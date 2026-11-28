"""CLI: `uv run bench <명령>`

  bench samples                         테스트 샘플 생성
  bench models                          설정된 모델과 사용 가능 여부 확인
  bench pull    [모델 이름 ...]          모델 파일(GGUF) 다운로드 (이름 생략 시 설정된 전체)
  bench server  [status|stop]           자동 실행된 llama-server 상태 / 종료
  bench ocr     [-m 모델 ...] [-i 입력 ...] [-n 반복] [--cold]
  bench embed   [-m 모델 ...] [-i 데이터셋]
  bench summary [-m 모델 ...] [-i 입력 ...] [--judge 모델]
  bench all     [-n 반복]                설정된 모든 태스크/모델 실행
  bench report  [--open]                results/report.html 생성
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import webbrowser

from . import report, samples, store, tasks
from . import llamacpp
from .backends import Client, ModelSpec, list_ollama_models
from .config import RESULTS_DIR, TASKS, load_config, model_specs, pick_specs, resolve

COLS = {
    "ocr": ["cer_nospace", "cer", "s_per_page", "tokens_per_s", "load_s"],
    # 자원 출력은 _print 참고
    "embedding": ["recall@1", "recall@3", "mrr", "single_query_ms", "docs_per_s"],
    "summary": ["keyword_coverage", "korean_ratio", "judge_avg", "total_s", "ttft_s", "tokens_per_s"],
}


def _print(task: str, rec: dict):
    head = f"[{task}] {rec['model']} · {rec['input']} · run{rec['run']}"
    if not rec["ok"]:
        print(f"  ✗ {head}\n    {rec['error']}")
        return
    m, r = rec["metrics"], rec["resources"]
    vals = " ".join(f"{k}={m[k]}" for k in COLS[task] if m.get(k) is not None)
    res = " ".join(f"{k}={r[k]}" for k in ("gpu_mem_mb", "host_mem_mb", "gpu_layers", "peak_gpu_mem_mb",
                                            "peak_proc_rss_mb", "gpu_offload_pct") if r.get(k) is not None)
    print(f"  ✓ {head}\n    {vals}\n    {res}")
    if task != "embedding":
        preview = rec["output"].strip().replace("\n", " ⏎ ")
        print(f"    출력: {preview[:160]}{'…' if len(preview) > 160 else ''}")


def _check(spec: ModelSpec) -> bool:
    ok, why = Client(spec).available()
    if not ok:
        print(f"  - 건너뜀 {spec.name}: {why}")
    return ok


def _run(task: str, specs: list[ModelSpec], inputs: list, cfg: dict, repeat: int, cold: bool,
         judge: ModelSpec | None = None, record: bool = True, prompt: str | None = None):
    for spec in specs:
        if not _check(spec):
            continue
        for inp in inputs:
            for i in range(repeat):
                if cold and i == 0:
                    Client(spec).unload()
                if task == "ocr":
                    tag = None if prompt is None else f"prompt#{hashlib.sha1(prompt.encode()).hexdigest()[:4]}"
                    rec = tasks.run_ocr(spec, inp, cfg=cfg, run=i, record=record, prompt=prompt, prompt_tag=tag)
                elif task == "embedding":
                    rec = tasks.run_embedding(spec, inp, cfg=cfg, run=i, record=record)
                else:
                    rec = tasks.run_summary(spec, inp, cfg=cfg, judge=judge, run=i, record=record)
                _print(task, rec)


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(prog="bench", description="PDF Summary OCR 모델 선정 벤치마크")
    ap.add_argument("--config", help="설정 파일 (기본: bench/bench.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("samples")
    sub.add_parser("models")
    pp = sub.add_parser("pull")
    pp.add_argument("names", nargs="*", help="bench.yaml 의 모델 name (생략 시 llamacpp 모델 전체)")
    sp = sub.add_parser("server")
    sp.add_argument("action", nargs="?", default="status", choices=["status", "stop"])
    for name in ("ocr", "embed", "summary", "all"):
        p = sub.add_parser(name)
        if name != "all":
            p.add_argument("-m", "--model", action="append",
                           help="설정의 name 또는 스펙(ollama:<id> | openai:<id>@<url>). 여러 번 지정 가능")
            p.add_argument("-i", "--input", action="append", help="입력 파일 (여러 번 지정 가능)")
        p.add_argument("-n", "--repeat", type=int, default=1, help="반복 횟수")
        p.add_argument("--cold", action="store_true", help="첫 실행 전 모델 언로드(콜드 스타트 측정, Ollama)")
        p.add_argument("--no-record", action="store_true", help="results/ 에 저장하지 않음")
        if name in ("summary", "all"):
            p.add_argument("--judge", help="LLM-as-judge 모델 스펙")
        if name == "ocr":
            p.add_argument("-p", "--prompt", help='OCR 프롬프트 덮어쓰기 ("" = 이미지만 전송)')
    rp = sub.add_parser("report")
    rp.add_argument("--open", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)

    if a.cmd == "samples":
        for p in samples.generate():
            print("생성:", p.relative_to(resolve(".")))
        return
    if a.cmd == "models":
        print("llama-server:", llamacpp.find_server_bin() or "(없음 — BENCH_GUIDE.md 참고)")
        ollama = list_ollama_models()
        if ollama:
            print("Ollama 설치 모델:", ", ".join(ollama))
        for t in TASKS:
            print(f"\n[{t}]")
            for s in model_specs(cfg, t):
                ok, why = Client(s).available()
                size = llamacpp.file_mb(s.gguf, s.mmproj) if s.backend == "llamacpp" else None
                print(f"  {'✓' if ok else '✗'} {s.name:40} {s.backend:8} {f'{size:.0f}MB' if size else '':>7}  {'' if ok else '← ' + why}")
        return
    if a.cmd == "pull":
        seen = set()
        for t in TASKS:
            for s in model_specs(cfg, t):
                if s.backend != "llamacpp" or (a.names and s.name not in a.names):
                    continue
                for ref in (s.gguf, s.mmproj):
                    if ref and ref not in seen:
                        seen.add(ref)
                        print(("✓ 이미 있음 " if llamacpp.local_path(ref) else "↓ 다운로드 ") + ref, flush=True)
                        llamacpp.download(ref)
        if not seen:
            print("다운로드할 모델이 없습니다. 이름을 확인하세요:", ", ".join(m.name for t in TASKS for m in model_specs(cfg, t)))
        return
    if a.cmd == "server":
        print("이 명령은 같은 프로세스에서 띄운 서버만 관리합니다. 남아 있는 llama-server 는 다음으로 종료:")
        print("  macOS/Linux: pkill -f llama-server   |   Windows: taskkill /IM llama-server.exe /F")
        return
    if a.cmd == "report":
        out = report.build_html(store.load())
        print("리포트:", out)
        if a.open:
            webbrowser.open(out.as_uri())
        return

    judge = None
    if getattr(a, "judge", None):
        judge = pick_specs(cfg, "summary", [a.judge])[0]
    elif cfg.get("summary", {}).get("judge"):
        judge = ModelSpec.from_dict(cfg["summary"]["judge"])
    record = not a.no_record

    plan = []
    if a.cmd in ("ocr", "all"):
        plan.append(("ocr", getattr(a, "model", None), getattr(a, "input", None) or cfg["ocr"]["inputs"]))
    if a.cmd in ("embed", "all"):
        plan.append(("embedding", getattr(a, "model", None), getattr(a, "input", None) or [cfg["embedding"]["dataset"]]))
    if a.cmd in ("summary", "all"):
        plan.append(("summary", getattr(a, "model", None), getattr(a, "input", None) or cfg["summary"]["inputs"]))
    for task, names, inputs in plan:
        print(f"\n=== {task.upper()} ===")
        _run(task, pick_specs(cfg, task, names), inputs, cfg, a.repeat, a.cold, judge, record,
             prompt=getattr(a, "prompt", None) if task == "ocr" else None)
    if record:
        print(f"\n결과 저장: {RESULTS_DIR}/  →  `uv run bench report --open` 또는 `uv run streamlit run app/playground.py`")


if __name__ == "__main__":
    sys.exit(main())
