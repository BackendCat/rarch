#!/bin/bash
# All tests that need no network, on Arch Linux as an ordinary user. RARCH names another rarch than the one of this folder.
# With a folder: also those with real packages, which it keeps there (3 GB, about fifteen minutes the first time).
set -euo pipefail
unset CDPATH
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
python3 tests/readme.py
python3 tests/scripts.py
python3 tests/progress.py
python3 tests/heads.py
python3 tests/judge.py
python3 tests/batches.py
python3 tests/hook.py
python3 tests/outcomes.py
python3 tests/upgrade.py
if [ $# -gt 0 ]; then
  python3 tests/real.py "$1/real"
  tests/live.sh "$1/live"
fi
