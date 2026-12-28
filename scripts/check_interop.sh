#!/bin/sh
# Compile the phone's real network code without building an Android package.
set -eu
cd "$(dirname "$0")/.."
mode=${1:-}
case "$mode" in
    ""|--hotspot) ;;
    *) echo "Usage: sh scripts/check_interop.sh [--hotspot]" >&2; exit 2 ;;
esac
cache=${GRADLE_USER_HOME:-"$HOME/.gradle"}
json=${JSON_JAR:-}
if [ -z "$json" ]; then
    version=$(sed -n 's/.*"org.json:json:\([^"]*\)".*/\1/p' android/app/build.gradle.kts)
    for jar in "$cache"/caches/modules-2/files-2.1/org.json/json/"$version"/*/"json-$version.jar"; do
        if [ -f "$jar" ]; then json=$jar; break; fi
    done
fi
if [ ! -f "$json" ]; then
    echo "Run :app:testDebugUnitTest first or set JSON_JAR to the org.json jar." >&2
    exit 1
fi
java=${JAVA_HOME:+$JAVA_HOME/bin/}java
lib=${GRADLE_HOME:-}/lib
if [ -z "${GRADLE_HOME:-}" ]; then
    for dir in "$cache"/wrapper/dists/gradle-9.6.0-*/*/gradle-9.6.0/lib; do
        if [ -d "$dir" ]; then lib=$dir; break; fi
    done
fi
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
src=android/app/src/main/java/com/inputbridge/android
set -- scripts/InteropPhone.kt "$src"/net/*.kt "$src"/protocol/*.kt "$src"/qr/*.kt
if command -v kotlinc >/dev/null 2>&1; then
    kotlinc -classpath "$json" -include-runtime -d "$tmp/phone.jar" "$@"
    classpath="$tmp/phone.jar:$json"
else
    set_compiler_path() {
        if [ "$#" != 1 ] || [ ! -f "$1" ]; then
            echo "Install kotlinc or set GRADLE_HOME to the unpacked Gradle 9.6.0 distribution." >&2
            exit 1
        fi
        deps="$json:$1"
    }
    set_compiler_path "$lib"/kotlin-stdlib-[0-9]*.jar
    "$java" -cp "$lib/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect \
        -classpath "$deps" -d "$tmp/classes" "$@"
    classpath="$tmp/classes:$deps"
fi
if [ "$mode" = --hotspot ]; then
    # An isolated network namespace owns both addresses. No host routes change.
    unshare -Urn sh -ec '
        ip link set lo up
        ip address add 10.254.213.41/24 dev lo
        ip address add 10.254.213.1/24 dev lo
        exec python3 scripts/test_interop.py --hotspot "$@"
    ' sh "$java" -cp "$classpath" InteropPhoneKt
else
    python3 scripts/test_interop.py "$java" -cp "$classpath" InteropPhoneKt
fi
