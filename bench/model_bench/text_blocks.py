"""OCR 블록 텍스트 형식 (bench·backend 공용 어휘).

추출 텍스트는 블록마다 '[종류] 내용' 표시를 붙인다. 종류 이름은 프론트 lib/blocks.ts 와 맞춘다.
"""
from __future__ import annotations

import re

BLOCK_LABELS = {"title": "제목", "text": "본문", "table": "표", "figure": "그림", "image": "그림",
                "picture": "그림", "chart": "차트", "formula": "수식", "list": "목록", "caption": "그림 설명",
                "header": "머리글", "footer": "바닥글"}
BLOCK_MARKER = re.compile(r"^\[(제목|본문|표|그림|차트|수식|목록|그림 설명|머리글|바닥글)\] ?", re.M)


def strip_block_markers(text: str) -> str:
    """키워드 위치 찾기·정확도 계산용: 저장 형식의 [종류] 표시를 뗀다."""
    return BLOCK_MARKER.sub("", text or "")
