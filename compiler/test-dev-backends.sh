#!/usr/bin/env bash
# Ordinary --dev compiles natively through LLVM. The internal no-fallback flag
# may never reuse a previous LLVM build and label it direct.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
host=$(uname -sm)
case ${1:-} in
  '') [[ $# == 0 && "$host" == 'Darwin x86_64' ]] || { echo 'requires a native Intel Mac' >&2; exit 2; }
      [[ $(sysctl -in sysctl.proc_translated 2>/dev/null || true) != 1 ]] || { echo 'Rosetta is not an Intel host' >&2; exit 2; }
      os=$(sw_vers -productVersion); [[ ${os%%.*} -ge 14 ]] || exit 2
      export MACOSX_DEPLOYMENT_TARGET=14.0
      foreign=x64;;
  --linux-smoke) [[ $# == 1 && "$host" == 'Linux x86_64' ]] || exit 2
      echo 'Linux control; not execution on an Intel Mac.'
      foreign=arm64;;
  *) echo "usage: bash $0 [--linux-smoke]" >&2; exit 2;;
esac
b=$(command -v "${BLOOD:-blood}"); b=$(cd "$(dirname "$b")" && pwd -P)/$(basename "$b")
root=$(mktemp -d "${TMPDIR:-/tmp}/native-kit-dev-backends.XXXXXXXX")
trap 'chmod -R u+rwX "$root" 2>/dev/null || :; rm -rf "$root"' EXIT
mkdir -p "$root/app/src" "$root/home"
cd "$root/app"
export HOME="$root/home" LC_ALL=C BLOOD_JOBS=1 BLOOD_THREADS=1 BLOOD_CPU=generic BLOOD_OBJ_CACHE=0
unset BLOOD_EXPERIMENTAL_MACX64_DIRECT BLOOD_STD_STORE B2_STD_STORE BLOOD_DB B2_DB BLOOD_DEV_BACKEND BLOOD_DEV_STRICT BLOOD_DEV_STATS BLOOD_DEV_JIT BLOOD_DEV_STANDALONE
printf '%s\n' 'Package { name: "app", src: "src", entry: "app.main", batches: [Batch { name: "app", include: ["src/"] }] }' > package.blood
source_value() { printf 'namespace app;\npub fn main() -> u8 { %s }\n' "$1" > src/main.blood; }
run_for() {
  local want=$1 rc=0; "$root/live" || rc=$?
  [[ $rc == "$want" ]] || { echo "dev output exited $rc, expected $want" >&2; exit 1; }
}
build() {
  "$b" --db "$root/db" --json build --dev app.main -o "$root/live" "$@" > "$root/result" || { cat "$root/result" >&2; return 1; }
  jq -e '.ok==true and .route=="query-v2"' "$root/result" >/dev/null
  if [[ "$host" == 'Darwin x86_64' ]]; then bash "$here/verify-macho.sh" "$root/live"; fi
}
# Distinct source edits rule out reusing the previous executable for a different backend request.
source_value 35; build; run_for 35
source_value 37; BLOOD_DEV_BACKEND=llvm build; run_for 37
source_value 39; BLOOD_DEV_BACKEND="$foreign" build; run_for 39
cp "$root/live" "$root/before"
reject_direct() {
  local backend=$1 out=$2 rc=0
  BLOOD_DEV_BACKEND="$backend" "$b" --db "$root/db" --json build --dev --no-fallback --target macos-x64 app.main -o "$out" > "$root/rejection" || rc=$?
  [[ $rc != 0 ]] || { echo 'strict Intel dev unexpectedly accepted an unsupported direct backend' >&2; return 1; }
  jq -e '.ok==false and .error=="host_refused" and (.message|contains("--no-fallback")) and (.message|contains("LLVM"))' "$root/rejection" >/dev/null || { cat "$root/rejection" >&2; return 1; }
  if [[ "$host" == 'Darwin x86_64' ]]; then
    jq -e '.message | contains("Intel macOS")' "$root/rejection" >/dev/null || { cat "$root/rejection" >&2; return 1; }
  fi
}
# Warm same-output path: never satisfy strict with a fallback receipt; also
# check a fresh destination cannot receive an executable after refusal.
reject_direct x64 "$root/live"
cmp "$root/before" "$root/live"; run_for 39
reject_direct arm64 "$root/missing"
[[ ! -e "$root/missing" ]]
if [[ "$host" == 'Linux x86_64' ]]; then
  # Positive control: the internal flag genuinely does select a non-LLVM binary
  # on its upstream-supported host, rather than always refusing the fixture.
  source_value 41
  BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STANDALONE=1 BLOOD_DEV_STATS="$root/stats" build --no-fallback
  grep -q '^backend=x64 mode=cold route=standalone ' "$root/stats"
  run_for 41
fi
printf 'PASS (%s): default, LLVM, fallback and strict refusal/preservation verified\n' "$host"
