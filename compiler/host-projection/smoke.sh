#!/usr/bin/env bash
# Real small upstream source + new distinct DBs. This isn't a whole-compiler projection claim.
set -euo pipefail
[[ $# == 4 ]] || { echo "usage: $0 UPSTREAM_SOURCE SEED_BLOOD SCANNER NEW_WORK" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
src=$(cd "$1" && pwd -P)
seed=$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")
scanner=$(cd "$(dirname "$3")" && pwd -P)/$(basename "$3")
mkdir "$4"; work=$(cd "$4" && pwd -P); full=$work/full; lean=$work/seed-only
mkdir -p "$full/compiler" "$full/std" "$work/home"
export HOME="$work/home" XDG_CACHE_HOME="$work/home/cache" BLOOD_THREADS=1 BLOOD_JOBS=1 BLOOD_OBJ_CACHE=0 BLOOD_LTO=off
export BLOOD_STD_STORE="${SMOKE_STD_STORE:-$(dirname "$seed")/std-store}"
[[ -e "$BLOOD_STD_STORE/sysroot.k2" ]] || { echo "Set SMOKE_STD_STORE to the seed's sealed std store" >&2; exit 1; }
printf '%s\n' 'Package { name: "blood", entry: "blood.probe.main" }' > "$full/package.blood"
printf '%s\n' 'Workspace { members: ["compiler"] }' > "$full/workspace.blood"
printf '%s\n' 'Package { name: "std" }' > "$full/std/package.blood"
printf '%s\n' 'Package { name:"blood",trust:.Compiler,batches:[Batch {name:"prod",include:["compiler/main.blood"]},Batch{name:"own-tests",marks:[.Test,.Leaf],include:["compiler/sort_tests.blood"]}] }' > "$full/compiler/package.blood"
printf '%s\n' 'namespace blood.probe;' 'pub fn main() -> u8 { std.sort_tests.pipeline_probe() }' > "$full/compiler/main.blood"
cp "$src/std/sort_tests.blood" "$full/compiler/sort_tests.blood"
# Deliberately invoke an unexported real helper which blanket *.test removal would break.
printf '%s\n' 'pub fn pipeline_probe() -> u8 { if sort_step(0u64) == 16294208416658607535u64 { 42u8 } else { 1u8 } }' >> "$full/compiler/sort_tests.blood"
python3 -B "$here/project-host.py" --scanner "$scanner" --source "$full" --out "$lean" --receipt "$work/projection.json.gz"
python3 -B "$here/verify-full.py" "$full" "$work/projection.json.gz"
if python3 -B "$here/verify-full.py" "$lean" "$work/projection.json.gz"; then echo "accepted a reduced workspace as full" >&2;exit 1; fi
for which in full seed-only; do
  # The miniature fixture has no standard-library implementation; its stage marker must not
  # shadow the genuine release's sealed std while executing. Make identical, explicit package
  # views without touching either verified source tree; compiler is the sole fixture member.
  mkdir "$work/run-$which"
  cp -R "$work/$which/compiler" "$work/$which/package.blood" "$work/$which/workspace.blood" "$work/run-$which/"
  (cd "$work/run-$which" && "$seed" --db "$work/db-$which" --json build --dev blood.probe.main -o "$work/bin-$which") > "$work/$which.json"
  rc=0; "$work/bin-$which" || rc=$?; [[ $rc == 42 ]]
done
cmp "$work/bin-full" "$work/bin-seed-only"
# A meaningful original upstream test runs only in the fully populated source.
(cd "$work/run-full" && "$seed" --db "$work/db-test" --json test compiler/sort_tests.blood -k 'Vec.sort_by_key handles empty, singleton, pair') > "$work/test.json"
python3 - "$work" <<'PY'
import json,pathlib,sys,hashlib
w=pathlib.Path(sys.argv[1])
for f in ['full','seed-only']:
 r=json.loads((w/(f+'.json')).read_text())
 assert r['ok'] and r['route']=='query-v2',r
r=json.loads((w/'test.json').read_text());assert r['ok'] and r['executed']==1 and r['passed']==1 and r['failed']==0,r
print('Real mixed-source A/B byte-identical, both returned 42; one original test passed. SHA256',hashlib.sha256((w/'bin-full').read_bytes()).hexdigest())
PY
