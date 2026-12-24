#!/bin/sh
# A small opt-in integration harness. No bootstrap executable or system installation replaced.
# Usage: emit.sh /path/to/patched/Blood/source /path/to/host/blood /empty/output-dir
set -eu
[ "$#" -eq 3 ] || { echo 'usage: emit.sh PATCHED_BLOOD_SOURCE HOST_BLOOD EMPTY_OUTPUT_DIR' >&2; exit 2; }
src=$(cd "$1" && pwd -P)
host=$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")
h=$(cd "$(dirname "$0")" && pwd -P)
mkdir -p "$3"; out=$(cd "$3" && pwd -P)
[ -x "$host" ] && [ -f "$src/compiler/asm/darwin_x64_cold_tests.blood" ] && [ ! -e "$out/cold-entry.o" ] && [ ! -e "$out/cold-callee.o" ] || exit 2
w=$(mktemp -d "${TMPDIR:-/tmp}/blood-intel-cold-proof.XXXXXXXX")
trap 'rm -rf "$w"' EXIT HUP INT TERM
sh "$src/tools/stage-bootstrap-ws.sh" "$w/ws" "$src"
cp "$h/lower_x64_cold_proof.blood" "$w/ws/compiler/asm/lower_x64_cold_proof.blood"
export BLOOD_JOBS=1 BLOOD_THREADS=1 BLOOD_OBJ_CACHE=0 BLOOD_CPU=generic
(cd "$w/ws"; "$host" --db "$w/db" load --stage-only .; "$host" --db "$w/db" --json build compiler.cold_fixture_main --opt=0 -o "$w/probe")
(cd "$out"; "$w/probe")
test -s "$out/cold-entry.o" && test -s "$out/cold-callee.o"
