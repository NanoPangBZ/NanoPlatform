#!/bin/sh
# Run on Linux or macOS with the build dependencies installed.
set -eu
cd "$(dirname "$0")/.."
for launcher in ./build.sh ./build_mac.sh; do
    echo "Checking $launcher"
    output=$("$launcher" --language en --target develop --dry-run </dev/null)
    printf '%s\n' "$output" | grep -F 'make -j 8 TARGET=develop DEBUG=0 UNIT_TEST=0'
    output=$("$launcher" --language en --target develop --config debug --full --unit-test --ozone --dry-run </dev/null)
    printf '%s\n' "$output" | grep -F 'make TARGET=develop clean'
    printf '%s\n' "$output" | grep -F 'make -j 8 TARGET=develop DEBUG=1 UNIT_TEST=1'
    status=0
    "$launcher" --target invalid-target </dev/null 2>/dev/null || status=$?
    test "$status" -eq 2
done
