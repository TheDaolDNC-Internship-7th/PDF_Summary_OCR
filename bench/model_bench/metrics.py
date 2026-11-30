"""정확도 지표 (모델 서버 없이 단독 테스트 가능한 순수 함수들)."""
from __future__ import annotations

import math
import re
import unicodedata

from rapidfuzz.distance import Levenshtein, LCSseq

# ---------------------------------------------------------------- OCR 정규화
_REF_LABEL = re.compile(r"<\|ref\|>.*?<\|/ref\|>", re.S)      # DeepSeek-OCR 계열: <|ref|>블록종류<|/ref|>
_BLOCK_LABEL = re.compile(r"\b[A-Za-z_]+\s*(?:<LEVEL\d+>)?\s*\[\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?){3}\s*\]")  # Unlimited-OCR-2: title[x1,y1,x2,y2], title<LEVEL1>[...]
_SPECIAL_TOKEN = re.compile(r"<\|[^|>]*\|>")                 # <|det|> 같은 모델 특수 토큰
_HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")                 # <table>, <td> ...
_BOX = re.compile(r"\[\[?\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?){3}\s*\]?\]")  # [[x1,y1,x2,y2]]
_MD_MARK = re.compile(r"(^|\s)(#{1,6}|[-*+]|\d+\.)\s+", re.M)  # 마크다운 제목/목록 기호
_MD_INLINE = re.compile(r"[*_`|]+")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}.*$", re.M)
_WS = re.compile(r"\s+")


def normalize_ocr(text: str) -> str:
    """레이아웃/마크다운 표기를 걷어내고 '읽히는 텍스트'만 남긴다."""
    t = unicodedata.normalize("NFC", text or "")
    t = _REF_LABEL.sub(" ", t)
    t = _BLOCK_LABEL.sub(" ", t)
    t = _SPECIAL_TOKEN.sub(" ", t)
    t = _BOX.sub(" ", t)
    t = _HTML_TAG.sub(" ", t)
    t = _TABLE_SEP.sub(" ", t)
    t = _MD_MARK.sub(r"\1", t)
    t = _MD_INLINE.sub(" ", t)
    return _WS.sub(" ", t).strip()


def cer(ref: str, hyp: str, ignore_space: bool = False) -> float:
    """Character Error Rate = 편집거리 / 정답 길이 (0이 최고, 1을 넘을 수 있음)."""
    r, h = normalize_ocr(ref), normalize_ocr(hyp)
    if ignore_space:
        r, h = r.replace(" ", ""), h.replace(" ", "")
    if not r:
        return 0.0 if not h else 1.0
    return Levenshtein.distance(r, h) / len(r)


def wer(ref: str, hyp: str) -> float:
    r, h = normalize_ocr(ref).split(), normalize_ocr(hyp).split()
    if not r:
        return 0.0 if not h else 1.0
    return Levenshtein.distance(r, h) / len(r)


# ------------------------------------------------------------- 요약 지표
_HANGUL = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[^\W\d_]", re.U)


def korean_ratio(text: str) -> float:
    """문자(letter) 중 한글 비율 — 모델이 한국어로 답했는지 확인용."""
    letters = _LETTER.findall(text or "")
    return len(_HANGUL.findall(text or "")) / len(letters) if letters else 0.0


def rouge_l_char(ref: str, hyp: str) -> float:
    """문자 단위 ROUGE-L F1 (한국어는 형태소 분석 없이 문자 단위가 무난)."""
    r, h = _WS.sub("", ref or ""), _WS.sub("", hyp or "")
    if not r or not h:
        return 0.0
    lcs = LCSseq.similarity(r, h)
    p, rc = lcs / len(h), lcs / len(r)
    return 0.0 if p + rc == 0 else 2 * p * rc / (p + rc)


def keyword_coverage(text: str, keywords: list[str]) -> float:
    """정답 키워드 중 출력에 등장한 비율 (공백 무시)."""
    if not keywords:
        return float("nan")
    t = _WS.sub("", (text or "").lower())
    return sum(1 for k in keywords if _WS.sub("", k.lower()) in t) / len(keywords)


def compression_ratio(source: str, summary: str) -> float:
    return len(summary or "") / max(1, len(source or ""))


# ------------------------------------------------------------ 임베딩 지표
def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def retrieval_metrics(sim: list[list[float]], positives: list[set[int]], k: int = 3) -> dict:
    """sim[q][d] 유사도 행렬과 질의별 정답 문서 인덱스로 Recall@1/@k, MRR, 정답-오답 유사도 격차 계산."""
    r1 = rk = mrr = gap = 0.0
    for row, pos in zip(sim, positives):
        order = sorted(range(len(row)), key=lambda i: -row[i])
        rank = next(i for i, d in enumerate(order, 1) if d in pos)
        r1 += rank == 1
        rk += rank <= k
        mrr += 1 / rank
        pos_s = [row[i] for i in pos]
        neg_s = [row[i] for i in range(len(row)) if i not in pos] or [0.0]
        gap += sum(pos_s) / len(pos_s) - sum(neg_s) / len(neg_s)
    n = len(sim) or 1
    return {"recall@1": r1 / n, f"recall@{k}": rk / n, "mrr": mrr / n, "pos_neg_gap": gap / n}
