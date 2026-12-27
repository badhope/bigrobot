#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
SOURCES=("$ROOT/src/top/badhope/bigrobot/ShellUtils.java" "$ROOT/test/ShellUtilsTest.java")
if command -v javac >/dev/null 2>&1; then
  javac -encoding UTF-8 -d "$BUILD" "${SOURCES[@]}"
else
  : "${ECJ_JAR:?请设置 ECJ_JAR 指向 ecj jar（无 javac 时用于跑 JVM 单测）}"
  java -jar "$ECJ_JAR" -source 8 -target 8 -encoding UTF-8 -nowarn -d "$BUILD" "${SOURCES[@]}"
fi
java -cp "$BUILD" top.badhope.bigrobot.ShellUtilsTest
