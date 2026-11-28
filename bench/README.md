# bench — 모델 선정용 단위 테스트 / 벤치마크 (개발자용)

> **사용법(설치·플레이그라운드·모델 추가)은 저장소 루트의 [BENCH_GUIDE.md](../BENCH_GUIDE.md)** 를 보세요.
> 이 문서는 구조와 설계, 확장 방법을 다룹니다.
> ⚠ `backend/` 가 `model_bench` (backends.py, llamacpp.py)를 그대로 가져다 쓴다. 이 모듈을 고치면 `cd backend && uv run pytest` 도 돌릴 것.

OCR · 임베딩 · 요약 LLM 후보를 바꿔 끼우며 같은 입력에 대한 출력과 성능(정확도·시간·자원)을 비교한다.
결과는 `results/*.jsonl` 에 장비 라벨과 함께 누적되어 팀원 장비 간 비교가 가능하다.

## 실행 경로 3가지 (모두 `tasks.run_*` 공유)

| 경로 | 명령 | 용도 |
|---|---|---|
| 플레이그라운드 | `uv run streamlit run app/playground.py` | 대화형 실행·비교·모델 설치·대시보드 (주 사용 경로) |
| CLI | `uv run bench {models,pull,ocr,embed,summary,all,report}` | 일괄 측정 |
| pytest | `uv run pytest [--ocr-model ..] [--embed-model ..] [--llm-model ..]` | 합격 기준 검증 |

## 백엔드

| backend | 설명 |
|---|---|
| `llamacpp` (기본) | GGUF 로 `llama-server` 를 **자동 기동/종료** (`model_bench/llamacpp.py`). 동시 1개(`max_loaded`), 빈 포트 자동 할당, 로그 `.logs/` |
| `openai` | 이미 떠 있는 OpenAI 호환 서버 (`base_url`) |
| `ollama` | Ollama REST (선택) |

모델 파일 참조: `hf://owner/repo/file.gguf` (HF 캐시로 다운로드) 또는 로컬 경로.
llama-server 실행 파일 우선순위: 모델별 `server` > 환경변수 `LLAMA_SERVER` > `bench.yaml llamacpp.server_bin` > PATH.

모델별 llama-server 인자: `-c {ctx} -np 1 -lv 4 [--mmproj] [--embeddings] [--reasoning off|on] {extra_args} {args}`.
요청에는 `cache_prompt: false` 를 넣어 반복 실행 시 프롬프트 캐시 재사용을 막는다(공정한 측정).

## 측정 지표

지표 정의와 비전문가용 설명은 `model_bench/glossary.py` 한 곳에 있다 (플레이그라운드 ⓘ 툴팁·대시보드·HTML 리포트가 공유).

| 태스크 | 정확도 | 속도 |
|---|---|---|
| OCR | CER, CER(공백무시), WER — 레이아웃 태그·마크다운 제거 후 비교 | 페이지당 초, tok/s, 로딩 초 |
| 임베딩 | Recall@1/@k, MRR, 정답-오답 유사도 격차 | 단건 질의 ms, 문단/초 |
| 요약 | 키워드 커버리지, 한국어 비율, ROUGE-L(문자), LLM-judge(선택) | 총 초, 첫 답변 토큰 초, thinking 글자 수, tok/s |

**자원**
- `gpu_mem_mb` / `host_mem_mb`: llama.cpp 가 로드 시 출력하는 memory breakdown(`-lv 4`)을 파싱 — 가중치+KV+연산 버퍼.
  비전 모듈(mmproj)은 표에 안 잡혀 파일 크기로 추정해 `gpu_mem_mb` 에 더한다(`mmproj_mb` 별도 기록).
- `gpu_offload_pct`, `gpu_layers`: 로그의 `offloaded N/M layers to GPU`.
- `peak_gpu_mem_mb`: NVIDIA 면 `nvidia-smi` 실측.
- `peak_proc_rss_mb`: 서버 포트를 LISTEN 하는 프로세스 트리의 RSS. Mac 은 mmap 때문에 과소 — 참고용.

## 정답(ground truth)

- `<파일명>.gt.txt` 사이드카 → 없으면 PDF 텍스트 레이어를 유사 정답으로 사용(`gt_source=pdf_text_layer`).
- 샘플 재생성: `uv run bench samples` (시스템 한글 폰트 사용: Apple SD Gothic Neo / 맑은 고딕 / 나눔고딕).

## 설정 파일

- `bench.yaml`: 팀 공용 후보·입력·프롬프트·합격 기준 (커밋)
- `models.local.yaml`: 플레이그라운드 '모델 설치'로 추가한 개인 모델 (gitignore, 자동 병합)

## 구조

```
bench/
  bench.yaml            팀 공용 설정
  model_bench/
    backends.py         ModelSpec, Client (llamacpp/openai/ollama, 스트리밍 TTFT, thinking 분리, 친절한 오류)
    llamacpp.py         GGUF 다운로드, llama-server 프로세스 관리, 메모리 로그 파싱
    monitor.py          추론 서버 자원 샘플링
    metrics.py          CER/WER, Recall/MRR, 키워드 커버리지 등 순수 함수
    glossary.py         지표 이름·설명·좋은 방향 (UI 공용)
    docs.py             PDF/이미지 → 페이지 이미지 + 정답
    tasks.py            run_ocr / run_embedding / run_summary → 결과 레코드
    report.py           집계 + plotly 차트 (대시보드/HTML 공용)
    store.py, cli.py, samples.py, config.py
  app/playground.py     Streamlit 플레이그라운드
  tests/                pytest (test_harness.py 는 모델 없이 실행)
  samples/              테스트 입력 (+ .gt.txt 정답)
  results/              *.jsonl 누적 결과 (커밋 대상)
  scripts/unlimited_ocr.sh  Unlimited-OCR-2 전용 패치 llama-server 빌드
```
