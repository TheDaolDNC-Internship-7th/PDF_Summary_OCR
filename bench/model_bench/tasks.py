"""태스크별 실행기. 각 함수는 1회 실행 결과를 dict(레코드)로 돌려주고, record=True 면 results/ 에 저장한다.

레코드 공통 필드
  model, backend, model_id, input, run, host, ok, error,
  metrics{...}, resources{...}, output
"""
from __future__ import annotations

import json
import re
import traceback
from pathlib import Path
from urllib.parse import urlparse

import pymupdf

from . import metrics as M
from . import store
from .backends import Client, ModelSpec, explain_error
from .config import resolve
from .docs import ground_truth, load_pages
from .monitor import ResourceMonitor


def _base(spec: ModelSpec, task: str, input_name: str, run: int, cfg: dict) -> dict:
    return {"task": task, "model": spec.name, "backend": spec.backend, "model_id": spec.model or spec.gguf, "input": input_name,
            "run": run, "host": store.host_info(cfg.get("host_label") or None), "ok": False, "error": None,
            "metrics": {}, "resources": {}, "output": ""}


def _finish(task: str, rec: dict, record: bool) -> dict:
    if record:
        store.append(task, rec)
    return rec


def _prepare(client: Client, cfg: dict, embedding: bool = False) -> float | None:
    """다른 모델을 내리고(isolate) 대상 모델을 메모리에 올린다. 새로 올렸으면 로딩 시간(초) 반환."""
    if cfg.get("isolate", True):
        client.unload_others(embedding)
    return client.start(embedding)


def _monitor(client: Client, embedding: bool = False) -> ResourceMonitor:
    u = urlparse(client.server_port_url(embedding))
    local = u.hostname in ("127.0.0.1", "localhost", "0.0.0.0", "::1")
    return ResourceMonitor(port=(u.port or (443 if u.scheme == "https" else 80)) if local else None)


def _r(x, n=4):
    return None if x is None else round(x, n)


# =================================================================== OCR
def run_ocr(spec: ModelSpec, path: str | Path | None = None, *, cfg: dict, data: bytes | None = None,
            filename: str | None = None, gt_text: str | None = None, run: int = 0, record: bool = True,
            prompt: str | None = None, prompt_tag: str | None = None) -> dict:
    """prompt: None 이면 모델/설정 기본 프롬프트, 문자열이면 그것으로 덮어씀("" = 이미지만 전송).
    prompt_tag: 덮어쓴 프롬프트의 짧은 이름 (대시보드에서 같은 모델이라도 프롬프트별로 구분)."""
    c = cfg.get("ocr", {})
    name = Path(path).name if path else filename
    rec = _base(spec, "ocr", name, run, cfg)
    try:
        pages = load_pages(resolve(path) if path else None, data=data, filename=filename,
                           dpi=c.get("render_dpi", 150), max_side=c.get("max_side", 1600),
                           max_pages=c.get("max_pages"))
        gt_source = "given" if gt_text else None
        if gt_text is None and path:
            gt_text, gt_source = ground_truth(resolve(path), pages)
        elif gt_text is None:
            gt_text = "\n".join(p.text_layer for p in pages) or None
            gt_source = "pdf_text_layer" if gt_text else None

        if prompt is None:
            prompt = spec.prompt if spec.prompt is not None else c.get("prompt")
            prompt_tag = None
        rec["prompt"], rec["prompt_tag"] = prompt, prompt_tag
        client = Client(spec)
        load = _prepare(client, cfg)
        outs, per_page = [], []
        with _monitor(client) as mon:
            for p in pages:
                g = client.generate(prompt, images=[p.png])
                outs.append(g.text)
                per_page.append(g)
        text = "\n\n".join(outs)
        wall = sum(g.wall_s for g in per_page)
        out_tok = sum(g.output_tokens or 0 for g in per_page)
        eval_s = sum(g.eval_s or 0 for g in per_page)
        m = {
            "pages": len(pages),
            "total_s": _r(wall, 3),
            "s_per_page": _r(wall / len(pages), 3),
            "load_s": _r(load if load is not None else per_page[0].load_s, 3),
            "ttft_s": _r(per_page[0].ttft_s, 3),
            "output_tokens": out_tok or None,
            "tokens_per_s": _r(out_tok / eval_s, 2) if eval_s else _r(per_page[0].tokens_per_s, 2),
            "output_chars": len(text),
            "thinking_chars": sum(len(g.thinking) for g in per_page),
        }
        if gt_text:
            m |= {"cer": _r(M.cer(gt_text, text)), "cer_nospace": _r(M.cer(gt_text, text, ignore_space=True)),
                  "wer": _r(M.wer(gt_text, text)), "gt_source": gt_source, "gt_chars": len(gt_text)}
        rec |= {"ok": True, "output": text, "metrics": m, "resources": mon.summary() | client.loaded_info(),
                "gt": gt_text}
    except Exception as e:
        rec["error"] = explain_error(e, spec)
        rec["traceback"] = traceback.format_exc(limit=3)
    return _finish("ocr", rec, record)


