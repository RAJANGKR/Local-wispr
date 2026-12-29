#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/module-cache build/tests
swiftc -swift-version 5 -target arm64-apple-macosx14.0 -module-cache-path build/module-cache \
  -framework ServiceManagement -framework SwiftUI \
  native/LoginItemController.swift tests/LoginItemTests.swift -o build/tests/login-item-tests
build/tests/login-item-tests
swiftc -swift-version 5 -target arm64-apple-macosx14.0 -module-cache-path build/module-cache \
  -framework Carbon -framework AppKit -framework SwiftUI -framework Security \
  native/DesktopBackend.swift native/TextInsertion.swift native/GeminiCredentials.swift tests/DesktopDataTests.swift \
  -o build/tests/desktop-data-tests
build/tests/desktop-data-tests
