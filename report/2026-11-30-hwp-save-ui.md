# 2026-11-30 HWP/HWPX 저장·화면 연결 (v0.09 예정)

## 체크리스트
- [x] 동료 커밋 v0.08(오지훈) 검토: 검증·rhwp 변환 배관, 인계 표시 `## HWP-SAVE`(schema·router 2곳·test xfail), `## HWP-MSG`(errors)
- [x] schema.sql: `file_type` CHECK 에 'hwp' + 기존 DB 제약 자동 교체(DO 블록, 멱등)
- [x] extract: `Extracted` NamedTuple(pages, ocr_model, took, converted_pdf) — 변환 1회. 동료 테스트의 언팩 1줄 수정
- [x] upload: 원본 + `<uuid>.pdf` 사이드카 저장 / `/file`: HWP 는 변환 PDF(`<원본이름>.pdf`), 사이드카 없으면 재변환
- [x] `/api/config.hwp` (변환기 준비 여부)
- [x] 프론트: 허용 형식·MSG-01, 변환기 없음 안내(HWP_UNAVAILABLE), HWP 미리보기 안내 → 업로드 후 변환 PDF, 처리 단계 문구, 문서 정보 'HWP 변환', 목록에서 연 HWP
- [x] 인계 표시 제거, xfail 해제
- [x] 테스트: backend 71 passed (+4: 사이드카·/file·재변환, HWP 요약·다운로드, config 변환기 상태, 기존 DB 제약 교체), frontend vitest 11
- [x] e2e: 가짜 AI 모드 확인 안전장치, MSG-01 예시를 .docx 로(HWP 가 허용 형식이 됨), HWP 흐름 4항목 추가
- [x] e2e HWP 흐름 확인 (사고 후 사용자 승인으로 재실행 — 아래 '실제 확인')

## 사고 기록 (2026-11-30 10:50)
- 상황: 사용자가 백엔드(8000)·프론트(3000)를 띄워 사용 중. 제 테스트 서버는 포트를 잡지 못해 종료됐는데 확인하지 않고 e2e 실행
  → e2e 가 **사용자 백엔드(실제 모델·운영 DB)** 로 실행됨
- 영향
  - 운영 DB 에 테스트 문서 1건 (documents.id=5 `ko_report.pdf`, 업로드 원본 포함) — 실제 Gemma 4 로 요약(17.9s), bge-m3 로 색인(청크 2) → 모델 미실행 원칙 위반
  - 정리 단계의 `pkill -f "uvicorn app.main:app --port 8000"` 이 **사용자 백엔드도 종료** (프론트 dev 서버는 유지)
- 조치: e2e 가 가짜 AI 모드가 아니면 실행 거부 / CLAUDE.md·메모리에 '포트 확인, 자기 PID 로만 종료' 규칙 추가
- 남은 처리 (사용자 확인 필요): 문서 5 삭제 여부, 사용자 백엔드 재시작

## 남은 이슈
- 실제 rhwp 미설치 — 실제 HWP 변환 품질·시간은 사용자 확인 (`tools/hwp_cli.py fetch`)
- 산출물 반영: ERD(260) file_type CHECK 에 'hwp', 요구사항·화면 정의서 MSG-01 문구·허용 형식

## 실제 확인 (사용자 승인: 서버 사용·실제 모델 실행 허용)
환경: 사용자 서버(8000·3000)는 그대로 두고 **8010(백엔드)·3010(프론트 빌드 + vite preview)**, DB 는 `pdfbrief_test`, 끝난 뒤 PID 로 종료·테스트 DB 비움.
(Vite 8 은 프로젝트당 개발 서버 1개만 허용 → 두 번째는 `vite preview` 로)

- rhwp: `tools/hwp_cli.py fetch` → v0.9.1 macos-aarch64, sha256 확인, `backend/bin/rhwp` (git 미포함)
- 샘플: 「2025 연말정산 신고안내 (251217)수정사항.hwp」(40KB, 정오표 1쪽). 개인정보가 든 다른 HWP 는 쓰지 않음
- CLI 변환: 1.7s, PDF 1쪽, 텍스트 레이어 94자 (표 셀이 한 줄씩 나뉘어 추출됨)
- 화면 스모크(가짜 AI + 실제 rhwp·HWP): **36/36** — 변환 안내 미리보기 → 변환 PDF 미리보기(정오표 표) → 문서 정보 'HWP 변환' → 목록에서 다시 열기
- 실제 모델(`real_flow.mjs`): 'HWP 문서 변환 중' 0.5s → '요약 중' → **14.1s 완료**
  - 요약: 고향사랑기부금(조특법 제58조) 한도 연간 500만원 → 2,000만원 변경을 정확히 짚음
  - 키워드 6개, 원문 하이라이트 19곳, bge-m3 색인 성공(1청크) — DF-01 은 짧은 문서라 재현 안 됨
  - 변환 사이드카 저장 확인 (`<uuid>.hwp` + `<uuid>.pdf`)

### 관찰
- 키워드 분류가 6개 키워드에 5종 — 프롬프트는 2~4종 요구. 소형 모델 한계 (요약 품질 개선 시 함께)
- HWP 표는 변환 PDF 텍스트에서 셀마다 줄이 나뉨 → 원문 패널이 세로로 길어짐. 요약 품질에는 영향 적음
- 실제 .hwpx 샘플은 없어 가짜 변환기로만 확인
