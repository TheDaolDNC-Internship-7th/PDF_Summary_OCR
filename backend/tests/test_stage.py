"""전송·처리 분리 (stage → process): 선택 시점에 바이트만 적재하고, 시작하기가 처리만 트리거한다."""
from __future__ import annotations

import time

from app.routers import documents as doc_router


def _stage(client, data: bytes, name: str = "r.pdf"):
    return client.post("/api/documents/stage", files={"file": (name, data, "application/octet-stream")})


def test_stage_then_process_links_document(client, digital_pdf, monkeypatch):
    from tests.conftest import _linked_doc
    r = _stage(client, digital_pdf)
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["content_hash"] and st["kind"] == "pdf" and st["size"] == len(digital_pdf)
    # 적재만으로는 작업이 등록되지 않는다 (워커 큐 미진입)
    assert client.get("/api/jobs").json()["total_active"] == 0
    p = client.post("/api/documents/process", json={"upload_id": st["upload_id"], "mode": "default"})
    assert p.status_code == 202, p.text
    doc_id = _linked_doc(client, p.json()["job_id"])
    assert doc_id > 0
    # 소진된 적재는 재사용 불가
    p2 = client.post("/api/documents/process", json={"upload_id": st["upload_id"], "mode": "default"})
    assert p2.status_code == 404


def test_stage_rejects_bad_signature(client):
    r = _stage(client, b"hello world, not a pdf", "fake.pdf")
    assert r.status_code in (400, 415), r.text
    r = _stage(client, b"MZ....", "a.exe")
    assert r.status_code in (400, 415), r.text


def test_process_unknown_or_bad_mode(client):
    r = client.post("/api/documents/process", json={"upload_id": "deadbeef", "mode": "default"})
    assert r.status_code == 404
    r = client.post("/api/documents/process", json={"upload_id": "deadbeef", "mode": "nope"})
    assert r.status_code in (400, 422), r.text


def test_unstage_cancels_and_cleans_file(client, digital_pdf, tmp_path):
    r = _stage(client, digital_pdf)
    upload_id = r.json()["upload_id"]
    d = client.delete(f"/api/documents/stage/{upload_id}")
    assert d.json() == {"cancelled": True}
    assert upload_id not in doc_router._staged
    p = client.post("/api/documents/process", json={"upload_id": upload_id, "mode": "default"})
    assert p.status_code == 404
    d2 = client.delete(f"/api/documents/stage/{upload_id}")
    assert d2.json() == {"cancelled": False}


def test_sweep_drops_expired_staged(client, digital_pdf, monkeypatch):
    r = _stage(client, digital_pdf)
    upload_id = r.json()["upload_id"]
    entry = doc_router._staged[upload_id]
    path = entry["path"]
    # 만료 척 (TTL 경과) 후 다음 적재 때 스윕된다
    import pathlib
    entry["created"] = time.time() - doc_router._staged_ttl_s() - 1
    r2 = _stage(client, digital_pdf, "r2.pdf")
    assert r2.status_code == 201
    assert upload_id not in doc_router._staged
    assert not pathlib.Path(path).exists()
    p = client.post("/api/documents/process", json={"upload_id": upload_id, "mode": "default"})
    assert p.status_code == 404
    # 방금 적재분은 살아 있다
    p2 = client.post("/api/documents/process",
                     json={"upload_id": r2.json()["upload_id"], "mode": "default"})
    assert p2.status_code == 202, p2.text
