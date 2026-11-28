# ARCHITECTURE.md

## 기술 스펙 (프로젝트 전체)

| 영역 | 스펙 | 상태 |
|---|---|---|
| 프론트엔드 | React 19 + TypeScript + Vite, Axios, pdf.js(미리보기) — `frontend/`, 포트 3000 | 구현 (가짜 AI 로 화면 검증) |
| 백엔드 | Python ≥3.10, FastAPI + uvicorn, uv — `backend/`, 포트 8000 | 구현 (가짜 AI 로 API 검증) |
| DB | SQLite (`backend/data/pdfbrief.db`) — 단일 사용자 로컬 실행 | D8 |
| 텍스트 추출 | PyMuPDF 텍스트 레이어 우선 → 글자 없는 페이지만 OCR | D3 |
| 모델 서빙 | **llama.cpp `llama-server`** (백엔드가 자동 기동/종료), GGUF. ChatGPT 는 OpenAI API(선택) | D6, D7 |
| OCR 모델 | 1순위 Unlimited-OCR-2 Q6_K (패치 llama.cpp b11913) → 없으면 Gemma 4 E2B 비전 | 후보 (최종 선정 전) |
| 임베딩 모델 | bge-m3 Q8_0 (1024차원) — **유사 문서 검색(FR-14)** 용 | 후보 |
| 요약 LLM | Gemma 4 E2B-it UD-Q4_K_XL (thinking 끔) / ChatGPT gpt-4o-mini(선택) | 후보 |
| 모델 벤치 | `bench/` — uv, pytest, Streamlit, plotly, PyMuPDF, huggingface_hub | 구현 완료 (`BENCH_GUIDE.md`) |
| 실행 환경 | 요구사항 NFR-03: **Windows 10, GPU 없음(CPU), RAM 16GB**. 개발: M1 Pro 16GB, GTX 1060 3GB | CPU 전용은 `extra_args: ["-ngl","0"]` |
| 브라우저 | 최신 Chrome (데스크톱) | NFR-04 |

## 저장소 구조

```
README.md (설치·실행), BENCH_GUIDE.md (모델 벤치 가이드), CLAUDE.md
docs/        PRD · DEV_PLAN · DEVLOG · ARCHITECTURE · references/(과제 가이드, 요구사항 정의서, 화면 정의서)
report/      작업 보고서
frontend/    React 화면 (SCR-01~05)
backend/     FastAPI (IF-01~06) — config.yaml(모델·제한값), app/{routers,services}, tests/
bench/       모델 선정용 단위 테스트·벤치마크 (backend 가 model_bench 모듈을 재사용)
```

## 시스템 구성

```
브라우저(React, :3000) ──Axios /api──▶ Vite 프록시 ──▶ FastAPI(:8000)
                                                      ├─ services/extract   PyMuPDF 텍스트 레이어 / OCR
                                                      ├─ services/summarize 키워드·요약 (긴 문서는 분할→병합)
                                                      ├─ services/search    청크 임베딩 · 유사 문서
                                                      ├─ services/export    .txt / .pdf(한글 폰트)
                                                      ├─ services/ai        LocalAI ─▶ model_bench.llamacpp ─▶ llama-server (OCR·LLM·임베딩, 동시 max_loaded 개)
                                                      │                     └─ ChatGPT(OpenAI API, 선택) / FakeAI(개발·테스트)
                                                      └─ db (SQLite)
```

### 처리 흐름 (화면 정의서 2장)
1. 화면이 파일을 고르면 즉시 형식·크기 검사, pdf.js 로 미리보기 + 스캔 페이지 여부 판별(처리 단계 문구용)
2. IF-01: 확장자 + 파일 서명 검증 → 페이지별 텍스트 레이어 추출, 글자 < 20자 페이지만 OCR → DB 저장
3. IF-02: 원문 ≤ 6,000자면 한 번에, 넘으면 조각별 메모(map) → 메모 합쳐 최종 JSON(reduce). 키워드 페이지는 백엔드가 원문에서 직접 찾음
4. IF-02 응답 후 백그라운드에서 청크 임베딩 저장 (유사 문서 검색용, 실패해도 요약에 영향 없음)
5. 화면은 IF-04 로 원문·요약·키워드를 받아 SCR-03/04 표시

