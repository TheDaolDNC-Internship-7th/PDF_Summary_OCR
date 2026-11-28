#!/usr/bin/env bash
# Unlimited-OCR-2 전용 llama-server 빌드 (macOS / Linux / Windows WSL2)
#
# Unlimited-OCR-2 GGUF 는 일반(메인라인) llama.cpp 로는 로드되지 않는다.
# llama.cpp b11913 + 커뮤니티 패치(RX5950XT/Unlimited-OCR-2-GGUF)로 빌드한 llama-server 가 필요하다.
#
# 패치 버전 고정: AtomicChat GGUF 모델카드가 정확도를 측정·명시한 원본(sha256 dcdac02e…, 2026-10-27)을 쓴다.
#   패치 저장소는 2026-11-01 에 Vulkan 최적화(tools/mtmd/models/deepseekocr.cpp)를 추가해 해시가 바뀌었다(f2c337…).
#   Vulkan(Windows/Linux AMD·NVIDIA Vulkan 빌드)에서 쓰려면 PATCH_REV=main 으로 실행하고 PATCH_SHA 검사를 끈다:
#     PATCH_REV=main PATCH_SHA=skip bash scripts/unlimited_ocr.sh
#
# 빌드 결과: bench/.vendor/llama.cpp/build/bin/llama-server  (bench.yaml 의 unlimited-ocr-2 항목 server 경로)
# 빌드 후에는 다른 모델과 똑같이 사용:
#   uv run bench pull unlimited-ocr-2:Q6_K     # 모델 파일 받기 (또는 플레이그라운드 '모델 설치' 탭)
#   플레이그라운드에서 OCR → unlimited-ocr-2:Q6_K 선택 → 실행 (서버는 자동으로 켜짐)
#
# 사용법 (bench/ 에서):  bash scripts/unlimited_ocr.sh
# 필요: git, cmake, C++ 컴파일러
#   macOS: xcode-select --install && brew install cmake
#   Linux: sudo apt install build-essential cmake git   (NVIDIA 면 CUDA Toolkit 추가)
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
VENDOR="$HERE/.vendor"
LLAMA="$VENDOR/llama.cpp"
TAG="b11913"
PATCH_REV="${PATCH_REV:-e9f7f4388b}"                     # 원본 패치가 들어 있는 마지막 리비전
PATCH_SHA="${PATCH_SHA:-dcdac02ede443987}"               # 모델카드 기재 sha256 앞 16자리
PATCH_URL="https://huggingface.co/RX5950XT/Unlimited-OCR-2-GGUF/resolve/$PATCH_REV/llama.cpp-patch/unlimited-ocr2.patch"
PATCH="$VENDOR/unlimited-ocr2.patch"

need() { command -v "$1" >/dev/null || { echo "❌ '$1' 이(가) 없습니다. $2"; exit 1; }; }
need git "git 을 설치하세요."
need cmake "macOS: brew install cmake / Linux: sudo apt install cmake"
need c++ "macOS: xcode-select --install / Linux: sudo apt install build-essential"

mkdir -p "$VENDOR"
[ -d "$LLAMA" ] || git clone https://github.com/ggml-org/llama.cpp "$LLAMA"
git -C "$LLAMA" fetch --tags -q
# 이전 실행에서 적용된 패치를 지우고 깨끗한 b11913 에서 다시 시작 (.vendor 는 이 스크립트 전용 폴더)
git -C "$LLAMA" reset -q --hard
git -C "$LLAMA" clean -q -fd -e build/
git -C "$LLAMA" checkout -q "$TAG"

curl -fsSL "$PATCH_URL" -o "$PATCH"
SHA="$( (shasum -a 256 "$PATCH" 2>/dev/null || sha256sum "$PATCH") | cut -c1-64)"
echo "패치: $PATCH (rev $PATCH_REV)"
echo "sha256: $SHA"
if [ "$PATCH_SHA" != "skip" ] && [ "${SHA:0:16}" != "$PATCH_SHA" ]; then
  echo "❌ 패치 해시가 예상값($PATCH_SHA…)과 다릅니다. 내용을 확인하기 전에는 빌드하지 않습니다."
  exit 1
fi
git -C "$LLAMA" apply --check "$PATCH"
git -C "$LLAMA" apply "$PATCH"
echo "✅ 패치 적용 완료"

FLAGS="-DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF"
command -v nvidia-smi >/dev/null && FLAGS="$FLAGS -DGGML_CUDA=ON"
cmake -S "$LLAMA" -B "$LLAMA/build" -DCMAKE_BUILD_TYPE=Release $FLAGS
cmake --build "$LLAMA/build" --config Release -j --target llama-server
"$LLAMA/build/bin/llama-server" --version 2>&1 | head -1
echo "✅ 빌드 완료: $LLAMA/build/bin/llama-server"
echo "다음: uv run bench pull unlimited-ocr-2:Q6_K  →  플레이그라운드에서 OCR 실행"
