"""공통 오류 (FR-15). 응답 형식: {"error": {"code", "msg_id", "message", "detail"}}

msg_id 는 화면 정의서의 메시지 ID 이며, 프론트엔드가 한 곳에서 사용자 메시지로 바꾼다.
"""
from __future__ import annotations


class AppError(Exception):
    status = 400
    code = "BAD_REQUEST"
    msg_id: str | None = None
    message = "요청을 처리할 수 없습니다."

    def __init__(self, detail: str = "", *, message: str | None = None):
        super().__init__(detail or self.message)
        self.detail = detail
        if message:
            self.message = message

    def payload(self) -> dict:
        return {"error": {"code": self.code, "msg_id": self.msg_id, "message": self.message, "detail": self.detail}}


class InvalidFileType(AppError):
    status, code, msg_id = 415, "INVALID_FILE_TYPE", "MSG-01"
    message = "지원하지 않는 파일 형식입니다. PDF·이미지·HWP·Office 파일만 업로드할 수 있습니다."


class FileTooLarge(AppError):
    status, code, msg_id = 413, "FILE_TOO_LARGE", "MSG-02"
    message = "파일 크기는 20MB 이하여야 합니다."


class TooManyPages(AppError):
    """쪽수 상한 초과 — 일부만 처리해 결과가 빠지지 않도록 거절한다 (DF-02). 문구에 실제 쪽수를 넣으므로 msg_id 없음."""
    status, code, msg_id = 413, "TOO_MANY_PAGES", None

    def __init__(self, pages: int, limit: int):
        super().__init__(f"{pages}쪽 > {limit}쪽",
                         message=f"문서가 너무 깁니다 ({pages}쪽). {limit}쪽 이하 문서만 처리할 수 있습니다.")


class ExtractFailed(AppError):
    status, code, msg_id = 422, "EXTRACT_FAILED", "MSG-03"
    message = "문서에서 텍스트를 읽지 못했습니다. 다른 파일로 시도해 주세요."


class AIFailed(AppError):
    status, code, msg_id = 502, "AI_FAILED", "MSG-04"
    message = "요약에 실패했습니다. 다시 시도하거나 다른 모델을 선택해 주세요."


class IndexFailed(AppError):
    """유사 검색용 임베딩 색인 실패 (v0.26) — 요약 실패(MSG-04)와 구분한다."""
    status, code, msg_id = 502, "INDEX_FAILED", None
    message = "유사 검색용 색인을 만들지 못했습니다."


class AITimeout(AIFailed):
    status, code = 504, "AI_TIMEOUT"


class AIUnavailable(AIFailed):
    status, code = 503, "AI_UNAVAILABLE"


class NotFound(AppError):
    status, code = 404, "NOT_FOUND"
    message = "문서를 찾을 수 없습니다."


class JobCancelled(Exception):
    """작업 취소 (제어 흐름용 — 오류 응답이 아니라 중단 신호다).

    프론트 타임아웃·취소 요청을 받은 작업이 다음 단계(다음 묶음·다음 구간·
    최종 요약·다음 그림 읽기)로 넘어가기 전에 스스로 멈출 때 쓴다.
    summarize() 진행 콜백과 extract() 진행 콜백이 이 예외를 던지면
    워커·추출 스레드가 작업을 실패(CANCELLED)로 닫는다.
    """


class Cancelled(AppError):
    """취소된 작업의 HTTP 응답 (이미 끊긴 타임아웃 연결에는 사실상 도달하지 않음)."""
    status, code = 499, "CANCELLED"
    message = "작업이 취소되었습니다."


class JobTimeout(Exception):
    """작업 실행 기한 초과 (제어 흐름용 — JobCancelled 와 같은 방식으로 중단 신호로 쓴다).

    프론트 타이머가 아니라 서버가 작업의 기한을 소유한다: 차례를 받아 실행을 시작한 뒤
    jobs.timeout_s 를 넘기면, 다음 단계 진입 전에 이 예외로 멈추고 작업을 실패(TIMEOUT)로 닫는다.
    대기 중엔 기한이 닳지 않는다 — 작업 하나당 타임아웃 하나. 탭을 닫아도 기한은 살아 있다.
    """


class Timeout(AppError):
    """작업 전체 기한 초과의 HTTP 응답 (동기 경로에서 대기하던 연결에 반환)."""
    status, code, msg_id = 504, "TIMEOUT", "MSG-04"
    message = "작업 제한 시간을 초과했습니다."


class DBError(AppError):
    status, code, msg_id = 503, "DB_UNAVAILABLE", "MSG-05"
    message = "서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요."
