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


## HWP-MSG (다음 에이전트용 — 프론트 작업 시): 허용 형식에 HWP 가 들어갔으므로
## frontend/src/messages.ts 의 MSG-01 문구도 "PDF·이미지·HWP" 로 맞춰야 한다. 이번 작업은 백엔드만.
class InvalidFileType(AppError):
    status, code, msg_id = 415, "INVALID_FILE_TYPE", "MSG-01"
    message = "지원하지 않는 파일 형식입니다. PDF·이미지·HWP 파일만 업로드할 수 있습니다."


class FileTooLarge(AppError):
    status, code, msg_id = 413, "FILE_TOO_LARGE", "MSG-02"
    message = "파일 크기는 20MB 이하여야 합니다."


class ExtractFailed(AppError):
    status, code, msg_id = 422, "EXTRACT_FAILED", "MSG-03"
    message = "문서에서 텍스트를 읽지 못했습니다. 다른 파일로 시도해 주세요."


class AIFailed(AppError):
    status, code, msg_id = 502, "AI_FAILED", "MSG-04"
    message = "요약에 실패했습니다. 다시 시도하거나 다른 모델을 선택해 주세요."


class AITimeout(AIFailed):
    status, code = 504, "AI_TIMEOUT"


class AIUnavailable(AIFailed):
    status, code = 503, "AI_UNAVAILABLE"


class NotFound(AppError):
    status, code = 404, "NOT_FOUND"
    message = "문서를 찾을 수 없습니다."


class DBError(AppError):
    status, code, msg_id = 503, "DB_UNAVAILABLE", "MSG-05"
    message = "서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요."
