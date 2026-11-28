"""SQLite 저장소 (FR-12: 문서 정보·추출 텍스트·요약·키워드·사용 모델·임베딩).

ERD
  documents 1─N pages        (페이지별 추출 텍스트, 추출 방식)
  documents 1─1 summaries    (개요·핵심 내용·결론, 사용 모델) — 다시 요약하면 덮어씀
  documents 1─N keywords     (단어·분류·등장 페이지)
  documents 1─N chunks       (유사 문서 검색용 텍스트 조각 + 임베딩 벡터)
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name   TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    file_size   INTEGER NOT NULL,
    file_type   TEXT NOT NULL,           -- pdf | image
    page_count  INTEGER NOT NULL,
    ocr_used    INTEGER NOT NULL DEFAULT 0,
    ocr_model   TEXT,
    extract_s   REAL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     INTEGER NOT NULL,        -- 1부터
    text        TEXT NOT NULL,
    source      TEXT NOT NULL,           -- text_layer | ocr
    PRIMARY KEY (document_id, page_no)
);
CREATE TABLE IF NOT EXISTS summaries (
    document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    overview    TEXT NOT NULL,
    key_points  TEXT NOT NULL,           -- JSON [{title, description}]
    conclusion  TEXT NOT NULL,
    llm         TEXT NOT NULL,           -- local | openai
    llm_model   TEXT NOT NULL,
    elapsed_s   REAL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keywords (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    idx         INTEGER NOT NULL,
    word        TEXT NOT NULL,
    category    TEXT NOT NULL,
    pages       TEXT NOT NULL,           -- JSON [int]
    PRIMARY KEY (document_id, idx)
);
CREATE TABLE IF NOT EXISTS chunks (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    idx         INTEGER NOT NULL,
    page_no     INTEGER NOT NULL,
    text        TEXT NOT NULL,
    model       TEXT NOT NULL,
    vector      BLOB NOT NULL,           -- float32
    PRIMARY KEY (document_id, idx)
);
CREATE INDEX IF NOT EXISTS ix_documents_created ON documents(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_keywords_word ON keywords(word);
"""

_lock = threading.RLock()
_path: Path | None = None


def init(path: Path) -> None:
    global _path
    path.parent.mkdir(parents=True, exist_ok=True)
    _path = path
    with connect() as c:
        c.executescript(SCHEMA)


@contextmanager
def connect():
    assert _path is not None, "db.init() 먼저 호출"
    with _lock:
        conn = sqlite3.connect(_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- documents
def create_document(file_name, stored_path, file_size, file_type, pages: list[dict], ocr_model, extract_s) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO documents (file_name, stored_path, file_size, file_type, page_count, ocr_used, ocr_model,"
            " extract_s, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (file_name, str(stored_path), file_size, file_type, len(pages),
             int(any(p["source"] == "ocr" for p in pages)), ocr_model, extract_s, now()))
        doc_id = cur.lastrowid
        c.executemany("INSERT INTO pages (document_id, page_no, text, source) VALUES (?,?,?,?)",
                      [(doc_id, p["page_no"], p["text"], p["source"]) for p in pages])
        return doc_id


def get_document(doc_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        return dict(row) if row else None


def get_pages(doc_id: int) -> list[dict]:
    with connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT page_no, text, source FROM pages WHERE document_id = ? ORDER BY page_no", (doc_id,))]


# ---------------------------------------------------------------- summary
def save_summary(doc_id: int, summary: dict, keywords: list[dict], llm: str, llm_model: str, elapsed_s: float):
    with connect() as c:
        c.execute("DELETE FROM summaries WHERE document_id = ?", (doc_id,))
        c.execute("DELETE FROM keywords WHERE document_id = ?", (doc_id,))
        c.execute("INSERT INTO summaries VALUES (?,?,?,?,?,?,?,?)",
                  (doc_id, summary["overview"], json.dumps(summary["key_points"], ensure_ascii=False),
                   summary["conclusion"], llm, llm_model, elapsed_s, now()))
        c.executemany("INSERT INTO keywords VALUES (?,?,?,?,?)",
                      [(doc_id, i, k["word"], k["category"], json.dumps(k["pages"])) for i, k in enumerate(keywords)])


def get_summary(doc_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM summaries WHERE document_id = ?", (doc_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["key_points"] = json.loads(d["key_points"])
    return d


def get_keywords(doc_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT word, category, pages FROM keywords WHERE document_id = ? ORDER BY idx", (doc_id,))
        return [{"word": r["word"], "category": r["category"], "pages": json.loads(r["pages"])} for r in rows]


# ---------------------------------------------------------------- 목록·검색 (IF-03)
def list_documents(q: str | None, page: int, size: int) -> tuple[list[dict], int]:
    where, args = "", []
    if q and q.strip():
        like = f"%{q.strip()}%"
        where = ("WHERE d.file_name LIKE ? OR EXISTS (SELECT 1 FROM keywords k "
                 "WHERE k.document_id = d.id AND (k.word LIKE ? OR k.category LIKE ?))")
        args = [like, like, like]
    with connect() as c:
        total = c.execute(f"SELECT COUNT(*) FROM documents d {where}", args).fetchone()[0]
        rows = c.execute(f"SELECT d.* FROM documents d {where} ORDER BY d.created_at DESC, d.id DESC LIMIT ? OFFSET ?",
                         [*args, size, (page - 1) * size]).fetchall()
        return [dict(r) for r in rows], total


def documents_by_ids(ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    with connect() as c:
        rows = c.execute(f"SELECT * FROM documents WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        return {r["id"]: dict(r) for r in rows}


# ---------------------------------------------------------------- 임베딩 (IF-06)
def save_chunks(doc_id: int, chunks: list[dict], model: str):
    with connect() as c:
        c.execute("DELETE FROM chunks WHERE document_id = ?", (doc_id,))
        c.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?)",
                      [(doc_id, i, ch["page_no"], ch["text"], model,
                        np.asarray(ch["vector"], dtype=np.float32).tobytes()) for i, ch in enumerate(chunks)])


def all_chunk_vectors(model: str) -> tuple[np.ndarray, np.ndarray]:
    """(document_id 배열, 정규화된 벡터 행렬)."""
    with connect() as c:
        rows = c.execute("SELECT document_id, vector FROM chunks WHERE model = ?", (model,)).fetchall()
    if not rows:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 0), dtype=np.float32)
    ids = np.array([r["document_id"] for r in rows], dtype=np.int64)
    mat = np.stack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
    mat /= np.linalg.norm(mat, axis=1, keepdims=True) + 1e-12
    return ids, mat


def documents_without_chunks(model: str) -> list[int]:
    with connect() as c:
        rows = c.execute("SELECT d.id FROM documents d WHERE NOT EXISTS "
                         "(SELECT 1 FROM chunks ch WHERE ch.document_id = d.id AND ch.model = ?)", (model,)).fetchall()
        return [r["id"] for r in rows]
