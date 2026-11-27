# DEVLOG.md

## v0.01 (예정) — 2026-11-27 · 모델 선정용 단위 테스트 하네스
- `bench/` 추가: OCR·임베딩·요약 LLM 후보를 교체하며 입출력·성능(정확도/시간/자원)을 측정하는 pytest + CLI + Streamlit 대시보드
- Ollama + OpenAI 호환(llama-server) 백엔드 지원 — Unlimited-OCR-2 가 Ollama 미지원이라 필요
- 정답을 아는 한국어 테스트 문서(디지털 PDF/이미지/스캔본) 생성기, 한국어 검색 테스트셋
- 1차 측정(M1 Pro): Gemma 4 E2B OCR CER 0~2%, bge-m3 Recall@1 1.0, Gemma thinking 끄면 요약 지연 약 1/3
- docs: PRD 신규 작성, DEV_PLAN phase 구성, ARCHITECTURE 기술 스펙·결정(D1~D5)
- 상세: `report/2026-11-27-model-bench.md`
- (피드백 반영) **llama.cpp 를 기본 엔진으로 전환**: llama-server 자동 기동/종료, HF GGUF 다운로드, `--reasoning` 으로 thinking 제어, `-lv 4` 메모리 분석 파싱
- (피드백 반영) 플레이그라운드: ConnectError 수정(준비된 모델만 기본 선택·실행, 원인/해결 안내), 모든 지표 ⓘ 툴팁·지표 설명 탭, 📦 모델 설치 탭
- (피드백 반영) 팀원용 `BENCH_GUIDE.md` (Mac/Windows 설치, 플레이그라운드, 모델 추가, 결과 공유, 문제 해결)
- 상세: `report/2026-11-27-llamacpp-default.md`
