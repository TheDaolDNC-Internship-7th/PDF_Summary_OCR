# 2026-12-01 · sub-office-to-pdf 통합: Office(docx/xlsx/pptx) 업로드 (v0.17 예정)

## 체크리스트
- [x] `origin/sub-office-to-pdf` (`242ba24`, 기준 `12b1b6b`) 변경 검토 — 24개 파일, 문서 변경 없음
- [x] `git merge-tree` 로 시험 병합 → 작업 트리에만 반영 (git 인덱스·커밋 건드리지 않음)
- [x] 충돌 2건 해결: `frontend/src/components/Processing.tsx`, `frontend/src/lib/format.ts`
- [x] v0.16 변경(ChatGPT 제거·그림 읽기 기본 켬·요약 방식)이 되돌아가지 않았는지 확인
- [x] 스모크 갱신: MSG-01 예시 `.docx` → `.txt`, 'Office 변환기 없음 안내' 확인 추가
- [x] 문서: DEVLOG v0.17, DEV_PLAN 3-12, ARCHITECTURE D21·기술 스펙, PRD, README 'Office 변환기', CLAUDE.md(로컬)
- [x] 검증: backend pytest, frontend test + tsc, 화면 스모크

## 요약
- **무엇을**: 팀원 브랜치의 Office 업로드 기능(LibreOffice 로 PDF 변환 → 기존 PDF 추출 경로)을 dev_lsh(v0.16) 위에 합침.
- **어떻게**: 브랜치는 v0.15 이전(`12b1b6b`)에서 갈라져 있어, `git merge-tree --write-tree` 로 병합 결과 트리를 만든 뒤
  `git diff HEAD <트리> | git apply` 로 작업 트리에만 적용. 충돌 부분은 직접 합침.
  - `Processing.tsx`: 브랜치의 Office 안내 + 우리 쪽의 '그림 속 글자도 함께 읽습니다'(항상) · 구간별 요약 안내. 브랜치의 `imageOcr` prop 은 v0.16 에서 없앴으므로 버림.
  - `format.ts`: 브랜치의 'Office 변환' 표시 + 우리 쪽 openai 이전 저장분 주석.
  - 자동 병합된 `UploadCard.tsx`(Office 안내 문구)·`App.tsx`(isOffice)·`main.py`(image_ocr 기본 true 유지)도 확인.
- 커밋 형태: 일반 커밋(병합 커밋 아님)이 된다. 병합 이력을 남기고 싶으면 이 변경을 버리고 사용자가 직접 `git merge origin/sub-office-to-pdf` 후
  같은 충돌을 이 보고서대로 풀면 된다.

## 검증 결과
- backend `uv run pytest` (테스트 DB `pdfbrief_test`): **137 passed**, 9 skipped (v0.16 119 → +18: Office 9, 설치 7, 표 격리 2)
- frontend `npm test` **22** (+3), `npx tsc -b` 통과
- 화면 스모크 (가짜 AI, 8010/3010, `PDFBRIEF_SKIP_OFFICE_INSTALL=1`): **57/57**
  - 처음 55/56: MSG-01 확인이 `memo.docx` 를 '허용 안 되는 형식' 예로 썼는데 이제 허용됨 → `.txt` 로 바꾸고 Office 안내 확인 추가
- 띄운 서버는 자기 PID 로 종료, 임시 데이터는 scratchpad 에서 삭제

## 남은 이슈 / 사용자 확인 필요
- **이 PC 에 LibreOffice 가 없어 실제 변환은 미확인** (테스트는 가짜 soffice 스크립트). 확인: `cd backend && uv run python -m app.libre_office_install` 후 docx/xlsx/pptx 업로드.
- **자동 설치**: 백엔드 시작 때 soffice 가 없으면 brew/sudo/winget 으로 수백 MB 설치를 시도하고, 끝날 때까지(최대 20분) 시작이 멈춤.
  원치 않으면 `PDFBRIEF_SKIP_OFFICE_INSTALL=1`. 팀에서 '자동 설치 유지 / 기본 끔' 결정 필요.
- **표 탐색 격리 비용**: 모든 PDF 에서 선이 있는 쪽마다 자식 프로세스 + PDF 전체 직렬화 → 큰 PDF 추출이 느려질 수 있음. 실문서 벤치로 시간 비교 권장.
- 한글 Office 문서는 OS 한글 폰트가 필요. Excel 은 시트가 쪽으로 나뉘는 방식이 LibreOffice 인쇄 설정을 따름.
- 산출물(요구사항·화면 정의서 FR-01/MSG-01, ERD file_type)에 Office 반영은 아직.
