"""HTTPS 설정 (기본 끔 · 환경변수 우선 · 인증서 없으면 시작 거부)."""
from __future__ import annotations

import pytest

from app import config
from app.main import TLS_ACTIVE_ENV, check_tls

TLS_ENV = ("HTTPS_ENABLED", "SSL_CERTFILE", "SSL_KEYFILE", TLS_ACTIVE_ENV)


@pytest.fixture(autouse=True)
def _no_tls_env(monkeypatch):
    for k in TLS_ENV:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def pem(tmp_path):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    cert.write_text("cert")
    key.write_text("key")
    return cert, key


def _cfg(**server):
    return {"server": {"host": "127.0.0.1", "port": 8000, **server}}


def test_default_is_off_and_check_is_noop():
    t = config.tls(_cfg())
    assert t.enabled is False and t.problem() is None
    check_tls(_cfg())                                          # 아무것도 안 함 (예전 동작 그대로)


def test_env_overrides_config(monkeypatch, pem):
    cert, key = pem
    assert config.tls(_cfg(https=True)).enabled is True
    monkeypatch.setenv("HTTPS_ENABLED", "0")
    assert config.tls(_cfg(https=True)).enabled is False       # 0 이면 설정 파일보다 우선해 끔
    monkeypatch.setenv("HTTPS_ENABLED", "")
    assert config.tls(_cfg(https=True)).enabled is True        # 비어 있으면 설정 파일 값
    monkeypatch.setenv("HTTPS_ENABLED", "1")
    monkeypatch.setenv("SSL_CERTFILE", str(cert))
    monkeypatch.setenv("SSL_KEYFILE", str(key))
    t = config.tls(_cfg(certfile="other.pem", keyfile="other-key.pem"))
    assert t.enabled and t.certfile == cert and t.keyfile == key and t.problem() is None


def test_missing_cert_or_key_is_reported(monkeypatch, pem, tmp_path):
    cert, _ = pem
    monkeypatch.setenv("HTTPS_ENABLED", "1")
    assert "인증서(PEM) 경로가 없습니다" in config.tls(_cfg()).problem()
    monkeypatch.setenv("SSL_CERTFILE", str(cert))
    assert "개인키(PEM) 경로가 없습니다" in config.tls(_cfg()).problem()
    monkeypatch.setenv("SSL_KEYFILE", str(tmp_path / "없는파일.pem"))
    assert "개인키(PEM) 파일이 없습니다" in config.tls(_cfg()).problem()


def test_startup_refused_without_cert(monkeypatch, make_client, caplog):
    """DB 접속 실패와 같은 방식: 이유를 로그에 남기고 앱이 시작되지 않는다."""
    monkeypatch.setenv("HTTPS_ENABLED", "1")
    with pytest.raises(RuntimeError, match="인증서"):
        with make_client():
            pass
    assert any("시작 중단" in r.getMessage() for r in caplog.records)


def test_tls_on_but_plain_uvicorn_is_refused(monkeypatch, pem):
    cert, key = pem
    for k, v in (("HTTPS_ENABLED", "1"), ("SSL_CERTFILE", str(cert)), ("SSL_KEYFILE", str(key))):
        monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match="python -m app"):
        check_tls(_cfg())                                      # 조용히 http 로 뜨지 않게
    monkeypatch.setenv(TLS_ACTIVE_ENV, "1")
    check_tls(_cfg())                                          # 실행기가 TLS 로 띄운 경우 통과


def test_launcher(monkeypatch, pem):
    from app import __main__ as launcher

    calls = []
    monkeypatch.setattr(launcher.uvicorn, "run", lambda *a, **kw: calls.append(kw))
    monkeypatch.setattr(launcher.config, "get", lambda: _cfg())
    assert launcher.main(["--port", "8010"]) == 0
    assert calls[-1] == {"host": "127.0.0.1", "port": 8010}                         # 끄면 TLS 인자 없음
    monkeypatch.setenv("HTTPS_ENABLED", "1")
    assert launcher.main([]) == 1 and len(calls) == 1                                # 인증서 없으면 띄우지 않고 종료
    cert, key = pem
    monkeypatch.setenv("SSL_CERTFILE", str(cert))
    monkeypatch.setenv("SSL_KEYFILE", str(key))
    assert launcher.main([]) == 0
    assert calls[-1]["ssl_certfile"] == str(cert) and calls[-1]["ssl_keyfile"] == str(key)
