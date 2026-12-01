# ojh-sub 통합 + HTTPS 설정 (v0.14)

## 체크리스트
- [x] 팀 회의 결정 반영: dev_lsh 를 바탕으로 ojh-sub(`dee47b1`, 오지훈) 기능을 합침 (git 인덱스는 건드리지 않음 — `git archive` 로 파일만 꺼냄)
- [x] 평가 데이터: `bench/samples_real` 9종 + 기대값, `model_bench/layout_bench.py`, `backend/tests/test_layout_bench.py` (실제 모델, 켤 때만)
- [x] 그래프 값 검사 `chart_values` 추가 (census: 60.4%·54.4%·69.1%·64.5%·92.9%·7.1%) — 기존 기대값은 제목·대표 수치 위주라 그림 읽기 성능이 안 보였음
- [x] 진행 스트리밍: IF-01 `?stream=1` NDJSON, 화면 진행 문구·막대 (쪽 n/N, 그림 n/N)
- [x] 블록 저장·표시: `pages.blocks` JSONB, 원문 블록 뱃지·마크다운 표·'그림 판독', 미리보기 블록 겹쳐 보기
- [x] 텍스트 경로 구조: 제목·본문·표·읽기 순서 (`routing.blocks_from_lines` 로 분리 → 우리 띄어쓰기 복원 줄 사용)
- [x] 선으로 그린 표 → 마크다운 표 (병합 칸 열 합치기, 글자 손실 시 원문 유지)
- [x] 그림 읽기 Surya 2.5, 조각마다 1회 (3회 투표·띠 분할·덩어리 검출·LM 표 복원 제외)
- [x] PyMuPDF 구조 분석(D14)·블록 밖 잉크 검사 유지
- [x] HTTPS: 환경변수 on/off, 인증서 경로, config.yaml `server` 항목(환경변수 우선), 없으면 시작 거부, `python -m app` 실행기
- [x] HTTPS 프론트 연동: vite 프록시 `secure` 설정 (`API_INSECURE`), `NODE_EXTRA_CA_CERTS` 문서화
- [x] `.gitignore` 인증서 규칙, `backend/.env.example` 주석, README mkcert 절차·브라우저 경고 이유
- [x] 테스트: backend 111 (+9 건너뜀: 실제 모델 벤치), bench 23, frontend 19 + tsc, 화면 스모크 52 (HTTPS·http 백엔드 각각)
- [x] 문서: DEVLOG v0.14, DEV_PLAN 2-15~2-17, ARCHITECTURE D17·D18·기술 스펙·ERD 표, PRD, README, BENCH_GUIDE 5-1, CLAUDE.md

## 요약

### 1. 통합 — 무엇을 어디서 가져왔나
| 기능 | 출처 | 통합 방식 |
|---|---|---|
| 실문서 벤치 | ojh-sub 그대로 | 게이트 테스트는 `PDFBRIEF_LAYOUT_BENCH=1` 일 때만 (원래는 모델 파일이 있으면 자동 실행 → 평소 pytest 가 모델을 띄울 수 있었음). 모델 준비 판단은 config.yaml 기준으로 |
| 진행 스트리밍 | ojh-sub | 우리 `image_ocr` 폼 값 유지. 단계는 `convert/text/ocr/figures` — 그림 읽기는 모든 쪽 뒤에 한꺼번에 하므로 '그림 n/N' 으로 표시 |
| 블록·표 표시 | ojh-sub | 우리 KeywordView(칩 접기·반응형)·PdfPreview(lazy 썸네일) 위에 블록 렌더·겹쳐 보기만 옮김 |
| 텍스트 경로 구조 | ojh-sub `fast_blocks` | 묶는 규칙만 `blocks_from_lines` 로 분리해 공용. 줄 글자는 우리 글자 간격 기반 띄어쓰기 복원 (rhwp PDF) |
| Surya 파서 | ojh-sub 그대로 | OCR 의 HTML 표에도 재사용 (`mark_missing=False` — 병합 칸에 '?' 를 넣지 않게) |
| 쪽 판단 | dev_lsh 유지 | 20자 기준·빈 쪽·깨진 텍스트·그림 영역 선택. ojh-sub 의 '100자·이미지 25%' 는 bench 에만 |

### 2. 그림 읽기 흐름 (1회 판독)
OCR(Unlimited) 블록 중 내용이 빈 큰 블록 / '그림 속 글자도 읽기' 영역 / 블록 밖 잉크가 많은 쪽 전체 → 잘라서(300dpi, 여백 2%) 대기열 →
모든 쪽 처리 후 Surya 로 하나씩 1회 → `<|Table|>` 등은 쪽 좌표 블록으로, `<table>` 은 마크다운 표 → 빈 블록 자리에 끼워 넣음 → 쪽 텍스트 재구성.
Surya 가 아닌 모델(예: 설정을 Gemma 로 되돌림)의 답도 처리한다 (글 한 덩어리, '없음'·거절 문장 제외).