# ============================================================= Embedding
def load_retrieval_dataset(path: str | Path) -> dict:
    return json.loads(resolve(path).read_text(encoding="utf-8"))


def run_embedding(spec: ModelSpec, dataset: str | Path | dict | None = None, *, cfg: dict, run: int = 0,
                  record: bool = True) -> dict:
    c = cfg.get("embedding", {})
    dataset = dataset or c["dataset"]
    k = c.get("top_k", 3)
    name = dataset.get("name", "uploaded") if isinstance(dataset, dict) else Path(dataset).name
    rec = _base(spec, "embedding", name, run, cfg)
    try:
        ds = dataset if isinstance(dataset, dict) else load_retrieval_dataset(dataset)
        corpus, queries = ds["corpus"], ds["queries"]
        qp, dp = ds.get("query_prefix", ""), ds.get("doc_prefix", "")
        idx = {d["id"]: i for i, d in enumerate(corpus)}
        client = Client(spec)
        load = _prepare(client, cfg, embedding=True)
        with _monitor(client, embedding=True) as mon:
            warm = client.embed([qp + queries[0]["q"]])              # 로딩 + 단건 지연
            single = client.embed([qp + queries[0]["q"]])            # 웜 상태 단건 지연
            d = client.embed([dp + x["text"] for x in corpus])
            q = client.embed([qp + x["q"] for x in queries])
        sim = [[M.cosine(qv, dv) for dv in d.vectors] for qv in q.vectors]
        pos = [{idx[p] for p in x["pos"]} for x in queries]
        top = [[corpus[i]["id"] for i in sorted(range(len(r)), key=lambda i: -r[i])[:k]] for r in sim]
        corpus_chars = sum(len(x["text"]) for x in corpus)
        m = {k_: _r(v) for k_, v in M.retrieval_metrics(sim, pos, k).items()}
        m |= {
            "dim": len(d.vectors[0]),
            "load_s": _r(load if load is not None else warm.load_s, 3),
            "single_query_ms": _r(single.wall_s * 1000, 1),
            "corpus_embed_s": _r(d.wall_s, 3),
            "docs_per_s": _r(len(corpus) / d.wall_s, 2),
            "chars_per_s": _r(corpus_chars / d.wall_s, 1),
            "n_docs": len(corpus), "n_queries": len(queries),
        }
        detail = [{"q": x["q"], "pos": x["pos"], "top": t, "hit@1": t[0] in x["pos"]} for x, t in zip(queries, top)]
        rec |= {"ok": True, "metrics": m, "resources": mon.summary() | client.loaded_info(embedding=True),
                "output": json.dumps(detail, ensure_ascii=False)}
    except Exception as e:
        rec["error"] = explain_error(e, spec)
        rec["traceback"] = traceback.format_exc(limit=3)
    return _finish("embedding", rec, record)


