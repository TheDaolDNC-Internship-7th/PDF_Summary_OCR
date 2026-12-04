"""Dr.Doc(똑똑) 백엔드 진입점.

실행: cd backend && uv run python -m app            (config.yaml server 의 주소·포트, HTTPS 설정 반영)
      또는 uv run uvicorn app.main:app --port 8000  (http 전용 — 예전 방식, HTTPS_ENABLED=1 이면 시작을 거부)
      가짜 AI(모델 없이): PDFBRIEF_FAKE_AI=1 uv run python -m app
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from . import config, db, policy
from .errors import AppError, DBError
from .libre_office_install import ensure as ensure_office
from .routers import documents, jobs, search
from .services import ai as ai_service
from .services import hwp as hwp_service
from .services import office as office_service

log = logging.getLogger("pdfbrief")

# 2초 폴링(작업 목록·단건 조회·요약 꼬리) 경로. access 로그(앱 미들웨어·uvicorn 자체)에서 정상 응답은 뺀다.
_POLL_PATH_RE = re.compile(r"^/api/jobs(?:/[^/]+(?:/draft-tail)?)?$")


class _PollAccessFilter(logging.Filter):
    """uvicorn 자체 access 로그용: 폴링 정상 응답이면 버린다 (오류는 남긴다).
    uvicorn 0.54 형식 '%s - "%s %s HTTP/%s" %d' = (client, method, path, version, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        # 로깅 필터 안에서는 절대 로그를 남기지 않는다 (재귀 호출 위험) —
        # 그래서 blind 가 아니라 형태가 깨진 access 레코드만 걸러내는 좁은 except 다.
        try:
            args = record.args
            if isinstance(args, tuple) and len(args) >= 5:
                method, path, status = args[1], args[2], args[4]
                if (method == "GET" and isinstance(status, int) and status < 400
                        and isinstance(path, str) and _POLL_PATH_RE.match(path.split("?", 1)[0])):
                    return False
        except (TypeError, IndexError, AttributeError):
            pass
        return True


def setup_logging(cfg: dict) -> None:
    """요청·오류·AI 호출 시간을 파일 로그로 (NFR-08)."""
    log_dir = config.resolve(cfg.get("storage", {}).get("log_dir", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    # 직접 실행(uvicorn app.main:app)·python -m app 둘 다 create_app import 때 여기 거쳐 필터가 붙는다
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _PollAccessFilter) for f in access.filters):
        access.addFilter(_PollAccessFilter())
    root = logging.getLogger("pdfbrief")
    if root.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(log_dir / "app.log", maxBytes=5 * 2**20, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    root.setLevel(logging.INFO)


TLS_ACTIVE_ENV = "PDFBRIEF_TLS_ACTIVE"         # python -m app 이 TLS 로 띄웠다는 표시 (uvicorn 직접 실행과 구분)


def check_tls(cfg: dict) -> None:
    """HTTPS 가 켜져 있는데 인증서·개인키가 없거나, TLS 없이 실행됐으면 이유를 로그에 남기고 시작을 막는다.
    꺼져 있으면(기본) 아무것도 하지 않는다 — 예전과 똑같이 http."""
    t = config.tls(cfg)
    why = t.problem()
    if why is None and t.enabled and os.environ.get(TLS_ACTIVE_ENV) != "1" and "--ssl-certfile" not in sys.argv:
        why = ("HTTPS 가 켜져 있지만 TLS 없이 실행되었습니다 — `uv run python -m app` 으로 실행하세요 "
               "(uvicorn 을 직접 쓰면 --ssl-certfile/--ssl-keyfile 필요)")
    if why:
        log.error("시작 중단: %s", why)
        raise RuntimeError(why)


def create_app(cfg: dict | None = None, ai: ai_service.AIService | None = None) -> FastAPI:
    if cfg is not None:
        config.set_active(cfg)
    cfg = config.get()
    setup_logging(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        check_tls(cfg)                                 # HTTPS 설정이 잘못됐으면 시작하지 않음 (DB 실패와 같은 방식)
        db.init(config.database_url(cfg))              # PostgreSQL 접속 + 스키마 적용 (실패하면 시작하지 않음)
        if "PYTEST_CURRENT_TEST" not in os.environ and os.environ.get("PDFBRIEF_SKIP_OFFICE_INSTALL") != "1":
            ok, detail = ensure_office()               # 없으면 OS 별로 설치 시도, 실패해도 시작은 계속
            log.info("LibreOffice: %s (%s)", "사용 가능" if ok else "없음", detail)
        app.state.ai = ai or ai_service.create(cfg)
        log.info("started ai_mode=%s db=postgresql", app.state.ai.mode)
        yield
        app.state.ai.shutdown()                        # 띄운 llama-server 종료
        db.close()

    app = FastAPI(title="Dr.Doc (똑똑)", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=cfg.get("server", {}).get("cors_origins", ["*"]),
                       allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["Content-Disposition"])

    # 2초 폴링(작업 목록·단건·요약 꼬리)은 정상 응답이면 access 로그에서 뺀다 — 로그가 묻힘. 오류는 남긴다.
    @app.middleware("http")
    async def access_log(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        if request.url.path.startswith("/api") and not (
                response.status_code < 400 and _POLL_PATH_RE.match(request.url.path)):
            log.info("%s %s -> %s %.2fs", request.method, request.url.path, response.status_code, time.perf_counter() - t0)
        return response

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        level = logging.ERROR if exc.status >= 500 else logging.WARNING
        log.log(level, "%s %s: %s (%s)", request.url.path, exc.code, exc.detail, exc.msg_id)
        return JSONResponse(exc.payload(), status_code=exc.status)

    async def db_down(request: Request, exc: Exception):
        log.error("DB 연결 오류 %s: %s", request.url.path, exc)
        return JSONResponse(DBError(str(exc)[:300]).payload(), status_code=DBError.status)

    app.add_exception_handler(psycopg.OperationalError, db_down)   # DB 컨테이너가 꺼짐 등
    app.add_exception_handler(PoolTimeout, db_down)                # 연결 풀이 DB 에 닿지 못함

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse({"error": {"code": "VALIDATION", "msg_id": None, "message": "요청 형식이 올바르지 않습니다.",
                                       "detail": str(exc.errors())[:500]}}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"error": {"code": "INTERNAL", "msg_id": None,
                                       "message": "서버 내부 오류가 발생했습니다.", "detail": str(exc)[:300]}},
                            status_code=500)

    @app.get("/api/config", tags=["system"], summary="화면에서 쓰는 설정값과 모델 준비 상태")
    def client_config(request: Request):
        c = config.get()
        st = request.app.state.ai.status()
        return {
            "max_upload_mb": c.get("upload", {}).get("max_mb", 20),
            "allowed_exts": c.get("upload", {}).get("allowed_exts", []),
            "ai_timeout_s": c.get("ai", {}).get("timeout_s", policy.AI_TIMEOUT_S),
            "job_timeout_s": (c.get("jobs", {}) or {}).get("timeout_s", policy.JOB_TIMEOUT_S),   # 작업 전체 기한 (서버 소유, 프론트는 여유를 두고 따름)
            "page_size": c.get("search", {}).get("page_size", 10),
            "max_pages": c.get("extract", {}).get("max_pages", 300),
            "image_ocr_default": bool((c.get("extract", {}).get("image_ocr") or {}).get("enabled", True)),
            "hwp": dict(zip(("available", "detail"), hwp_service.available(c))),   # HWP 변환기(rhwp) 준비 여부
            "office": dict(zip(("available", "detail"), office_service.available(c))),   # Office 변환기(soffice) 준비 여부
            "ai": st,
        }

    @app.get("/api/health", tags=["system"])
    def health():
        return {"status": "ok"}

    app.include_router(documents.router)
    app.include_router(jobs.router)
    app.include_router(search.router)
    return app


app = create_app()
