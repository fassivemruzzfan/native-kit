#!/usr/bin/env bash
# Exercise the public selected-test driver with the extracted Intel compiler.
set -euo pipefail
: "${BLOOD_COMPILER:?absolute compiler path}" "${BLOOD_STD_STORE:?matching sealed std-store}"
[[ $(uname -sm) == 'Darwin x86_64' && $(sysctl -n machdep.cpu.vendor) == GenuineIntel ]]
[[ $(sysctl -in sysctl.proc_translated 2>/dev/null || true) != 1 ]]
version=$(sw_vers -productVersion)
[[ ${version%%.*} -ge 14 ]]
here=$(cd "$(dirname "$0")" && pwd -P)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/blood-intel-tests.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
tmp=$(pwd -P)
export HOME="$tmp/home" BLOOD_THREADS=1 BLOOD_JOBS=1 MACOSX_DEPLOYMENT_TARGET=14.0
mkdir "$HOME"
"$BLOOD_COMPILER" new demo
printf 'Workspace { members: ["demo"] }\n' >workspace.blood
export BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STRICT=1 BLOOD_EXPERIMENTAL_MACX64_DIRECT=1
export BLOOD_DEV_STATS="$tmp/stats" BLOOD_DEV_CAPTURE="$tmp/capture" BLOOD_NO_VERDICT_CACHE=1

selected() {
    local name=$1 expected=$2 lane=$3 status=0
    rm -f stats stats.runner capture
    "$BLOOD_COMPILER" --db "$tmp/db" --json test --engine native --exact -k "demo.$name" >result || status=$?
    jq -e --arg name "demo.$name" --argjson passed "$expected" '
        .route == "query-v2" and .picked == 1 and .executed == 1 and .cached == 0 and
        .refused == 0 and .passed == $passed and .failed == (1 - $passed) and
        .choices[0].name == $name and .choices[0].engine == "native"
    ' result >/dev/null || { cat result >&2; return 1; }
    [[ $status == $((1 - expected)) ]]
    grep -q '^backend=dev-macos-x64 mode=' stats
    awk -F '\t' -v lane="$lane" 'NR != 1 || $1 != lane { bad=1 } END { exit (bad || NR != 1) }' capture
    if [[ $lane == jit ]]; then
        grep -Eq '^runner=jit pid=[1-9][0-9]* cases=1 jit_cases=1 standalone=0 .* backend=dev-macos-x64$' stats.runner
    else
        grep -Eq '^runner=exec pid=0 cases=1 jit_cases=0 standalone=1 .* backend=dev-macos-x64$' stats.runner
    fi
}

export BLOOD_DEV_JIT=1
selected greets 1 jit
grep -q ' mode=cold ' stats
selected greets 1 jit
grep -q ' mode=warm ' stats
# A cached strict pass must not bypass the Intel host gate when it is switched off.
(
    unset BLOOD_NO_VERDICT_CACHE BLOOD_DEV_CAPTURE BLOOD_DEV_STATS
    run_cached() {
        # Only Auto reads and writes verdicts. Explicit --engine native revokes on failure only.
        "$BLOOD_COMPILER" --db "$tmp/db" --json test --exact -k demo.greets >result
    }
    check_result() {
        jq -e "$1" result >/dev/null || { cat result >&2; return 1; }
    }
    run_cached
    check_result '.ok and .executed == 1 and .cached == 0 and .choices[0].engine == "native"'
    run_cached
    check_result '.ok and .executed == 0 and .cached == 1'
    unset BLOOD_EXPERIMENTAL_MACX64_DIRECT
    if run_cached; then
        echo 'strict JIT reused a verdict with Intel direct execution disabled' >&2
        exit 1
    fi
    check_result '.ok == false and .cached == 0 and .refused == 1'
)
cp demo/main.blood original
sed 's/== "hello from demo/== "hello from fail/' original >demo/main.blood
selected greets 0 jit
grep -q ' mode=patch ' stats
cp original demo/main.blood
BLOOD_DEV_JIT=0 selected greets 1 exec
cat >demo/host_tests.blood <<'BLOOD'
namespace demo;
test "host" {
    provide { std.sys.SystemEnv } {
        assert std.sys.Env.var("INTEL_HOST_CASE") == .Some("visible")
    }
}
BLOOD
export INTEL_HOST_CASE=visible
BLOOD_DEV_JIT=0 selected host 1 exec
rm -f capture stats.runner
if "$BLOOD_COMPILER" --db "$tmp/db" --json test --engine native --exact -k demo.host >result; then
    echo 'strict JIT accepted a host-dependent test' >&2
    exit 1
fi
[[ ! -s capture && ! -s stats.runner ]]
jq -e '.ok == false and (tostring | contains("Intel JIT cannot run a host"))' result >/dev/null
python3 -B "$here/tests/selected-intel-ffi/check.py" --blood "$BLOOD_COMPILER" --store "$BLOOD_STD_STORE" --work "$tmp/ffi-case"
printf 'PASS: Intel macOS %s selected JIT and signed snapshots\n' "$version"
