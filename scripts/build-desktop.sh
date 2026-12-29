#!/bin/sh
# Build a local development .app using the installed Swift toolchain.
set -eu
cd "$(dirname "$0")/.."
app="build/VoiceDock.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/module-cache
cp native/assets/VoiceDock.icns "$app/Contents/Resources/VoiceDock.icns"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>VoiceDock</string>
  <key>CFBundleDisplayName</key><string>VoiceDock</string>
  <key>CFBundleIdentifier</key><string>local.dictation.voicedock</string>
  <key>CFBundleExecutable</key><string>VoiceDock</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>4</string>
  <key>CFBundleIconFile</key><string>VoiceDock.icns</string>
  <key>CFBundleShortVersionString</key><string>0.3.0</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSMicrophoneUsageDescription</key><string>VoiceDock records speech only when you start dictation.</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
swiftc -swift-version 5 -target arm64-apple-macosx14.0 -module-cache-path build/module-cache \
    -framework Carbon -framework AppKit -framework SwiftUI -framework ServiceManagement -framework Security \
    native/DesktopApp.swift native/DesktopBackend.swift native/RecordingIndicator.swift native/TextInsertion.swift native/LoginItemController.swift native/GeminiCredentials.swift \
    -o "$app/Contents/MacOS/VoiceDock"
/usr/bin/codesign --force --sign - "$app"
printf '%s\n' "Built $app" "Launch with: open $app"
