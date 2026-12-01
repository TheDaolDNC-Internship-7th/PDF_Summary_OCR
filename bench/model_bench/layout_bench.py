"""레이아웃 벤치 채점 (bench/samples_real + expected/*.json).

Datalab OmniParseBench 식 PASS/FAIL: 텍스트 포함·읽기 순서·표·블록 종류를 검사한다.
记录(record)은 extract() 페이지 목록 형태 [{page_no, text, source, blocks}].
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import metrics as M

_WS = re.compile(r"\s+")
_MD_SEP = re.compile(r"^\|[-|: ]+\|$", re.M)
FIGURE_TYPES = {"image", "figure", "picture", "chart"}


def normalize(t: str) -> str:
    return _WS.sub("", unicodedata.normalize("NFC", t or "")).lower()


def count_md_tables(text: str) -> int:
    """마크다운 표 개수 (구분선 행 수)."""
    return sum(1 for m in _MD_SEP.finditer(text or "") if "-" in m.group(0))


def load_expected(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_record(pages: list[dict], exp: dict, exp_dir: Path | None = None,
                 took_s: float | None = None) -> list[tuple[str, bool, str]]:
    """[(검사항목, 통과, 상세)] — 하나라도 False 면 회귀."""
    out: list[tuple[str, bool, str]] = []
    full = "\n".join(p.get("text") or "" for p in pages)
    norm = normalize(full)
    blocks = [b for p in pages for b in (p.get("blocks") or [])]

    def check(name: str, ok: bool, detail: str = ""):
        out.append((name, bool(ok), detail))

    if "pages" in exp:
        check("pages", len(pages) == exp["pages"], f"{len(pages)} != {exp['pages']}")
    for phrase in exp.get("must_contain", []):
        check(f"contains:{phrase[:20]}", normalize(phrase) in norm, phrase[:40])
    for v in exp.get("chart_values", []):              # 그래프 안에만 있는 값 — 그림 읽기 성능 (v0.14 추가)
        check(f"chart:{v}", normalize(v) in norm, v)
    for a, b in exp.get("ordered_pairs", []):
        ia, ib = norm.find(normalize(a)), norm.find(normalize(b))
        check(f"order:{a[:12]}<{b[:12]}", 0 <= ia < ib, f"{ia},{ib}")
    types: dict[str, int] = {}
    for b in blocks:
        types[b.get("type", "?")] = types.get(b.get("type", "?"), 0) + 1
    for typ, minimum in (exp.get("min_blocks") or {}).items():
        check(f"blocks:{typ}>={minimum}", types.get(typ, 0) >= minimum, str(types.get(typ, 0)))
    if "min_tables" in exp:
        n = count_md_tables(full)
        check(f"tables>={exp['min_tables']}", n >= exp["min_tables"], str(n))
    if "max_empty_figures" in exp:
        n = sum(1 for b in blocks if (b.get("type") or "") in FIGURE_TYPES and not (b.get("text") or "").strip())
        check(f"empty_figs<={exp['max_empty_figures']}", n <= exp["max_empty_figures"], str(n))
    if exp.get("gt_file") and exp_dir is not None:
        gt = (exp_dir / exp["gt_file"]).read_text(encoding="utf-8")
        from .text_blocks import strip_block_markers
        cer = M.cer(gt, strip_block_markers(full), ignore_space=True)
        check(f"cer<={exp.get('max_cer', 0.05)}", cer <= exp.get("max_cer", 0.05), f"{cer:.4f}")
    if took_s is not None and "took_max_s" in exp:
        check(f"took<={exp['took_max_s']}", took_s <= exp["took_max_s"], f"{took_s}")
    return out
