#!/usr/bin/env bash
# Builds, signs and installs ~/Applications/LayaDive.app.
#
#   scripts/build-mac.sh          the app to use
#   scripts/build-mac.sh --dev    adds a command channel and logs, for scripts/try.py
#
# Everything LayaDive runs (its code, Python, the engines and the models) is copied into the app
# and sealed by the signature; the app refuses to start if any of it changes. The hardened runtime
# keeps other programs from loading code into it. A stable signature lets macOS keep the app's
# permissions across rebuilds: set LAYADIVE_SIGN_ID to choose an identity, "-" to sign ad hoc.
set -euo pipefail
cd "$(dirname "$0")/.."
DEV=()
[[ "${1:-}" == "--dev" ]] && DEV=(-D DEV)
PY="$(ls -d vendor/python/cpython-3.12.*-macos-aarch64-none | head -1)"
DEST="$HOME/Applications/LayaDive.app"
STAGE="$(mktemp -d)" # not in the project: macOS tags bundles on the Desktop in ways codesign refuses
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/LayaDive.app"
R="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$R/engines" "$R/models" build/modules "$HOME/Applications"
cp mac/Info.plist "$APP/Contents/Info.plist"

swiftc -O -swift-version 5 ${DEV[@]+"${DEV[@]}"} -target arm64-apple-macos14.0 -module-cache-path build/modules \
  mac/Sources/*.swift -o "$APP/Contents/MacOS/LayaDive"

SKIP=(--exclude=__pycache__ --exclude='*.pyc' --exclude=.claude --exclude=.DS_Store)
rsync -a "${SKIP[@]}" core/ "$R/core/"
rsync -a "${SKIP[@]}" --exclude=bin vendor/site/ "$R/site/"
rsync -a "${SKIP[@]}" --exclude=test --exclude=idlelib --exclude=tkinter --exclude=ensurepip --exclude=site-packages \
  --exclude=include --exclude=share --exclude='/lib/libtcl*' --exclude='/lib/libtk*' --exclude='/lib/tcl*' --exclude='/lib/tk*' --exclude='/lib/itcl*' --exclude='/lib/thread*' "$PY/" "$R/python/"
cp -a vendor/llama/llama-server vendor/llama/*.dylib vendor/llama/LICENSE "$R/engines/"
cp vendor/whisper-src/build/bin/whisper-server "$R/engines/"
cp models/ggml-base.en.bin models/speaker-campplus-en.onnx models/Ternary-Bonsai-2-4B-Q2_0.gguf "$R/models/"
if [[ -f models/laya-dive-q8.gguf ]]; then cp models/laya-dive-q8.gguf "$R/models/"; else cp models/Laya-Q8_0.gguf "$R/models/"; fi
xattr -cr "$APP"

ID="${LAYADIVE_SIGN_ID:-$(security find-identity -v -p codesigning | awk '/Apple Development/ {print $2; exit}')}"
[[ -n "$ID" ]] || { echo "No Apple Development certificate; signing ad hoc (permissions reset on each build)." >&2; ID="-"; }
codesign --force --timestamp=none --options runtime --entitlements mac/LayaDive.entitlements --identifier dev.layadive.mac -s "$ID" "$APP"
codesign --verify --strict "$APP"
rsync -a --delete "$APP/" "$DEST/"
codesign --verify --strict "$DEST" && echo "Installed $DEST ($(du -sh "$DEST" | cut -f1 | tr -d ' '))${DEV[0]:+ — DEVELOPMENT BUILD, do not leave installed}"