### 3. 표 (텍스트 레이어)
ojh-sub v1 은 표 영역 줄을 한 줄로 이어 붙였다("구분 값 인구 10"). 팀이 '표 표시' 를 가져오기로 해서, PyMuPDF `find_tables` 칸마다 띄어쓰기 복원 줄을 넣어 마크다운으로 바꿨다.
실문서(arch_10p.pdf)에서 병합 칸 때문에 머리글은 홀수 열, 본문은 짝수 열로 어긋나는 현상 → 어느 행에서도 동시에 차지 않는 이웃 열을 합쳐 해결.
칸 나누기로 글자를 20% 이상 잃으면 표로 바꾸지 않는다 (원문 보존 우선).

### 4. HTTPS
- 끄면(기본) 변화 없음 — `uvicorn app.main:app` 실행도 그대로, 화면 스모크 52/52.
- 켜면 `python -m app` 이 uvicorn 에 인증서를 넘긴다. 실수로 `uvicorn` 직접 실행하면 조용히 http 로 뜨는 대신 시작을 거부한다.
- 실제 확인 (자체서명 인증서, scratchpad, 확인 후 삭제):
  - 인증서 파일 없음 → `시작 중단: HTTPS 인증서(PEM) 파일이 없습니다 …`, exit 1
  - `uvicorn` 직접 + `HTTPS_ENABLED=1` → `시작 중단: … python -m app 으로 실행하세요`, `Application startup failed`
  - HTTPS 백엔드: `https://localhost:8010/api/health` 200, 같은 포트 http 접속은 실패
  - 프록시: CA 미지정 502 / `NODE_EXTRA_CA_CERTS` 200 / `API_INSECURE=1` 200 → 화면 스모크 52/52

## 남은 이슈 / 사용자 확인 필요
- **실제 모델 실측 (Claude 는 실행 안 함)**: `cd backend && PDFBRIEF_LAYOUT_BENCH=1 PDFBRIEF_LAYOUT_FULL=1 uv run pytest tests/test_layout_bench.py -s`
  → `bench/samples_real/BASELINE.md` 갱신. 특히 census `chart:*` 6항목(그래프 값)과 시간
- Surya 모델 받기: `uv run python -m app.models_cli pull` (약 800MB). `--special` 이 필요한 일반 llama-server 로 동작 (ojh-sub 확인)
- Surya 가중치 라이선스 (수정 OpenRAIL-M, 500만 달러 기준) — 관공서 배포 전 팀 확인
- 산출물 반영 필요: ERD(260) `pages.blocks JSONB`, 운영자 매뉴얼(530) 실행 명령 `python -m app`·HTTPS 절차·Surya 모델
- Unlimited 양자화 Q6_K 유지 — ojh-sub 의 Q4_K 는 벤치 결과를 보고 결정
- 화면 블록 겹쳐 보기는 기본 켬 (ojh-sub 와 같음). 사용자 반응에 따라 기본값 조정 가능

## 추가: 사용자 실측 결과와 후속 수정 (2026-12-01)
- 실문서 벤치 9종 전체 2분 5초, 7종 통과 (95/98 항목). 자세한 표: `bench/samples_real/BASELINE.md`
  - census_infographic 54.5s (ojh-sub 74~247s), 그래프 값 `chart:*` 6/6 — Surya 1회 판독으로 그래프 값을 모두 읽음
  - arch_10p 2.4s (ojh-sub 71.6s) — 텍스트 경로 + 마크다운 표
- [x] census `blocks:image>=8` (7) — 원인: 그림 블록을 Surya 결과 블록으로 **바꿔 끼워** 그림 블록 수가 줄어듦 (그림 10개를 찾고 읽었는데도).
  수정: 그림 블록은 남겨 그 안에서 읽은 글을 담고(`rescued`), Surya 표는 바로 뒤에 표 블록으로 (ojh-sub 와 같은 모양, 화면에서도 '그림' 아래 내용이 보임). 쪽 전체 다시 읽기만 Surya 블록 그대로.
  재측정 필요.
- [x] bar_chart `tables>=2` (1) — 사용자 결정: 표 기대값 2→1 (`expected/bar_chart.json` 에 이유 note). — 수치 10개는 모두 통과. 차트 3개 중 1개만 표 형태로 나오고 나머지는 글. 기대값 2 는 ojh-sub 의 LM 표 복원 기준이라,
  1회 판독에서 기대값을 1 로 낮출지 / 그대로 두고 '알려진 차이'로 남길지 사용자 결정 대기. (Surya 원본 출력은 저장하지 않아 어떤 형태로 왔는지는 미확인)
- 시간 조정 후보 (데이터 확인 후): census 의 쪽 전체 다시 읽기 18.5s(블록 밖 잉크 35%), 빈 그림 10개 중 8개만 읽음(`max_per_page: 8`)

- [x] 재측정 (사용자): census_infographic 21/21 (55.0s), bar_chart 16/16 (14.3s) → **실문서 벤치 9종 전체 통과**
