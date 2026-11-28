"""모델 플레이그라운드 + 대시보드.

실행: cd bench && uv run streamlit run app/playground.py   (자세한 사용법: 저장소 루트 BENCH_GUIDE.md)

탭
- 🧪 실행 / 비교 : 태스크·모델(여러 개)·입력을 골라 돌리고 입력↔출력·지표를 나란히 확인
- 📦 모델 설치   : Hugging Face 에서 GGUF 모델을 받아 후보에 추가
- 🔎 임베딩 탐색 : 질의/문단을 직접 입력해 유사도 순위 확인
- 📊 대시보드   : results/*.jsonl 누적 결과 시각화 (장비별·모델별)
- ❓ 지표 설명
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re

import pandas as pd
import pymupdf
import streamlit as st

from model_bench import llamacpp, report, store, tasks
from model_bench.backends import Client, ModelSpec, list_ollama_models
from model_bench.config import (CONFIG_PATH, LOCAL_MODELS_PATH, SAMPLES_DIR, TASKS, _read, add_local_model,
                                load_config, model_specs, remove_local_model)
from model_bench.docs import SUPPORTED_EXTS, load_pages
from model_bench.glossary import ARROW, METRICS, TASK_METRICS, better, help_text, label
from model_bench.metrics import cosine, normalize_ocr

st.set_page_config(page_title="Model Bench · PDF Summary OCR", page_icon="🧪", layout="wide")
cfg = load_config()
TASK_LABEL = {"ocr": "OCR (글자 추출)", "embedding": "임베딩 (의미 검색)", "summary": "요약 LLM"}
GPU_BUDGET_MB = 2500   # GTX 1060 3GB 에서 여유 있게 들어가는 기준
OCR_PROMPT_EN = ("Transcribe all text visible in this image exactly. "
                 "Output only the transcribed text, no explanations.")


@st.cache_data(ttl=10, show_spinner=False)
def model_status(spec_key: str, _spec: ModelSpec) -> tuple[bool, str]:
    return Client(_spec).available()


def status_of(spec: ModelSpec) -> tuple[bool, str]:
    return model_status(repr(spec), spec)


@st.cache_data(ttl=3600, show_spinner=False)
def repo_files(repo: str) -> list[dict]:
    return llamacpp.list_repo_ggufs(repo)


# ------------------------------------------------------------------ 사이드바
with st.sidebar:
    st.header("🧪 Model Bench")
    task = st.radio("① 무엇을 테스트할까요?", list(TASK_LABEL), format_func=TASK_LABEL.get,
                    help="OCR: 문서 이미지에서 글자 뽑기 · 임베딩: 질문과 비슷한 문단 찾기 · 요약 LLM: 긴 글을 요약")
    configured = {m.name: m for m in model_specs(cfg, task)}
    pool = dict(configured)
    for n in list_ollama_models():                      # Ollama 가 켜져 있으면 선택지에 추가 (선택 사항)
        pool.setdefault(f"ollama:{n}", ModelSpec.parse(f"ollama:{n}"))
    ready = [n for n, s in pool.items() if status_of(s)[0]]
    picked = st.multiselect(
        "② 모델 선택 (여러 개 고르면 나란히 비교)", list(pool), default=ready[:1],
        format_func=lambda n: ("🟢 " if n in ready else "⚪ ") + n,
        help="🟢 바로 실행 가능 · ⚪ 준비 필요(아래에 이유 표시). 모델을 더 받으려면 '📦 모델 설치' 탭으로.")
    custom = st.text_input("직접 입력 (고급)", placeholder="hf://owner/repo/file.gguf 또는 ollama:<이름>",
                           help="설정에 없는 모델을 한 번만 시험할 때. 보통은 '모델 설치' 탭을 쓰세요.")
    specs = [pool[n] for n in picked] + ([ModelSpec.parse(custom)] if custom else [])
    for s in specs:
        ok, why = status_of(s)
        if not ok:
            st.warning(f"**{s.name}** 준비 안 됨\n\n{why}", icon="⚠️")
    if not ready:
        st.info("실행 가능한 모델이 없습니다. '📦 모델 설치' 탭에서 모델을 받으세요.")
    record = st.checkbox("결과를 대시보드에 기록", value=True,
                         help="켜두면 실행 결과가 results/ 에 저장되어 '📊 대시보드'에서 비교할 수 있습니다.")

    st.divider()
    st.caption("⚙️ 실행 중인 모델 서버")
    running = [x for x in llamacpp.manager.status() if x["alive"]]
    if running:
        for x in running:
            mem = f" · GPU {x['gpu_mem_mb']}MB" if x.get("gpu_mem_mb") else ""
            st.caption(f"🟢 {x['model']}{mem}")
        if st.button("서버 끄기 (메모리 반환)", help="모델을 메모리에서 내립니다. 다음 실행 때 다시 로딩합니다."):
            llamacpp.manager.stop()
            st.rerun()
    else:
        st.caption("없음 — 실행하면 자동으로 켜집니다")
    st.caption(f"💻 장비: {store.host_info(cfg.get('host_label') or None)['label']}")

tab_run, tab_install, tab_emb, tab_dash, tab_help = st.tabs(
    ["🧪 실행 / 비교", "📦 모델 설치", "🔎 임베딩 탐색", "📊 대시보드", "❓ 지표 설명"])


def show_metrics(rec: dict):
    if not rec["ok"]:
        st.error(rec["error"], icon="🚫")
        return
    vals = rec["metrics"] | rec["resources"]
    cols_present = [c for c in TASK_METRICS[rec["task"]] if vals.get(c) is not None]
    grid = st.columns(3)
    for i, c in enumerate(cols_present[:6]):
        grid[i % 3].metric(label(c), vals[c], help=help_text(c))
    rest = [c for c in cols_present[6:]] + [c for c in ("gpu_layers", "model_file_mb", "peak_proc_rss_mb")
                                            if vals.get(c) is not None and c not in cols_present]
    with st.expander("지표 더 보기"):
        st.dataframe(pd.DataFrame([{"지표": label(c), "값": str(vals[c]), "설명": METRICS.get(c, ("", "", None))[1]}
                                   for c in rest]), hide_index=True, width="stretch")
        st.caption("원본 데이터")
        st.json({"metrics": rec["metrics"], "resources": rec["resources"]}, expanded=False)


# ---------------------------------------------------------------- 실행 / 비교
with tab_run:
    st.subheader(f"③ 입력 고르기 — {TASK_LABEL[task]}")
    if task == "ocr":
        src = st.radio("입력", ["샘플 문서", "내 파일 올리기"], horizontal=True, label_visibility="collapsed")
        gt_text, path, data, fname = None, None, None, None
        if src == "샘플 문서":
            files = sorted(p for p in SAMPLES_DIR.glob("*") if p.suffix.lower() in SUPPORTED_EXTS)
            path = st.selectbox("샘플 파일", files, format_func=lambda p: p.name,
                                help="ko_report.pdf: 디지털 PDF · _p1.png: 깨끗한 이미지 · _scan.jpg: 기울고 흐린 스캔본") if files else None
            if path is None:
                st.info("`uv run bench samples` 로 샘플을 먼저 생성하세요.")
        else:
            up = st.file_uploader("PDF / 이미지를 끌어다 놓거나 클릭해서 선택", type=[e[1:] for e in SUPPORTED_EXTS])
            if up:
                data, fname = up.getvalue(), up.name
            gt_text = st.text_area("정답 텍스트 (선택)", help="문서의 실제 글자를 붙여넣으면 글자 오류율(CER)을 계산합니다. "
                                   "비워두면 PDF 안의 텍스트(있을 경우)를 정답으로 씁니다.") or None
        if path or data:
            pages = load_pages(path, data=data, filename=fname, max_pages=cfg["ocr"].get("max_pages"))
            with st.expander(f"입력 미리보기 ({len(pages)} 페이지)", expanded=False):
                st.image([p.png for p in pages], width=280)

        # ---- 프롬프트 (이미지와 함께 보낼 지시문)
        presets = {
            "모델 기본값": None,
            "글자만 그대로 (영문 지시)": OCR_PROMPT_EN,
            "글자만 그대로 (한국어 지시)": (cfg["ocr"].get("prompt") or "").strip(),
            "직접 입력": "",
        }
        st.markdown("**프롬프트** — 모델에게 이미지와 함께 보낼 지시문",
                    help="같은 모델이라도 지시문에 따라 출력 형식이 달라집니다. 예) Unlimited-OCR-2 는 기본값(지시문 없음)이면 "
                         "레이아웃 표시(<BLOCK>title[좌표]<FORK>)를 붙여 출력합니다. 지시문을 넣으면 글자만 나오게 할 수 있습니다. "
                         "기본값이 아닌 프롬프트로 실행한 결과는 대시보드에서 '모델 · 프롬프트 이름' 으로 따로 비교됩니다.")
        preset = st.selectbox("프롬프트 선택", list(presets), label_visibility="collapsed")
        if presets[preset] is None:
            ocr_prompt, ocr_prompt_tag = None, None
            for s_ in specs:
                d = s_.prompt if s_.prompt is not None else (cfg["ocr"].get("prompt") or "")
                st.caption(f"**{s_.name}** 기본값: " + ("(지시문 없음 — 이미지만 전송, 모델이 학습한 기본 동작)" if not d.strip()
                                                        else d.strip().replace("\n", " ")))
        else:
            ocr_prompt = st.text_area("프롬프트 내용 (수정 가능, 비우면 이미지만 전송)", presets[preset], height=90,
                                      key=f"ocr_prompt_{preset}")
            if ocr_prompt == presets[preset] and preset != "직접 입력":
                ocr_prompt_tag = preset
            elif not ocr_prompt.strip():
                ocr_prompt_tag = "지시문 없음"
            else:
                ocr_prompt_tag = "직접 입력#" + hashlib.sha1(ocr_prompt.encode()).hexdigest()[:4]
            st.caption(f"대시보드 표시 이름: `모델 · {ocr_prompt_tag}`")
    elif task == "summary":
        src = st.radio("입력", ["샘플", "파일 올리기(PDF/TXT)", "직접 입력", "방금 한 OCR 결과"], horizontal=True,
                       label_visibility="collapsed")
        case = None
        if src == "샘플":
            files = sorted((SAMPLES_DIR / "summary").glob("*.json"))
            if files:
                case = tasks.load_summary_case(st.selectbox("케이스", files, format_func=lambda p: p.name))
        elif src.startswith("파일"):
            up = st.file_uploader("PDF / TXT 를 끌어다 놓거나 클릭해서 선택", type=["pdf", "txt", "md"])
            if up:
                if up.name.lower().endswith(".pdf"):
                    with pymupdf.open(stream=up.getvalue(), filetype="pdf") as d:
                        text = "\n".join(p.get_text() for p in d)
                    if not text.strip():
                        st.warning("글자 정보가 없는 스캔 PDF입니다. OCR 태스크로 먼저 글자를 뽑은 뒤 '방금 한 OCR 결과'를 쓰세요.")
                else:
                    text = up.getvalue().decode("utf-8", errors="ignore")
                case = {"id": up.name, "text": text}
        elif src == "직접 입력":
            t = st.text_area("요약할 텍스트", height=200)
            case = {"id": "manual", "text": t} if t else None
        else:
            last = st.session_state.get("last_ocr")
            if last:
                st.caption(f"OCR 결과 사용: {last['model']} · {last['input']}")
                case = {"id": f"ocr:{last['input']}", "text": last["output"]}
            else:
                st.info("OCR 태스크를 먼저 실행하면 그 결과를 바로 요약해볼 수 있습니다 (실제 서비스 흐름: OCR → 요약).")
        if case:
            kw = st.text_input("정답 키워드 (쉼표로 구분, 선택)", ", ".join(case.get("keywords", [])),
                               help="요약에 꼭 들어가야 할 단어. '핵심 키워드 포함률'을 계산합니다.")
            case["keywords"] = [k.strip() for k in kw.split(",") if k.strip()]
            with st.expander(f"입력 텍스트 보기 ({len(case['text'])}자)"):
                st.text(case["text"][:5000])
        judge_name = st.selectbox("AI 채점 모델 (선택)", ["(사용 안 함)"] + [n for n in ready if n not in picked],
                                  help="다른 LLM 이 요약을 1~5점으로 채점합니다. 시간이 더 걸립니다.")
    else:
        files = sorted((SAMPLES_DIR / "embedding").glob("*.json"))
        ds_path = st.selectbox("검색 테스트셋", files, format_func=lambda p: p.name,
                               help="질문 12개와 문단 12개. 각 질문의 정답 문단을 잘 찾는지 봅니다.") if files else None
        up = st.file_uploader("또는 테스트셋 JSON 올리기 (corpus/queries 형식)", type=["json"])

    runnable = [s for s in specs if status_of(s)[0]]
    st.subheader("④ 실행")
    if specs and not runnable:
        st.warning("선택한 모델이 아직 준비되지 않았습니다. 왼쪽 경고의 안내를 따르거나 '📦 모델 설치' 탭을 이용하세요.")
    if st.button("▶ 실행", type="primary", disabled=not runnable,
                 help="처음 실행하는 모델은 메모리에 올리는 데 10~60초 걸립니다. 두 번째부터는 빠릅니다."):
        results = []
        for spec in runnable:
            with st.spinner(f"{spec.name} 실행 중… (처음이면 모델 로딩에 10~60초)"):
                if task == "ocr" and (path or data):
                    rec = tasks.run_ocr(spec, path, cfg=cfg, data=data, filename=fname, gt_text=gt_text, record=record,
                                        prompt=ocr_prompt, prompt_tag=ocr_prompt_tag)
                    if rec["ok"]:
                        st.session_state["last_ocr"] = rec
                elif task == "summary" and case:
                    judge = pool.get(judge_name) if judge_name in pool else None
                    rec = tasks.run_summary(spec, case, cfg=cfg, judge=judge, record=record)
                elif task == "embedding" and (ds_path or up):
                    ds = (json.loads(up.getvalue()) | {"name": up.name}) if up else ds_path
                    rec = tasks.run_embedding(spec, ds, cfg=cfg, record=record)
                else:
                    st.warning("입력을 먼저 고르세요.")
                    break
            results.append(rec)
        st.session_state["results"] = results
        st.rerun()   # 사이드바의 '실행 중인 모델 서버' 표시 갱신

    results = st.session_state.get("results", [])
    if results and results[0]["task"] == task:
        cols = st.columns(len(results))
        for col, rec in zip(cols, results):
            with col:
                st.markdown(f"#### {rec['model']}")
                if rec.get("prompt_tag"):
                    st.caption(f"프롬프트: {rec['prompt_tag']}")
                show_metrics(rec)
                if rec["ok"] and task == "embedding":
                    df = pd.DataFrame(json.loads(rec["output"])).rename(
                        columns={"q": "질문", "pos": "정답", "top": "검색 결과(상위)", "hit@1": "1등 적중"})
                    st.dataframe(df, width="stretch", hide_index=True)
                elif rec["ok"]:
                    st.text_area("출력", rec["output"], height=420, key=f"out_{rec['model']}")
                    if task == "ocr" and rec.get("gt"):
                        with st.expander("정답과 비교 (빨강/초록 = 다른 부분)"):
                            a, b = normalize_ocr(rec["gt"]), normalize_ocr(rec["output"])
                            table = difflib.HtmlDiff(wrapcolumn=40).make_table(a.split(". "), b.split(". "), "정답", "출력")
                            st.html(f"<div style='max-height:400px;overflow:auto;font-size:12px'>{table}</div>")
                    st.download_button("⬇ 결과 .txt 받기", rec["output"], file_name=f"{task}_{rec['model']}.txt",
                                       key=f"dl_{rec['model']}")


# ------------------------------------------------------------------ 모델 설치
with tab_install:
    st.subheader("1. 팀 후보 모델 받기")
    st.caption("bench.yaml 에 등록된 팀 공용 후보입니다. 처음 한 번만 받으면 됩니다 (Hugging Face 캐시에 저장).")
    seen = {}
    team_cfg = _read(CONFIG_PATH)
    for t in TASKS:
        for s in model_specs(team_cfg, t):
            if s.backend == "llamacpp":
                seen.setdefault((s.gguf, s.mmproj), (s, []))[1].append(TASK_LABEL[t])
    for (gguf, mmproj), (s, used) in seen.items():
        c1, c2 = st.columns([4, 1])
        size = llamacpp.file_mb(gguf, mmproj)
        c1.markdown(f"**{s.name}** — {', '.join(used)}" + (f" · {size:.0f}MB ✅ 설치됨" if size else ""))
        if s.server:
            c1.caption(f"전용 llama-server 필요: {s.server} " +
                       ("✅" if llamacpp.find_server_bin(s.server) else "❌ (BENCH_GUIDE.md '패치 빌드가 필요한 모델' 참고)"))
        if not size and c2.button("⬇ 받기", key=f"pull_{gguf}"):
            with st.status(f"{s.name} 다운로드 중… (수 GB, 몇 분 걸릴 수 있음)", expanded=True) as stt:
                for ref in (gguf, mmproj):
                    if ref:
                        st.write(ref)
                        llamacpp.download(ref)
                stt.update(label="완료", state="complete")
            model_status.clear()
            st.rerun()

    st.subheader("2. 새 모델 추가 (Hugging Face)")
    st.caption("Hugging Face 에서 GGUF 형식 모델을 찾아 저장소 이름을 넣으세요. "
               "[GGUF 모델 검색](https://huggingface.co/models?library=gguf&sort=trending) · "
               "예: `unsloth/Qwen3-1.7B-GGUF`, `ggml-org/gemma-3-4b-it-GGUF`, `gpustack/bge-m3-GGUF`")
    repo = st.text_input("Hugging Face 저장소 (owner/repo)", placeholder="unsloth/Qwen3-1.7B-GGUF").strip()
    repo = re.sub(r"^https?://huggingface.co/", "", repo).strip("/")
    if repo:
        try:
            files = repo_files(repo)
        except Exception as e:
            files = []
            st.error(f"저장소를 불러오지 못했습니다: {e}")
        mains = [f for f in files if not f["mmproj"]]
        mms = [f for f in files if f["mmproj"]]
        if files and not mains:
            st.warning("이 저장소에는 모델 GGUF 파일이 없습니다.")
        if mains:
            pick = st.selectbox("양자화(크기) 선택", mains, format_func=lambda f: f"{f['file']}  ({f['size_mb']:,} MB)",
                                index=next((i for i, f in enumerate(mains) if "Q4_K_M" in f["file"]), 0),
                                help="숫자가 작을수록(Q2~Q4) 가볍고 빠르지만 정확도가 조금 떨어집니다. Q4_K_M 이 보통 무난한 선택입니다.")
            mm = None
            if mms:
                mm_pick = st.selectbox("비전 모듈 (이미지 입력용)", ["(사용 안 함)"] + [f["file"] for f in mms],
                                       index=1, help="OCR 처럼 이미지를 넣으려면 필요합니다. 요약만 할 거면 '사용 안 함'이 메모리를 아낍니다.")
                mm = None if mm_pick.startswith("(") else next(f for f in mms if f["file"] == mm_pick)
            total = pick["size_mb"] + (mm["size_mb"] if mm else 0)
            if total > GPU_BUDGET_MB:
                st.warning(f"합계 약 {total:,}MB — GTX 1060 3GB 에서는 전부 GPU 에 못 올라가 느려질 수 있습니다. "
                           "(M1 16GB 에서는 문제없음)")
            guess = ["ocr"] if mm else (["embedding"] if re.search(r"bge|e5|embed|gte|minilm", repo, re.I) else ["summary"])
            use = st.multiselect("어디에 쓸 모델인가요?", list(TASK_LABEL), default=guess, format_func=TASK_LABEL.get)
            if "ocr" in use and not mm:
                st.info("OCR 에 쓰려면 비전 모듈이 있는 모델이어야 합니다.")
            quant = re.search(r"(I?Q\d\w*|F16|BF16|F32)", pick["file"], re.I)
            default_name = repo.split("/")[-1].replace("-GGUF", "").replace("-gguf", "") + (f":{quant.group(1)}" if quant else "")
            name = st.text_input("표시 이름", default_name)
            think = st.radio("숨은 생각(thinking)", ["모델 기본", "끔", "켬"], horizontal=True,
                             help="thinking 을 지원하는 모델(Qwen3, Gemma 4 등)은 답 전에 속으로 생각합니다. "
                                  "끄면 빠르고, 켜면 느리지만 품질이 오를 수 있습니다. 둘 다 추가해 비교해보세요.")
            if st.button("⬇ 다운로드하고 후보에 추가", type="primary", disabled=not use or not name):
                with st.status(f"{pick['file']} 다운로드 중…", expanded=True) as stt:
                    gguf = f"hf://{repo}/{pick['file']}"
                    llamacpp.download(gguf)
                    mmref = None
                    if mm and ("ocr" in use):
                        mmref = f"hf://{repo}/{mm['file']}"
                        st.write(mm["file"])
                        llamacpp.download(mmref)
                    for t in use:
                        entry = {"name": name, "gguf": gguf}
                        if t == "ocr" and mmref:
                            entry["mmproj"] = mmref
                        if think != "모델 기본":
                            entry["think"] = think == "켬"
                        if t == "ocr":
                            entry["options"] = {"temperature": 0, "max_tokens": 4096}
                        elif t == "summary":
                            entry["options"] = {"temperature": 0.2, "max_tokens": 1024 if think != "켬" else 4096}
                        add_local_model(t, entry)
                    stt.update(label="완료! 왼쪽에서 태스크를 고르면 모델 목록에 보입니다.", state="complete")
                model_status.clear()

    st.subheader("3. 내가 추가한 모델")
    local = _read(LOCAL_MODELS_PATH)
    mine = [(t, m) for t in TASKS for m in (local.get(t) or [])]
    if not mine:
        st.caption("아직 없습니다.")
    for t, m in mine:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"**{m['name']}** — {TASK_LABEL[t]}  \n`{m.get('gguf')}`")
        if c2.button("목록에서 빼기", key=f"rm_{t}_{m['name']}", help="목록에서만 빠지고 받은 파일은 남습니다."):
            remove_local_model(t, m["name"])
            st.rerun()
    st.caption("팀 후보로 공유하려면 이 항목을 bench/bench.yaml 에 옮겨 적고 커밋하세요 (BENCH_GUIDE.md 참고).")


# ---------------------------------------------------------------- 임베딩 탐색
with tab_emb:
    st.caption("질문 하나와 후보 문단 여러 개를 넣으면, 임베딩 모델이 매긴 '의미가 비슷한 정도(유사도)' 순으로 보여줍니다.")
    q = st.text_input("질문", "스캔한 문서에서 글자 뽑는 방법")
    docs = [d for d in st.text_area("후보 문단 (한 줄에 하나)", "OCR은 이미지 속 문자를 텍스트로 변환한다.\n"
                                    "출장비는 7일 이내에 청구해야 한다.\nPDF 텍스트 레이어가 없으면 OCR이 필요하다.").splitlines() if d.strip()]
    emb_specs = [s for s in model_specs(cfg, "embedding") if status_of(s)[0]]
    if not emb_specs:
        st.info("실행 가능한 임베딩 모델이 없습니다. '📦 모델 설치' 탭에서 bge-m3 를 받으세요.")
    if st.button("유사도 계산", disabled=not emb_specs) and q and docs:
        cols = st.columns(len(emb_specs))
        for col, spec in zip(cols, emb_specs):
            with col:
                st.markdown(f"#### {spec.name}")
                try:
                    v = Client(spec).embed([q] + docs).vectors
                    sims = [cosine(v[0], x) for x in v[1:]]
                    st.dataframe(pd.DataFrame({"문단": docs, "유사도": sims}).sort_values("유사도", ascending=False),
                                 width="stretch", hide_index=True,
                                 column_config={"유사도": st.column_config.ProgressColumn(
                                     "유사도", help="1에 가까울수록 질문과 의미가 비슷함", min_value=0, max_value=1, format="%.3f")})
                except Exception as e:
                    st.error(str(e))


# ------------------------------------------------------------------ 대시보드
with tab_dash:
    df_all = report.to_frame(store.load())
    if df_all.empty:
        st.info("아직 결과가 없습니다. '🧪 실행 / 비교' 탭에서 실행하면 여기에 쌓입니다.")
    else:
        t = st.selectbox("태스크", list(TASK_LABEL), format_func=TASK_LABEL.get, key="dash_task")
        df = df_all[df_all["task"] == t]
        c1, c2, c3 = st.columns(3)
        hosts = c1.multiselect("장비", sorted(df["host"].unique()), default=sorted(df["host"].unique()),
                               help="팀원들이 각자 장비에서 측정해 커밋한 결과가 장비별로 구분됩니다.")
        models = c2.multiselect("모델", sorted(df["model"].unique()), default=sorted(df["model"].unique()))
        inputs = c3.multiselect("입력", sorted(df["input"].unique()), default=sorted(df["input"].unique()))
        df = df[df["host"].isin(hosts) & df["model"].isin(models) & df["input"].isin(inputs)]
        if df.empty:
            st.warning("필터 결과 없음")
        else:
            st.markdown("**요약표** (장비 × 모델별 평균)",
                        help="여러 번 실행한 결과의 평균입니다. 각 열 제목에 마우스를 올리면 설명이 나옵니다.")
            agg = report.aggregate(df, t)
            colcfg = {c: st.column_config.NumberColumn(label(c), help=help_text(c), format="%.3g")
                      for c in TASK_METRICS[t] if c in agg}
            colcfg |= {"host": st.column_config.TextColumn("장비"), "model": st.column_config.TextColumn("모델"),
                       "runs": st.column_config.NumberColumn("실행", help="실행 횟수"),
                       "fails": st.column_config.NumberColumn("실패", help="오류로 끝난 횟수")}
            st.dataframe(agg, column_config=colcfg, hide_index=True, width="stretch")

            st.markdown("**정확도 vs 속도**", help=report.scatter_help(t))
            sc = report.scatter_figure(df, t)
            if sc is not None:
                st.plotly_chart(sc, width="stretch")

            st.markdown("**지표별 비교** — 제목 옆 ⓘ 에 마우스를 올리면 설명이 나옵니다")
            present = report.present_metrics(df, t)
            grid = st.columns(2)
            for i, c in enumerate(present):
                with grid[i % 2]:
                    st.markdown(f"**{label(c)}** · <small>{ARROW[better(c)]}</small>", help=help_text(c),
                                unsafe_allow_html=True)
                    fig = report.metric_figure(df, t, c)
                    if fig is not None:
                        st.plotly_chart(fig, width="stretch", key=f"fig_{t}_{c}")
            with st.expander("개별 실행 기록 (원본)"):
                st.dataframe(df, width="stretch")
        if st.button("📄 공유용 HTML 리포트 만들기", help="results/report.html 파일을 만듭니다. 메신저 등으로 공유할 때 사용."):
            st.success(f"생성: {report.build_html(store.load())}")


# ------------------------------------------------------------------ 지표 설명
with tab_help:
    st.markdown("측정 지표를 풀어 쓴 설명입니다. 다른 화면에서도 ⓘ 아이콘에 마우스를 올리면 같은 설명이 나옵니다.")
    for t in TASKS:
        st.markdown(f"#### {TASK_LABEL[t]}")
        st.dataframe(pd.DataFrame([{"지표": label(c), "좋은 방향": ARROW[better(c)], "설명": METRICS[c][1]}
                                   for c in TASK_METRICS[t]]), hide_index=True, width="stretch")
