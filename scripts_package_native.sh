#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

APP_NAME="x2notion"
SWIFT_CONFIGURATION="${SWIFT_CONFIGURATION:-release}"
SKIP_SWIFT_BUILD="${SKIP_SWIFT_BUILD:-0}"
APP_ICON_PNG="${APP_ICON_PNG:-$ROOT_DIR/Assets/AppIcon.png}"
APP_BUNDLE="dist-native/${APP_NAME}.app"
CONTENTS_DIR="$APP_BUNDLE/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
BACKEND_DIR="$RESOURCES_DIR/Backend"
RUNTIME_DIR="$RESOURCES_DIR/Runtime"

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  for candidate in \
    "$ROOT_DIR/.venv312/bin/python" \
    "$ROOT_DIR/.venv-macos/bin/python" \
    "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3" \
    "/opt/homebrew/bin/python3.12" \
    "/opt/homebrew/bin/python3"; do
    if [[ -x "$candidate" ]]; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi

if [[ -z "$PYTHON_BIN" ]]; then
  echo "No suitable Python interpreter found. Set PYTHON_BIN=/path/to/python" >&2
  exit 1
fi

echo "Using Python: $PYTHON_BIN"

if [[ "$SKIP_SWIFT_BUILD" != "1" ]]; then
  echo "Building Swift app ($SWIFT_CONFIGURATION)..."
  swift build -c "$SWIFT_CONFIGURATION"
fi

rm -rf "$APP_BUNDLE"
mkdir -p "$MACOS_DIR" "$BACKEND_DIR" "$RUNTIME_DIR"

SWIFT_BIN_DIR="$(swift build -c "$SWIFT_CONFIGURATION" --show-bin-path)"
if [[ -f "$SWIFT_BIN_DIR/$APP_NAME" ]]; then
  cp "$SWIFT_BIN_DIR/$APP_NAME" "$MACOS_DIR/$APP_NAME"
else
  echo "Swift binary not found at $SWIFT_BIN_DIR/$APP_NAME" >&2
  exit 1
fi
chmod +x "$MACOS_DIR/$APP_NAME"

cp backend_api.py importer.py notion_utils.py selection_policy.py "$BACKEND_DIR/"

if [[ -d "$ROOT_DIR/.venv312" ]]; then
  echo "Reusing existing .venv312 runtime..."
  cp -R "$ROOT_DIR/.venv312" "$RUNTIME_DIR/venv"
elif [[ -d "$ROOT_DIR/.venv-macos" ]]; then
  echo "Reusing existing .venv-macos runtime..."
  cp -R "$ROOT_DIR/.venv-macos" "$RUNTIME_DIR/venv"
else
  echo "Creating runtime venv..."
  "$PYTHON_BIN" -m venv "$RUNTIME_DIR/venv"
  "$RUNTIME_DIR/venv/bin/pip" install -r requirements.txt >/tmp/xtn_pack_pip.log 2>&1 || {
    cat /tmp/xtn_pack_pip.log >&2
    exit 1
  }
fi

echo "Ensuring runtime dependencies are installed..."
"$RUNTIME_DIR/venv/bin/pip" install -r requirements.txt >/tmp/xtn_pack_pip.log 2>&1 || {
  cat /tmp/xtn_pack_pip.log >&2
  exit 1
}

cat > "$RUNTIME_DIR/python" <<'PYEOF'
#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$SCRIPT_DIR/venv/bin/python" "$@"
PYEOF
chmod +x "$RUNTIME_DIR/python"

ICON_PLIST_ENTRY=""
if [[ -f "$APP_ICON_PNG" ]]; then
  if ! command -v sips >/dev/null 2>&1 || ! command -v iconutil >/dev/null 2>&1; then
    echo "Warning: App icon PNG found but sips/iconutil missing; skipping icon generation." >&2
  else
    if ! sips -g pixelWidth -g pixelHeight "$APP_ICON_PNG" >/tmp/xtn_icon_probe.log 2>&1; then
      cat /tmp/xtn_icon_probe.log >&2
      echo "Warning: Failed to inspect icon PNG; skipping icon generation." >&2
    else
      width="$(awk '/pixelWidth:/{print $2}' /tmp/xtn_icon_probe.log | tail -n1)"
      height="$(awk '/pixelHeight:/{print $2}' /tmp/xtn_icon_probe.log | tail -n1)"
      if [[ "$width" != "1024" || "$height" != "1024" ]]; then
        echo "Warning: $APP_ICON_PNG is ${width}x${height}; expected 1024x1024. Skipping icon generation." >&2
      else
        ICONSET_TMP_DIR="$(mktemp -d /tmp/xtn_iconset.XXXXXX)"
        ICONSET_DIR="${ICONSET_TMP_DIR}.iconset"
        mv "$ICONSET_TMP_DIR" "$ICONSET_DIR"
        cp "$APP_ICON_PNG" "$ICONSET_DIR/icon_512x512@2x.png"
        sips -z 16 16 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_16x16.png" >/dev/null
        sips -z 32 32 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_16x16@2x.png" >/dev/null
        sips -z 32 32 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_32x32.png" >/dev/null
        sips -z 64 64 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_32x32@2x.png" >/dev/null
        sips -z 128 128 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_128x128.png" >/dev/null
        sips -z 256 256 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_128x128@2x.png" >/dev/null
        sips -z 256 256 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_256x256.png" >/dev/null
        sips -z 512 512 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_256x256@2x.png" >/dev/null
        sips -z 512 512 "$APP_ICON_PNG" --out "$ICONSET_DIR/icon_512x512.png" >/dev/null
        if iconutil -c icns "$ICONSET_DIR" -o "$RESOURCES_DIR/AppIcon.icns" >/tmp/xtn_iconutil.log 2>&1; then
          ICON_PLIST_ENTRY='  <key>CFBundleIconFile</key>
  <string>AppIcon</string>'
          echo "App icon generated: $RESOURCES_DIR/AppIcon.icns"
        else
          cat /tmp/xtn_iconutil.log >&2
          echo "Warning: iconutil failed; skipping app icon." >&2
        fi
        rm -rf "$ICONSET_DIR"
      fi
    fi
  fi
fi

cat > "$CONTENTS_DIR/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>x2notion</string>
  <key>CFBundleIdentifier</key>
  <string>com.local.x2notion</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>x2notion</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
${ICON_PLIST_ENTRY}
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

echo -n "APPL????" > "$CONTENTS_DIR/PkgInfo"

if command -v codesign >/dev/null 2>&1; then
  xattr -cr "$APP_BUNDLE" || true
  codesign --force --deep --sign - "$APP_BUNDLE" >/tmp/xtn_codesign.log 2>&1 || {
    cat /tmp/xtn_codesign.log >&2
    echo "Warning: codesign failed; app may still run locally." >&2
  }
fi

echo "Packaged app: $APP_BUNDLE"