### DB (ERD — FR-12)
| 테이블 | 키 | 주요 컬럼 |
|---|---|---|
| documents | id | file_name, stored_path, file_size, file_type(pdf/image), page_count, ocr_used, ocr_model, extract_s, created_at |
| pages | (document_id, page_no) | text, source(text_layer/ocr) |
| summaries | document_id | overview, key_points(JSON), conclusion, llm(local/openai), llm_model, elapsed_s, created_at |
| keywords | (document_id, idx) | word, category, pages(JSON) |
| chunks | (document_id, idx) | page_no, text, model, vector(float32 BLOB) |

documents 1─N pages · 1─1 summaries(다시 요약하면 덮어씀) · 1─N keywords · 1─N chunks. 삭제는 CASCADE.

## 설계 결정

### D1. 모델 벤치를 `bench/` 독립 프로젝트로 분리 (2026-11-27)
- 앱(backend/frontend)과 의존성·수명주기가 달라 분리. 백엔드 착수 시 `model_bench.backends` 어댑터는 재사용 후보.

### D2. 모델 백엔드 복수 지원 (2026-11-27, D6 으로 기본값 변경)
- 가이드는 Ollama API 지정. 하지만 **Unlimited-OCR-2 GGUF 는 Ollama·메인라인 llama.cpp 에서 로드 불가**
  (llama.cpp b11913 + 커뮤니티 패치 필요, `AtomicChat/Unlimited-OCR-2-GGUF` 모델카드).
- 따라서 llama.cpp `llama-server`(OpenAI 호환) 경로가 필요하다 → D6 에서 기본 엔진으로 채택. Unlimited-OCR-2 는 모델별 `server` 로 패치 빌드 바이너리를 지정.
- 패치 버전 고정: 모델카드가 정확도를 측정한 원본 패치(sha256 `dcdac02e…`, 패치 저장소 rev `e9f7f4388b`). 2026-11-01 갱신본(`f2c337…`)은
  Vulkan 최적화(`tools/mtmd/models/deepseekocr.cpp`)만 추가됨 — Vulkan 빌드가 필요할 때만 사용. 빌드 스크립트가 해시를 검증.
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

### D7. 백엔드는 bench 의 `model_bench` 모듈을 재사용 (2026-11-28)
- `backend/pyproject.toml` 에서 `../bench` 를 editable path 의존성으로 사용. llama-server 자동 기동·메모리 파싱·HF 다운로드 등
  벤치에서 검증한 코드를 그대로 쓰고, 모델 항목 형식도 `bench.yaml` 과 같아 후보를 그대로 옮길 수 있다.
- `model_bench.llamacpp.configure()` 로 bench.yaml 대신 backend `config.yaml` 의 llama.cpp 설정을 주입, `Client(timeout=)` 으로 AI 제한 시간(NFR-02) 적용.
- 대가: 백엔드 설치 시 bench 의 의존성(streamlit 등)도 함께 설치됨. 필요해지면 공통 부분을 별도 패키지로 분리.
- 모델 호출은 lock 으로 한 번에 하나 (`-np 1`, 메모리 절약). `max_loaded` 개까지 서버를 유지(기본 1 → OCR·LLM·임베딩 전환 시 재로딩).

### D8. 저장소는 SQLite, 유사 검색은 numpy 코사인 (2026-11-28)
- 요구사항이 단일 사용자 로컬 실행·인증 없음이라 별도 DB 서버 불필요. 임베딩은 BLOB 으로 저장하고 검색 시 전부 읽어 행렬곱 — 문서 수천 건까지 충분.
- 질의 검색 = 질의 벡터와 각 문서 청크의 최대 유사도, 문서 기준 검색 = 그 문서 청크 평균 벡터 (자기 자신 제외).

