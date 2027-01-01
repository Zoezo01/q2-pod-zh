#!/bin/sh
# Before a push: what CI runs that needs no stock ZIP (tests.yml with its mypy and format check,
# firmware.yml's test/fw and tidy).
# --full adds a --dev build and every suite that reads one (tools/release.py suites; test/thirdparty.py
# among them needs bwrap, qemu-mipsel and the network), the host suites and test/fw under ASan. PY names a
# Python with test/unit's requirements and mypy (docs/building.md#type-check).
# Usage: tools/check.sh [--full [stock.zip]]
set -eu
cd "$(dirname "$0")/.."
PY=${PY:-python3}

"$PY" -m mypy tools test/unit
"$PY" -m mypy test/fw # its own run: test/unit has a conftest module too
"$PY" -m coverage run -m pytest test/unit -q
"$PY" -m coverage report >/dev/null || { "$PY" -m coverage report; exit 1; } # under pyproject.toml's floor
"$PY" -m pytest test/fw -q
PY="$PY" tools/tidy.sh
tools/format.sh --check

[ "${1:-}" = --full ] || exit 0
zip=${2:-Q2 Firmware V1.39.zip}
out=dist/dev-$("$PY" -c 'import sys; sys.path.insert(0, "tools"); import build; print(build.source_sha256()[:12])')
# The build of these sources (build.source_sha256, the hash test/patch.py checks the build against), whatever
# the commit, if one is there already: an edit not yet committed builds anew, and a commit, rebase or amend
# that leaves the build's sources alone reuses it, so the build checked is the one installed.
# Every state of the sources gets a dist/dev-HASH folder of some 320 MB, a failed build's too, so the ones no
# check used for a day go. A folder named any other way is left alone.
# ponytail: a change the source hash leaves out (requirements.txt's pins, such as fonttools, which the build
# subsets fonts with; the clang or ImageMagick installed) reuses the build: delete its folder to rebuild.
[ -e "$out/update.tar" ] || "$PY" tools/build.py "$zip" --dev --out "$out"
touch "$out"
find dist -maxdepth 1 -type d -regex 'dist/dev-[0-9a-f]*' -mtime +0 -exec rm -rf {} +
"$PY" -c 'import pathlib, sys; sys.path.insert(0, "tools"); import release; release.suites(pathlib.Path(sys.argv[1]).resolve())' "$out"
for t in library_scope coverflow_position chapters; do "$PY" "test/$t.py"; done
asan=$(cc -print-file-name=libasan.so)
export Q2_FW_SANITIZE=1 ASAN_OPTIONS=detect_leaks=0:allocator_may_return_null=1:quarantine_size_mb=64
# ASan keeps about 0.8 MB for each test's load of fw.so until its process ends: one build, a few files a process.
fw=$(mktemp -d)
trap 'rm -rf "$fw"' EXIT
"$PY" -c 'import pathlib, sys; sys.path.insert(0, "test/fw"); import host
host.build(pathlib.Path(sys.argv[1]), host.flags())' "$fw"
jobs=2
[ "${Q2_JOBS:-}" != 1 ] || jobs=1
# Separate bases keep parallel pytest sessions from unlinking the same pytest-current symlink.
printf '%s\n' test/fw/test_*.py | Q2_FW_LIBRARY="$fw/fw.so" ASAN="$asan" \
    xargs -P "$jobs" -n 4 sh -c 'LD_PRELOAD="$ASAN" exec "$0" -m pytest -q --basetemp="${Q2_FW_LIBRARY%/*}/pytest-$$" "$@"' "$PY"
echo "check.sh --full: all passed ($out)"
