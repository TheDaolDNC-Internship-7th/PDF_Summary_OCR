"""지표 설명 (비전문가용). 플레이그라운드의 ⓘ 툴팁, 대시보드, HTML 리포트가 공유한다.

METRICS[컬럼] = (짧은 이름, 풀어쓴 설명, 좋은 방향)  — 좋은 방향: "high" | "low" | None(참고값)
"""
from __future__ import annotations

METRICS: dict[str, tuple[str, str, str | None]] = {
    # ---------------- OCR 정확도
    "cer_nospace": ("글자 오류율 (띄어쓰기 무시)",
                    "정답 텍스트와 비교해 틀린 글자의 비율입니다. 0이면 완벽, 0.05면 100글자 중 5글자가 틀렸다는 뜻입니다. "
                    "한국어는 띄어쓰기만 다른 경우가 많아 띄어쓰기는 빼고 셉니다. OCR 정확도의 대표 지표입니다.", "low"),
    "cer": ("글자 오류율",
            "띄어쓰기까지 포함해 틀린 글자의 비율입니다. 0이면 완벽. 빠진 글자·잘못 읽은 글자·덧붙인 글자를 모두 셉니다.", "low"),
    "wer": ("단어 오류율",
            "띄어쓰기로 나눈 단어 단위의 오류 비율입니다. 한 글자만 틀려도 단어 전체가 틀린 것으로 쳐서 CER 보다 높게 나옵니다.", "low"),
    "s_per_page": ("페이지당 처리 시간 (초)",
                   "문서 한 페이지에서 글자를 뽑아내는 데 걸린 시간입니다. 10페이지 문서라면 대략 이 값 × 10초가 걸립니다.", "low"),
    # ---------------- 공통 속도
    "tokens_per_s": ("출력 속도 (토큰/초)",
                     "모델이 1초에 만들어내는 '토큰' 수입니다. 토큰은 글자 조각으로, 한국어는 대략 1~2글자입니다. "
                     "높을수록 답이 빨리 써집니다.", "high"),
    "load_s": ("모델 로딩 시간 (초)",
               "모델 파일을 읽어 메모리(GPU)에 올리는 데 걸린 시간입니다. 처음 한 번만 들고, 이후 실행에는 비어 있습니다(-). "
               "서비스에서는 서버를 켤 때 한 번 기다리는 시간입니다.", "low"),
    "total_s": ("전체 소요 시간 (초)",
                "요청을 보내고 답이 끝까지 나올 때까지 걸린 시간입니다. 사용자가 결과를 다 받기까지 기다리는 시간입니다.", "low"),
    "ttft_s": ("첫 글자까지 시간 (초)",
               "요청 후 답변의 첫 글자가 화면에 나오기까지의 시간입니다. 이 값이 짧으면 '바로 반응한다'고 느낍니다. "
               "모델이 속으로 생각(thinking)하는 동안은 첫 글자가 늦게 나옵니다.", "low"),
    "thinking_chars": ("숨은 생각 글자 수",
                       "모델이 답하기 전에 내부적으로 '생각'한 글자 수입니다(사용자에겐 안 보임). "
                       "많을수록 품질이 오를 수 있지만 그만큼 느려집니다. 0이면 생각 없이 바로 답한 것입니다.", None),
    # ---------------- 임베딩
    "recall@1": ("검색 정확도 (1등 적중률)",
                 "질문을 던졌을 때 정답 문단이 검색 결과 1등으로 나온 비율입니다. 1.0이면 모든 질문에서 정답을 1등으로 찾았습니다.", "high"),
    "recall@3": ("검색 정확도 (3등 안 적중률)",
                 "정답 문단이 검색 결과 상위 3개 안에 들어간 비율입니다. 요약 근거로 상위 몇 개를 함께 쓸 때 중요합니다.", "high"),
    "mrr": ("평균 순위 점수 (MRR)",
            "정답이 1등이면 1점, 2등이면 0.5점, 3등이면 0.33점… 식으로 매긴 점수의 평균입니다. 1에 가까울수록 정답을 앞쪽에 둡니다.", "high"),
    "pos_neg_gap": ("정답-오답 구분력",
                    "정답 문단과 오답 문단의 유사도 점수 차이입니다. 클수록 정답과 엉뚱한 문단을 확실하게 구분합니다. "
                    "적중률이 같을 때 어느 모델이 더 '여유 있게' 맞혔는지 보여줍니다.", "high"),
    "single_query_ms": ("질문 1건 처리 시간 (ms)",
                        "질문 하나를 숫자 벡터로 바꾸는 데 걸린 시간입니다(1000ms = 1초). 검색 기능의 반응 속도입니다.", "low"),
    "docs_per_s": ("문단 처리량 (개/초)",
                   "1초에 몇 개의 문단을 벡터로 바꾸는지입니다. 문서를 DB에 처음 등록(색인)할 때의 속도입니다.", "high"),
    "dim": ("벡터 크기 (차원)", "문장을 표현하는 숫자 개수입니다. 클수록 정보가 많지만 저장 공간이 늘어납니다.", None),
    # ---------------- 요약
    "keyword_coverage": ("핵심 키워드 포함률",
                         "미리 정해둔 정답 키워드 중 요약에 들어간 비율입니다. 1.0이면 중요한 단어를 모두 담았습니다.", "high"),
    "korean_ratio": ("한국어 비율",
                     "출력 글자 중 한글의 비율입니다. 영어나 다른 언어로 답하면 낮아집니다. 0.9 이상이면 정상입니다 "
                     "(OCR·PDF 같은 영어 약어가 섞여 1.0은 잘 안 나옵니다).", "high"),
    "judge_avg": ("AI 채점 점수 (1~5)",
                  "다른 LLM이 요약을 읽고 정확성(지어낸 내용이 없는지)·포괄성·자연스러움을 1~5점으로 채점한 평균입니다. "
                  "Judge 모델을 지정했을 때만 나옵니다.", "high"),
    "rouge_l_char": ("정답 요약과의 일치도",
                     "사람이 쓴 정답 요약과 글자 순서가 얼마나 겹치는지(0~1)입니다. 정답 요약이 있을 때만 나옵니다.", "high"),
    "compression": ("압축률", "요약 길이 ÷ 원문 길이입니다. 0.2면 원문의 20% 길이로 줄였다는 뜻입니다.", None),
    # ---------------- 자원
    "gpu_mem_mb": ("필요 GPU 메모리 (MB)",
                   "모델을 돌리는 데 그래픽카드 메모리(VRAM)가 얼마나 필요한지입니다(1024MB = 1GB). llama.cpp가 직접 계산한 값으로, "
                   "모델 가중치 + 대화 기억(KV 캐시) + 계산용 공간의 합입니다(비전 모델은 이미지 인코더 크기를 더한 추정치). GTX 1060 3GB는 약 2,500MB 이하여야 여유 있게 들어갑니다. "
                   "Mac은 통합 메모리라 RAM에서 이만큼 쓰입니다.", "low"),
    "host_mem_mb": ("필요 시스템 RAM (MB)",
                    "GPU가 아니라 일반 메모리(RAM)에 두는 양입니다. GPU에 다 못 올린 부분이나, 모델 구조상 CPU 쪽에 두는 부분입니다.", "low"),
    "total_mem_mb": ("필요 메모리 합계 (MB)", "필요 GPU 메모리 + 필요 시스템 RAM 입니다.", "low"),
    "gpu_offload_pct": ("GPU 적재율 (%)",
                        "모델의 층(layer) 중 GPU에 올라간 비율입니다. 100%면 전부 GPU에서 계산해 빠르고, "
                        "낮을수록 나머지를 CPU가 계산해 느려집니다. GPU 메모리가 부족하면 자동으로 낮아집니다.", "high"),
    "gpu_layers": ("GPU에 올라간 층", "GPU에 올라간 층 수 / 전체 층 수 입니다.", None),
    "peak_gpu_mem_mb": ("실측 VRAM 최대 사용량 (MB)",
                        "NVIDIA 그래픽카드에서 실제로 측정한 메모리 최대 사용량입니다(다른 프로그램 사용분 포함). NVIDIA GPU가 있을 때만 나옵니다.", "low"),
    "peak_proc_rss_mb": ("서버 프로세스 메모리 (MB)",
                         "추론 서버 프로그램이 차지한 RAM 최대치입니다. Mac에서는 모델 파일을 '빌려 쓰는(mmap)' 방식이라 "
                         "실제보다 작게 보일 수 있어, 필요 GPU 메모리 / 필요 시스템 RAM 을 우선 보세요.", "low"),
    "mmproj_mb": ("비전 모듈 크기 (MB)", "이미지를 읽는 부품(mmproj)의 크기입니다. OCR 처럼 이미지를 넣을 때만 필요합니다.", None),
    "model_file_mb": ("모델 파일 크기 (MB)", "다운로드한 GGUF 파일(비전 모듈 포함) 크기입니다. 디스크 공간과 대략적인 메모리 규모의 기준입니다.", None),
    "model_mem_mb": ("모델 메모리 (Ollama 보고값)", "Ollama가 보고한 모델 메모리입니다. Gemma 4 등 일부 모델은 부정확합니다.", None),
    "avg_proc_cpu_pct": ("평균 CPU 사용률 (%)", "추론 중 서버의 평균 CPU 사용률입니다. 100% = 코어 1개를 꽉 씀.", None),
}