### D9. API 는 요구사항 정의서대로 동기 호출, 진행 단계는 화면이 판단 (2026-11-28)
- IF-01 은 추출까지 끝내고 응답(document_id, ocr_used), IF-02 는 요약까지 끝내고 응답 — 정의서 형식 유지.
- 처리 단계 표시: 업로드 진행률(Axios onUploadProgress) 100% → '텍스트 추출 중', 화면이 pdf.js 로 미리 본 결과
  텍스트가 없는 페이지가 있으면 'OCR 인식 중'. IF-01 응답 후 '요약 중'.
- 다시 시도: 업로드가 끝났으면 IF-02 만 재호출 (요약하기 버튼도 동일 — 모델을 바꿔 재시도 가능).

### D10. LLM 출력은 JSON 스키마로 강제, 키워드 위치는 백엔드가 계산 (2026-11-28)
- `response_format: json_schema` (llama-server 문법 제약 / OpenAI structured output). 깨지면 1회 재요청 후 MSG-04.
- 소형 모델은 페이지 번호를 틀리기 쉬워, 키워드의 원문 페이지는 원문 텍스트에서 공백·대소문자 무시로 직접 찾는다 (FR-05).
- OCR 출력의 레이아웃 태그(`<BLOCK>종류[좌표]<FORK>` 등)는 추출 단계에서 제거하고 줄바꿈은 유지.

### D11. 가짜 AI 모드 (2026-11-28)
- `ai.mode: fake` 또는 `PDFBRIEF_FAKE_AI=1`: 모델 없이 결정적 응답(원문 문장·빈출 단어 기반). 화면/API 개발, 자동 테스트,
  모델이 없는 팀원의 화면 확인용. 화면 상단에 '가짜 AI 모드' 표시.

## 측정 결과 — llama.cpp (M1 Pro 16GB, llama.cpp build 12774, 합성 샘플)

| 태스크 | 모델 | 정확도 | 속도 | 필요 GPU 메모리 / RAM |
|---|---|---|---|---|
| OCR | Gemma 4 E2B UD-Q4_K_XL + mmproj F16 (think off) | CER 0.0% PNG / 0.35% PDF / 2.1% 스캔본 | 6.8~7.3 s/page | ~2,616MB (가중치 1,481 + KV 78 + 연산 284 + 비전 940) / 1,881MB |
| 임베딩 | bge-m3 Q8_0 | Recall@1 1.0 | 로딩 2.2s | 326MB / 312MB |
| 요약 | Gemma 4 E2B (think off) | 키워드 6/6 | 총 3.7s, 첫 토큰 0.3s | ~1,676MB / 1,881MB |
| 요약 | Gemma 4 E2B (thinking on) | 키워드 6/6 | 총 18.1s, 첫 토큰 14.6s (thinking 2,092자) | 동일 |

| OCR | **Unlimited-OCR-2 AD-Q6_K** + mmproj F16 (패치 build 11913) | **CER 0% (PDF/PNG/스캔본 모두)** | 9.3~11 s/page, 스캔본 16~18 s/page | ~3,885MB (가중치 2,443 + KV 528 + 연산 126 + 비전 787) / 203MB |
| OCR | Unlimited-OCR-2 AD-Q4_K, ctx 4096, 비전 모듈 CPU (3GB용) | CER 0% | 14~30 s/page (동시 실행 간섭 — 재측정 필요) | **~2,105MB** / 982MB |

- Unlimited-OCR-2 는 출력에 레이아웃(`<BLOCK>종류[좌표]<FORK>`)을 포함 → 서비스에서 '추출 텍스트 보여주기'에 쓰려면 태그 제거 필요(벤치의 `normalize_ocr` 참고). 좌표는 원본↔텍스트 하이라이트에 활용 가능.
- Q6_K 기본 설정은 GTX 1060 3GB 초과. 3GB용 설정(Q4_K + ctx 4096 + `--no-mmproj-offload`)은 GPU ~2.1GB 로 들어감 — 비전 인코딩이 CPU 라 느려짐.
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
