# PDF Brief AI — PDF 요약 도구

PDF·이미지 문서를 올리면 **로컬 AI 모델**로 텍스트를 추출(스캔본은 OCR)하고, 핵심 키워드를 분류해 요약합니다.
요약 결과는 저장되어 문서명·키워드·유사 문서로 다시 찾을 수 있고, .txt/.pdf 로 내려받을 수 있습니다.

| 폴더 | 내용 |
|---|---|
| `frontend/` | 화면 (React + TypeScript + Vite, Axios) — http://localhost:3000 |
| `backend/` | API 서버 (Python FastAPI, SQLite) — http://localhost:8000 |
| `bench/` | 모델 선정용 테스트 도구 — 사용법은 [BENCH_GUIDE.md](BENCH_GUIDE.md) |
| `docs/` | 요구사항·설계 문서 (PRD, ARCHITECTURE, DEV_PLAN, 요구사항 정의서·화면 정의서 PDF) |

---

## 1. 설치 (처음 한 번)

| 필요한 것 | 설치 |
|---|---|
| **uv** (파이썬 실행 도구) | Mac: `curl -LsSf https://astral.sh/uv/install.sh \| sh` · Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **Node.js 20 이상** | https://nodejs.org (LTS) |
| **llama.cpp** (모델 실행 엔진) | Mac: `brew install llama.cpp` · Windows: [BENCH_GUIDE.md 1-3](BENCH_GUIDE.md#1-3-llamacpp-설치-모델-실행-엔진) |

```bash
git clone https://github.com/TheDaolDNC-Internship-7th/PDF_Summary_OCR.git
cd PDF_Summary_OCR

cd backend && uv sync && cd ..          # 백엔드 라이브러리
cd frontend && npm install && cd ..     # 프론트 라이브러리
```

### 모델 파일 받기 (약 6GB)

```bash
cd backend
uv run python -m app.models_cli status    # 모델별 준비 상태
uv run python -m app.models_cli pull      # 없는 모델 다운로드 (Hugging Face)
```

- 모델 목록은 `backend/config.yaml` 에 있습니다 (NFR-10: 코드 수정 없이 교체).
- **OCR 1순위 Unlimited-OCR-2 는 전용 빌드가 필요**합니다 → [BENCH_GUIDE.md 4-4](BENCH_GUIDE.md#4-4-패치-빌드가-필요한-모델-unlimited-ocr-2).
  빌드가 없으면 자동으로 다음 후보(Gemma 4 E2B 비전)를 씁니다.
- **GPU 가 없는 PC** (요구사항 NFR-03): `backend/config.yaml` 의 `ai.llamacpp.extra_args` 를 `["-ngl", "0"]` 으로 바꾸세요.

### ChatGPT 를 쓰려면 (선택)

`backend/.env.example` 을 `backend/.env` 로 복사하고 `OPENAI_API_KEY=` 에 키를 넣습니다. `.env` 는 git 에 올라가지 않습니다.
키가 없으면 화면의 ChatGPT 선택지가 비활성화됩니다.

---

## 2. 실행

터미널 두 개를 엽니다.

```bash
# 터미널 1 — 백엔드
cd backend
uv run uvicorn app.main:app --port 8000

# 터미널 2 — 프론트
cd frontend
npm run dev
```

브라우저에서 **http://localhost:3000** 을 엽니다. 끝낼 때는 각 터미널에서 `Ctrl + C` (백엔드가 띄운 모델도 함께 종료).

> 처음 요약할 때는 모델을 메모리에 올리느라 수십 초가 더 걸립니다. 스캔 문서의 OCR 은 페이지당 수십 초가 걸릴 수 있습니다.

### 모델 없이 화면만 확인 (가짜 AI 모드)

```bash
cd backend
PDFBRIEF_FAKE_AI=1 uv run uvicorn app.main:app --port 8000          # Mac/Linux
$env:PDFBRIEF_FAKE_AI="1"; uv run uvicorn app.main:app --port 8000   # Windows PowerShell
```

화면 상단에 '가짜 AI 모드' 표시가 나오고, 요약은 원문 문장을 잘라 만든 가짜 결과입니다.

---

## 3. 화면 (화면 정의서 SCR-01 ~ 05)

| 화면 | 기능 |
|---|---|
| 요약하기 (SCR-01) | 파일 선택 버튼 또는 드래그 앤 드롭 · 로컬 모델 / ChatGPT 선택 · PDF 미리보기(썸네일) |
| 처리 중 (SCR-02) | 업로드 → 텍스트 추출(스캔본은 OCR) → 요약 단계와 경과 시간, 실패 시 실패한 단계부터 다시 시도 |
| 요약 결과 (SCR-03) | 개요 · 핵심 내용 · 결론, .txt/.pdf 다운로드 |
| 키워드 (SCR-04) | 분류별 색 칩, 원문·요약문 하이라이트, 칩으로 필터, 요약문 번호 → 원문 위치로 이동 |
| 문서 목록 (SCR-05) | 문서명·키워드 검색, 유사 문서 검색(임베딩), 저장된 결과 다시 열기 |

## 4. API (요구사항 정의서 IF-01 ~ 06)

백엔드 실행 중 http://localhost:8000/docs 에서 직접 호출해 볼 수 있습니다.

| ID | 메서드 · 경로 | 설명 |
|---|---|---|
| IF-01 | `POST /api/documents` | 업로드 + 텍스트/OCR 추출 (file: multipart) |
| IF-02 | `POST /api/documents/{id}/summary` | 키워드 분류 + 요약 (`{"llm": "local" \| "openai"}`, `ollama` 는 `local` 과 같음) |
| IF-03 | `GET /api/documents?q=&page=` | 문서 목록·검색 (10건 단위) |
| IF-04 | `GET /api/documents/{id}` | 문서 상세 (원문·요약·키워드) |
| IF-05 | `GET /api/documents/{id}/download?format=txt\|pdf` | 요약 파일 다운로드 |
| IF-06 | `GET /api/search/similar?q=` 또는 `?document_id=` | 유사 문서 검색 |
| — | `GET /api/config` · `GET /api/documents/{id}/file` · `POST /api/search/reindex` | 화면 설정·모델 상태 / 원본 파일 / 유사 검색 색인 재생성 |

오류 응답은 `{"error": {"code", "msg_id", "message", "detail"}}` 형식이며, `msg_id` 는 화면 정의서의 MSG-01 ~ 05 입니다.

## 5. 테스트

```bash
cd backend && uv run pytest          # API 전 구간 (가짜 AI, 모델 불필요)
cd frontend && npm test              # 키워드 하이라이트·파일 검사 단위 테스트
cd frontend && npm run e2e           # 화면 흐름 스모크 테스트 — 백엔드(가짜 AI)와 npm run dev 를 먼저 띄운 뒤, 설치된 Chrome 사용
```

## 6. 저장 위치 · 로그

- 데이터: `backend/data/` (SQLite `pdfbrief.db` + 업로드 원본) — git 미포함
- 로그: `backend/logs/app.log` (요청·오류·AI 호출 시간, NFR-08) · 모델 서버 로그: `bench/.logs/`
- 모델 파일: Hugging Face 캐시 (`~/.cache/huggingface/hub`, bench 와 공유)

## 7. 문제 해결

| 증상 | 해결 |
|---|---|
| 화면에 "서버에 연결할 수 없습니다" | 백엔드(터미널 1)가 켜져 있는지 확인 |
| "요약에 실패했습니다" | `backend/logs/app.log` 마지막 줄 확인. 모델 미설치면 `uv run python -m app.models_cli status` |
| 첫 요약이 매우 느림 / 시간 초과 | 모델 로딩 시간. `backend/config.yaml` 의 `ai.timeout_s` 를 늘리거나, `ai.llamacpp.max_loaded` 를 2~3 으로 올려 모델 전환을 줄이기 (RAM 16GB 이상) |
| 메모리 부족으로 모델이 안 뜸 | 더 작은 양자화 모델로 교체 (BENCH_GUIDE.md 4장) 또는 `ai.llamacpp.ctx` 를 4096 으로 |
