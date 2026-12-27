#!/bin/sh
# Compile the local helper using Apple's installed Swift compiler.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/module-cache
swiftc -swift-version 5 -target arm64-apple-macosx14.0 \
  -module-cache-path build/module-cache -framework Carbon \
  native/HotkeyHelper.swift native/TextInsertion.swift -o build/hotkey-helper
printf '%s\n' "Built build/hotkey-helper"
