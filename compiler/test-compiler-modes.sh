#!/usr/bin/env bash
# End-user PGO/ThinLTO release and query-store regression on the extracted compiler.
# Only the default (real Intel Mac) mode is an acceptance test for the Darwin port.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
export LC_ALL=C BLOOD_OBJ_CACHE=0 BLOOD_CPU=generic
case ${1:-} in
  '') [[ $# == 0 && $(uname -sm) == 'Darwin x86_64' ]] || { echo 'requires native Intel macOS' >&2; exit 2; }
      [[ $(sysctl -in sysctl.proc_translated 2>/dev/null || true) != 1 ]] || { echo 'Rosetta is not an Intel host' >&2; exit 2; }
      os=$(sw_vers -productVersion); [[ ${os%%.*} -ge 14 ]] || exit 2
      export MACOSX_DEPLOYMENT_TARGET=14.0
      profdata=$(xcrun --find llvm-profdata);;
  --linux-smoke) [[ $# == 1 && $(uname -sm) == 'Linux x86_64' ]] || exit 2
      echo 'Control: Linux x86_64 only; not a Darwin acceptance run.'
      profdata=$(command -v "${LLVM_PROFDATA:-llvm-profdata}");;
  *) echo "usage: bash $0 [--linux-smoke]" >&2; exit 2;;
esac
blood=$(command -v "${BLOOD:-blood}")
blood=$(cd "$(dirname "$blood")" && pwd -P)/$(basename "$blood")
tmp=$(mktemp -d "${TMPDIR:-/tmp}/native-kit-compiler-modes.XXXXXXXX")
trap 'chmod -R u+rwX "$tmp" 2>/dev/null || :; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/app/src" "$tmp/raw" "$tmp/home"
export HOME="$tmp/home" BLOOD_JOBS=1 BLOOD_THREADS=1
unset BLOOD_STD_STORE B2_STD_STORE BLOOD_DB B2_DB LLVM_PROFILE_FILE BLOOD_PGO_USE BLOOD_PGO_GENERATE
# Observe the installed compiler's real driver argv on Intel. A forwarded
# SDKROOT alone cannot mask a missing explicit sysroot in a cold release link.
if [[ $(uname -s) == Darwin ]]; then
  mkdir -p "$tmp/observed" "$tmp/tool"
  export NK_REAL_CLANG=$(xcrun --sdk macosx --find clang)
  sdk=$(xcrun --sdk macosx --show-sdk-path)
  [[ $sdk = /* && -r "$sdk/usr/lib/libSystem.tbd" && -x "$NK_REAL_CLANG" ]]
  ln -s "$sdk" "$tmp/Selected macOS SDK"
  export SDKROOT="$tmp/Selected macOS SDK" NK_CC_LOG="$tmp/observed"
  export BLOOD_CC="$tmp/tool/clang" BLOOD_RELEASE_CC=clang
  cat > "$BLOOD_CC" <<'PY_CC'
#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if "-o" in args:
    (Path(os.environ["NK_CC_LOG"]) / str(os.getpid())).write_text(json.dumps(args))
os.environ.pop("SDKROOT", None)
p = os.environ["NK_REAL_CLANG"]
os.execv(p, [p, *args])
PY_CC
  chmod +x "$BLOOD_CC"
fi
cd "$tmp/app"
printf '%s\n' 'Package { name: "app", src: "src", entry: "app.main", batches: [Batch { name: "app", include: ["src/"] }] }' > package.blood
printf '%s\n' 'namespace app;' 'pub fn main() -> u8 { 37 }' > src/main.blood
expected_exit() { local expected=$1 rc=0; shift; "$@" || rc=$?; [[ $rc == "$expected" ]] || { echo "$*: exited $rc, expected $expected" >&2; return 1; }; }
build() {
  "$blood" --db "$tmp/db" --json build app.main --release --lto thin "$@" > "$tmp/build.json" || { cat "$tmp/build.json" >&2; return 1; }
  jq -e '.ok == true and .route == "query-v2"' "$tmp/build.json" >/dev/null
}
# Match upstream's Darwin release gates on a fresh tiny app, not on an ARM seed or a cached app.
build --pgo "generate=$tmp/raw" -o "$tmp/training"
# A successful link alone would not prove that --lto thin was honored.
python3 - "$tmp/db/k2-objects" <<'PYBC'
from pathlib import Path
import sys
def is_bitcode(path):
    with path.open('rb') as f:
        return f.read(4) in (b'BC\xc0\xde', b'\xde\xc0\x17\x0b')
if not any(is_bitcode(p) for p in Path(sys.argv[1]).glob('*.o')):
    raise SystemExit('no LLVM bitcode objects in fresh --lto thin database')
PYBC
expected_exit 37 env LLVM_PROFILE_FILE="$tmp/raw/exec-%p-%m.profraw" "$tmp/training"
shopt -s nullglob; raw=("$tmp/raw/"*.profraw); [[ ${#raw[@]} -gt 0 ]]
"$profdata" merge -o "$tmp/learned.profdata" "${raw[@]}"
"$profdata" show "$tmp/learned.profdata" > "$tmp/training.txt"
cat "$tmp/training.txt"
awk -F': ' '/^Total functions:/ {f=$2+0} /^Maximum function count:/ {m=$2+0} END {exit !(f>0 && m>0)}' "$tmp/training.txt" || { cat "$tmp/training.txt" >&2; exit 1; }
build --pgo "use=$tmp/learned.profdata" -o "$tmp/release"
expected_exit 37 env LLVM_PROFILE_FILE="$tmp/unexpected.profraw" "$tmp/release"
[[ ! -e "$tmp/unexpected.profraw" ]]
if [[ $(uname -s) == Darwin ]]; then
  python3 - "$SDKROOT" "$NK_CC_LOG" <<'PY_ARGV'
import json, sys
from pathlib import Path
expected = "-isysroot" + str(Path(sys.argv[1]).resolve(strict=True))
all_args = [json.loads(p.read_text()) for p in Path(sys.argv[2]).iterdir()]
for phase, switch in (("generate", "-fprofile-generate"), ("use", "-fprofile-use")):
    for compile_phase in (False, True):
        matches = [args for args in all_args if ("-c" in args) == compile_phase
                   and "-###" not in args and any(x == switch or x.startswith(switch+"=") for x in args)]
        if not matches or any(expected not in args for args in matches):
            raise SystemExit(f"missing selected SDK in real {phase} {'compile' if compile_phase else 'link'} argv")
PY_ARGV
fi
# The regenerated binary must carry no profiling runtime or counter sections.
nm "$tmp/release" > "$tmp/symbols"
if [[ $(uname -s) == Darwin ]]; then
  otool -l "$tmp/release" > "$tmp/sections"
  bash "$here/verify-macho.sh" "$tmp/training" "$tmp/release"
else
  readelf -SW "$tmp/release" > "$tmp/sections"
fi
if grep -E '__llvm_profile_|__llvm_prf_' "$tmp/symbols" "$tmp/sections"; then
  echo 'final release contains instrumentation' >&2; exit 1
fi
# The CLI must consume the provided profile, not just silently drop the PGO mode.
printf 'not a profile\n' > "$tmp/junk.profdata"
if "$blood" --db "$tmp/db" --json build app.main --release --lto thin --pgo "use=$tmp/junk.profdata" -o "$tmp/bad" > "$tmp/invalid.log" 2>&1; then
  echo 'invalid PGO profile was silently accepted' >&2; exit 1
fi
[[ ! -e "$tmp/bad" ]]
# A rejected source edit cannot advance the accepted store revision or poison a subsequent build.
cp src/main.blood "$tmp/good"
"$blood" --db "$tmp/db" --json check > "$tmp/accepted.json"
head_before=$(jq -er '.head | select(type=="string" and length>0)' "$tmp/accepted.json")
cp "$tmp/db/k2/HEAD" "$tmp/accepted.head"
printf '%s\n' 'namespace app;' 'pub fn main() -> u8 { "not a u8" }' > src/main.blood
expected_exit 1 "$blood" --db "$tmp/db" --json check > "$tmp/rejected.json"
jq -e --arg h "$head_before" '.route=="query-v2" and .ok==false and .head==$h and any(.diagnostics[]; contains("type_mismatch"))' "$tmp/rejected.json" >/dev/null
cmp "$tmp/accepted.head" "$tmp/db/k2/HEAD"
cp "$tmp/good" src/main.blood
"$blood" --db "$tmp/db" --json build app.main --dev -o "$tmp/restored" > "$tmp/restored.json"
jq -e '.ok==true and .route=="query-v2"' "$tmp/restored.json" >/dev/null
expected_exit 37 "$tmp/restored"
printf 'PASS (%s): trained, merged, used and rejected profiles; restored compiler store after type mismatch\n' "$(uname -sm)"
