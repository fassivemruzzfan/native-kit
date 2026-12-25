#!/bin/sh
# Full physical/virtualized native x86_64 Sonoma 14.8.2 CLI regression. Not a cross-run.
set -eu
: "${BLOOD_COMPILER:?absolute path to self-built blood}" "${BLOOD_STD_STORE:?sealed matching standard store}"
[ "$(uname -sm)" = "Darwin x86_64" ] || { echo "requires native Intel Darwin" >&2; exit 1; }
[ "$(/usr/bin/sw_vers -productVersion)" = "14.8.2" ] || { echo "requires macOS 14.8.2 exactly" >&2; exit 1; }
[ "$(/usr/sbin/sysctl -in sysctl.proc_translated 2>/dev/null || true)" != 1 ] || { echo "refusing Rosetta" >&2; exit 1; }
case "$BLOOD_COMPILER" in /*) ;; *) echo "compiler must be absolute" >&2; exit 1;; esac
command -v python3 >/dev/null
check=$(cd "$(dirname "$0")" && pwd -P)/verify_rows.py
tmp=$(mktemp -d "${TMPDIR:-/tmp}/blood-macx64.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"; tmp=$(pwd -P)
export BLOOD_EXPERIMENTAL_MACX64_DIRECT=1 BLOOD_DEV_BACKEND=x64 BLOOD_DEV_STRICT=1 BLOOD_NO_VERDICT_CACHE=1
unset BLOOD_DEV_JIT BLOOD_DEV_STATS BLOOD_DEV_CAPTURE BLOOD_QUERY_V2 BLOOD_TEST_COHORT BLOOD_DEV_CAPTURE_PID
"$BLOOD_COMPILER" new demo >/dev/null
printf 'Workspace { members: ["demo"] }\n' >workspace.blood
b() { "$BLOOD_COMPILER" --db "$tmp/db" "$@"; }
# Poison the legacy store. No successful check, test or failed build may run V1.
mkdir db; printf 'closed\n' >db/pack.wal
b check; cp db/k2/HEAD before; cp db/k2-cache/HEAD seal
build() {
    label=$1; hello=$2
    BLOOD_DEV_STATS="$tmp/$label" b build --dev --no-fallback demo.main -o "$tmp/live"
    grep -q "^backend=dev-macos-x64 mode=$label route=query " "$label"
    /usr/bin/codesign --verify --strict --all-architectures live
    [ "$(./live)" = "hello from $hello" ]
}
build cold demo
if BLOOD_DEV_STRICT=0 b build --dev --no-fallback --opt 2 demo.main -o "$tmp/bad" >bad.err 2>&1; then exit 1; fi
grep -q -- '--no-fallback' bad.err
[ ! -e bad ]
sed -i '' 's/hello from demo/hello from edit/g' demo/main.blood
build patch edit
cp live good
sed -i '' 's/greet() -> str/greet() -> bool/' demo/main.blood
if b build --dev demo.main -o "$tmp/live"; then exit 1; fi
cmp live good
sed -i '' 's/greet() -> bool/greet() -> str/' demo/main.blood

# Each invocation gets a fresh stats/TSV pair. No stale or mixed-lane receipts.
test_case() {
    slug=$1; shift
    [ ! -e "$slug.tsv" ] && [ ! -e "$slug.stats.runner" ] || exit 1
    BLOOD_DEV_STATS="$tmp/$slug.stats" BLOOD_DEV_CAPTURE="$tmp/$slug.tsv" b --json test "$@" >"$slug.json"
}
rows() { python3 "$check" "$@"; }
BLOOD_DEV_JIT=1 test_case strict --engine native
rows strict jit pass 1
BLOOD_TEST_COHORT=0 BLOOD_DEV_JIT=1 test_case singleton --engine native
rows singleton jit pass 1
BLOOD_TEST_COHORT=0 BLOOD_DEV_JIT=1 test_case singleton2 --engine native
rows singleton2 jit pass 1
sed -i '' 's/== "hello from edit/== "hello from fail/' demo/main.blood
if BLOOD_DEV_JIT=1 test_case failed --engine native; then exit 1; fi
# An ordinary failed assertion must be captured exactly once, never retried by signed exec.
rows failed jit fail 1
grep -q '^backend=dev-macos-x64 mode=patch route=query ' failed.stats
sed -i '' 's/== "hello from fail/== "hello from edit/' demo/main.blood
BLOOD_DEV_JIT=0 test_case signed --engine native
rows signed exec pass 1

cat >demo/cohort_tests.blood <<'BLOOD'
namespace demo;
test "cohort_plain_a" { assert 17u64+2u64==19u64 }
test "cohort_plain_b" { assert 3u64*7u64==21u64 }
BLOOD
# Setting BLOOD_DEV_CAPTURE disables queue grouping upstream. Exercise real
# batching without it and require both successes in the same post-run receipt.
BLOOD_DEV_JIT=1 BLOOD_DEV_STATS="$tmp/cohort.stats" b --json test --engine native -k cohort_plain >cohort.json
rows cohort jit grouped 2
cat >demo/host_tests.blood <<'BLOOD'
namespace demo;
test "host" { provide { std.sys.SystemEnv } { assert std.sys.Env.var("FUSION_HOST")==.Some("visible") } }
BLOOD
FUSION_HOST=visible test_case host --engine native -k host
rows host exec pass 1
if FUSION_HOST=visible BLOOD_DEV_JIT=1 test_case blocked --engine native -k host; then exit 1; fi
rows blocked none refuse 0

cat >demo/seed_tests.blood <<'BLOOD'
namespace demo;
test "seeded_native" (seed:u64) { assert seed>=7u64 && seed<10u64 }
test "seeded_tape" (seed:u64, mut t:std.Tape) { let _=seed; assert t.pick(2u64)<2u64 }
BLOOD
BLOOD_DEV_JIT=1 test_case seeds --engine native -k seeded_native --seeds 7:3
rows seeds jit seeds 3
# Upstream ordinary Tape tests are VM-only. Do not make them native by weakening the planner.
test_case tape -k seeded_tape
rows tape none tape 0
if BLOOD_DEV_JIT=1 test_case blocked_tape --engine native -k seeded_tape --seeds 7:3; then exit 1; fi
rows blocked_tape none tape-refuse 0
rc=0; test_case empty -k nonexistent || rc=$?
[ "$rc" = 2 ]; rows empty none empty 0
cmp before db/k2/HEAD; cmp seal db/k2-cache/HEAD
[ ! -e db/k2-cache/image/HEAD ]
[ "$(cat db/pack.wal)" = closed ]
printf 'Full selected CLI acceptance passed on %s (%s), %s.\n' "$(/usr/bin/sw_vers -productVersion)" "$(/usr/bin/sw_vers -buildVersion)" "$(uname -m)"
