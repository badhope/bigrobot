#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
SOURCES=("$ROOT/src/top/badhope/bigrobot/ShellUtils.java" "$ROOT/test/ShellUtilsTest.java")
LIB_JAR="$ROOT/libs/minimal-json-0.9.5.jar"
[ -f "$LIB_JAR" ] || { echo "缺少依赖：$LIB_JAR" >&2; exit 1; }
if command -v javac >/dev/null 2>&1; then
  javac -encoding UTF-8 -cp "$LIB_JAR" -d "$BUILD" "${SOURCES[@]}"
else
  : "${ECJ_JAR:?请设置 ECJ_JAR 指向 ecj jar（无 javac 时用于跑 JVM 单测）}"
  java -jar "$ECJ_JAR" -source 8 -target 8 -encoding UTF-8 -nowarn -cp "$LIB_JAR" -d "$BUILD" "${SOURCES[@]}"
fi
java -cp "$BUILD:$LIB_JAR" top.badhope.bigrobot.ShellUtilsTest
