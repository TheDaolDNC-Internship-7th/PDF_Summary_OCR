"""서버 타이밍·기한 정책 단일 지점 (지시 9).

원칙: 서버가 기한의 주인이다. 프론트는 /api/config 로 같은 값을 따라간다.
config.yaml 에 값이 있으면 그게 우선이고, 없으면 여기가 기본값이다.
산재하던 초·간격·재시도 숫자는 모두 여기로 모은다 — 코드에 직접 숫자를 묻지 않는다.
"""
from __future__ import annotations

# -- 작업 기한 ---------------------------------------------------------------
JOB_TIMEOUT_S = 7200          # 작업 하나당 타임아웃 하나 (40분). 차례를 받아 실행을 시작한 시각부터 잰다.
STUCK_TIMEOUT_S = 900         # 진행 알림 없는 실행 단계의 멈춤 감지 (15분). 단일 단계 최장(요약 1회 600초)보다 길게.
SUPERVISOR_INTERVAL_S = 30    # 멈춤 감시·워커 재시작 루프 간격.
PIPELINE_WAIT_POLL_S = 1.0    # 동기 IF-02 직접 호출의 파이프라인 대기 확인 간격.
WORKER_RETRY_SLEEP_S = 1      # 차례잡기 실패 후 재시도 전 대기.

# -- 실시간 채널 --------------------------------------------------------------
WS_BROADCAST_INTERVAL_S = 0.5  # WS 작업 스냅샷 전송 간격 (바뀔 때만 전송).

# -- 외부 실행 -----------------------------------------------------------------
TABLE_WORKER_TIMEOUT_S = 60    # find_tables 격리 프로세스 제한 (세그폴트 대비).
LIBREOFFICE_INSTALL_TIMEOUT_S = 1200  # LibreOffice 설치 (수백 MB — 넉넉히).
APT_UPDATE_TIMEOUT_S = 300     # apt-get update 상한.

# -- AI·변환 (config ai./hwp./office. 가 있으면 그게 우선) -----------------------
AI_TIMEOUT_S = 600             # AI 1회 호출 제한 (NFR-02).
HWP_TIMEOUT_S = 180            # HWP 변환 1회 제한.
OFFICE_TIMEOUT_S = 180         # Office 변환 1회 제한.


STAGED_TTL_S = 24 * 3600    # 적재된 전송(처리 전 바이트) 보관 기한. 넘으면 스윕이 파일까지 지운다.


def _jobs(cfg: dict | None) -> dict:
    try:
        return (cfg or {}).get("jobs") or {}
    except AttributeError:
        return {}


def job_timeout_s(cfg: dict | None) -> float:
    """작업 전체 기한. config jobs.timeout_s 우선, 없으면 기본값."""
    try:
        return float(_jobs(cfg).get("timeout_s", JOB_TIMEOUT_S))
    except (TypeError, ValueError):
        return float(JOB_TIMEOUT_S)


def stuck_timeout_s(cfg: dict | None) -> float:
    """멈춤 감지 기한. config jobs.stuck_timeout_s 우선, 없으면 기본값."""
    try:
        return float(_jobs(cfg).get("stuck_timeout_s", STUCK_TIMEOUT_S))
    except (TypeError, ValueError):
        return float(STUCK_TIMEOUT_S)


def supervisor_interval_s(cfg: dict | None) -> float:
    """감시 루프 간격. config jobs.supervisor_interval_s 우선, 없으면 기본값."""
    try:
        return float(_jobs(cfg).get("supervisor_interval_s", SUPERVISOR_INTERVAL_S))
    except (TypeError, ValueError):
        return float(SUPERVISOR_INTERVAL_S)


def table_worker_timeout_s(cfg: dict | None) -> float:
    """표 탐색 격리 프로세스 제한. config jobs.table_worker_timeout_s 우선, 없으면 기본값."""
    try:
        return float(_jobs(cfg).get("table_worker_timeout_s", TABLE_WORKER_TIMEOUT_S))
    except (TypeError, ValueError):
        return float(TABLE_WORKER_TIMEOUT_S)
