"""Run from repository root: PYTHONPATH=backend backend/.venv/bin/python bench/results/long_business_summary/run_comparison.py

Synthetic text-only report, no OCR or production DB. One generation per version.
Persists every model call for manual source/notes/final-summary evaluation.
"""
import ast
import copy
import json
import subprocess
import time
from pathlib import Path

from app import config
from app.services.ai import LocalAI
from app.services import summarize as service

DEST = Path(__file__).resolve().parent
# settings.json에 기록된 프롬프트 개편 전 기준. HEAD가 바뀌어도 비교 대상을 유지한다.
OLD_REVISION = "0bf40532bc9b6488ae034190fd3e1c55ea775851"
FACTS = [
    (1, "2025년 유지보수 비용은 1,000만 원, 2026년은 1,500만 원이다."),
    (1, "정보지원팀은 노후 시스템 교체를 제안했으며 교체 결정은 아직 확정되지 않았다."),
    (1, "예상 도입 비용은 3,000만 원이며 예산은 아직 승인되지 않았다."),
    (2, "예산 승인 시 2027년 3월 도입을 목표로 한다."),
    (2, "계약 체결 일정은 미정이다."),
    (2, "전환 중 최대 4시간 업무 중단이 예상되며 실제 중단 시간은 사전 시험 후 확정한다."),
    (3, "기존 시스템은 신규 시스템 도입 완료 전까지 유지한다."),
    (3, "인사 평가 원본과 급여 자료는 이번 이관 범위에서 제외한다."),
    (3, "보안 검토가 끝나기 전에는 외부 협력사에 고객 원본 데이터를 전달하지 않는다."),
    (4, "11월 문의는 240건으로 10월 300건보다 20% 감소했다."),
    (4, "문의 감소 원인은 아직 확인되지 않았다."),
    (4, "응답시간 단축 효과는 아직 측정되지 않았으며 효과가 검증된 것은 아니다."),
    (5, "김민수는 12월 8일까지 반복 문의 유형을 분석해 공유하기로 했다."),
    (5, "박지연은 12월 9일까지 장애 대응 절차 초안을 제출하기로 했다."),
    (5, "FAQ 개편 예산은 미정이며 시스템 도입 예상 비용 3,000만 원에 포함되지 않는다."),
    (6, "FAQ 개편안은 검토 단계이며 도입 여부는 결정되지 않았다."),
    (6, "다음 검토 회의는 12월 10일이다."),
    (6, "이번 보고서만으로 시스템 교체나 FAQ 개편에 대한 구매 발주를 진행하지 않는다."),
]
TITLES = ["사업 배경과 비용 검토", "일정과 전환 위험", "이관 범위와 보안", "고객지원 현황", "담당자별 후속 조치", "의사결정 및 다음 회의"]
TOPICS = ["접수 경로", "업무 용어", "화면 구성", "문서 양식", "사용 안내", "자료 보관", "권한 신청", "문의 분류", "운영 기록", "검토 의견", "내부 연락", "참고 자료", "기록 정리", "문서 검색"]


def dump(name, obj):
    (DEST / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_source():
    pages = []
    for page, title in enumerate(TITLES, 1):
        facts = "\n".join(text for p, text in FACTS if p == page)
        details = []
        for i, topic in enumerate(TOPICS, 1):
            details.append(
                f"참고 기록 {page}-{i}: {title} 관련 {topic} 자료는 부서별로 작성 방식이 달라 "
                "원래 항목 이름을 유지해 정리했다. 이 기록은 자료를 찾기 위한 배경 설명이며, "
                "위에 기재한 조건과 결정 상태를 변경하는 승인 문서가 아니다. "
                "표현이 다른 항목을 확인할 때는 해당 부서의 원본 기록과 함께 읽도록 했다.")
        pages.append({"page_no": page, "text": title + "\n" + facts + "\n\n" + "\n\n".join(details)})
    dump("source.json", {"synthetic": True, "pages": pages,
                         "facts": [{"id": f"F{i:02}", "page": p, "source": text}
                                   for i, (p, text) in enumerate(FACTS, 1)]})
    (DEST / "source.txt").write_text("\n\n".join(f"[p.{p['page_no']}]\n{p['text']}" for p in pages))
    return pages


if __name__ == "__main__":
    pages = make_source()
    cfg = config.load()
    chunks = service.split_chunks(pages, cfg['summary']['chunk_chars'])
    print(json.dumps({"input_chars": sum(len(p['text']) for p in pages), "chunks": [(w, len(t)) for w, t in chunks]}), flush=True)
    old_source = subprocess.check_output(['git', 'show', f'{OLD_REVISION}:backend/app/services/summarize.py'], text=True)
    old = {target.id: ast.literal_eval(node.value)
           for node in ast.parse(old_source).body if isinstance(node, ast.Assign)
           for target in node.targets if isinstance(target, ast.Name)
           and target.id in ('SYSTEM', 'FINAL_PROMPT', 'CHUNK_PROMPT')}
    new = {key: getattr(service, key) for key in old}
    dump('settings.json', {"old_revision": OLD_REVISION,
                          "old_prompts": old, "new_prompts": new,
                          "llm": cfg['ai']['llm']['local'], "summary": cfg['summary'],
                          "method": "one run each; old key_points=3~5; new key_points=3~7; same six-page synthetic text; no OCR; no production DB"})
    for version, prompts, points in [('old', old, '3~5'), ('new', new, '3~7')]:
        for key, value in prompts.items():
            setattr(service, key, value)
        run_cfg = copy.deepcopy(cfg)
        run_cfg['summary']['key_points'] = points
        ai = LocalAI(run_cfg)
        calls = []
        original_chat = ai.chat

        def capture(llm, system, prompt, schema=None, options=None):
            start = time.perf_counter()
            output, model = original_chat(llm, system, prompt, schema, options=options)
            calls.append({"stage": "final" if schema else "notes", "system": system,
                          "prompt": prompt, "options": dict(options or {}), "output": output, "elapsed_s": time.perf_counter() - start})
            dump(f'{version}_calls.json', calls)
            print(f'{version} {calls[-1]["stage"]} {len(calls)}: {calls[-1]["elapsed_s"]:.1f}s', flush=True)
            return output, model

        ai.chat = capture
        try:
            summary, keywords, model, elapsed = service.summarize(pages, 'local', ai, run_cfg)
            result = {"summary": summary, "keywords": keywords, "model": model, "elapsed_s": elapsed}
            dump(f'{version}_result.json', result)
            print(json.dumps({"version": version, **result}, ensure_ascii=False), flush=True)
        finally:
            ai.shutdown()
