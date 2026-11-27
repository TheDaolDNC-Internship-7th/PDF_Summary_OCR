# DEV_PLAN.md

상태 표기: ✅ 완료 · 🔄 진행 중 · ⏳ 대기

## Phase 0 — 기획 및 환경 구축 🔄
- ✅ 저장소 생성, 문서 체계(CLAUDE.md + docs 5종 + report/) 구성
- ✅ 과제 가이드 검토 (`docs/references/`)
- ⏳ 개발계획서 / 단위서비스별 개발계획서 (Task 분리, Task-Flow) — 과제 산출물

## Phase 1 — 모델 선정 🔄 (현재 최우선)
- ✅ 1-1. 모델 단위 테스트/벤치마크 하네스 (`bench/`): 모델 교체, 입출력 확인, 성능 시각화
- ✅ 1-2. Ollama 후보 1차 측정 (M1 Pro): Gemma 4 E2B(OCR·요약), bge-m3, 비교군 qwen3:1.7b
- ✅ 1-2b. **llama.cpp 기본 엔진 전환** + 재측정 (M1 Pro), 메모리 분석(GPU/RAM) 기록
- ✅ 1-2c. 플레이그라운드 개선: 지표 ⓘ 설명, 모델 설치 탭(HF GGUF), 친절한 오류 안내 / 팀원용 `BENCH_GUIDE.md`
- ⏳ 1-2d. 팀원 장비에서 가이드대로 설치·실행 검증 (특히 Windows + GTX 1060)
- ⏳ 1-3. Unlimited-OCR-2 측정 — 패치된 llama.cpp 빌드 필요 (`bench/scripts/unlimited_ocr.sh`)
- ⏳ 1-4. **GTX 1060 3GB 장비 측정** — VRAM 적재 가능 여부·속도 (`BENCH_HOST` 라벨로 기록 후 results 커밋)
- ⏳ 1-5. 실제 업무형 문서(표·다단·스캔본) 테스트셋 추가 + 정답(.gt.txt) 작성 — 현재 샘플은 쉬워서 변별력 부족
- ⏳ 1-6. 추가 OCR 비교군 검토 (Ollama 지원 비전 모델 등)
- ⏳ 1-7. 임베딩 용도 확정 후 필요성 판단 (PRD 열린 질문)
- ⏳ 1-8. 최종 선정 + 근거 정리 (ARCHITECTURE.md 결정 기록)

## Phase 2 — 백엔드 (FastAPI) ⏳
- 업로드 API (PDF/이미지), 텍스트 추출 (텍스트 레이어 우선 → 없으면 OCR), 요약·키워드 API
- DB 저장/검색, .txt/.pdf 다운로드

## Phase 3 — 프론트엔드 (React) ⏳
- 드래그&드롭 + 첨부 버튼 업로드, 로딩 상태
- 결과: 요약 / 원본 ↔ 추출 텍스트 비교 뷰, 다운로드

## Phase 4 — 통합 테스트 및 보고서 ⏳
- 테스트 보고서, 에러/이슈 리포트, 운영 매뉴얼, 프로젝트 완료 보고서
