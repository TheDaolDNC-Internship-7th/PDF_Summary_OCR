# 2026-12-02 · 요약 결과 방식별 보관·조회 + 결과별 삭제 (v0.22 예정)

## 체크리스트
- [x] DB (`backend/schema.sql`): `summaries` PK `(document_id, mode)`, `keywords.mode` + PK `(document_id, mode, idx)`
- [x] 이전 DB 자동 변환 (DO 블록, summaries PK 가 `(document_id)` 일 때만): 기존 키워드 mode = 그 문서 요약의 mode
- [x] `db.py`: `save_summary`(같은 방식만 교체), `get_summary(mode)`, `summary_modes`, `get_keywords(mode)`, `keywords_for`(최근 결과),
      `keywords_for_results`, `list_documents`(행 = 결과), `delete_result`
- [x] API: IF-03 행 = 결과(`mode`·`summarized_at`·`result_count`), IF-04 `?mode=`·`modes`, IF-05 `?mode=`, `DELETE /api/documents/{id}?mode=`
- [x] 파일 정리: 마지막 결과 삭제 시 업로드 원본 + HWP/Office 변환 PDF 삭제 (업로드 폴더 밖 경로는 건드리지 않음)
- [x] 화면: 목록 '요약 방식' 열·결과별 '삭제' 버튼·확인 창, 저장된 방식으로 라디오 전환 시 다시 요약 없이 결과 전환, '저장된 결과' 안내, 다운로드는 보고 있는 방식
- [x] 테스트: `tests/test_results.py` 12개, `test_api.test_section_summary_mode` 갱신, `src/messages.test.ts` 3개, 스모크 +8
- [x] 문서: DEVLOG v0.22, DEV_PLAN 3-14, ARCHITECTURE D22·ERD 표, PRD, README

## 요약
- **왜**: 문서당 요약 1건 구조라 기본 ↔ 구간별로 다시 요약하면 이전 결과·키워드가 덮어써짐. 히스토리에서 지울 방법도 없어 업로드 파일이 쌓임.
- **보관**: 결과 = (문서, 방식). 같은 방식으로 다시 요약할 때만 그 방식을 교체. 원문(pages)·임베딩(chunks)은 문서 단위라 공유.
- **조회**: 목록은 결과마다 한 행 (최근 결과 순). 결과 화면에서 라디오를 저장된 방식으로 바꾸면 그 결과를 불러오고, 저장 안 된 방식이면 요약하기가 켜짐.
- **삭제** (사용자 질문 "DB 데이터도 삭제하는 게 낫겠지?"에 대한 결정)
  - 결과 하나만 지우면 그 요약·키워드만 삭제 (다른 방식 결과가 남아 있으면 원문·파일은 필요하므로 유지)
  - **문서의 마지막 결과를 지우면 문서 전체 삭제**: DB 의 원문·키워드·임베딩(CASCADE) + 디스크의 업로드 원본·변환 PDF → 용량 회수
  - 요약 전 문서(목록의 '요약 전' 행)는 문서 전체 삭제
  - 확인 창에서 마지막 결과인지(파일까지 지워지는지)를 구분해 알림

## 검증 결과
- backend `uv run pytest` (테스트 DB): 160 passed, 9 skipped — 두 번 연속 실행해도 같은 결과 (이전 DB 변환 테스트가 끝나면 테이블을 원래대로 되돌림)
- frontend `npm test` 27, `npx tsc -b` 통과
- 화면 스모크 (가짜 AI, 8010/3010): 65/66
  - 새 확인: 저장된 결과 안내, 저장된 구간별로 전환(요약 호출 없음), 목록 두 행(기본·구간별), 구간별 삭제(확인 문구·기본만 남음),
    보고 있던 결과 삭제 → 첫 화면, 마지막 결과 삭제(파일까지 안내·`/file` 404)
  - 실패 1건 '넓은 표 + 스플리터 최대: 페이지 가로 스크롤 없음 (4767px)' 은 v0.21 보고서에 적은 기존 실패 (이번 변경과 무관)
- `e2e/missing-file.mjs`, `e2e/block-navigation.mjs` PASS. 띄운 서버는 자기 PID 로 종료

## 남은 이슈 / 사용자 확인
- **운영 DB 자동 변환**: 다음에 백엔드를 시작하면 schema.sql 이 운영 DB(`pdfbrief`)의 기본키를 바꾼다. 기존 결과·키워드는 그대로 유지 (테스트로 확인).
  혹시 몰라 시작 전에 백업을 권장: `docker exec pdfbrief-db pg_dump -U pdfbrief pdfbrief > backup.sql`
- ERD 산출물(`deliverables/200_분석설계/260. ERD/*.pptx`)·화면 정의서 SCR-05 에 아직 반영 안 함
- 기존 스모크 실패('넓은 표 + 스플리터 최대') 별도 수정 필요

## 추가: 같은 이름의 업로드 구분 (사용자 피드백, 같은 v0.22)
- [x] 보고: "[1조] 기획안_현대이지웰_최종프로젝트 (1).docx" 3행 중 위 2개는 '결과만 삭제', 맨 밑은 '마지막이라 원문 삭제' 경고 → 인덱스만 보는 것 같다
- [x] 원인 확인 (운영 DB 읽기 전용 조회, 데이터 변경 없음): 위 2행 = 문서 33 의 구간별·기본 (결과 2개), 맨 밑 = 같은 파일을 따로 올린 문서 31 (결과 1개)
  → 삭제 판단은 문서별로 맞았음. 문제는 **같은 이름의 업로드를 화면에서 구분할 수 없는 것**
- [x] 목록: 같은 업로드의 결과끼리 붙여 정렬 + 둘째 행부터 '└ 같은 업로드', '업로드'·'요약' 시각 열 (MM-DD HH:mm)
- [x] IF-03 행에 `doc_modes` → 확인 창이 업로드 시각과 '이 업로드에 남는 결과' 또는 '같은 이름의 다른 업로드에는 영향 없음' 을 적음
- [x] 테스트: `test_list_keeps_same_upload_together`, `messages.test.ts` 갱신, 스모크는 같은 파일을 한 번 더 올려 실제 상황 재현
  (묶음 표시 · 구간별 삭제 시 '기본이 남음' · 한쪽 업로드의 마지막 결과 삭제 후 다른 업로드 파일 200)
- 검증: backend 161, frontend 27 + tsc, 스모크 66/67 (기존 '넓은 표 + 스플리터 최대' 1건만 실패), missing-file·block-navigation PASS
- 참고: 1차 스모크에서 3행이 보였던 것은 이전 스모크 실행이 테스트 DB 에 남긴 데이터 때문 — 이번엔 실행 전에 테스트 DB 를 비우고 확인
- 운영 DB 는 이미 새 구조로 변환돼 있음 (summaries PK `(document_id, mode)` 확인)
