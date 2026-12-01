"""PostgreSQL 16 + pgvector 저장소 (FR-12). 드라이버 psycopg 3 + 연결 풀.

스키마: backend/schema.sql (물리 ERD 그대로). 시작할 때 자동 적용(IF NOT EXISTS).
  documents 1─N pages · 1─0..1 summaries · 1─0..N keywords · 1─0..N chunks (ON DELETE CASCADE)
검색: 목록(IF-03) = ILIKE + pg_trgm GIN, 유사 문서(IF-06) = pgvector 코사인 거리(<=>) + HNSW.
접속 정보: .env 의 DATABASE_URL (NFR-05).
"""
from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

log = logging.getLogger("pdfbrief.db")

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"
EMBED_DIM = 1024                       # chunks.embedding VECTOR(1024) — bge-m3

_pool: ConnectionPool | None = None


class DBUnavailable(RuntimeError):
    pass


def init(url: str) -> None:
    """스키마 적용 후 연결 풀 생성. 확장(vector)이 먼저 있어야 벡터 타입을 등록할 수 있어 순서가 중요."""
    global _pool
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    except psycopg.OperationalError as e:
        raise DBUnavailable(f"PostgreSQL 에 연결할 수 없습니다 (DATABASE_URL 확인, DB 컨테이너 실행 여부): {e}") from e
    _pool = ConnectionPool(url, min_size=1, max_size=5, open=True,
                           kwargs={"row_factory": dict_row}, configure=register_vector)


def close() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def _conn():
    if _pool is None:
        raise DBUnavailable("db.init() 이 호출되지 않음")
    return _pool.connection()          # with 블록이 끝나면 commit (예외면 rollback)


def truncate_all() -> None:
    """테스트용: 모든 데이터 삭제 + ID 초기화."""
    with _conn() as c:
        c.execute("TRUNCATE documents RESTART IDENTITY CASCADE")


# ---------------------------------------------------------------- 변환
def _ts(v) -> str:
    """TIMESTAMPTZ → 이 PC 현지 시각 ISO 문자열 (DB 는 UTC 로 보관)."""
    return v.astimezone().isoformat(timespec="seconds") if isinstance(v, datetime) else str(v)


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def _doc(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {**row, "created_at": _ts(row["created_at"]), "extract_s": _num(row["extract_s"])}


def _cut(s: str | None, n: int) -> str | None:
    return s[:n] if isinstance(s, str) else s


def _file_name(name: str) -> str:
    """VARCHAR(255) — 너무 긴 파일명은 확장자를 살려 자른다."""
    if len(name) <= 255:
        return name
    stem, dot, ext = name.rpartition(".")
    return (stem[: 254 - len(ext)] + dot + ext) if dot and len(ext) < 20 else name[:255]


def like_pattern(q: str) -> str:
    """ILIKE 부분 일치 패턴. 검색어의 %, _, \\ 는 글자 그대로 찾는다 (DF-04, MIG-05)."""
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


# ---------------------------------------------------------------- documents
def create_document(file_name, stored_path, file_size, file_type, pages: list[dict], ocr_model, extract_s) -> int:
    with _conn() as c:
        doc_id = c.execute(
            "INSERT INTO documents (file_name, stored_path, file_size, file_type, page_count, ocr_used, ocr_model, extract_s)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (_file_name(file_name), str(stored_path), file_size, file_type, len(pages),
             any(p["source"] == "ocr" or p.get("ocr_regions") for p in pages),   # 그림 영역 OCR 도 OCR 사용
             _cut(ocr_model, 100), extract_s)).fetchone()["id"]
        with c.cursor() as cur:
            cur.executemany("INSERT INTO pages (document_id, page_no, text, source, blocks) VALUES (%s,%s,%s,%s,%s)",
                            [(doc_id, p["page_no"], p["text"], p["source"],
                              Jsonb(p["blocks"]) if p.get("blocks") is not None else None) for p in pages])
        return doc_id


def get_document(doc_id: int) -> dict | None:
    with _conn() as c:
        return _doc(c.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone())


def get_pages(doc_id: int) -> list[dict]:
    with _conn() as c:
        return c.execute("SELECT page_no, text, source, blocks FROM pages WHERE document_id = %s ORDER BY page_no",
                         (doc_id,)).fetchall()


# ---------------------------------------------------------------- summary
def save_summary(doc_id: int, summary: dict, keywords: list[dict], llm: str, llm_model: str, elapsed_s: float):
    """요약 + 키워드를 한 트랜잭션으로 교체 (다시 요약하면 덮어씀)."""
    with _conn() as c:
        c.execute(
            "INSERT INTO summaries (document_id, overview, key_points, conclusion, mode, sections, llm, llm_model, elapsed_s)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (document_id) DO UPDATE SET overview = EXCLUDED.overview, key_points = EXCLUDED.key_points,"
            " conclusion = EXCLUDED.conclusion, mode = EXCLUDED.mode, sections = EXCLUDED.sections,"
            " llm = EXCLUDED.llm, llm_model = EXCLUDED.llm_model, elapsed_s = EXCLUDED.elapsed_s, created_at = now()",
            (doc_id, summary["overview"], Jsonb(summary["key_points"]), summary["conclusion"],
             summary.get("mode", "default"), Jsonb(summary.get("sections") or []), llm, _cut(llm_model, 100), elapsed_s))
        c.execute("DELETE FROM keywords WHERE document_id = %s", (doc_id,))
        with c.cursor() as cur:
            cur.executemany("INSERT INTO keywords (document_id, idx, word, category, pages) VALUES (%s,%s,%s,%s,%s)",
                            [(doc_id, i, _cut(k["word"], 100), _cut(k["category"], 50), list(k["pages"]))
                             for i, k in enumerate(keywords)])


