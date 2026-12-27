#!/bin/sh
# Recreate both the master PNG and macOS's multi-resolution icon resource.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/module-cache native/assets
swiftc -swift-version 5 -module-cache-path build/module-cache scripts/render-icon.swift -o build/render-icon
build/render-icon native/assets/VoiceDockIcon.png
iconset="build/VoiceDock.iconset"
mkdir -p "$iconset"
for size in 16 32 128 256 512; do
    /usr/bin/sips -z "$size" "$size" native/assets/VoiceDockIcon.png --out "$iconset/icon_${size}x${size}.png" >/dev/null
    doubled=$((size * 2))
    /usr/bin/sips -z "$doubled" "$doubled" native/assets/VoiceDockIcon.png --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
# Package the pre-rendered PNGs into the native ICNS container. Unlike
# iconutil, this also works in restricted/headless build sessions.
python3 - "$iconset" native/assets/VoiceDock.icns <<'PYICON'
from pathlib import Path
import struct
import sys

iconset, output = map(Path, sys.argv[1:])
formats = {
    "icp4": "icon_16x16.png", "icp5": "icon_32x32.png",
    "icp6": "icon_32x32@2x.png", "ic07": "icon_128x128.png",
    "ic08": "icon_256x256.png", "ic09": "icon_512x512.png",
    "ic10": "icon_512x512@2x.png", "ic11": "icon_16x16@2x.png",
    "ic12": "icon_32x32@2x.png", "ic13": "icon_128x128@2x.png",
    "ic14": "icon_256x256@2x.png",
}
chunks = []
for kind, filename in formats.items():
    data = (iconset / filename).read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    chunks.append(kind.encode("ascii") + struct.pack(">I", len(data) + 8) + data)
body = b"".join(chunks)
output.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)
PYICON
printf '%s\n' "Built native/assets/VoiceDock.icns"
