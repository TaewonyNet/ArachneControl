"""self-signed 인증서 생성 검증 — GT-https.

실 https 사이트에 북마크릿을 주입하려면 서버가 https여야 한다(mixed-content 우회).
gen_cert가 유효한 PEM 인증서/키를 만드는지 가린다(openssl 없으면 skip).
"""
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from gen_cert import generate_cert  # noqa: E402


def test_self_signed_cert_generated_GT_https(tmp_path):
    """GT-https: gen_cert가 cert.pem·key.pem(PEM) 생성."""
    if not shutil.which("openssl"):
        pytest.skip("openssl 미설치 — 인증서 생성 skip")
    cert, key = generate_cert(tmp_path / "certs")
    assert cert.exists() and key.exists(), "인증서/키 미생성"
    cert_txt = cert.read_text()
    key_txt = key.read_text()
    assert "BEGIN CERTIFICATE" in cert_txt, "cert.pem이 PEM 인증서가 아님"
    assert "PRIVATE KEY" in key_txt, "key.pem이 PEM 키가 아님"
