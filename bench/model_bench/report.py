"""결과 집계 + 시각화 (Streamlit 대시보드와 정적 HTML 리포트가 공유)."""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px

from .config import RESULTS_DIR
from .glossary import ARROW, SCATTER, TASK_METRICS, better, help_text, label

# 하위 호환: (컬럼, 라벨, 높을수록 좋은가)
KEY_METRICS = {t: [(c, label(c), better(c) == "high") for c in cols] for t, cols in TASK_METRICS.items()}


def to_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    flat = []
    for r in rows:
        f = {k: r.get(k) for k in ("ts", "task", "model", "backend", "model_id", "input", "run", "ok", "error")}
        f["host"] = (r.get("host") or {}).get("label", "?")
        if r.get("prompt_tag"):                       # 프롬프트를 바꿔 실행한 기록은 별도 항목으로 비교
            f["model"] = f"{f['model']} · {r['prompt_tag']}"
        f["prompt"] = r.get("prompt")
        f |= r.get("metrics") or {}
        f |= r.get("resources") or {}
        flat.append(f)
    return pd.DataFrame(flat)


def present_metrics(df: pd.DataFrame, task: str) -> list[str]:
    return [c for c in TASK_METRICS[task] if c in df.columns and pd.to_numeric(df[c], errors="coerce").notna().any()]


def aggregate(df: pd.DataFrame, task: str) -> pd.DataFrame:
    """장비×모델별 평균 (성공한 실행만) + 실행/실패 횟수."""
    if df.empty:
        return df
    cols = present_metrics(df, task)
    ok = df[df["ok"] == True]  # noqa: E712
    agg = ok.groupby(["host", "model"])[cols].mean(numeric_only=True).round(3) if cols else pd.DataFrame()
    counts = df.groupby(["host", "model"]).agg(runs=("ok", "size"), fails=("ok", lambda s: int((~s.astype(bool)).sum())))
    return counts.join(agg).reset_index()


def metric_figure(df: pd.DataFrame, task: str, col: str, height: int = 260):
    """지표 하나의 모델별 막대 차트 (색 = 장비)."""
    agg = aggregate(df, task)
    if agg.empty or col not in agg or agg[col].isna().all():
        return None
    fig = px.bar(agg, x="model", y=col, color="host", barmode="group", text_auto=".3g", height=height,
                 labels={col: label(col), "model": "", "host": "장비"})
    fig.update_layout(margin=dict(t=10, b=10, l=10, r=10), legend=dict(orientation="h", y=-0.3))
    fig.update_xaxes(tickangle=-15)
    return fig


def scatter_figure(df: pd.DataFrame, task: str):
    x, y = SCATTER[task]
    ok = df[df["ok"] == True] if not df.empty else df  # noqa: E712
    if ok.empty or x not in ok or y not in ok or ok[[x, y]].dropna().empty:
        return None
    ok = ok.copy()
    size = None
    if "gpu_mem_mb" in ok and ok["gpu_mem_mb"].notna().all():
        size = "gpu_mem_mb"
    fig = px.scatter(ok, x=x, y=y, color="model", symbol="host", size=size, hover_data=["input", "run"],
                     labels={x: label(x), y: label(y), "gpu_mem_mb": label("gpu_mem_mb")}, height=420)
    fig.update_layout(margin=dict(t=10))
    return fig


SCATTER_HELP = ("점 하나가 실행 1회입니다. 가로축은 속도(왼쪽일수록 빠름), 세로축은 정확도입니다. "
                "점 크기는 필요 GPU 메모리(클수록 무거움). 같은 모델의 점들이 모여 있을수록 결과가 안정적입니다.")


def scatter_help(task: str) -> str:
    x, y = SCATTER[task]
    good_y = "아래쪽" if better(y) == "low" else "위쪽"
    return f"{SCATTER_HELP} 이 그래프에서는 **왼쪽 {good_y}**에 있을수록 좋은 모델입니다."


def build_html(rows: list[dict], out: Path = RESULTS_DIR / "report.html") -> Path:
    df_all = to_frame(rows)
    parts = [f"<h1>모델 벤치마크 리포트</h1><p>생성: {datetime.now():%Y-%m-%d %H:%M} · 실행 {len(df_all)}건</p>"]
    first = True
    for task, title in (("ocr", "OCR (글자 추출)"), ("embedding", "임베딩 (의미 검색)"), ("summary", "요약 LLM")):
        df = df_all[df_all["task"] == task] if not df_all.empty else df_all
        parts.append(f"<h2>{title}</h2>")
        if df.empty:
            parts.append("<p>결과 없음</p>")
            continue
        agg = aggregate(df, task).rename(columns={c: label(c) for c in TASK_METRICS[task]} | {
            "host": "장비", "model": "모델", "runs": "실행", "fails": "실패"})
        parts.append(agg.to_html(index=False, na_rep="-", classes="t"))
        parts.append("<div class='grid'>")
        for col in present_metrics(df, task):
            fig = metric_figure(df, task, col)
            if fig is None:
                continue
            parts.append(f"<div class='card'><h3>{html.escape(label(col))} <small>{ARROW[better(col)]}</small></h3>"
                         f"<p class='d'>{html.escape(help_text(col).split(chr(10))[0])}</p>"
                         + fig.to_html(full_html=False, include_plotlyjs="cdn" if first else False) + "</div>")
            first = False
        parts.append("</div>")
        sc = scatter_figure(df, task)
        if sc is not None:
            parts.append(f"<h3>정확도 vs 속도</h3><p class='d'>{html.escape(scatter_help(task).replace('**', ''))}</p>"
                         + sc.to_html(full_html=False, include_plotlyjs="cdn" if first else False))
            first = False
        errs = df[df["ok"] != True]  # noqa: E712
        if not errs.empty:
            parts.append("<h4>실패</h4><ul>" + "".join(
                f"<li>{html.escape(str(r.model))} / {html.escape(str(r.input))}: {html.escape(str(r.error))}</li>"
                for r in errs.itertuples()) + "</ul>")
    style = ("<style>body{font-family:-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif;margin:24px;max-width:1400px}"
             "table.t{border-collapse:collapse;font-size:13px}table.t td,table.t th{border:1px solid #ccc;padding:4px 8px}"
             ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:16px}"
             ".card{border:1px solid #e5e5e5;border-radius:8px;padding:8px 12px}.card h3{margin:4px 0;font-size:15px}"
             ".d{color:#555;font-size:12.5px;margin:4px 0}small{color:#888;font-weight:normal}</style>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>Model Bench</title>{style}</head>"
                   f"<body>{''.join(parts)}</body></html>", encoding="utf-8")
    return out
