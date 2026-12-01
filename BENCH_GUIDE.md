# 모델 테스트 가이드 (Model Bench)

이 도구는 우리 프로젝트에 쓸 **AI 모델 3종을 직접 돌려보고 비교**하기 위한 것입니다.

| 역할 | 하는 일 | 현재 후보 |
|---|---|---|
| OCR | 문서 이미지에서 글자 뽑기 | Unlimited-OCR-2, Gemma 4 E2B(비전) |
| 임베딩 | 질문과 비슷한 문단 찾기 (검색) | bge-m3 |
| 요약 LLM | 긴 글을 요약하고 키워드 뽑기 | Gemma 4 E2B |

모든 작업은 브라우저 화면(**플레이그라운드**)에서 합니다. 명령어는 처음 설치할 때와 화면을 띄울 때만 씁니다.

> 소요 시간: 처음 설치 20~30분 (모델 다운로드 포함) · 디스크 여유 공간 약 6GB 필요

---

## 목차
1. [처음 한 번만: 설치](#1-처음-한-번만-설치)
2. [플레이그라운드 띄우기](#2-플레이그라운드-띄우기)
3. [화면 사용법](#3-화면-사용법)
4. [다른 모델 설치하기](#4-다른-모델-설치하기)
5. [측정 결과를 팀과 공유하기](#5-측정-결과를-팀과-공유하기)
   - [5-1. 실문서 레이아웃 벤치 (앱 추출 파이프라인 전체)](#5-1-실문서-레이아웃-벤치-앱-추출-파이프라인-전체)
6. [문제가 생겼을 때](#6-문제가-생겼을-때)
7. [(고급) 명령어로 실행하기](#7-고급-명령어로-실행하기)

---

## 1. 처음 한 번만: 설치

필요한 것은 3가지입니다: **① 프로젝트 코드  ② uv (파이썬 실행 도구)  ③ llama.cpp (모델 실행 엔진)**

### 1-1. 프로젝트 코드 받기

```bash
git clone https://github.com/TheDaolDNC-Internship-7th/PDF_Summary_OCR.git
cd PDF_Summary_OCR
```

### 1-2. uv 설치

uv 는 파이썬과 필요한 라이브러리를 알아서 설치해주는 도구입니다. 파이썬을 따로 설치할 필요가 없습니다.

| 운영체제 | 터미널에 붙여넣기 |
|---|---|
| **Mac** (터미널) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| **Windows** (PowerShell) | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |

설치 후 **터미널을 닫았다가 다시 열고** `uv --version` 이 나오면 성공입니다.

### 1-3. llama.cpp 설치 (모델 실행 엔진)

모델을 실제로 돌리는 프로그램입니다. 플레이그라운드가 이걸 자동으로 켜고 끕니다.

**Mac**

```bash
brew install llama.cpp          # Homebrew 가 없다면 https://brew.sh 에서 먼저 설치
llama-server --version          # 버전이 나오면 성공
```

**Windows (NVIDIA 그래픽카드, 예: GTX 1060)**

1. 그래픽 드라이버를 최신으로 업데이트합니다 (NVIDIA 앱 또는 nvidia.com).
2. https://github.com/ggml-org/llama.cpp/releases 에 들어가 가장 위(최신) 릴리스의 **Assets** 를 펼칩니다.
3. 두 파일을 받습니다 (이름의 숫자는 버전마다 다름):
   - `llama-b?????-bin-win-cuda-12.?-x64.zip` — 프로그램 본체
   - `cudart-llama-bin-win-cuda-12.?-x64.zip` — CUDA 실행 파일
   > ⚠ GTX 10 시리즈(1060 등)는 **cuda-12** 버전을 고르세요. cuda-13 은 GTX 10 시리즈를 지원하지 않습니다.
   > CUDA 버전이 안 맞아 실행이 안 되면 `...-bin-win-vulkan-x64.zip` 하나만 받아도 됩니다(조금 느릴 수 있음).
4. 두 zip 을 **같은 폴더**에 풉니다. 예: `C:\llama.cpp`
5. 그 폴더를 PATH 에 추가합니다. PowerShell 에서:
   ```powershell
   [Environment]::SetEnvironmentVariable("Path", $env:Path + ";C:\llama.cpp", "User")
   ```
6. **PowerShell 을 새로 열고** `llama-server --version` 이 나오면 성공입니다.
   > PATH 설정이 어렵다면 대신 환경변수 `LLAMA_SERVER` 에 `C:\llama.cpp\llama-server.exe` 를 넣어도 됩니다.

**Linux**: `brew install llama.cpp` (Linuxbrew) 또는 https://github.com/ggml-org/llama.cpp 의 빌드 안내를 따르세요.

### 1-4. 라이브러리 설치

```bash
cd bench
uv sync
```

---

## 2. 플레이그라운드 띄우기

매번 이렇게 띄웁니다. 먼저 **내 장비 이름**을 정해 붙이면, 팀원들 결과와 장비별로 비교할 수 있습니다.

**Mac**

```bash
cd bench
BENCH_HOST="M1Pro-16GB" uv run streamlit run app/playground.py
```

**Windows (PowerShell)**

```powershell
cd bench
$env:BENCH_HOST="GTX1060-3GB"; uv run streamlit run app/playground.py
```

- 잠시 후 브라우저가 자동으로 열립니다. 안 열리면 주소창에 **http://localhost:8501** 을 입력하세요.
- 장비 이름은 자유롭게 정하되, 같은 장비면 매번 같은 이름을 쓰세요. (안 붙이면 CPU 이름이 자동으로 들어갑니다)
- **끝낼 때**: 터미널에서 `Ctrl + C`. 켜져 있던 모델도 함께 꺼집니다.

---

## 3. 화면 사용법

### 처음이라면 이 순서대로

1. **📦 모델 설치** 탭 → "1. 팀 후보 모델 받기"에서 `⬇ 받기` 를 누릅니다 (모델마다 0.6~4GB, 한 번만).
2. 왼쪽 사이드바 **① 무엇을 테스트할까요?** 에서 `OCR` 선택
3. **② 모델 선택** 에서 🟢 표시된 모델 선택 (여러 개 고르면 나란히 비교)
4. **🧪 실행 / 비교** 탭 → **③ 입력 고르기** 에서 샘플 문서 선택
5. **▶ 실행** → 결과 확인
   - 처음 실행하는 모델은 메모리에 올리는 데 10~60초 걸립니다. 두 번째부터는 빠릅니다.

### 사이드바

| 항목 | 설명 |
|---|---|
| ① 태스크 | OCR / 임베딩 / 요약 LLM 중 무엇을 테스트할지 |
| ② 모델 선택 | 🟢 바로 실행 가능, ⚪ 준비 필요 (선택하면 이유와 해결 방법이 노란 박스로 나옵니다) |
| 결과를 대시보드에 기록 | 켜두면 실행 결과가 저장되어 대시보드에서 비교됩니다 |
| ⚙️ 실행 중인 모델 서버 | 지금 메모리에 올라가 있는 모델. `서버 끄기` 로 메모리를 반환할 수 있습니다 |

### 탭별 기능

| 탭 | 할 수 있는 것 |
|---|---|
| 🧪 **실행 / 비교** | 샘플 또는 **내 파일(드래그&드롭)** 로 실행 · 결과 지표 · 출력 텍스트 · 정답과 차이 비교 · `.txt` 받기 |
| 📦 **모델 설치** | 팀 후보 받기 · Hugging Face 에서 새 모델 추가 · 내가 추가한 모델 관리 |
| 🔎 **임베딩 탐색** | 질문과 문단을 직접 써 넣고 어떤 문단이 가장 비슷하다고 나오는지 확인 |
| 📊 **대시보드** | 지금까지 실행한 결과를 장비·모델별로 그래프 비교, 공유용 HTML 리포트 만들기 |
| ❓ **지표 설명** | 모든 지표의 뜻을 한 표로 정리 |

### 결과 읽는 법

- 숫자 옆의 **ⓘ (물음표) 아이콘에 마우스를 올리면** 그 지표가 무슨 뜻인지, 높은 게 좋은지 낮은 게 좋은지 나옵니다.
- 가장 먼저 볼 지표:
  - **OCR**: `글자 오류율 (띄어쓰기 무시)` — 0에 가까울수록 정확 (0.02 = 100글자 중 2글자 틀림)
  - **임베딩**: `검색 정확도 (1등 적중률)` — 1에 가까울수록 정확
  - **요약**: `핵심 키워드 포함률`, `전체 소요 시간`
  - **공통**: `필요 GPU 메모리 (MB)` — **GTX 1060(3GB)은 약 2,500MB 이하**여야 여유 있게 돌아갑니다
- **OCR 프롬프트 바꿔보기**: OCR 의 ③ 입력 아래 **프롬프트** 에서 모델에게 함께 보낼 지시문을 고를 수 있습니다.
  - `모델 기본값` / `글자만 그대로 (영문 지시)` / `글자만 그대로 (한국어 지시)` / `직접 입력`. 내용은 고쳐서 쓸 수 있습니다.
  - 기본값이 아닌 프롬프트로 실행한 결과는 대시보드에 `모델 · 프롬프트 이름` 으로 따로 나와서 프롬프트별 비교가 됩니다.
- **실제 서비스 흐름 체험**: OCR 실행 → 태스크를 `요약 LLM` 으로 바꾸고 입력에서 `방금 한 OCR 결과` 선택 → 실행

---

## 4. 다른 모델 설치하기

모든 모델은 **Hugging Face** 에서 **GGUF** 형식 파일로 받습니다. 플레이그라운드 **📦 모델 설치 → "2. 새 모델 추가"** 에서 합니다.

### 4-1. 모델 찾기

1. https://huggingface.co/models?library=gguf 에서 모델 이름으로 검색합니다. (예: `qwen3`, `gemma-3`, `bge`)
2. 이름에 **GGUF** 가 들어간 저장소를 고릅니다. `unsloth/`, `ggml-org/`, `bartowski/`, `lmstudio-community/` 가 올린 것이 무난합니다.
3. 저장소 이름(`owner/repo`)을 복사합니다. 예: `unsloth/Qwen3-1.7B-GGUF`

   > 주소창의 URL 전체(`https://huggingface.co/unsloth/Qwen3-1.7B-GGUF`)를 붙여넣어도 됩니다.

### 4-2. 화면에서 추가하기

1. **Hugging Face 저장소** 칸에 붙여넣기 → 파일 목록이 자동으로 나옵니다.
2. **양자화(크기) 선택**: 같은 모델을 얼마나 압축했는지입니다.

   | 표기 | 특징 | 언제 |
   |---|---|---|
   | Q2 ~ Q3 | 가장 가볍지만 정확도 손실 큼 | 메모리가 정말 부족할 때만 |
   | **Q4_K_M** | 크기·정확도 균형 (기본 추천) | 대부분 |
   | Q5 ~ Q6 | 정확도↑, 조금 무거움 | 메모리 여유 있을 때 |
   | Q8 / F16 | 거의 원본 품질, 무거움 | M1 16GB 에서 비교용 |

   파일 크기가 대략 필요한 메모리입니다. 합계가 2,500MB 를 넘으면 화면에 GTX 1060 경고가 뜹니다.
3. **비전 모듈 (mmproj)**: 이미지를 읽는 부품. **OCR 에 쓰려면 꼭 선택**, 요약만 할 거면 `사용 안 함` (메모리 절약).
4. **어디에 쓸 모델인가요?**: OCR / 임베딩 / 요약 중 선택 (여러 개 가능).
5. **숨은 생각(thinking)**: Qwen3·Gemma 4 처럼 답하기 전에 속으로 생각하는 모델용. `끔` 이 빠르고, `켬` 은 느리지만 품질이 오를 수 있습니다. 같은 모델을 이름만 바꿔 두 번 추가하면 비교할 수 있습니다.
6. **⬇ 다운로드하고 후보에 추가** → 완료되면 사이드바 ② 모델 목록에 나타납니다.

> 이렇게 추가한 모델은 **내 컴퓨터에만** 등록됩니다 (`bench/models.local.yaml`, git 에 안 올라감).

### 4-3. 팀 후보로 공유하기

좋은 모델을 찾았으면 `bench/bench.yaml` 의 해당 태스크 `models:` 아래에 추가하고 커밋하세요. 형식은 `models.local.yaml` 에 저장된 내용을 그대로 옮기면 됩니다.

```yaml
summary:
  models:
    - name: qwen3-1.7b:Q4_K_M                                   # 화면에 보일 이름
      gguf: hf://unsloth/Qwen3-1.7B-GGUF/Qwen3-1.7B-Q4_K_M.gguf  # hf://저장소/파일명
      think: false                                              # thinking 끔 (생략하면 모델 기본)
      options: {temperature: 0.2, max_tokens: 1024}
ocr:
  models:
    - name: gemma-3-4b:Q4_K_M (vision)
      gguf: hf://ggml-org/gemma-3-4b-it-GGUF/gemma-3-4b-it-Q4_K_M.gguf
      mmproj: hf://ggml-org/gemma-3-4b-it-GGUF/mmproj-model-f16.gguf   # OCR 은 비전 모듈 필수
```

다른 팀원은 pull 받은 뒤 **📦 모델 설치 → 팀 후보 모델 받기**에서 `⬇ 받기` 만 누르면 됩니다.

### 4-4. 패치 빌드가 필요한 모델 (Unlimited-OCR-2)

Unlimited-OCR-2 는 일반 llama.cpp 로는 실행되지 않고, **전용 패치를 적용해 직접 빌드한 llama-server** 가 필요합니다.
사이드바에 "전용 llama-server 가 없음" 이 뜨는 이유입니다.

```bash
# 준비물 (처음 한 번)
xcode-select --install               # Mac: C++ 컴파일러 (이미 있으면 "already installed" 메시지)
brew install cmake                   # Mac: 빌드 도구     (Linux: sudo apt install build-essential cmake git)

cd bench
bash scripts/unlimited_ocr.sh        # 약 5분. 마지막에 "✅ 빌드 완료" 가 나오면 성공
```

- 빌드가 끝나면 다른 모델과 똑같이 **모델 설치 탭에서 받기 → 실행** 하면 됩니다.
- 후보가 두 가지입니다:
  - `unlimited-ocr-2:Q6_K` — 기본. GPU 메모리 약 3.9GB 필요 (M1 16GB 용)
  - `unlimited-ocr-2:Q4_K (3GB)` — **GTX 1060 3GB 용**. GPU 약 2.1GB. 이미지 인코딩을 CPU 에서 해서 느립니다
- 출력에 `<BLOCK>title[좌표]<FORK>` 같은 레이아웃 표시가 섞여 나오는 것은 정상입니다 (글자 오류율 계산 때는 자동으로 무시).
  이 모델은 기본값이 '지시문 없이 이미지만 보내기'라서 이렇게 나옵니다. 글자만 받고 싶으면 OCR **프롬프트**에서
  `글자만 그대로 (영문 지시)` 를 골라 실행해 보세요.
- 스크립트는 검증된 패치 버전만 받고, 파일 내용(해시)이 다르면 빌드하지 않고 멈춥니다.
- 패치는 외부 커뮤니티가 만든 코드입니다. 빌드 전에 `bench/.vendor/unlimited-ocr2.patch` 를 팀에서 한 번 확인하세요.
- Windows 는 WSL2(우분투)에서 위 스크립트를 쓰거나, CUDA Toolkit + Visual Studio 로 직접 빌드해야 해서 난이도가 높습니다.

### 4-5. Ollama 를 쓰고 싶다면 (선택)

Ollama 앱이 켜져 있으면 설치된 Ollama 모델이 사이드바 목록에 `ollama:모델명` 으로 자동으로 나타납니다.
기본은 llama.cpp 이고, Ollama 는 비교용으로만 쓰는 것을 권장합니다.

---

## 5. 측정 결과를 팀과 공유하기

1. 2장의 `BENCH_HOST` 로 장비 이름을 붙여 플레이그라운드를 띄우고, 실행할 때 **결과를 대시보드에 기록**을 켜둡니다.
2. 결과는 `bench/results/ocr.jsonl`, `embedding.jsonl`, `summary.jsonl` 에 쌓입니다.
3. 이 파일들을 커밋 & 푸시하면, 다른 팀원의 **📊 대시보드**에 내 장비 결과가 함께 나옵니다.
   - 같은 파일을 여러 명이 고치므로 pull 할 때 충돌이 나면 **양쪽 줄을 모두 남기면** 됩니다 (한 줄 = 실행 1회).
4. 메신저로 공유할 때는 대시보드의 **📄 공유용 HTML 리포트 만들기** → `bench/results/report.html` 파일을 보내세요.

**권장 측정 방법**
- 같은 모델을 2~3번 실행하세요. 첫 실행에는 로딩 시간이 섞이고, 대시보드는 여러 번의 평균을 보여줍니다.
- **측정할 때는 한 곳에서만 실행하세요.** 플레이그라운드 창을 두 개 띄우거나, 플레이그라운드와 명령어(`bench`)를 동시에 돌리면
  모델 두 개가 GPU 를 나눠 써서 속도가 몇 배로 느리게 기록됩니다.

### 5-1. 실문서 레이아웃 벤치 (앱 추출 파이프라인 전체)

플레이그라운드는 모델 하나씩 비교하고, 이 벤치는 **앱의 추출 전체**(PDF 구조 분석 → OCR → 그림 읽기 → 표)를 실제 문서로 채점합니다.
`bench/samples_real/` 9종(인포그래픽·차트·스캔·HWP·표 많은 PDF)과 기대값 `expected/*.json`.

```bash
cd backend
PDFBRIEF_LAYOUT_BENCH=1 uv run pytest tests/test_layout_bench.py -s                       # 빠른 문서만
PDFBRIEF_LAYOUT_BENCH=1 PDFBRIEF_LAYOUT_FULL=1 uv run pytest tests/test_layout_bench.py -s # 9종 전체 (수 분)
```

- 문서마다 `통과 수/전체, 걸린 시간, 쓴 모델` 을 출력하고, 하나라도 틀리면 어떤 항목인지 보여줍니다.
- 검사 항목: 포함 문구(`must_contain`), 읽기 순서(`ordered_pairs`), 블록 종류 수, 표 수, 빈 그림 수,
  **그래프 안에만 있는 값**(`chart_values`, 그림 읽기 성능), CER(정답 글이 있는 문서), 시간 상한.
- 기준선은 `bench/samples_real/BASELINE.md`. 파이프라인이나 모델을 바꾸면 다시 측정해 표를 갱신하세요.
- 모델 파일·Unlimited 전용 빌드가 없으면 이유를 보여주고 건너뜁니다. `PDFBRIEF_LAYOUT_BENCH=1` 이 없으면 항상 건너뜁니다
  (평소 `uv run pytest` 가 모델을 띄우지 않게).

---

## 6. 문제가 생겼을 때

| 증상 | 원인 / 해결 |
|---|---|
| `llama-server 미설치` | 1-3 을 다시 확인. 설치 후 **터미널을 새로 열고** 플레이그라운드를 다시 띄우세요. |
| `모델 파일 미설치` | 📦 모델 설치 탭에서 `⬇ 받기` |
| `전용 llama-server 가 없음` | Unlimited-OCR-2 등 패치 빌드가 필요한 모델 → 4-4 참고 |
| 빌드 중 `cmake: command not found` | `brew install cmake` (Linux: `sudo apt install cmake`) 후 스크립트 다시 실행 |
| 빌드 중 `패치 해시가 예상값과 다릅니다` | 패치 파일이 바뀌었다는 뜻. 임의로 넘기지 말고 팀에 공유해 내용 확인 |
| 갑자기 한 번만 몇 배 느림 | 다른 창/명령에서 모델을 동시에 돌렸는지 확인 (5장 '권장 측정 방법') |
| 첫 실행이 1분 가까이 걸림 | 정상입니다 (모델을 메모리에 올리는 중). 두 번째부터 빠릅니다. |
| `llama-server 가 시작 중 종료됨` | 대부분 **메모리 부족**. 오류에 나온 로그 파일(`bench/.logs/…`) 마지막 줄을 확인하세요. 해결: 더 작은 양자화(Q4/Q3) 사용 · `bench.yaml` 의 `llamacpp.ctx` 를 `4096` 으로 낮추기 · 다른 프로그램(게임, 크롬 탭) 닫기 |
| GTX 1060 에서 너무 느림 | `GPU 적재율` 이 100% 미만이면 일부를 CPU 가 계산 중입니다. 더 작은 모델/양자화를 쓰거나, 비전 모듈이 필요 없는 태스크는 비전 모듈 없이 등록하세요. |
| 모델 응답 시간 초과 | 문서가 너무 길거나 장비 대비 모델이 큼. `bench.yaml` 의 `ocr.max_pages` 를 줄이거나 작은 모델 사용 |
| 화면이 이상하거나 멈춤 | 터미널에서 `Ctrl + C` 후 다시 띄우기. 남아 있는 서버 정리: Mac `pkill -f llama-server` / Windows `taskkill /IM llama-server.exe /F` |
| 브라우저가 안 열림 | 직접 http://localhost:8501 접속. 포트가 사용 중이면 `--server.port 8502` 를 붙여 실행 |
| 다운로드가 느리거나 끊김 | 다시 누르면 이어받습니다. 받은 파일은 `~/.cache/huggingface/hub` (Windows: `C:\Users\<이름>\.cache\huggingface\hub`) 에 있습니다. |

그래도 안 되면 오류 메시지 전체와 `bench/.logs/` 의 로그 파일을 팀 채널에 공유해 주세요.

---

## 7. (고급) 명령어로 실행하기

화면 없이 한꺼번에 측정하거나 자동화할 때 씁니다. 모두 `bench/` 폴더에서 실행합니다.

```bash
uv run bench models                    # 후보 모델 준비 상태 확인
uv run bench pull                      # 팀 후보 모델 파일 전부 받기 (특정 모델만: uv run bench pull bge-m3:Q8_0)
uv run bench all -n 3                  # 모든 후보를 3번씩 측정 → results/ 에 기록
uv run bench ocr -m "gemma-4-e2b:UD-Q4_K_XL (vision)" -i ~/Downloads/내문서.pdf
uv run bench ocr -m unlimited-ocr-2:Q6_K -p "Transcribe all text visible in this image exactly. Output only the transcribed text, no explanations."
uv run bench report --open             # HTML 리포트 열기

uv run pytest -m "not model"           # 모델 없이 도구 자체 점검 (1초)
uv run pytest -v                       # 후보 모델 단위 테스트 (합격 기준은 bench.yaml)
uv run pytest tests/test_summary.py --llm-model "hf://unsloth/Qwen3-1.7B-GGUF/Qwen3-1.7B-Q4_K_M.gguf"
```

설정 파일 `bench/bench.yaml` 에서 프롬프트, 합격 기준, 컨텍스트 길이 등을 바꿀 수 있습니다. 구조와 지표 상세는 `bench/README.md` 를 참고하세요.
