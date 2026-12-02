# 2026-12-02 · 프로그램 이름 Dr.Doc(똑똑) 반영 + 버전 규칙 (v0.21 예정)

## 체크리스트
- [x] 화면: 헤더 'PDF 요약 도구' → 'Dr.Doc 똑똑' (`Header.tsx`, 똑똑은 `.brand-ko` 작은 회색), 브라우저 탭 제목 (`index.html`)
- [x] 백엔드 표기: FastAPI title, `python -m app` 설명, `pyproject.toml` 설명, `config.yaml`·`schema.sql` 머리 주석
- [x] e2e: 홈 버튼을 이름 'Dr.Doc 똑똑' 으로 찾기 (`smoke.mjs`, `missing-file.mjs`)
- [x] 문서: README 제목, PRD 개요, ARCHITECTURE 기술 스펙 머리, DEVLOG 머리말(이름·버전 규칙·v1.0.0) + v0.21
- [x] 버전 규칙: 커밋 두 자리 `vX.XX`, 릴리스 태그 세 자리 `vX.Y.Z` — CLAUDE.md(로컬, gitignore)와 DEVLOG 머리말에 기록
- [x] 릴리스 태그 `v1.0.0` → 커밋 `3977ab9` (v0.20), 로컬 주석 태그 (push 는 사용자)

## 요약
- 프로그램 이름을 영어 **Dr.Doc**, 한국어 **똑똑** 으로 확정 → 사용자에게 보이는 이름만 바꿈.
- 바꾸지 않은 것과 이유
  - 내부 식별자 `pdfbrief` (DB 이름·Docker 컨테이너·`PDFBRIEF_*` 환경변수·로거·frontend 패키지명): 바꾸면 기존 DB·.env·실행 명령이 끊김
  - 과제 산출물·요구사항 정의서 파일명 ('PDF Brief AI 시스템 …'): 제출 문서 이름이라 그대로, PRD 에 '과제 문서상 이름' 으로 병기
  - bench (모델 벤치 도구, 'PDF Summary OCR'): 앱 밖의 개발 도구
  - FastAPI `version` 값: 요청 범위 밖이라 그대로

## 검증 결과
- backend `uv run pytest` (테스트 DB): 148 passed, 9 skipped
- frontend `npm test` 24, `npx tsc -b` 통과
- 화면 스모크 (가짜 AI): 59/60 — 실패 1건 '넓은 표 + 스플리터 최대: 페이지 가로 스크롤 없음 (4767px)'
  - **이번 변경과 무관**: 이번 변경 전 HEAD(`8031036`) 프론트로 같은 스모크를 돌려도 같은 값으로 실패 (v0.20 레이아웃 변경 이후로 추정)
- `e2e/missing-file.mjs` PASS. 헤더 캡처에서 'Dr.Doc 똑똑' 확인. 띄운 서버는 자기 PID 로 종료

## 남은 이슈
- 위 스모크 실패(넓은 표에서 페이지 가로 스크롤) — 별도 수정 필요 (사용자 확인 후)
- 과제 산출물(docx/xlsx)·화면 정의서의 이름 표기는 그대로
