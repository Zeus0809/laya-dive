#!/usr/bin/env bash
# Fetches everything LayaDive needs into vendor/ and models/, checking each file's SHA-256 before use.
#
#   scripts/setup-mac.sh              about 2 GB; enough to build the app
#   scripts/setup-mac.sh --training   also what fine-tuning Laya needs (another 900 MB plus PyTorch)
#
# Needs Xcode (or its command line tools) and uv (https://docs.astral.sh/uv/). Installs nothing outside this folder.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo "This script is for Apple silicon Macs." >&2; exit 1; }
for t in uv swiftc curl; do command -v $t >/dev/null || { echo "Please install $t first." >&2; exit 1; }; done
mkdir -p vendor models
TMP="$(mktemp -d "${TMPDIR:-/tmp}/layadive.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

matches() { [[ -f "$1" && "$(shasum -a 256 "$1" | cut -d' ' -f1)" == "$2" ]]; }

fetch() { # url, destination, sha256
  if matches "$2" "$3"; then echo "ok       $2"; return; fi
  echo "getting  $2"
  mkdir -p "$(dirname "$2")"
  curl -fL --progress-bar -o "$2.part" "$1"
  matches "$2.part" "$3" || { rm -f "$2.part"; echo "$2 does not match its checksum, so it was deleted. Stopping." >&2; exit 1; }
  mv "$2.part" "$2"
}

unpack() { # url, sha256, folder
  if [[ -d "$3" ]]; then echo "ok       $3"; return; fi
  fetch "$1" "$TMP/archive.tgz" "$2"
  mkdir "$TMP/out" && tar xzf "$TMP/archive.tgz" -C "$TMP/out" --strip-components 1
  mv "$TMP/out" "$3" && rm "$TMP/archive.tgz"
}

HF=https://huggingface.co
GH=https://github.com
fetch $HF/ggml-org/Laya-GGUF/resolve/main/Laya-Q8_0.gguf models/Laya-Q8_0.gguf ac6a51fd7a7907bc9dd61e85f7e6b989f57a635e2232a8f0345f5c51ca6cb3ea
fetch $HF/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin models/ggml-base.en.bin a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002
fetch "$GH/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B_LM.onnx" models/speaker-campplus-en.onnx 0be5daa2973ccf935ff75016ac908e78a2b8bba6b0d92a4d51474a6f4e767704
fetch $HF/prism-ml/Ternary-Bonsai-2-4B-gguf/resolve/main/Ternary-Bonsai-2-4B-Q2_0.gguf models/Ternary-Bonsai-2-4B-Q2_0.gguf 64a5183b44921bdb5ac4a6f5f92007821d6ebe5c66997d3c147fd214ab9433d4
unpack $GH/ggml-org/llama.cpp/releases/download/b13688/llama-b13688-bin-macos-arm64.tar.gz e289ee44d500ea09bd138f5fda4d3e7192b8a68c66f40e2cfce24e702cc2bfd6 vendor/llama

if [[ ! -x vendor/whisper-src/build/bin/whisper-server ]]; then
  unpack $GH/ggml-org/whisper.cpp/archive/refs/tags/v1.9.6.tar.gz 7ab15dc88022d2425ad94dcffd8abbf1b6d7018089b4e48d6b40780738e0b445 vendor/whisper-src
  echo "building whisper-server"
  (cd vendor/whisper-src && uvx cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF \
    -DGGML_METAL_EMBED_LIBRARY=ON -DCMAKE_OSX_DEPLOYMENT_TARGET=14.0 && uvx cmake --build build -j 4 --target whisper-server) >"$TMP/whisper.log" 2>&1 \
    || { tail -20 "$TMP/whisper.log" >&2; exit 1; }
fi

export UV_PYTHON_INSTALL_DIR="$PWD/vendor/python"
ls -d vendor/python/cpython-3.12.*-macos-aarch64-none >/dev/null 2>&1 || uv python install -q --no-bin 3.12
PY="$(ls -d "$PWD"/vendor/python/cpython-3.12.*-macos-aarch64-none | head -1)/bin/python3.12"
[[ -d vendor/site ]] || uv pip install -q --require-hashes --python "$PY" --target vendor/site -r core/requirements.txt

if [[ "${1:-}" == "--training" ]]; then
  L=$HF/convaiinnovations/laya/resolve/main
  fetch $L/config.json models/laya-base/config.json 7add7c041b53f7091e65908553af79ab3f077946e5f2312d510ae13b17c7c134
  fetch $L/encoder/config.json models/laya-base/encoder/config.json bf3ab80598fdccf414855a2ce80f22859e4492d06ca8a62ddd1cfb63972f8979
  fetch $L/model.safetensors models/laya-base/model.safetensors 891102d372688fc2a094dac56a384bc537b87c63f21f9f3dac0be2b7cbc8d86c
  fetch $L/rl_agent_config.json models/laya-base/rl_agent_config.json ae287b56bbcf5f8c4f4541ae9dfd00c914c4c48b940b8398c3058af37ba92bbd
  fetch $L/tokenizer/tokenizer.json models/laya-base/tokenizer/tokenizer.json 6c8aaa9a542084f2457eab775d4eeb51f92a70c0fd9de28d5edb0ddec3c08d30
  fetch $L/tokenizer/tokenizer_config.json models/laya-base/tokenizer/tokenizer_config.json 50044de60daaa73df97d262e15a40d4faf0160e7d742df64b377877a1320dd12
  unpack $GH/ggml-org/llama.cpp/archive/refs/tags/b13688.tar.gz 4146db6214e011881251225e465b9349f93711bb74016a9c67600ec8972bb970 vendor/llama-src
  [[ -d vendor/train-venv ]] || uv venv -q --python "$PY" vendor/train-venv
  uv pip install -q --python vendor/train-venv/bin/python 'laya==0.6.0' sentencepiece ./vendor/llama-src/gguf-py
fi
echo "Done. Next: scripts/build-mac.sh"
