#!/usr/bin/env bash
# Opt-in BUILD acceptance only: run with the compiler and sealed std-store from
# the same native Intel package. No Linux or Rosetta result is a native pass.
set -euo pipefail
[[ $(uname -sm) == 'Darwin x86_64' ]] || { echo 'needs native Intel macOS 14+' >&2; exit 2; }
[[ $(/usr/sbin/sysctl -n machdep.cpu.vendor) == GenuineIntel ]] || exit 2
[[ $(/usr/sbin/sysctl -in sysctl.proc_translated) != 1 ]] || exit 2
version=$(/usr/bin/sw_vers -productVersion); [[ ${version%%.*} -ge 14 ]] || exit 2
: "${BLOOD_COMPILER:?absolute path to self-built compiler}" "${BLOOD_STD_STORE:?matching sealed std-store}"
[[ "$BLOOD_COMPILER" = /* && -x "$BLOOD_COMPILER" && "$BLOOD_STD_STORE" = /* && -d "$BLOOD_STD_STORE" ]] || exit 2
here=$(cd "$(dirname "$0")" && pwd -P)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/blood-k2-intel-build.XXXXXXXX"); trap 'rm -rf "$tmp"' EXIT
tmp=$(cd "$tmp" && pwd -P); cd "$tmp"
export HOME="$tmp/home" LC_ALL=C MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_JOBS=1 BLOOD_THREADS=1 BLOOD_CPU=generic
mkdir "$HOME" db
unset BLOOD_QUERY_V2 B2_QUERY_V2 BLOOD_DEV_STATS B2_DEV_STATS BLOOD_DEV_FRESH B2_DEV_FRESH BLOOD_QUERY_V2_COLD B2_QUERY_V2_COLD
unset BLOOD_DEV_STANDALONE B2_DEV_STANDALONE BLOOD_KEEP_STAGE B2_KEEP_STAGE BLOOD_EXPERIMENTAL_MACX64_DIRECT
export BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STRICT=0
printf 'closed\n' >db/pack.wal
"$BLOOD_COMPILER" new demo >/dev/null
printf 'Workspace { members: ["demo"] }\n' >workspace.blood
b() { "$BLOOD_COMPILER" --db "$tmp/db" "$@"; }
b check
cp db/k2/HEAD head.before; cp db/k2-cache/HEAD kcache.before
build() { b --json build --dev --no-fallback demo.main -o "$1" "${@:2}"; }
reject() {
    local dest=$1; shift
    if build "$dest" "$@" > rejected; then echo "unexpected successful strict build: $*" >&2; return 1; fi
    jq -e '.ok==false and .error=="host_refused" and (.message|contains("--no-fallback"))' rejected >/dev/null || { cat rejected >&2; return 1; }
}
# With the gate off the former 0010 refusal must still apply.
reject "$tmp/absent"; test ! -e absent
jq -e '.message|contains("Intel macOS")' rejected >/dev/null
# Verify the hidden 40-byte fallible main result, not just its success discriminant.
# Use a separate explicitly LLVM-built, physically native copy of the *same* scaffold
# as the observable oracle. Neither the live executable nor its K2 receipts are touched.
(
    unset BLOOD_DEV_STATS B2_DEV_STATS
    export BLOOD_DEV_BACKEND=llvm BLOOD_DEV_STRICT=0 BLOOD_EXPERIMENTAL_MACX64_DIRECT=0
    "$BLOOD_COMPILER" --db "$tmp/llvm-abi-db" --json build --dev --opt 0 demo.main -o "$tmp/llvm-abi" >"$tmp/llvm-abi.json"
    jq -e '.ok==true and .route=="query-v2"' "$tmp/llvm-abi.json" >/dev/null
    [[ $(/usr/bin/lipo -archs "$tmp/llvm-abi") == x86_64 ]]
    printf 'hello from demo\n' >"$tmp/llvm-abi.expected"
    "$tmp/llvm-abi" >"$tmp/llvm-abi.actual"; cmp "$tmp/llvm-abi.expected" "$tmp/llvm-abi.actual"
)
# A live O_RDONLY fd is much stronger than a closed fd, which dyld or libc could reuse.
# Writing it must produce the real std.sys.IoError; a signal or fake failing exit is not enough.
check_stdio_failure() {
    local exe=$1 log=$2 rc=0
    "$exe" 1< /dev/null 2>"$log" || rc=$?
    [[ $rc == 1 ]] && grep -Fq 'blood failure:' "$log" && grep -Fq '<stdout>' "$log" || {
        printf 'expected typed read-only stdout failure, got status %s from %s\n' "$rc" "$exe" >&2
        cat "$log" >&2; return 1
    }
}
check_stdio_failure "$tmp/llvm-abi" "$tmp/llvm-abi.failure"
export BLOOD_EXPERIMENTAL_MACX64_DIRECT=1 BLOOD_DEV_STATS="$tmp/stats"
run_mode() {
    local mode=$1 expected=$2
    rm -f "$tmp/stats"
    build "$tmp/live" >build.json
    jq -e '.ok==true and .route=="query-v2"' build.json >/dev/null
    grep -Eq "^backend=dev-macos-x64 mode=$mode route=query indexed=true( |$)" stats
    case $mode in
        warm) grep -Eq 'functions=0( |$)' stats;;
        cold|patch) grep -Eq 'functions=[1-9][0-9]*( |$)' stats;;
    esac
    /usr/bin/codesign --verify --strict live
    bash "$here/verify-macho.sh" live
    # Prove that the original app functions, not merely an unrelated reachable unit,
    # own editable machine-code bodies in this executable. The provider cannot satisfy this.
    if [[ "$mode" == cold ]]; then
        python3 -B "$here/tests/starter-direct/verify_slots.py" live --controls > "$mode.app-slots.json"
    else
        python3 -B "$here/tests/starter-direct/verify_slots.py" live > "$mode.app-slots.json"
    fi
    printf 'native host=%s app-slots=%s\n' "$version" "$(cat "$mode.app-slots.json")"
    printf 'hello from %s\n' "$expected" >expected
    ./live >actual; cmp expected actual
    check_stdio_failure "$tmp/live" "$tmp/$mode.failure"
    cmp "$tmp/llvm-abi.failure" "$tmp/$mode.failure"
    cat stats
}
run_mode cold demo
shopt -s nullglob
receipts=("$tmp"/db/k2-objects/dev-macos-x64/streams/*.intel.receipt)
[[ ${#receipts[@]} == 1 ]]; receipt=${receipts[0]}; index=${receipt%.receipt}.index
test -s "$receipt"; test -s "$index"
rpath=$(/usr/bin/otool -l live | awk '$1=="cmd"{m=$2;next} m=="LC_RPATH"&&$1=="path"{print $2}')
[[ "$rpath" = /* && "$rpath" != *$'\n'* && -f "$rpath/libblood_rt_dev.dylib" ]] || { echo "invalid provider RPATH: $rpath" >&2; exit 1; }
provider="$rpath/libblood_rt_dev.dylib"
/usr/bin/codesign --verify --strict "$provider"; bash "$here/verify-macho.sh" "$provider"
if [[ -n "${BNK_EXACT_DIRECT_IMPORT_REPORT:-}" ]]; then
    # The exact-host runner allocates a fresh evidence file. Consume the real cold image
    # and its verified provider here, before this disposable private workspace is removed.
    [[ "$BNK_EXACT_DIRECT_IMPORT_REPORT" = /* && ! -e "$BNK_EXACT_DIRECT_IMPORT_REPORT" && ! -L "$BNK_EXACT_DIRECT_IMPORT_REPORT" ]]
    (set -C; python3 -B "$here/check_sonoma_imports.py" "$tmp/live" "$provider" >"$BNK_EXACT_DIRECT_IMPORT_REPORT")
fi
cp live cold.bin; cp "$receipt" cold.receipt; cp "$index" cold.index
run_mode warm demo; cmp cold.bin live; cmp cold.receipt "$receipt"; cmp cold.index "$index"
sed 's/hello from demo/hello from edit/g' demo/main.blood > source.new; mv source.new demo/main.blood
run_mode patch edit
if cmp -s cold.bin live; then echo 'patch reused stale executable bytes' >&2; exit 1; fi
cp demo/main.blood good.blood; cp live good.bin; cp "$index" good.index; cp "$receipt" good.receipt
preserved() { cmp live good.bin; cmp "$index" good.index; cmp "$receipt" good.receipt; ./live >actual; cmp actual expected; }
# A type error must not mutate either the running program or the typed K2 seal/index.
sed 's/greet() -> str/greet() -> bool/' good.blood > demo/main.blood
if build "$tmp/live" >type-error.json; then echo 'invalid type edit succeeded' >&2; exit 1; fi
jq -e '.ok==false' type-error.json >/dev/null; preserved
cp good.blood demo/main.blood
reject "$tmp/live" --opt 2; preserved
# A supported but non-host ISA must not reuse the same-path Intel build or mutate its seal.
BLOOD_DEV_BACKEND=x64 reject "$tmp/live" --target macos-arm64; preserved
reject "$tmp/absent" --symbols; test ! -e absent; preserved
BLOOD_DEV_BACKEND=llvm reject "$tmp/absent"; test ! -e absent; preserved
# Stats deliberately bypass the finished artifact cache. Exercise that cache
# separately, then turn the switch off with precisely the same input, db and -o.
unset BLOOD_DEV_STATS
BLOOD_QUERY_PROFILE=1 build "$tmp/live" >receipt1.json 2>receipt1.log
BLOOD_QUERY_PROFILE=1 build "$tmp/live" >receipt2.json 2>receipt2.log
grep -Eq 'artifact hit=1' receipt2.log || { cat receipt2.log >&2; exit 1; }
BLOOD_EXPERIMENTAL_MACX64_DIRECT=0 reject "$tmp/live"; preserved
BLOOD_EXPERIMENTAL_MACX64_DIRECT=true reject "$tmp/live"; preserved
BLOOD_DEV_BACKEND=llvm reject "$tmp/live"; preserved
# Seed a real, ordinary LLVM optimized receipt, then repeat the exact same request
# under env-only strict acceptance. A previous success must not bypass the gate.
env_build() { b --json build --dev --opt 2 demo.main -o "$tmp/optimized"; }
BLOOD_EXPERIMENTAL_MACX64_DIRECT=0 BLOOD_DEV_STRICT=1 env_build >ordinary.json
jq -e '.route=="query-v2" and .ok' ordinary.json >/dev/null
"$tmp/optimized" >actual; cmp actual expected
cp "$tmp/optimized" "$tmp/ordinary-good"
if BLOOD_DEV_STRICT=1 env_build >env-refused.json; then echo 'env-only strict hit ordinary LLVM receipt' >&2; exit 1; fi
jq -e '.ok==false and .error=="host_refused" and (.message|contains("--no-fallback"))' env-refused.json >/dev/null
cmp "$tmp/optimized" "$tmp/ordinary-good"
# Explicit LLVM remains an intentional choice for env-only strict; --no-fallback above does not.
BLOOD_DEV_BACKEND=llvm BLOOD_DEV_STRICT=1 env_build >explicit-llvm.json
jq -e '.route=="query-v2" and .ok' explicit-llvm.json >/dev/null
"$tmp/optimized" >actual; cmp actual expected
cmp head.before db/k2/HEAD; cmp kcache.before db/k2-cache/HEAD
[[ ! -e db/k2-cache/image/HEAD && $(cat db/pack.wal) == closed ]]
# Material native inputs must go through the Darwin proof. A Linux x64 early
# return here either leaves native_answer unresolved or reuses the old value.
mkdir "$tmp/package-ws"
cp -R "$here/tests/direct-package-input" "$tmp/package-ws/app"
printf 'Workspace { members: ["app"] }\n' > "$tmp/package-ws/workspace.blood"
(
    cd "$tmp/package-ws/app"
    export BLOOD_DEV_STATS="$tmp/package.stats"
    package_build() { b --json build --dev --no-fallback app.main -o "$tmp/linked" >"$tmp/package.json"; }
    package_exit() {
        local rc=0; "$tmp/linked" || rc=$?
        [[ "$rc" == "$1" ]] || { echo "native C provider returned $rc, expected $1" >&2; exit 1; }
    }
    # Mutable package inputs deliberately have no stream: re-prove them on every build.
    # Use an entirely separate db to keep the original workspace's immutable head witnesses.
    b() { "$BLOOD_COMPILER" --db "$tmp/package-db" "$@"; }
    package_build; grep -Eq '^backend=dev-macos-x64 mode=cold route=query indexed=false ' "$tmp/package.stats"
    /usr/bin/codesign --verify --strict "$tmp/linked"; package_exit 41
    sed 's/40/41/' src/answer.h > src/answer.new; mv src/answer.new src/answer.h
    rm -f "$tmp/package.stats"
    package_build; grep -Eq '^backend=dev-macos-x64 mode=cold route=query indexed=false ' "$tmp/package.stats"
    /usr/bin/codesign --verify --strict "$tmp/linked"; package_exit 42
    cp "$tmp/linked" "$tmp/ffi-good"
    printf '%s\n' '#error intentional native input rejection' > src/answer.h
    if package_build; then echo 'broken native dependency accepted' >&2; exit 1; fi
    cmp "$tmp/linked" "$tmp/ffi-good"; package_exit 42
)
printf 'PASS: physical Intel macOS %s; signed starter build, cold/warm/patch, finished-receipt isolation and last-good preservation\n' "$version"
