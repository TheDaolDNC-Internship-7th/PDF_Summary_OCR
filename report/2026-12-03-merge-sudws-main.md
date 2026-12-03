# 2026-12-03 · sud-ws ← main 병합 (작업 큐·WS + 유사 검색 색인·요약 스트리밍) — v0.27 예정

## 체크리스트
- [x] 비교: 기준 `cdbee8c`(v0.24). sud-ws `d33d787` 1커밋(24파일, 작업 큐·WS) / main 5커밋(34파일, v0.25 방어·v0.26 색인·산출물·`299b2f5` 스트리밍)
- [x] `git merge-tree` 시험 병합 → 작업 트리에만 반영 (git 인덱스·커밋 건드리지 않음)
- [x] 충돌 6건: `summarize.py`, `routers/documents.py`, `App.tsx`, `api/client.ts`, `Processing.tsx`, `DocumentList.tsx`
- [x] 겹친 설계 정리: 요약 진행 알림이 양쪽에서 따로 생김 → main 형식으로 하나, 작업 큐가 그 형식을 기록·`draft` 누적
- [x] 병합 중 발견해 고친 것: sud-ws 타입 오류 6건, `/api/jobs` 응답 이상 시 화면 전체 멈춤, e2e 모킹에 작업 API, ARCHITECTURE D23 번호 겹침
- [x] 테스트 추가: `test_jobs.py` 2개(진행·draft 누적, 워커가 main 형식 진행을 받아 완료), `jobs.test.ts` 새 형식 배지
- [x] 문서: DEVLOG v0.27, DEV_PLAN 3-16, ARCHITECTURE D24(병합 내용), README API 표

## 요약
- **양쪽이 같은 걸 다르게 만든 부분**: 요약 진행 표시.
  - sud-ws: `{"stage": "summarizing", "section"/"part", "title"}` → 작업에 기록 → WS → 화면 (요약은 작업 큐로)
  - main: `{"step": "note"|"section"|"final", "page", "pages", "delta"}` → IF-02 `?stream=1` NDJSON → 화면 (생성 중 요약 글 미리보기)
- **합친 방식**: 화면은 sud-ws 작업 경로를 유지하고, 진행 형식은 main 것으로 통일. 워커가 final 의 `delta` 를 `progress.draft` 로 쌓아
  WS 로 보내므로 main 의 '생성 중 미리보기'가 작업 경로에서도 동작. main 의 `?stream=1` API 는 그대로 남김(파이프라인 점유는 sud-ws 방식).
- **업로드**: main 의 공용 스트림 함수 + sud-ws 작업 추적(진행 기록·문서 연결·실패 표시)을 한 `work()` 로.
- **목록**: 진행 작업 행·배지(sud-ws)와 색인 상태 배지·다시 색인(main)이 한 행에 함께.

## 검증
- backend `uv run pytest` (테스트 DB): **195 passed**, 9 skipped
- frontend `npm test` **46**, `npx tsc -b` 통과 (sud-ws 그대로는 tsc 오류 6건이었음)
- 브라우저 (가짜 AI 호출마다 1.5초 지연, 8010/3010, `--bypass-lock`):
  - 기본: 요청은 `POST /api/jobs` 하나, 단계 '텍스트 읽는 중… 쪽 n/10' → '긴 문서를 나눠 메모하는 중… 조각 2/3' → '최종 요약 작성 중…' → 결과. 헤더 알약 '최종 요약 작성중 · arch_10p.pdf'
  - 구간별: '구간별로 요약 중… 구간 2/6 · 3. 구성요소 정의' 처럼 구간 제목까지 → 결과. 콘솔 오류 없음
- e2e: `index-status`·`block-navigation` PASS
- 기존 실패 (main 그대로도 같은 자리, 병합과 무관): `smoke.mjs` 5단계 'filechooser', `missing-file.mjs` 36행 단언
- 띄운 서버는 자기 PID 로 종료, 임시 파일 삭제

## 남은 이슈
- **WS 주소 `:8000` 고정** (`frontend/src/lib/useJobs.ts`): 백엔드를 다른 포트로 띄우면 WS 실패 → 2초 폴링만 (콘솔에 WS 오류). 설정으로 빼는 것 권장
- 가짜 AI 는 응답을 한 번에 흘려 '생성 중 미리보기'가 화면에 잠깐만 보임 → **실제 모델로 미리보기 표시 확인 필요** (단위 테스트로는 누적·비움 확인)
- 버전: 두 브랜치가 모두 'v0.25' 를 사용 — 이번 병합 커밋은 v0.27
- 기존 e2e 2건(smoke·missing-file) 갱신은 별도 작업
