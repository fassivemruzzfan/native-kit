#!/usr/bin/env bash
# Runs the private typed route inside the actual patched compiler sources before CLI eligibility.
# It is a genuine Intel/Apple CI check: never issue a passing receipt on Linux or Rosetta.
set -euo pipefail
[[ $# -eq 3 ]] || { echo 'usage: test-k2-intel-program.sh SELF-BUILT-BLOOD PATCHED-BLOOD-SOURCE MATCHING-STD-STORE' >&2; exit 2; }
compiler="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
src="$(cd "$2" && pwd -P)"
stdlib="$(cd "$3" && pwd -P)"
[[ -x "$compiler" && -s "$stdlib/sysroot.k2" && -f "$src/compiler/emit/dev/intel_program_darwin_tests.blood" ]]
[[ $(uname -sm) == 'Darwin x86_64' && $(/usr/sbin/sysctl -in sysctl.proc_translated 2>/dev/null || true) != 1 && $(/usr/sbin/sysctl -n machdep.cpu.vendor) == GenuineIntel ]] ||
    { echo 'requires a genuine Intel Mac; no translated or cross execution' >&2; exit 1; }
version=$(/usr/bin/sw_vers -productVersion)
[[ ${version%%.*} -ge 14 ]]
tmp=$(mktemp -d "${TMPDIR:-/tmp}/blood-k2-intel-gate.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
export BLOOD_STD_STORE="$stdlib" BLOOD_CPU=generic BLOOD_JOBS=1 BLOOD_THREADS=1 MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_NO_VERDICT_CACHE=1
# The test harness binary is an ordinary upstream build. The *subject* dispatch under test
# is K2 -> typed MacX64 -> signed Program, selected privately with strict refusal.
export BLOOD_DEV_BACKEND=llvm
unset BLOOD_DEV_JIT BLOOD_DEV_STANDALONE BLOOD_DEV_FRESH BLOOD_DEV_PROVISION BLOOD_DEV_STRICT
name='blood.emit.K2 Intel Darwin private Program runs cold, unchanged and reader-edited signed binaries on Intel'
cd "$src"
"$compiler" --db "$tmp/db" --json test --engine native --timeout 300 -k "$name" --exact > "$tmp/receipt.json" || { cat "$tmp/receipt.json" >&2; exit 1; }
jq -e --arg n "$name" '
  .route=="query-v2" and .ok and .picked==1 and .executed==1 and .cached==0 and .passed==1 and .failed==0 and .refused==0 and
  (.choices|length)==1 and .choices[0].name==$n and .choices[0].engine=="native" and .choices[0].cached==false and
  .choices[0].observation.stop=="Complete" and .choices[0].observation.ran==1
' "$tmp/receipt.json" >/dev/null || { cat "$tmp/receipt.json" >&2; exit 1; }
printf 'PASS: native macOS %s Intel K2 private Program cold, stable warm, incremental output edit, and signed Apple execution.\n' "$version"
