# ARCHITECTURE.md

## 기술 스펙 (프로젝트 전체)

| 영역 | 스펙 | 상태 |
|---|---|---|
| 백엔드 | Python, FastAPI | 가이드 지정, 미착수 |
| 프론트엔드 | React, Axios | 가이드 지정, 미착수 |
| 모델 서빙 | **llama.cpp `llama-server` (기본)**, GGUF 모델. Ollama 는 비교용 선택 | D6 |
| OCR 모델 | 후보: Unlimited-OCR-2 Q6_K / 비교군: Gemma 4 E2B(비전) | 선정 중 |
| 임베딩 모델 | 후보: bge-m3 Q8_0 (1024차원) | 선정 중 |
| 요약 LLM | 후보: Gemma 4 E2B-it UD-Q4_K_XL | 선정 중 |
| DB | 미정 | — |
| 모델 벤치 | `bench/` — Python ≥3.10, uv, pytest, Streamlit, plotly, PyMuPDF, huggingface_hub | 구현 완료 (사용법: `BENCH_GUIDE.md`) |
| 대상 HW | GTX 1060 3GB(평균) ~ M1 Pro 16GB(최고) | — |

## 저장소 구조

```
CLAUDE.md, BENCH_GUIDE.md(팀원용 벤치 사용 가이드), docs/ (PRD·DEV_PLAN·DEVLOG·ARCHITECTURE·references), report/
bench/        모델 선정용 단위 테스트·벤치마크 (독립 uv 프로젝트) — bench/README.md
(예정) backend/   FastAPI
(예정) frontend/  React
```

## 설계 결정

### D1. 모델 벤치를 `bench/` 독립 프로젝트로 분리 (2026-11-27)
- 앱(backend/frontend)과 의존성·수명주기가 달라 분리. 백엔드 착수 시 `model_bench.backends` 어댑터는 재사용 후보.

### D2. 모델 백엔드 복수 지원 (2026-11-27, D6 으로 기본값 변경)
- 가이드는 Ollama API 지정. 하지만 **Unlimited-OCR-2 GGUF 는 Ollama·메인라인 llama.cpp 에서 로드 불가**
  (llama.cpp b11913 + 커뮤니티 패치 필요, `AtomicChat/Unlimited-OCR-2-GGUF` 모델카드).
- 따라서 llama.cpp `llama-server`(OpenAI 호환) 경로가 필요하다 → D6 에서 기본 엔진으로 채택. Unlimited-OCR-2 는 모델별 `server` 로 패치 빌드 바이너리를 지정.
- 백엔드 종류: `llamacpp`(자동 기동, 기본) / `openai`(이미 떠 있는 서버) / `ollama`(비교용).
- 서비스에 Unlimited-OCR-2 를 채택하면 배포 시 패치된 llama.cpp 빌드가 필요해짐 → Windows/GTX 1060 장비 배포 난이도 상승. 선정 시 고려.

### D6. llama.cpp 를 기본 모델 엔진으로 (2026-11-27)
- 팀 결정: Ollama 보다 llama.cpp 를 주로 사용. 벤치의 기본 backend 를 `llamacpp` 로 변경.
- 방식: 하네스가 모델별로 `llama-server` 프로세스를 **직접 띄우고 끈다** (GGUF 경로·mmproj·ctx·thinking 을 인자로).
  동시에 1개만 유지 → 3GB GPU 에서도 측정 가능하고, 측정 대상 프로세스가 명확해짐.
- 모델 파일은 `hf://owner/repo/file.gguf` 로 지정하고 huggingface_hub 로 받는다 (HF 캐시 공유, 이어받기).
- thinking 제어: `--reasoning off|on`. Gemma 4 는 기본 thinking — `off` 시 요약 첫 토큰 0.3s, `on` 시 ~14s (M1 Pro).
- 메모리: `-lv 4` 로그의 memory breakdown 을 파싱해 필요 GPU/RAM 을 기록 (Ollama `/api/ps` 보다 정확, VRAM 판단 근거).
- 반복 측정 공정성: 요청에 `cache_prompt: false`.
- 서비스(백엔드) 단계에서도 같은 방식(llama-server + OpenAI 호환 API)을 쓰면 벤치 결과를 그대로 신뢰할 수 있음 → 백엔드 설계 시 우선 검토.
- Ollama 대비 장점: 최신 모델 지원이 빠름, 양자화·ctx·GPU 층 수를 직접 제어, Unlimited-OCR-2 같은 패치 빌드도 같은 경로로 사용.