# 태스크별로 화면/차트에 보여줄 지표 (앞쪽일수록 중요)
TASK_METRICS: dict[str, list[str]] = {
    "ocr": ["cer_nospace", "s_per_page", "gpu_mem_mb", "cer", "tokens_per_s", "load_s",
            "host_mem_mb", "gpu_offload_pct", "peak_gpu_mem_mb", "wer"],
    "embedding": ["recall@1", "mrr", "single_query_ms", "gpu_mem_mb", "recall@3", "pos_neg_gap",
                  "docs_per_s", "load_s", "host_mem_mb", "gpu_offload_pct", "peak_gpu_mem_mb"],
    "summary": ["keyword_coverage", "total_s", "gpu_mem_mb", "ttft_s", "korean_ratio", "tokens_per_s",
                "thinking_chars", "judge_avg", "rouge_l_char", "load_s", "host_mem_mb", "gpu_offload_pct",
                "peak_gpu_mem_mb"],
}

# 정확도 vs 속도 산점도 (x: 속도, y: 정확도)
SCATTER = {"ocr": ("s_per_page", "cer_nospace"), "embedding": ("single_query_ms", "mrr"),
           "summary": ("total_s", "keyword_coverage")}

ARROW = {"high": "↑ 높을수록 좋음", "low": "↓ 낮을수록 좋음", None: "참고값"}


def label(col: str) -> str:
    return METRICS.get(col, (col, "", None))[0]


def help_text(col: str) -> str:
    name, desc, better = METRICS.get(col, (col, "", None))
    return f"{desc}\n\n({ARROW[better]})" if desc else ""


def better(col: str) -> str | None:
    return METRICS.get(col, (col, "", None))[2]