# =============================================================== Summary
def load_summary_case(path: str | Path) -> dict:
    """.json(정답 키워드/요약 포함) / .txt / .md / .pdf(텍스트 레이어) 지원."""
    p = resolve(path)
    if p.suffix == ".json":
        case = json.loads(p.read_text(encoding="utf-8"))
        if "text_file" in case:
            case["text"] = (p.parent / case["text_file"]).read_text(encoding="utf-8")
        return case
    if p.suffix == ".pdf":
        with pymupdf.open(p) as doc:
            return {"id": p.stem, "text": "\n".join(pg.get_text() for pg in doc)}
    return {"id": p.stem, "text": p.read_text(encoding="utf-8")}


_JUDGE_PROMPT = """다음은 원문과 그 요약이다. 요약을 1~5점 정수로 채점하라.
- faithfulness: 원문에 없는 내용(환각)이 없는가
- coverage: 원문의 핵심 내용을 빠짐없이 담았는가
- fluency: 자연스러운 한국어인가
JSON 한 줄로만 답하라. 예: {{"faithfulness": 4, "coverage": 3, "fluency": 5}}

[원문]
{source}

[요약]
{summary}
"""


def judge_summary(judge: ModelSpec, source: str, summary: str) -> dict:
    g = Client(judge).generate(_JUDGE_PROMPT.format(source=source[:8000], summary=summary),
                               options={"temperature": 0})
    m = re.search(r"\{[^{}]*\}", g.text)
    try:
        s = json.loads(m.group(0)) if m else {}
        s = {f"judge_{k}": float(v) for k, v in s.items() if k in ("faithfulness", "coverage", "fluency")}
        if s:
            s["judge_avg"] = round(sum(s.values()) / len(s), 2)
        return s
    except (ValueError, TypeError):
        return {}


def run_summary(spec: ModelSpec, case: dict | str | Path, *, cfg: dict, judge: ModelSpec | None = None,
                run: int = 0, record: bool = True) -> dict:
    c = cfg.get("summary", {})
    if not isinstance(case, dict):
        case = load_summary_case(case)
    rec = _base(spec, "summary", case.get("id", "input"), run, cfg)
    try:
        text = case["text"][: c.get("max_chars", 12000)]
        template = spec.prompt or c.get("prompt", "{text}")
        client = Client(spec)
        load = _prepare(client, cfg)
        with _monitor(client) as mon:
            g = client.generate(template.format(text=text), system=c.get("system"))
        out = re.sub(r"<think>.*?</think>", "", g.text, flags=re.S).strip()
        m = {
            "total_s": _r(g.wall_s, 3), "load_s": _r(load if load is not None else g.load_s, 3), "ttft_s": _r(g.ttft_s, 3),
            "first_token_s": _r(g.first_token_s, 3), "thinking_chars": len(g.thinking),
            "prompt_tokens": g.prompt_tokens, "output_tokens": g.output_tokens,
            "prefill_tok_per_s": _r(g.prompt_tokens / g.prompt_eval_s, 1) if g.prompt_tokens and g.prompt_eval_s else None,
            "tokens_per_s": _r(g.tokens_per_s, 2),
            "input_chars": len(text), "output_chars": len(out),
            "compression": _r(M.compression_ratio(text, out)),
            "korean_ratio": _r(M.korean_ratio(out)),
        }
        if case.get("keywords"):
            m["keyword_coverage"] = _r(M.keyword_coverage(out, case["keywords"]))
        if case.get("reference_summary"):
            m["rouge_l_char"] = _r(M.rouge_l_char(case["reference_summary"], out))
        resources = mon.summary() | client.loaded_info()
        if judge:
            m |= judge_summary(judge, text, out)
            m["judge_model"] = judge.name
        rec |= {"ok": True, "output": out, "metrics": m, "resources": resources}
    except Exception as e:
        rec["error"] = explain_error(e, spec)
        rec["traceback"] = traceback.format_exc(limit=3)
    return _finish("summary", rec, record)
