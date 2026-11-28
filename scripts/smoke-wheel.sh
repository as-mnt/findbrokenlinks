#!/usr/bin/env bash
# Install the built wheel into a clean venv and check that it works outside the
# source tree. The editable install used by the test suite reads files straight
# from src/, so it cannot notice a file missing from the wheel; this can.
#
# Checks: --version matches the installed metadata, the built-in soft-404
# patterns shipped (load_patterns() silently skips a missing builtin.yaml, so a
# crawl alone would not notice), and a crawl of tests/fixtures/site exits 1 with
# exactly one finding: HTTP_ERROR 404 on missing.html. The finding is checked,
# not counted: an unreachable start page is one error-level finding too.
#
# Usage: scripts/smoke-wheel.sh DIST_DIR   (PYTHON=python3.12 to pick the interpreter)
# Used by `make package` and the CI job `package`.
set -euo pipefail

dist_dir=${1:?usage: smoke-wheel.sh DIST_DIR}
python=${PYTHON:-python3}
repo_root=$(cd "$(dirname "$0")/.." && pwd)
site="$repo_root/tests/fixtures/site"

work=$(mktemp -d)
server_pid=
cleanup() {
    if [ -n "$server_pid" ]; then kill "$server_pid" 2>/dev/null || true; fi
    rm -rf "$work"
}
trap cleanup EXIT

shopt -s nullglob
wheels=("$dist_dir"/*.whl)
if [ ${#wheels[@]} -ne 1 ]; then
    echo "expected exactly one wheel in $dist_dir, found ${#wheels[@]}" >&2
    exit 1
fi
wheel=$(cd "$(dirname "${wheels[0]}")" && pwd)/$(basename "${wheels[0]}")

echo "--- installing $(basename "$wheel") into a clean venv"
"$python" -m venv "$work/venv"
"$work/venv/bin/python" -m pip install --quiet --disable-pip-version-check "$wheel"
py="$work/venv/bin/python"
fbl="$work/venv/bin/findbrokenlinks"
cd "$work"  # away from the source tree, so nothing is imported from src/

echo "--- --version"
expected=$("$py" -c 'from importlib.metadata import version; print(version("findbrokenlinks"))')
got=$("$fbl" --version)
if [ "$got" != "findbrokenlinks $expected" ]; then
    echo "--version printed '$got', expected 'findbrokenlinks $expected'" >&2
    exit 1
fi
echo "$got"

echo "--- built-in soft-404 patterns"
"$py" - <<'PY'
from findbrokenlinks.checks.soft_404_pattern import load_patterns

count = len(load_patterns())
assert count > 0, "no built-in soft-404 patterns: patterns/builtin.yaml is missing from the wheel"
print(f"{count} patterns")
PY

echo "--- crawl of tests/fixtures/site"
port=$("$py" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
"$py" -m http.server "$port" --bind 127.0.0.1 -d "$site" >"$work/http.log" 2>&1 &
server_pid=$!
base="http://127.0.0.1:$port/"
up=
for _ in $(seq 1 50); do
    if "$py" -c "import urllib.request; urllib.request.urlopen('$base', timeout=0.2)" 2>/dev/null; then
        up=1
        break
    fi
    sleep 0.1
done
if [ -z "$up" ]; then
    echo "the fixture server did not answer on $base" >&2
    cat "$work/http.log" >&2
    exit 1
fi

set +e
"$fbl" "$base" --format json -o "$work/report.json" --rate-limit 0 2>"$work/crawl.log"
code=$?
set -e
if [ "$code" -ne 1 ]; then
    echo "crawler exited with $code, expected 1 (one error-level finding)" >&2
    cat "$work/crawl.log" >&2
    exit 1
fi
"$py" - "$work/report.json" "$base" <<'PY'
import json
import sys

report = json.load(open(sys.argv[1], encoding="utf-8"))
found = [
    (f["link_url"], f["status"], [i["code"] for i in f["issues"]]) for f in report["findings"]
]
expected = [(sys.argv[2] + "missing.html", 404, ["HTTP_ERROR"])]
assert found == expected, f"findings {found}, expected {expected}"
print("exit 1, one finding: HTTP_ERROR 404 on missing.html")
PY

echo "wheel smoke test passed"
