#!/usr/bin/env bash
# Run all dev tests from the project root.
# Usage: bash logs/dev_tests/run_all.sh [--fast]
#
# --fast  skips the 5000-row load tests (saves ~2s)

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_ROOT"

# Activate venv if present
if [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
elif [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
fi

FAST=${1:-}
PASS=0
FAIL=0
ERRORS=()

run_test() {
    local file="$1"
    local name
    name=$(basename "$file")
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  $name"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    if python "$file"; then
        PASS=$((PASS + 1))
    else
        FAIL=$((FAIL + 1))
        ERRORS+=("$name")
    fi
}

TEST_DIR="$SCRIPT_DIR"

run_test "$TEST_DIR/test_01_concurrent_csv.py"
run_test "$TEST_DIR/test_02_sheets_retry.py"
run_test "$TEST_DIR/test_03_corrupt_csv.py"
run_test "$TEST_DIR/test_04_access_control.py"
run_test "$TEST_DIR/test_05_csv_injection.py"
run_test "$TEST_DIR/test_06_image_security.py"
run_test "$TEST_DIR/test_07_csrf.py"
run_test "$TEST_DIR/test_08_load.py"

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  SUMMARY: $PASS test files passed, $FAIL failed"
if [ ${#ERRORS[@]} -gt 0 ]; then
    echo "  FAILED FILES:"
    for e in "${ERRORS[@]}"; do
        echo "    ✗ $e"
    done
fi
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

[ $FAIL -eq 0 ]
