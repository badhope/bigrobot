#!/usr/bin/env bash
# BigRobot Console Android WebView 客户端构建脚本（零 Gradle / 零 AndroidX）
# 需要：Android SDK build-tools 35.0.0 + platforms/android-35；javac 或 ECJ jar；签名 keystore
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
BT="$ANDROID_HOME/build-tools/35.0.0"
PLATFORM="$ANDROID_HOME/platforms/android-35/android.jar"
OUT_DIR="${1:-$ROOT/../release}"
BUILD_DIR="$ROOT/build"
VERSION_NAME="1.2.4"
VERSION_CODE="124"
ECJ_JAR="${ECJ_JAR:-}"
MINIMAL_JSON_JAR="$ROOT/libs/minimal-json-0.9.5.jar"

: "${BIGROBOT_KS:?请设置 BIGROBOT_KS 指向签名 keystore（私有区，不入仓库）}"
: "${BIGROBOT_KS_PASS:?请设置 BIGROBOT_KS_PASS}"
export BIGROBOT_KS_PASS
export BIGROBOT_KEY_PASS="${BIGROBOT_KEY_PASS:-$BIGROBOT_KS_PASS}"

for t in aapt2 d8 zipalign apksigner; do
  [ -x "$BT/$t" ] || { echo "缺少 Android build-tools 工具：$BT/$t" >&2; exit 1; }
done
[ -f "$PLATFORM" ] || { echo "缺少 Android platform jar：$PLATFORM" >&2; exit 1; }
[ -f "$MINIMAL_JSON_JAR" ] || { echo "缺少 Android 依赖：$MINIMAL_JSON_JAR" >&2; exit 1; }

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex" "$OUT_DIR"

echo "[1/6] aapt2 compile"
"$BT/aapt2" compile --dir "$ROOT/res" -o "$BUILD_DIR/res.zip"

echo "[2/6] aapt2 link"
"$BT/aapt2" link -o "$BUILD_DIR/base.apk" \
  -I "$PLATFORM" \
  --manifest "$ROOT/AndroidManifest.xml" \
  -R "$BUILD_DIR/res.zip" \
  --java "$BUILD_DIR/gen" \
  --auto-add-overlay

echo "[3/6] compile java"
if command -v javac >/dev/null 2>&1; then
  javac -encoding UTF-8 -source 8 -target 8 -Xlint:-options \
    -bootclasspath "$PLATFORM" -cp "$MINIMAL_JSON_JAR" -d "$BUILD_DIR/classes" \
    $(find "$ROOT/src" "$BUILD_DIR/gen" -name '*.java')
else
  [ -n "$ECJ_JAR" ] && [ -f "$ECJ_JAR" ] || { echo "缺少 javac，且未设置有效的 ECJ_JAR" >&2; exit 1; }
  java -jar "$ECJ_JAR" -source 8 -target 8 -bootclasspath "$PLATFORM" -cp "$MINIMAL_JSON_JAR" -encoding UTF-8 -nowarn \
    -d "$BUILD_DIR/classes" \
    $(find "$ROOT/src" "$BUILD_DIR/gen" -name '*.java')
fi

echo "[4/6] d8"
"$BT/d8" --release --lib "$PLATFORM" --min-api 26 --output "$BUILD_DIR/dex" \
  $(find "$BUILD_DIR/classes" -name '*.class') \
  "$MINIMAL_JSON_JAR"

echo "[5/6] package + zipalign"
( cd "$BUILD_DIR/dex" && zip -qj ../base.apk classes.dex )
"$BT/zipalign" -f -p 4 "$BUILD_DIR/base.apk" "$BUILD_DIR/aligned.apk"

APK_OUT="$OUT_DIR/BigRobotConsole-${VERSION_NAME}-android.apk"
echo "[6/6] apksigner sign + verify"
"$BT/apksigner" sign \
  --ks "$BIGROBOT_KS" \
  --ks-key-alias "${BIGROBOT_KEY_ALIAS:-bigrobot}" \
  --ks-pass env:BIGROBOT_KS_PASS \
  --key-pass env:BIGROBOT_KEY_PASS \
  --out "$APK_OUT" \
  "$BUILD_DIR/aligned.apk"
"$BT/apksigner" verify --verbose --print-certs "$APK_OUT" | sed -n '1,14p'
"$BT/aapt2" dump badging "$APK_OUT" | grep -E '^(package|application-label|sdkVersion|targetSdkVersion|launchable-activity)' || true
ls -lh "$APK_OUT"
echo "APK 输出：$APK_OUT"