### D3. 텍스트 추출은 "텍스트 레이어 우선, 없으면 OCR" (제안, 2026-11-27)
- 디지털 PDF 는 PyMuPDF 로 텍스트 레이어를 즉시·정확히 얻을 수 있다(샘플에서 CER 0). OCR 은 스캔본/이미지에만 적용하면 비용이 크게 준다.
- 벤치에서도 PDF 텍스트 레이어를 유사 정답(ground truth)으로 사용.

### D4. Gemma 4 는 Ollama 에서 기본으로 thinking 출력 → `think: false` (2026-11-27)
- 기본 상태에서 숨은 추론(약 2,000자)을 먼저 생성해 요약 첫 답변 토큰까지 ~15초(M1 Pro). `think: false` 시 ~2초.
- 키워드 커버리지·한국어 비율은 동일(샘플 기준) → 서비스에선 `think: false` 가 기본값 후보. `think: true` 는 Ollama 가 거부함(기본값을 쓰려면 생략).

### D5. 벤치 자원 측정 방식
- 측정 대상 = 백엔드 포트를 LISTEN 중인 프로세스 + 자식 프로세스(모델 러너). 이름 매칭은 LM Studio 등 다른 서버가 섞여 부정확했음.
- 실행 전 다른 Ollama 모델 언로드(`isolate`). Ollama `/api/ps` 의 메모리 값은 Gemma 4 에서 과소 보고 → RSS/VRAM 피크를 기준으로 함.

## 측정 결과 — llama.cpp (M1 Pro 16GB, llama.cpp build 12774, 합성 샘플)

| 태스크 | 모델 | 정확도 | 속도 | 필요 GPU 메모리 / RAM |
|---|---|---|---|---|
| OCR | Gemma 4 E2B UD-Q4_K_XL + mmproj F16 (think off) | CER 0.0% PNG / 0.35% PDF / 2.1% 스캔본 | 6.8~7.3 s/page | ~2,616MB (가중치 1,481 + KV 78 + 연산 284 + 비전 940) / 1,881MB |
| 임베딩 | bge-m3 Q8_0 | Recall@1 1.0 | 로딩 2.2s | 326MB / 312MB |
| 요약 | Gemma 4 E2B (think off) | 키워드 6/6 | 총 3.7s, 첫 토큰 0.3s | ~1,676MB / 1,881MB |
| 요약 | Gemma 4 E2B (thinking on) | 키워드 6/6 | 총 18.1s, 첫 토큰 14.6s (thinking 2,092자) | 동일 |

- Gemma 4 E2B 는 per-layer embedding(~1.8GB)을 **시스템 RAM** 쪽에 두므로, 파일 크기(3GB)보다 VRAM 요구가 작다
  → 텍스트 전용은 GTX 1060 3GB 에 들어갈 가능성 높음, 비전 포함(~2.6GB)은 빠듯. 실측 필요 (DEV_PLAN 1-4).
- 정확도 수치는 Ollama 측정과 동일 (같은 GGUF 가중치).

## 1차 측정 결과 — Ollama (M1 Pro 16GB, Ollama 0.40.16, 2회 평균, 합성 샘플)

| 태스크 | 모델 | 정확도 | 속도 | 서버 RSS 피크 |
|---|---|---|---|---|
| OCR | Gemma 4 E2B (vision, think off) | CER 0.0%(깨끗한 PNG) / 0.4%(PDF 2p) / 2.1%(스캔본) | 5.3~6.8 s/page | ~2.6 GB |
| 임베딩 | bge-m3 | Recall@1 1.0, MRR 1.0 (12질의/12문단) | 단건 20ms, 42 문서/s | ~1.3 GB |
| 요약 | Gemma 4 E2B (think off) | 키워드 6/6, 한국어 94% | 총 5.6s, 첫 토큰 2.3s | ~2.6 GB |
| 요약 | Gemma 4 E2B (thinking) | 키워드 6/6, 한국어 96% | 총 18.6s, 첫 토큰 14.8s | ~2.6 GB |
| 요약 | qwen3:1.7b (비교군) | 키워드 0.92, 한국어 94% | 총 3.9s | ~2.1 GB |

**해석 주의**: 합성 샘플은 쉬워서 정확도가 포화됨 → 실제 문서 테스트셋 필요(DEV_PLAN 1-5).
GTX 1060 3GB: Gemma(~2.6GB)와 bge-m3(~1.3GB)를 동시에 VRAM 에 올릴 수 없을 가능성이 큼 → 실측 필요(DEV_PLAN 1-4).
