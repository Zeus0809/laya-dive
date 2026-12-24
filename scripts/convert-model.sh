#!/usr/bin/env bash
# Turns the fine-tuned checkpoint into the 8-bit file llama.cpp serves.
set -euo pipefail
cd "$(dirname "$0")/.."
vendor/train-venv/bin/python vendor/llama-src/convert_hf_to_gguf.py models/laya-dive-hf --outtype q8_0 --outfile models/laya-dive-q8.gguf
