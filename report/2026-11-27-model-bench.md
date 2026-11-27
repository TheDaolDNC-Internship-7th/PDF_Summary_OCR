# 2026-11-27 모델 선정용 단위 테스트 하네스 (v0.01 예정)

## 체크리스트
- [x] 과제 가이드(`docs/references/shared_guide_1~3.jpg`) 검토
- [x] 후보 모델 배포 형태 조사 (HF 모델카드)
  - [x] Unlimited-OCR-2: GGUF 는 패치된 llama.cpp 전용 → Ollama 불가 확인
  - [x] Gemma 4 E2B-it: unsloth GGUF(UD-Q4_K_XL 3.18GB + mmproj), 비전 입력 지원 확인
  - [x] bge-m3: Ollama 공식 라이브러리
- [x] `bench/` uv 프로젝트 구성
- [x] 백엔드 어댑터: Ollama / OpenAI 호환, 스트리밍으로 TTFT·tok/s 측정, thinking 출력 분리
- [x] 자원 모니터: 백엔드 포트 기준 프로세스 트리 RSS·CPU, 시스템 메모리, nvidia-smi VRAM, Ollama GPU 적재율
- [x] 지표: CER/WER(레이아웃 표기 정규화), Recall@k/MRR/유사도 격차, 키워드 커버리지/한국어 비율/ROUGE-L/LLM-judge
- [x] 테스트 샘플 생성기: 한국어 디지털 PDF 2p, 깨끗한 PNG, 열화 스캔본 JPG + 정답(.gt.txt)
- [x] 한국어 검색 테스트셋 (12문단 / 12질의, 패러프레이즈 + 영어 질의 2)
- [x] pytest: 하네스 테스트 11개(모델 불필요) + 모델별 OCR/임베딩/요약 테스트, `--ocr-model` 등으로 교체
- [x] CLI `bench` (samples / models / ocr / embed / summary / all / report)
- [x] Streamlit 플레이그라운드: 다중 모델 비교, 업로드, GT diff, OCR→요약 체인, 임베딩 탐색, 대시보드
- [x] 정적 HTML 리포트 (`bench report`)
- [x] Unlimited-OCR-2 빌드/다운로드/서버 스크립트 (`bench/scripts/unlimited_ocr.sh`) — 실행은 안 함
- [x] Ollama 후보 실측 (M1 Pro) 및 results 기록
- [x] 문서: PRD 신규, DEV_PLAN, ARCHITECTURE, DEVLOG, CLAUDE.md 갱신

## 요약

**무엇을**: 모델 선정(1차 목표)을 위해 OCR·임베딩·요약 LLM 후보를 같은 입력으로 돌려
입력↔출력과 정확도·시간·자원을 비교하는 단위 테스트/벤치마크 하네스를 만들었다.

**왜**: 후보 모델(Unlimited-OCR-2, bge-m3, Gemma 4 E2B)을 팀원 장비(GTX 1060 3GB ~ M1 Pro 16GB)에서
정량 비교해 근거 있게 선정하기 위해. 결과를 장비 라벨과 함께 jsonl 로 누적·커밋해 여러 장비 결과를 한 대시보드에서 본다.

**어떻게**:
- 모델은 `bench.yaml` 목록 또는 CLI/pytest 인자(`ollama:<id>`, `openai:<id>@<url>`)로 교체.
- 세 가지 실행 경로가 같은 `tasks.run_*` 를 공유: pytest(합격 기준 검증) / CLI(일괄 측정) / Streamlit(대화형 확인).
- 플러스 알파: 정답을 아는 합성 문서 + 열화 스캔본, PDF 텍스트 레이어를 유사 정답으로 활용, OCR→요약 체인,
  LLM-as-judge(선택), thinking 분리 측정, 콜드 스타트 측정(`--cold`), 정적 HTML 리포트.

## 검증 결과 (M1 Pro 16GB, 2회 반복)
- pytest 전체: **18 passed, 3 skipped** (skip = Unlimited-OCR-2 서버 없음)
- Streamlit: AppTest 로 OCR(스캔본)→요약(2모델 비교)→임베딩→대시보드 흐름 예외 없음 확인

| 태스크 | 모델 | 결과 |
|---|---|---|
| OCR | Gemma 4 E2B vision (think off) | CER 0.0% PNG / 0.4% PDF / 2.1% 스캔본, 5.3~6.8 s/page, RSS ~2.6GB |
| 임베딩 | bge-m3 | Recall@1 1.0, MRR 1.0, 단건 20ms, RSS ~1.3GB |
| 요약 | Gemma 4 E2B think off / thinking | 5.6s / 18.6s (thinking ~2,000자), 키워드 6/6 둘 다 |
| 요약 | qwen3:1.7b (비교군) | 3.9s, 키워드 0.92 |

## 작업 중 발견·수정한 문제
1. **Gemma 4 가 Ollama 에서 기본으로 thinking 출력** → 첫 토큰 15~20초. `think:false` 로 해결, thinking 글자 수를 지표로 기록.
   (`think:true` 는 Ollama 가 "does not support thinking" 으로 거부 — 기본값 사용 시 필드 생략)
2. **자원 측정 오염**: 프로세스 이름 매칭이 LM Studio 의 `llama-server`(3.6GB 모델 로드 상태)까지 합산 → 백엔드 포트 LISTEN 프로세스 트리로 변경.
   + Ollama 가 여러 모델을 동시에 올려두는 문제 → 실행 전 다른 모델 언로드(`isolate`).
3. **포트 8080 충돌**(Docker) → llama-server 기본 포트 8081.
4. 기본 CJK 폰트가 숫자·영문을 전각으로 렌더 → 시스템 한글 폰트(Apple SD Gothic Neo / 맑은 고딕 / 나눔고딕) 우선 사용.

## 남은 이슈
- Unlimited-OCR-2 미측정 — 패치된 llama.cpp 빌드 필요. 커뮤니티 패치라 적용 전 검토 권장.
- GTX 1060 3GB 실측 필요 (Gemma ~2.6GB 단독도 빠듯, bge-m3 동시 적재 불가 예상).
- 합성 샘플은 쉬워 정확도 포화 → 표·다단·저해상도 실제 문서 + 정답 필요.
- Ollama `/api/ps` 의 모델 메모리가 Gemma 4 에서 과소 보고(≈240MB) → RSS/VRAM 기준으로 판단.
- Windows 장비용 Unlimited-OCR-2 빌드 스크립트 없음 (WSL2 또는 수동).
