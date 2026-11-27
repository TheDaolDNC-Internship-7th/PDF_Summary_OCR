#!/usr/bin/env bash
# Unlimited-OCR-2 전용 llama-server 빌드 (macOS / Linux / Windows WSL2)
#
# Unlimited-OCR-2 GGUF 는 일반(메인라인) llama.cpp 로는 로드되지 않는다.
# llama.cpp b11913 + 커뮤니티 패치(RX5950XT/Unlimited-OCR-2-GGUF)로 빌드한 llama-server 가 필요하다.
# ⚠ 패치는 서드파티 코드 — 적용 전에 .vendor/unlimited-ocr2.patch 내용을 확인할 것.
#
# 빌드 결과: bench/.vendor/llama.cpp/build/bin/llama-server  (bench.yaml 의 unlimited-ocr-2 항목 server 경로)
# 빌드 후에는 다른 모델과 똑같이 사용:
#   uv run bench pull unlimited-ocr-2:Q6_K     # 모델 파일 받기 (또는 플레이그라운드 '모델 설치' 탭)
#   플레이그라운드에서 OCR → unlimited-ocr-2:Q6_K 선택 → 실행 (서버는 자동으로 켜짐)
#
# 사용법 (bench/ 에서):  bash scripts/unlimited_ocr.sh
# 필요: git, cmake, C++ 컴파일러 (macOS: xcode-select --install / Linux: build-essential), NVIDIA 면 CUDA Toolkit
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
VENDOR="$HERE/.vendor"
LLAMA="$VENDOR/llama.cpp"
TAG="b11913"
PATCH_URL="https://huggingface.co/RX5950XT/Unlimited-OCR-2-GGUF/resolve/main/llama.cpp-patch/unlimited-ocr2.patch"

mkdir -p "$VENDOR"
[ -d "$LLAMA" ] || git clone https://github.com/ggml-org/llama.cpp "$LLAMA"
git -C "$LLAMA" fetch --tags -q && git -C "$LLAMA" checkout -q "$TAG"
curl -fL "$PATCH_URL" -o "$VENDOR/unlimited-ocr2.patch"
echo "패치: $VENDOR/unlimited-ocr2.patch  (모델카드 기재 sha256 앞자리: dcdac02ede443987)"
shasum -a 256 "$VENDOR/unlimited-ocr2.patch" 2>/dev/null || sha256sum "$VENDOR/unlimited-ocr2.patch"
if git -C "$LLAMA" apply --check "$VENDOR/unlimited-ocr2.patch" 2>/dev/null; then
  git -C "$LLAMA" apply "$VENDOR/unlimited-ocr2.patch"
else
  echo "(패치가 이미 적용되었거나 적용할 수 없음 — 위 메시지 확인)"
fi
FLAGS=""
command -v nvidia-smi >/dev/null && FLAGS="-DGGML_CUDA=ON"
cmake -S "$LLAMA" -B "$LLAMA/build" $FLAGS
cmake --build "$LLAMA/build" --config Release -j --target llama-server
echo "빌드 완료: $LLAMA/build/bin/llama-server"
