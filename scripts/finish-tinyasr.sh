#!/bin/sh
# Run from the user's Terminal after installing the new app.
set -eu
cd "$(dirname "$0")/.."
app="/Applications/VoiceDock.app"
resources="$app/Contents/Resources"
runtime="$resources/PythonRuntime"
test "$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$app/Contents/Info.plist")" = local.dictation.voicedock
if [ ! -f "$resources/TinyASR/en-ru-uk.gz" ]; then
    echo "Install the new VoiceDock from dist first. Whisper files have been kept."
    exit 1
fi
/usr/bin/codesign --verify --strict "$app"
PYTHONHOME="$runtime" "$runtime/bin/python3.13" -s -P -B - <<'PY'
from dictation.tiny_engine import PACKS, Preview, load
for code, pack in PACKS.items():
    if code not in load(pack).languages:
        raise RuntimeError("Missing pack for " + code)
preview = Preview(None, lambda _: None)
preview.close()
print("Installed TinyASR packs verified.")
PY
.venv313/bin/hf cache rm model/mlx-community/whisper-small-mlx model/mlx-community/whisper-tiny --yes
