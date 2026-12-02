# 2026-12-02 · 유사 검색 색인 실패가 화면에 드러나지 않는 현상 — 분석 + 수정 (v0.26 예정)

## 체크리스트
- [x] 색인 흐름 추적: `routers/documents.py` → `search.index_safely` → `index_document` → `ai.embed` → `model_bench` llama-server `/v1/embeddings`
- [x] 실제 실패 로그 확인 (`backend/logs/app.log`)
- [x] 운영 DB 영향 범위 확인 (읽기 전용 조회, 데이터 변경 없음)
- [x] 화면에 드러나지 않는 경로 확인 (요약 응답·목록·유사 검색 응답·프론트)
- [x] 수정 방향 정리 (구현은 사용자 결정 후)

## 1. 실패 원인 — 청크가 임베딩 서버의 한 번 처리 한도(512토큰)를 넘음
- 청크는 **글자 수** 기준 800자 (`search.chunk_chars: 800`, `chunk_pages`)인데, 임베딩 서버의 한도는 **토큰 수** 기준이다.
- 임베딩 서버(llama-server, `--embeddings`)는 실행 옵션에 `-ub`(physical batch)를 주지 않아 기본값 **512토큰**.
  bge-m3 같은 인코더 임베딩 모델은 입력 하나를 한 번에 처리해야 해서 **입력 하나가 512토큰을 넘으면 거절**(HTTP 500)한다.
  bge-m3 자체는 8,192토큰까지 받는 모델이라 모델 한계가 아니라 **서버 설정 한계**다.
- 한국어·숫자·표(마크다운 `|`)가 섞이면 800자가 512토큰을 쉽게 넘는다 — 실측 515~798토큰.
- 로그 (7건, 모두 같은 오류):
  `input (565 tokens) is too large to process. increase the physical batch size (current batch size: 512)`

| 문서 | 넘친 청크 | 파일 |
|---|---|---|
| 4 | 616 토큰 | 증권사리포트pdf.pdf (50쪽) |
| 8, 9 | 565 | 2025 인구주택총조사 … 보도자료.hwpx (50쪽) |
| 10, 14 | 565, 798 | 같은 보도자료 (77쪽) |
| 12 | 565 | a63f28a2…-페이지-1.pdf (10쪽) |
| 32 | 515 | 100. PDF Brief AI 미니프로젝트 WBS.xlsx (10쪽) |

## 2. 한 청크만 넘쳐도 문서 전체가 빠짐
- `index_document` 는 청크 16개씩 보내고, 한 묶음이라도 실패하면 예외 → **그 문서의 청크를 하나도 저장하지 않음** (전부 아니면 전무).
- 같은 문서를 다시 요약해도 같은 청크라 **매번 같은 이유로 실패** (자동 복구 없음).
- **운영 DB 현황: 요약된 문서 37건 중 7건(19%)이 유사 검색에서 아예 빠져 있음** (위 표의 문서 전부). 표·수치가 많은 긴 문서일수록 걸리기 쉬움.

## 3. 화면에 드러나지 않는 이유
| 경로 | 지금 동작 |
|---|---|
| 요약(IF-02) | 색인은 응답 **뒤에** 백그라운드(`BackgroundTasks`)로 실행 → 사용자는 이미 '요약이 완료되었습니다' 를 봄 |
| 색인 실패 | `index_safely` 가 예외를 삼키고 `log.warning` 한 줄만 남김. DB·API 어디에도 상태가 없음 |
| 유사 검색(IF-06) | `indexed_documents` 는 색인된 문서 수만 줌. 화면은 **0건일 때만** 안내 → 일부가 빠진 건 알 수 없음, 결과에 그냥 안 나옴 |
| 문서 목록(IF-03)·상세(IF-04) | 색인 여부 필드 없음 |
| 다시 색인 | `POST /api/search/reindex` 가 있지만 화면에 버튼이 없고, **첫 실패에서 예외로 중단**(나머지 문서도 안 함). 같은 원인이라 다시 해도 실패 |
| (부수) 기준 문서 유사 검색 `?document_id=` | 색인 전이면 그 자리에서 색인 → 실패하면 AIFailed → 화면에는 MSG-04 '**요약에** 실패했습니다' 로 잘못 안내 (지금 화면은 이 경로를 쓰지 않음) |

