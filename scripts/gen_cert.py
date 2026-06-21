#!/usr/bin/env python3
"""self-signed 인증서 생성 — https 서버용(실 https 사이트에 북마크릿 주입).

openssl CLI로 localhost/127.0.0.1 자기서명 인증서를 만든다(추가 의존성 없음).
주의: 자기서명이라 브라우저가 한 번 경고 → 서버 주소를 직접 방문해 예외 허용해야
이후 그 오리진의 스크립트 로드가 허용된다(mixed-content 우회).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def generate_cert(out_dir: str | Path = "certs") -> tuple[Path, Path]:
    """out_dir에 cert.pem · key.pem 자기서명 인증서를 생성하고 경로를 반환."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cert = out / "cert.pem"
    key = out / "key.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "365",
            "-subj", "/CN=localhost",
            "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    return cert, key


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "certs"
    cert, key = generate_cert(out)
    print(f"생성: {cert} · {key}")
    print("기동: uv run uvicorn arachne.main:app --app-dir src --port 8443 \\")
    print(f"        --ssl-keyfile {key} --ssl-certfile {cert}")
    print("→ https://127.0.0.1:8443/ui (자기서명: 한 번 방문해 예외 허용)")
