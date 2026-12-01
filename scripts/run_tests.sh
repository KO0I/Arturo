#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
test_python="$(command -v python3)"
test_home="$(mktemp -d)"
trap 'rm -rf -- "$test_home"' EXIT
cd "$project_root"
env -i PATH="$PATH" HOME="$test_home" TMPDIR="$test_home" LANG=C.UTF-8 TZ=UTC \
    "$test_python" -I tests/run.py "$@"
