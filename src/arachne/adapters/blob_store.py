"""바이너리 블롭 임시 저장소 (specs/17 §2 `fetch_image`).

로더가 인증된 페이지 컨텍스트에서 fetch한 이미지 등 바이너리를 업로드받아 잠깐
보관한다(휘발성 — 프로세스 메모리, DB 아님). 브리지/운영자가 GET으로 곧바로
내려받아 가는 용도라 TTL을 짧게 둔다.

청크 조립(D-blob-chunk, 실측 대응): 대상 사이트의 CSP `connect-src`가 임의 외부
도메인으로의 fetch()를 차단하는 경우(예: grok.com — script-src는 strict-dynamic,
img-src는 https: 와일드카드라 통과하지만 connect-src는 엄격 화이트리스트)를 위해,
`<img src>` GET 비콘(HTTP/2 헤더 크기 실측 상한 ~65KB 이내로 분할)으로 여러 조각을
보내 서버에서 재조립하는 경로도 제공한다.
"""
from __future__ import annotations

import base64
import binascii
import secrets
import threading
from datetime import datetime, timezone
from typing import NamedTuple

BLOB_TTL_SECONDS = 600.0          # 10분 — 즉시 소비 용도, 장기 보관 불필요
MAX_BLOB_BYTES = 15 * 1024 * 1024  # 15MB — 텔레그램 sendPhoto 상한(10MB)에 여유
# 업로드 엔드포인트는 무인증 공개다 — 재조립 전 메모리가 무한히 쌓이지 않게 상한을 둔다.
MAX_B64_CHARS = MAX_BLOB_BYTES * 4 // 3 + 4       # 블롭 1개의 base64 최대 길이
MAX_PENDING_UPLOADS = 64                           # 동시 미완 청크 업로드 수
MAX_TOTAL_BYTES = 256 * 1024 * 1024                # 보관 중 블롭+미완 청크 합계


class _Blob(NamedTuple):
    data: bytes
    content_type: str
    op: str
    created_at: datetime


class _PendingUpload:
    __slots__ = ("op", "total", "content_type", "chunks", "created_at", "size")

    def __init__(self, op: str, total: int, content_type: str) -> None:
        self.op = op
        self.total = total
        self.content_type = content_type
        self.chunks: dict[int, str] = {}
        self.size = 0
        self.created_at = datetime.now(timezone.utc)


class BlobStore:
    """op-스코프 바이너리 저장소(스레드 안전, TTL 청소)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._blobs: dict[str, _Blob] = {}
        self._pending: dict[str, _PendingUpload] = {}

    def _used_bytes(self) -> int:
        return sum(len(b.data) for b in self._blobs.values()) + sum(p.size for p in self._pending.values())

    def put(self, op: str, data: bytes, content_type: str) -> str | None:
        """저장 후 blob_id 반환. 전체 보관 용량(MAX_TOTAL_BYTES)을 넘으면 None."""
        blob_id = "blob_" + secrets.token_hex(12)
        with self._lock:
            self._evict_stale()
            if self._used_bytes() + len(data) > MAX_TOTAL_BYTES:
                return None
            self._blobs[blob_id] = _Blob(
                data=data, content_type=content_type, op=op,
                created_at=datetime.now(timezone.utc),
            )
        return blob_id

    def get(self, blob_id: str, op: str) -> tuple[bytes, str] | None:
        """op이 일치할 때만 반환 — 다른 op의 blob_id를 추측해도 못 가져가게."""
        with self._lock:
            b = self._blobs.get(blob_id)
            if b is None or b.op != op:
                return None
            return b.data, b.content_type

    def add_chunk(
        self, op: str, upload_id: str, idx: int, total: int,
        content_type: str, data_b64: str,
    ) -> str | None:
        """base64 청크 1개 추가. 전부 모이면 재조립해 정식 블롭으로 저장하고 blob_id 반환.

        아직 미완이면 None. op이 최초 등록과 다르면(다른 세션이 upload_id를 노렸을
        가능성) 무시하고 None.
        """
        with self._lock:
            self._evict_stale()
            p = self._pending.get(upload_id)
            if p is None:
                if len(self._pending) >= MAX_PENDING_UPLOADS:
                    return None
                p = _PendingUpload(op=op, total=total, content_type=content_type)
                self._pending[upload_id] = p
            # idx는 최초 등록 시의 p.total(요청마다 total이 달라도 무시하고 고정) 기준으로
            # 검증한다 — 엔드포인트는 요청 자체의 total로만 idx를 검증하므로, 같은
            # upload_id에 total이 다르게 오면(오류·변조) idx가 p.total 밖에 저장되어
            # 재조립 시 range(p.total) 순회 중 KeyError로 크래시할 수 있었다(실측 재현).
            if p.op != op or not (0 <= idx < p.total) or len(p.chunks) >= p.total:
                return None
            if idx in p.chunks or p.size + len(data_b64) > MAX_B64_CHARS:
                return None  # 중복 조각·용량 초과는 버린다(메모리 상한)
            if self._used_bytes() + len(data_b64) > MAX_TOTAL_BYTES:
                return None
            p.chunks[idx] = data_b64
            p.size += len(data_b64)
            if len(p.chunks) < p.total:
                return None
            ordered = "".join(p.chunks[i] for i in range(p.total))
            del self._pending[upload_id]
        try:
            raw = base64.b64decode(ordered, validate=True)
        except (binascii.Error, ValueError):
            return None
        if len(raw) > MAX_BLOB_BYTES:
            return None
        return self.put(op, raw, content_type)

    def _evict_stale(self) -> None:
        now = datetime.now(timezone.utc)
        for k in list(self._blobs.keys()):
            if (now - self._blobs[k].created_at).total_seconds() > BLOB_TTL_SECONDS:
                del self._blobs[k]
        for k in list(self._pending.keys()):
            if (now - self._pending[k].created_at).total_seconds() > BLOB_TTL_SECONDS:
                del self._pending[k]


# 앱 전역 단일 저장소
BLOBS = BlobStore()
