"""BlobStore 단위테스트 — 직접 업로드(`put`/`get`) + 청크 재조립(`add_chunk`) — GT-blob-store.

`tests/integration/test_blob.py`(GT-blob)는 HTTP 레벨(POST /agent/blob)만 다루고
청크 업로드(`GET /api/v1/blob-chunk.json` → `add_chunk`) 경로는 커버하지 않는다 —
이 파일이 그 격차를 메운다: 정상 재조립, 순서 뒤바뀐 청크, op 불일치, 손상된
base64, 크기 초과, 그리고 upload_id당 total 불일치 크래시(실측 재현·수정) 회귀.
"""
from __future__ import annotations

import base64

from arachne.adapters.blob_store import BlobStore, MAX_BLOB_BYTES


def _chunks(raw: bytes, n: int) -> list[str]:
    b64 = base64.b64encode(raw).decode()
    size = -(-len(b64) // n)  # ceil
    return [b64[i * size:(i + 1) * size] for i in range(n)] or [""]


def test_add_chunk_reassembles_in_order_GT_blob_store() -> None:
    """GT-blob-store: 청크가 순서대로 도착하면 마지막 청크에서 blob_id를 반환한다."""
    store = BlobStore()
    payload = b"\xff\xd8\xff\xe0" + b"x" * 5000
    parts = _chunks(payload, 4)
    blob_id = None
    for i, part in enumerate(parts):
        blob_id = store.add_chunk("op_a", "up1", i, len(parts), "image/jpeg", part)
        if i < len(parts) - 1:
            assert blob_id is None, f"미완성 상태에서 blob_id가 나옴(idx={i})"
    assert blob_id is not None
    got = store.get(blob_id, "op_a")
    assert got is not None and got[0] == payload and got[1] == "image/jpeg"


def test_add_chunk_out_of_order_still_reassembles_correctly_GT_blob_store() -> None:
    """GT-blob-store: 청크가 뒤섞여 도착해도 idx 순서대로 재조립된다(순서 자체는 무관)."""
    store = BlobStore()
    payload = b"small-out-of-order-blob"
    parts = _chunks(payload, 3)
    order = [2, 0, 1]
    blob_id = None
    for i in order:
        blob_id = store.add_chunk("op_b", "up2", i, len(parts), "text/plain", parts[i])
    assert blob_id is not None
    got = store.get(blob_id, "op_b")
    assert got is not None and got[0] == payload


def test_add_chunk_rejects_mismatched_op_GT_blob_store() -> None:
    """GT-blob-store: 최초 등록과 다른 op로 같은 upload_id를 노려도 무시(None)한다."""
    store = BlobStore()
    assert store.add_chunk("op_owner", "up3", 0, 2, "text/plain", "AA") is None
    # 다른 op가 같은 upload_id로 끼어들어도 진행 안 됨(None) — op-스코프 보호.
    assert store.add_chunk("op_attacker", "up3", 1, 2, "text/plain", "BB") is None
    # 정당한 op가 나머지를 채우면 정상 완료.
    blob_id = store.add_chunk("op_owner", "up3", 1, 2, "text/plain", "BB")
    assert blob_id is not None
    assert store.get(blob_id, "op_attacker") is None  # 공격자 op로는 여전히 회수 불가


def test_add_chunk_rejects_idx_out_of_range_for_stored_total_GT_blob_store() -> None:
    """GT-blob-store(회귀): 같은 upload_id에 total이 다르게 와도(오류/변조) 크래시 없이 무시된다.

    실측 재현: 최초 등록 시의 total(=3)을 기준으로 idx 범위를 검증하지 않으면, 이후 요청이
    다른 total(=5)을 주장해 idx=4처럼 p.total(3) 밖의 키가 저장되고, 재조립 시
    `range(p.total)` 순회 중 누락된 idx에서 KeyError로 크래시했다.
    """
    store = BlobStore()
    payload = b"ArachneChunkRegressionPayload123"
    parts = _chunks(payload, 3)  # 최초 등록 total=3
    assert store.add_chunk("op_a", "up4", 0, 3, "text/plain", parts[0]) is None
    assert store.add_chunk("op_a", "up4", 1, 3, "text/plain", parts[1]) is None
    # total=5라고 우기며 idx=4(=최초 등록 total=3 밖)를 보냄 — 크래시하지 않고 무시(None).
    assert store.add_chunk("op_a", "up4", 4, 5, "text/plain", "garbage") is None
    # idx=2를 정상적으로 채우면(원래 total=3 기준) 그제서야 완료.
    blob_id = store.add_chunk("op_a", "up4", 2, 3, "text/plain", parts[2])
    assert blob_id is not None
    got = store.get(blob_id, "op_a")
    assert got is not None and got[0] == payload


def test_add_chunk_rejects_corrupt_base64_GT_blob_store() -> None:
    """GT-blob-store: 재조립 결과가 유효한 base64가 아니면 None(블롭 미생성)."""
    store = BlobStore()
    assert store.add_chunk("op_a", "up5", 0, 1, "text/plain", "not-valid-base64!!") is None


def test_add_chunk_rejects_oversized_result_GT_blob_store() -> None:
    """GT-blob-store: 재조립된 바이트가 MAX_BLOB_BYTES를 넘으면 None(저장 거부)."""
    store = BlobStore()
    oversized = b"x" * (MAX_BLOB_BYTES + 1)
    parts = _chunks(oversized, 2)
    assert store.add_chunk("op_a", "up6", 0, 2, "application/octet-stream", parts[0]) is None
    assert store.add_chunk("op_a", "up6", 1, 2, "application/octet-stream", parts[1]) is None


def test_chunk_upload_rejects_oversize_and_duplicates_GT_blob_store(monkeypatch):
    """무인증 청크 업로드가 재조립 전 메모리를 무한히 쌓지 못한다."""
    from arachne.adapters import blob_store as bs

    monkeypatch.setattr(bs, "MAX_B64_CHARS", 8)
    store = bs.BlobStore()
    assert store.add_chunk("op", "u1", 0, 3, "image/png", "AAAA") is None
    assert store.add_chunk("op", "u1", 0, 3, "image/png", "AAAA") is None  # 중복 idx 무시
    assert store._pending["u1"].size == 4
    assert store.add_chunk("op", "u1", 1, 3, "image/png", "AAAAAAAA") is None  # 상한 초과
    assert store._pending["u1"].size == 4


def test_pending_upload_count_capped_GT_blob_store(monkeypatch):
    from arachne.adapters import blob_store as bs

    monkeypatch.setattr(bs, "MAX_PENDING_UPLOADS", 2)
    store = bs.BlobStore()
    for i in range(5):
        store.add_chunk("op", f"u{i}", 0, 2, "image/png", "AAAA")
    assert len(store._pending) == 2