## 4. 수정 방향 (추천 순)
1. **원인 제거 — 임베딩 서버 한도 올리기** (설정만): `ai.embedding` 에 `args: ["-ub", "2048", "-b", "2048"]` 같은 실행 옵션.
   bge-m3 는 8,192토큰까지 되므로 800자 청크(최대 ~800토큰)는 넉넉히 들어감. 메모리가 조금 늘어나므로 **모델을 띄워 메모리·속도 확인은 사용자 측정** 필요.
2. **안전망 — 넘치면 쪼개서 다시** (코드): 임베딩이 '너무 크다' 로 실패하면 그 청크를 반으로 나눠 다시 보냄(재귀). 묶음 실패 시 청크 하나씩 재시도해 **문서 전체가 빠지지 않게**.
   (대안: 글자 수 대신 토큰 수로 청크 나누기 — llama-server `/tokenize` 호출이 추가로 필요)
3. **드러내기 — 색인 상태 저장·표시** (코드+DB):
   - 문서별 색인 상태 저장 (예: `documents.index_status` = ok / failed / pending, `index_error`)
   - 목록에 '유사 검색 제외' 표시(마우스를 올리면 이유), 유사 검색 결과에 "요약된 37건 중 30건만 검색 대상 — 7건 색인 실패" 안내
   - '다시 색인' 버튼: `reindex` 를 문서별·실패해도 다음 문서 계속으로 바꿔 연결
4. (부수) 색인 실패를 MSG-04(요약 실패)가 아닌 별도 문구로.

1번만 해도 지금 빠진 7건은 `reindex` 한 번으로 복구될 가능성이 높고, 2·3번은 같은 일이 다시 생겼을 때 조용히 빠지지 않게 하는 장치.

---

## 5. 수정 (사용자 요청 '다 진행', v0.26)
- [x] 1번 원인 제거: `backend/config.yaml` `ai.embedding.args: ["-ub", "2048", "-b", "2048"]`
  - 실행 명령에 `--embeddings -ub 2048 -b 2048` 이 붙는 것만 확인 (명령 조립, 모델은 띄우지 않음). **메모리·속도는 사용자 측정**
- [x] 2번 안전망 `services/search.py`: `_embed_chunks` — 묶음 실패 → 하나씩, '너무 길다' → `_halves` 로 반씩 재귀(최소 40자, 깊이 8).
  AIUnavailable·AITimeout·응답 개수/차원 오류는 즉시 실패
- [x] 3번 드러내기
  - DB `documents.index_status/index_error/indexed_at`, `db.set_index_status`·`index_counts`, 목록 쿼리에 화면용 상태(ok/failed/pending/missing)
  - `index_and_record`(상태 기록 + `IndexFailed`), `index_safely` 는 기록 후 조용히, `reindex`(문서별·전체, 실패해도 계속)
  - API: IF-03 `index_status`·`index_error`, IF-06 `summarized_documents`·`failed_documents`, `POST /api/search/reindex?document_id=` → `ReindexResponse`
  - 화면: 목록 '유사 검색 제외'·'색인 없음'·'색인 중' 배지 + '다시 색인', 유사 검색 아래 "요약된 문서 N건 중 M건만 …" 안내
- [x] 4번: 기준 문서 유사 검색의 색인 실패 → `INDEX_FAILED` (요약 실패 MSG-04 와 분리)

### 검증
- backend pytest **179 passed** (+13 `tests/test_index_status.py`: 나누기·하나씩·재시도 안 하는 오류·이유 문구,
  실패 표시→다시 색인 복구, 예전 실패=missing→전체 다시 색인, 전체 다시 색인이 실패해도 계속, 기준 문서 유사 검색 오류 코드, 없는 문서 404)
- frontend `npm test` 30 (+3 안내 문구), `npx tsc -b` 통과
- 새 e2e `frontend/e2e/index-status.mjs` (API 모킹) PASS — 배지·툴팁, 다시 색인(그 문서만, 행이 열리지 않음, 배지 사라짐), 37건 중 30건 안내. 화면 캡처 확인
- `block-navigation.mjs` PASS. `smoke.mjs`·`missing-file.mjs` 는 v0.24 화면 변경 후부터의 기존 실패 (이번 변경과 무관)

### 사용자 확인 필요
1. 백엔드 재시작 → 스키마(색인 상태 열)와 임베딩 서버 옵션 반영
2. 임베딩 모델 메모리·속도 확인 (`-ub 2048`)
3. 문서 목록에서 빠진 7건이 '색인 없음' 으로 보이는지 → '다시 색인' (또는 `curl -X POST localhost:8000/api/search/reindex`)