def get_summary(doc_id: int) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM summaries WHERE document_id = %s", (doc_id,)).fetchone()
    if not row:
        return None
    return {**row, "created_at": _ts(row["created_at"]), "elapsed_s": _num(row["elapsed_s"])}


def get_keywords(doc_id: int) -> list[dict]:
    with _conn() as c:
        return c.execute("SELECT word, category, pages FROM keywords WHERE document_id = %s ORDER BY idx",
                         (doc_id,)).fetchall()


def keywords_for(doc_ids: list[int]) -> dict[int, list[str]]:
    """여러 문서의 키워드 단어를 한 번에 (목록 화면용)."""
    if not doc_ids:
        return {}
    with _conn() as c:
        rows = c.execute("SELECT document_id, array_agg(word ORDER BY idx) AS words FROM keywords"
                         " WHERE document_id = ANY(%s) GROUP BY document_id", (doc_ids,)).fetchall()
    return {r["document_id"]: r["words"] for r in rows}


def summarized_ids(doc_ids: list[int]) -> set[int]:
    if not doc_ids:
        return set()
    with _conn() as c:
        rows = c.execute("SELECT document_id FROM summaries WHERE document_id = ANY(%s)", (doc_ids,)).fetchall()
    return {r["document_id"] for r in rows}


# ---------------------------------------------------------------- 목록·검색 (IF-03)
def list_documents(q: str | None, page: int, size: int) -> tuple[list[dict], int]:
    where, args = "", []
    if q and q.strip():
        pat = like_pattern(q.strip())
        where = ("WHERE d.file_name ILIKE %s OR EXISTS (SELECT 1 FROM keywords k "
                 "WHERE k.document_id = d.id AND (k.word ILIKE %s OR k.category ILIKE %s))")
        args = [pat, pat, pat]
    with _conn() as c:
        total = c.execute(f"SELECT COUNT(*) AS n FROM documents d {where}", args).fetchone()["n"]
        rows = c.execute(f"SELECT d.* FROM documents d {where} ORDER BY d.created_at DESC, d.id DESC"
                         " LIMIT %s OFFSET %s", [*args, size, (page - 1) * size]).fetchall()
    return [_doc(r) for r in rows], total


def documents_by_ids(ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    with _conn() as c:
        rows = c.execute("SELECT * FROM documents WHERE id = ANY(%s)", (ids,)).fetchall()
    return {r["id"]: _doc(r) for r in rows}


# ---------------------------------------------------------------- 임베딩 (IF-06)
def save_chunks(doc_id: int, chunks: list[dict], model: str):
    with _conn() as c:
        c.execute("DELETE FROM chunks WHERE document_id = %s", (doc_id,))
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (document_id, idx, page_no, text, model, embedding) VALUES (%s,%s,%s,%s,%s,%s)",
                [(doc_id, i, ch["page_no"], ch["text"], _cut(model, 100), np.asarray(ch["vector"], dtype=np.float32))
                 for i, ch in enumerate(chunks)])


def indexed_count(model: str) -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(DISTINCT document_id) AS n FROM chunks WHERE model = %s",
                         (model,)).fetchone()["n"]


def document_centroid(doc_id: int, model: str) -> np.ndarray | None:
    """문서 청크들의 평균 벡터 (문서 기준 유사 검색)."""
    with _conn() as c:
        row = c.execute("SELECT AVG(embedding) AS v FROM chunks WHERE document_id = %s AND model = %s",
                        (doc_id, model)).fetchone()
    v = row["v"]
    if v is None:
        return None
    return np.asarray(v.to_numpy() if hasattr(v, "to_numpy") else v, dtype=np.float32)   # AVG 는 Vector 객체로 옴


def nearest_documents(vector, model: str, top_k: int, exclude: int | None = None) -> list[tuple[int, float]]:
    """코사인 거리(<=>)가 가까운 청크를 HNSW 인덱스로 찾고, 문서별 최고 유사도로 묶어 상위 top_k 문서."""
    v = np.asarray(vector, dtype=np.float32)
    with _conn() as c:
        rows = c.execute(
            "SELECT document_id, 1 - (embedding <=> %s) AS score FROM chunks"
            " WHERE model = %s AND document_id IS DISTINCT FROM %s"
            " ORDER BY embedding <=> %s LIMIT %s",
            (v, model, exclude, v, max(50, top_k * 20))).fetchall()
    best: dict[int, float] = {}
    for r in rows:                                  # 거리 순이므로 문서별 첫 행이 최고 점수
        best.setdefault(r["document_id"], float(r["score"]))
    return sorted(best.items(), key=lambda x: -x[1])[:top_k]


def documents_without_chunks(model: str) -> list[int]:
    with _conn() as c:
        rows = c.execute("SELECT d.id FROM documents d WHERE NOT EXISTS "
                         "(SELECT 1 FROM chunks ch WHERE ch.document_id = d.id AND ch.model = %s) ORDER BY d.id",
                         (model,)).fetchall()
    return [r["id"] for r in rows]
