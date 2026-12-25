#!/usr/bin/env bash
# Optional (nonstrict) K2 Intel Darwin Program admission and honest fallback.
# This must run with the self-built 39-patch candidate; Linux only checks the
# pure role predicates elsewhere and must not manufacture a Mach-O witness.
set -euo pipefail
[[ $(uname -sm) == 'Darwin x86_64' ]] || { echo 'needs native Intel macOS 14+' >&2; exit 2; }
[[ $(/usr/sbin/sysctl -n machdep.cpu.vendor) == GenuineIntel && $(/usr/sbin/sysctl -in sysctl.proc_translated) != 1 ]] || exit 2
version=$(/usr/bin/sw_vers -productVersion); [[ ${version%%.*} -ge 14 ]] || exit 2
: "${BLOOD_COMPILER:?absolute path to self-built compiler}" "${BLOOD_STD_STORE:?matching sealed std-store}"
[[ "$BLOOD_COMPILER" = /* && -x "$BLOOD_COMPILER" && "$BLOOD_STD_STORE" = /* && -f "$BLOOD_STD_STORE/sysroot.k2" ]] || exit 2
here=$(cd "$(dirname "$0")" && pwd -P)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/blood-intel-optional.XXXXXXXX"); trap 'rm -rf "$tmp"' EXIT
tmp=$(cd "$tmp" && pwd -P); cd "$tmp"
export HOME="$tmp/home" LC_ALL=C MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_JOBS=1 BLOOD_THREADS=1 BLOOD_CPU=generic
mkdir "$HOME" db
unset BLOOD_QUERY_V2 B2_QUERY_V2 BLOOD_QUERY_V2_COLD B2_QUERY_V2_COLD BLOOD_DEV_FRESH B2_DEV_FRESH
unset BLOOD_DEV_STANDALONE B2_DEV_STANDALONE BLOOD_DEV_STATS B2_DEV_STATS BLOOD_DEV_BACKEND BLOOD_DEV_STRICT B2_DEV_STRICT
export BLOOD_EXPERIMENTAL_MACX64_DIRECT=1
printf 'closed\n' >db/pack.wal
"$BLOOD_COMPILER" new demo >/dev/null
printf 'Workspace { members: ["demo"] }\n' >workspace.blood
b() { "$BLOOD_COMPILER" --db "$tmp/db" "$@"; }
b check
cp db/k2/HEAD head.before; cp db/k2-cache/HEAD kcache.before
cp demo/main.blood original.blood
build_raw() { b --json build --dev demo.main -o "$tmp/live" "$@"; }
build() { build_raw "$@" >result.json; jq -e '.ok==true and .route=="query-v2"' result.json >/dev/null; }
reset_stats() { rm -f "$tmp/stats" "$tmp/stats.declines" "$tmp/stats.miss"; }
check_ordinary() {
    # A true LLVM compile has no dependency on the direct Program provider.
    if /usr/bin/otool -L "$tmp/live" | grep -F 'libblood_rt_dev.dylib' >/dev/null; then
        echo 'ordinary request produced an Intel direct provider-linked image' >&2; exit 1
    fi
    if [[ -f "$tmp/stats" ]] && grep -Eq '^backend=dev-macos-x64 (mode=|phase=)' "$tmp/stats"; then
        echo 'ordinary request reported the direct backend' >&2; cat "$tmp/stats" >&2; exit 1
    fi
    /usr/bin/codesign --verify --strict "$tmp/live"
    bash "$here/verify-macho.sh" "$tmp/live"
}
check_direct() {
    local mode=$1
    grep -Eq "^backend=dev-macos-x64 mode=$mode route=query indexed=true( |$)" "$tmp/stats" || { cat "$tmp/stats" >&2; exit 1; }
    if [[ "$mode" == warm ]]; then grep -Eq 'functions=0( |$)' "$tmp/stats"; else grep -Eq 'functions=[1-9][0-9]*( |$)' "$tmp/stats"; fi
    cat "$tmp/stats"
    /usr/bin/codesign --verify --strict "$tmp/live"
    bash "$here/verify-macho.sh" "$tmp/live"
    local rp
    rp=$(/usr/bin/otool -l "$tmp/live" | awk -f "$here/tests/starter-direct/provider-rpath.awk")
    [[ "$rp" = /* && "$rp" != *$'\n'* && -f "$rp/libblood_rt_dev.dylib" ]]
    /usr/bin/otool -L "$tmp/live" | grep -F '@rpath/libblood_rt_dev.dylib' >/dev/null
    /usr/bin/codesign --verify --strict "$rp/libblood_rt_dev.dylib"
    bash "$here/verify-macho.sh" "$rp/libblood_rt_dev.dylib"
    python3 -B "$here/tests/starter-direct/verify_slots.py" "$tmp/live"
}
assert_output() { printf 'hello from %s\n' "$1" >expected; "$tmp/live" >actual; cmp expected actual; }
export BLOOD_DEV_STATS="$tmp/stats"
# Gate alone must not alter the normal default, even on a physical Intel Mac.
reset_stats; build; check_ordinary; assert_output demo
# Same source, DB and output; explicit x64 but NO strict, NO --no-fallback.
# A default LLVM receipt cannot satisfy the new direct admission.
reset_stats; BLOOD_DEV_BACKEND=x64 build; check_direct cold; assert_output demo
cp "$tmp/live" direct.cold
reset_stats; BLOOD_DEV_BACKEND=x64 build; check_direct warm; assert_output demo; cmp direct.cold live
sed 's/hello from demo/hello from optional/g' original.blood > demo/main.blood
reset_stats; BLOOD_DEV_BACKEND=x64 build; check_direct patch; assert_output optional
if cmp -s direct.cold live; then echo 'optional program reused stale output' >&2; exit 1; fi
# Cache-on must produce an actual finished direct hit with no stale LLVM reuse.
unset BLOOD_DEV_STATS
BLOOD_DEV_BACKEND=x64 BLOOD_QUERY_PROFILE=1 build 2>cache-first.log
BLOOD_DEV_BACKEND=x64 BLOOD_QUERY_PROFILE=1 build 2>cache-second.log
grep -Eq 'artifact hit=1' cache-second.log || { cat cache-second.log >&2; exit 1; }
assert_output optional
/usr/bin/otool -L "$tmp/live" | grep -F '@rpath/libblood_rt_dev.dylib' >/dev/null
# Toggle each semantic admission knob on the same output. Neither gate alone,
# explicit LLVM/native nor any false/nonexact gate value may reuse direct output.
export BLOOD_DEV_STATS="$tmp/stats"
reset_stats; BLOOD_DEV_BACKEND=llvm build; check_ordinary; assert_output optional
reset_stats; BLOOD_DEV_BACKEND=native build; check_ordinary; assert_output optional
reset_stats; build; check_ordinary; assert_output optional
reset_stats; BLOOD_EXPERIMENTAL_MACX64_DIRECT=0 BLOOD_DEV_BACKEND=x64 build; check_ordinary; assert_output optional
reset_stats; BLOOD_EXPERIMENTAL_MACX64_DIRECT=true BLOOD_DEV_BACKEND=x64 build; check_ordinary; assert_output optional
# A malformed backend can never enter the optional route; preserve the ordinary
# build policy for this nonstrict case instead of introducing a new CLI meaning.
reset_stats; BLOOD_DEV_BACKEND=macos-x64 build; check_ordinary; assert_output optional
cp "$tmp/live" ordinary.good
if BLOOD_DEV_BACKEND=macos-x64 build_raw --no-fallback >rejected.json; then
    echo 'unknown backend spelling satisfied hard direct request' >&2; exit 1
fi
jq -e '.ok==false and .error=="host_refused" and (.message|contains("--no-fallback"))' rejected.json >/dev/null
cmp ordinary.good live; assert_output optional
# CRC-32 is legal ordinary source and the exact checked BIR route table names
# Crc32Ieee as unsupported by the direct image. The seed's Linux direct control
# refuses this same intrinsic; the value is independently specified by CRC-32.
cat >demo/main.blood <<'BLOOD'
namespace demo;
pub fn main() -> u8 {
    if std.hash.crc32("The quick brown fox jumps over the lazy dog") == 0x414fa339u32 { 43 } else { 99 }
}
BLOOD
reset_stats; BLOOD_DEV_BACKEND=x64 build
# This must be a real attempted direct decline, not an ineligible command-shape
# that silently skipped the selection; the fallback is native LLVM, not Rosetta.
grep -Eq '^backend=llvm decline=unsupported native op: Crc32Ieee' "$tmp/stats"
cat "$tmp/stats"
check_ordinary
status=0; "$tmp/live" || status=$?; [[ $status == 43 ]]
cp "$tmp/live" fallback.good
# The fallback's finished receipt cannot be relabeled as an admitted direct
# image. Retrying the same optional request is safe even after cache lookup.
unset BLOOD_DEV_STATS
BLOOD_DEV_BACKEND=x64 BLOOD_QUERY_PROFILE=1 build 2>fallback-first.log
BLOOD_DEV_BACKEND=x64 BLOOD_QUERY_PROFILE=1 build 2>fallback-second.log
if grep -Eq 'artifact hit=1' fallback-second.log; then echo 'fallback hit satisfied a direct candidate' >&2; exit 1; fi
check_ordinary; status=0; "$tmp/live" || status=$?; [[ $status == 43 ]]; cp "$tmp/live" fallback.good
export BLOOD_DEV_STATS="$tmp/stats"
reject_crc() {
    reset_stats
    if build_raw "$@" >rejected.json; then echo 'strict request accepted the LLVM fallback' >&2; exit 1; fi
    jq -e '.ok==false and .error=="host_refused" and (.message|contains("unsupported native op: Crc32Ieee"))' rejected.json >/dev/null || { cat rejected.json >&2; exit 1; }
    grep -Eq '^backend=llvm decline=unsupported native op: Crc32Ieee' "$tmp/stats"
    cat "$tmp/stats"
    cmp fallback.good live
    status=0; "$tmp/live" || status=$?; [[ $status == 43 ]]
}
BLOOD_DEV_BACKEND=x64 reject_crc --no-fallback
BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STRICT=1 reject_crc
# The previous LLVM publication cannot masquerade as a valid warm Intel stream.
cp original.blood demo/main.blood
reset_stats; BLOOD_DEV_BACKEND=x64 build; check_direct cold; assert_output demo
cmp head.before db/k2/HEAD; cmp kcache.before db/k2-cache/HEAD
[[ ! -e db/k2-cache/image/HEAD && $(cat db/pack.wal) == closed ]]
# Verify the optional route also resolves a Darwin C dependency BEFORE native
# package proof, and re-proves the changed header instead of using an ELF cache.
mkdir "$tmp/package-ws"
cp -R "$here/tests/direct-package-input" "$tmp/package-ws/app"
printf 'Workspace { members: ["app"] }\n' >"$tmp/package-ws/workspace.blood"
(
    cd "$tmp/package-ws/app"
    export BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STATS="$tmp/package.stats"
    linked() { "$BLOOD_COMPILER" --db "$tmp/package-db" --json build --dev app.main -o "$tmp/linked" >"$tmp/package.json"; }
    answer() { local rc=0; "$tmp/linked" || rc=$?; [[ "$rc" == "$1" ]]; }
    linked; jq -e '.ok and .route=="query-v2"' "$tmp/package.json" >/dev/null
    grep -Eq '^backend=dev-macos-x64 mode=cold route=query indexed=false ' "$tmp/package.stats"
    cat "$tmp/package.stats"
    /usr/bin/codesign --verify --strict "$tmp/linked"; answer 41
    sed 's/40/41/' src/answer.h > src/answer.new; mv src/answer.new src/answer.h
    rm -f "$tmp/package.stats"
    linked; jq -e '.ok and .route=="query-v2"' "$tmp/package.json" >/dev/null
    grep -Eq '^backend=dev-macos-x64 mode=cold route=query indexed=false ' "$tmp/package.stats"
    cat "$tmp/package.stats"
    /usr/bin/codesign --verify --strict "$tmp/linked"; answer 42
    cp "$tmp/linked" "$tmp/ffi.good"
    printf '%s\n' '#error intentional native input rejection' > src/answer.h
    if linked; then echo 'invalid native input produced a successful stale build' >&2; exit 1; fi
    cmp "$tmp/linked" "$tmp/ffi.good"; answer 42
)
printf 'PASS: physical Intel macOS %s, optional direct Program and ordinary LLVM fallback, strict refusal and native package isolation\n' "$version"
