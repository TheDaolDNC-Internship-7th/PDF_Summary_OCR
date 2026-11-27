# 2026-11-27 llama.cpp 기본 전환 · 플레이그라운드 개선 · 팀원 가이드 (v0.01 예정, 피드백 반영)

## 체크리스트
- [x] (피드백 1) 플레이그라운드 `ConnectError: [Errno 61]` 원인 파악 및 수정
- [x] (피드백 2) 모든 지표에 비전문가용 설명 ⓘ 툴팁 + '지표 설명' 탭
- [x] (피드백 3) 팀원용 `BENCH_GUIDE.md` (설치 → 플레이그라운드 → 모델 추가 → 결과 공유 → 문제 해결)
- [x] (피드백 4) llama.cpp 를 기본 엔진으로 전환
  - [x] Homebrew llama.cpp 설치 (build 12774) 및 서버 옵션 확인
  - [x] `model_bench/llamacpp.py`: llama-server 자동 기동/종료, 빈 포트, /health 대기, 로그 `.logs/`
  - [x] GGUF 다운로드 (`hf://owner/repo/file`, huggingface_hub)
  - [x] thinking 제어 `--reasoning off|on`, 반복 측정용 `cache_prompt: false`
  - [x] `-lv 4` memory breakdown 파싱 → 필요 GPU/RAM, GPU 적재 층 수 기록
  - [x] `bench.yaml` 후보 전부 llamacpp 로 전환 (Gemma 4 E2B, bge-m3 Q8_0, Unlimited-OCR-2 는 패치 빌드 경로)
  - [x] CLI `bench pull`, `bench models` 에 파일 크기·준비 상태
- [x] 플레이그라운드 📦 모델 설치 탭: 팀 후보 받기 / HF 저장소 조회 → 양자화·비전 모듈 선택 → 다운로드+등록 / 개인 모델 관리
- [x] 개인 모델 목록 `models.local.yaml` (gitignore, 설정에 자동 병합)
- [x] 기존 Ollama 측정 결과는 모델명에 ` [ollama]` 를 붙여 구분 보존
- [x] 문서: ARCHITECTURE(D6, 측정 결과), DEV_PLAN, DEVLOG, CLAUDE.md, bench/README.md

## 요약

**1. ConnectError 원인**: 사이드바 기본 선택이 설정 목록의 첫 모델(Unlimited-OCR-2)이었고, 이 모델은 포트 8081 에
직접 띄운 서버를 전제로 했는데 서버가 없어서 연결 거부가 났다. 오류도 원문 그대로 노출됐다.
→ 준비된(🟢) 모델만 기본 선택, 준비 안 된 모델은 사이드바에 이유와 해결 방법을 표시하고 실행 버튼 비활성화,
모든 오류를 `explain_error()` 로 풀어서 표시. 또 llama.cpp 자동 기동 방식으로 바뀌어 "서버를 먼저 띄워야 하는" 상황 자체가 사라짐.

**2. 지표 설명**: `model_bench/glossary.py` 에 지표별 (이름, 풀어쓴 설명, 좋은 방향)을 한 곳에 정의하고
결과 카드(st.metric help), 대시보드 차트 제목·요약표 열 머리글, 산점도, HTML 리포트, '❓ 지표 설명' 탭에서 공유.
대시보드는 지표마다 개별 차트로 바꿔 각 차트에 ⓘ 를 붙였다.

**3. 가이드**: 루트 `BENCH_GUIDE.md`. Mac/Windows 별 uv·llama.cpp 설치(GTX 10 시리즈는 CUDA 12 빌드),
`BENCH_HOST` 로 장비 라벨 붙여 띄우기, 처음 순서, 모델 찾기·양자화 고르기·비전 모듈·thinking, 팀 후보로 공유, 결과 커밋, FAQ.

**4. llama.cpp 기본화**: 하네스가 모델마다 llama-server 를 직접 띄우고(동시 1개) 끄는 방식.
사용자는 서버를 신경 쓸 필요 없이 모델만 고르면 된다. 로딩 시간은 서버 기동~준비 시간으로 측정.

## 검증 결과 (M1 Pro 16GB)
- pytest: 하네스 15 passed (모델 불필요) / 모델 7 passed, 3 skipped (Unlimited-OCR-2: 패치 빌드 없음 — 안내 메시지 확인)
- 테스트 후 llama-server 잔존 프로세스 없음 (atexit 정리 확인)
- Streamlit AppTest: 기본 선택 = 준비된 모델, 미준비 모델 선택 시 경고+실행 비활성, OCR(스캔본)→요약(think off/on 2모델 비교),
  모델 설치 탭 HF 조회(unsloth/Qwen3-1.7B-GGUF), 대시보드 ⓘ 11개 — 예외 없음
- 실제 `streamlit run` 헤드리스 기동 → health ok

| 태스크 | 모델 (llama.cpp) | 결과 | 필요 GPU / RAM |
|---|---|---|---|
| OCR | Gemma 4 E2B + mmproj (think off) | CER 0~2.1%, 6.8~7.3 s/page | ~2,616 / 1,881 MB |
| 임베딩 | bge-m3 Q8_0 | Recall@1 1.0 | 326 / 312 MB |
| 요약 | Gemma 4 E2B think off / on | 3.7s / 18.1s, 키워드 6/6 | ~1,676 / 1,881 MB |

## 발견 사항
- Homebrew llama.cpp 의 기본 로그(verbosity 3)에는 메모리 정보가 없음 → `-lv 4` 필요.
- llama.cpp memory breakdown 에 비전 모듈(mmproj)이 포함되지 않음 → 파일 크기로 추정해 더함.
- llama-server 는 기본으로 프롬프트 캐시를 재사용해 2회차 prefill 이 25배 빨라 보임 → `cache_prompt: false`.
- Gemma 4 E2B 는 per-layer embedding 을 RAM 에 둬서 VRAM 요구(텍스트 1.7GB)가 파일 크기(3GB)보다 훨씬 작음 → GTX 1060 가능성 ↑.

## 남은 이슈
- Windows + GTX 1060 에서 가이드대로 설치·실행되는지 실제 검증 필요 (Mac 에서만 검증됨).
- Unlimited-OCR-2 패치 빌드 미실행 (서드파티 패치 검토 후 진행).
- Mac 에서 `peak_proc_rss_mb` 는 mmap 때문에 과소 — 참고용으로 강등, 필요 GPU/RAM 을 주 지표로 사용.
