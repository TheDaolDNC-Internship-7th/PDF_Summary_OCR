"""설정 로딩: backend/config.yaml + .env (NFR-05, NFR-10)."""
from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("PDFBRIEF_CONFIG", BACKEND_DIR / "config.yaml"))

load_dotenv(BACKEND_DIR / ".env")

_active: dict | None = None


def resolve(p: str | Path) -> Path:
    """설정의 상대 경로는 backend/ 기준."""
    p = Path(p).expanduser()
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


def load() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    if os.environ.get("PDFBRIEF_FAKE_AI") == "1":
        cfg.setdefault("ai", {})["mode"] = "fake"
    return cfg


def get() -> dict:
    global _active
    if _active is None:
        _active = load()
    return _active


def set_active(cfg: dict) -> None:
    """테스트 등에서 설정 전체를 교체."""
    global _active
    _active = cfg


def with_patch(patch: dict) -> dict:
    """설정 파일 원본에 patch 를 깊게 병합한 사본 (이전에 바꾼 설정이 섞이지 않게 원본 기준)."""
    base = copy.deepcopy(load())

    def merge(a: dict, b: dict):
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict):
                merge(a[k], v)
            else:
                a[k] = v
    merge(base, patch)
    return base


def database_url(cfg: dict | None = None) -> str:
    """접속 정보는 .env 의 DATABASE_URL (NFR-05). 테스트는 설정의 database.url 로 덮어쓴다."""
    url = ((cfg or get()).get("database") or {}).get("url") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL 이 없습니다. backend/.env 에 DATABASE_URL=postgresql://... 를 적으세요 (README 참고)")
    return url


class TLS:
    """HTTPS 설정 (기본 끔). 환경변수가 있으면 설정 파일(server.https/certfile/keyfile)보다 우선 —
    HTTPS_ENABLED (1 이면 켬, 0 이면 끔, 비어 있으면 설정 파일 값), SSL_CERTFILE, SSL_KEYFILE (ai.mode 의 PDFBRIEF_FAKE_AI 와 같은 방식)."""

    def __init__(self, enabled: bool, certfile: Path | None, keyfile: Path | None):
        self.enabled, self.certfile, self.keyfile = enabled, certfile, keyfile

    def problem(self) -> str | None:
        """켜져 있는데 인증서·개인키가 없으면 그 이유 (None 이면 문제없음 또는 꺼짐)."""
        if not self.enabled:
            return None
        for label, env, path in (("인증서(PEM)", "SSL_CERTFILE", self.certfile), ("개인키(PEM)", "SSL_KEYFILE", self.keyfile)):
            if path is None:
                return f"HTTPS 가 켜져 있지만 {label} 경로가 없습니다 ({env} 또는 config.yaml server.{env[4:].lower()})"
            if not path.is_file():
                return f"HTTPS {label} 파일이 없습니다: {path} ({env})"
        return None


def tls(cfg: dict | None = None) -> TLS:
    srv = (cfg or get()).get("server", {}) or {}
    env = os.environ.get("HTTPS_ENABLED", "").strip()
    enabled = env == "1" if env else bool(srv.get("https", False))

    def path(env_name: str, key: str) -> Path | None:
        v = os.environ.get(env_name, "").strip() or str(srv.get(key) or "").strip()
        return resolve(v) if v else None
    return TLS(enabled, path("SSL_CERTFILE", "certfile"), path("SSL_KEYFILE", "keyfile"))


def openai_key() -> str | None:
    return os.environ.get("OPENAI_API_KEY") or None
