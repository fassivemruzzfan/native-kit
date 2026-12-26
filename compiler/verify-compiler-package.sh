#!/usr/bin/env bash
# Receipt for the exact compiler archive users download, not the staging directory.
set -euo pipefail
export LC_ALL=C COPYFILE_DISABLE=1
[[ $# == 2 ]] || { echo 'usage: verify-compiler-package.sh ARCHIVE PATCHED-SOURCE' >&2; exit 2; }
arc="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
src=$(cd "$2" && pwd -P)
here=$(cd "$(dirname "$0")" && pwd -P)
[[ "$(uname -sm)" == 'Darwin x86_64' && "$(sysctl -in sysctl.proc_translated 2>/dev/null || true)" != 1 ]] ||
    { echo 'requires a native Intel macOS host' >&2; exit 1; }
sh "$src/tools/check-release-tarball.sh" --strict --name blood --target macos-x64 "$arc"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/native-kit-roundtrip.XXXXXXXX")
trap 'chmod -R u+rwX "$tmp" 2>/dev/null || :; rm -rf "$tmp"' EXIT
mkdir "$tmp/home" "$tmp/empty"
st="$tmp/unpack"
# A checkout-only installer could pass even when users receive no installer,
# or a different one. Both hosted and exact-host releases ship this sibling.
installer="$(dirname "$arc")/install-intel.py"
[[ -f "$installer" && ! -L "$installer" ]] && cmp -s "$installer" "$here/install-intel.py" ||
    { echo 'release installer is missing or differs from the qualified source' >&2; exit 1; }
python3 -I -B "$installer" "$arc" "$st"
if python3 -I -B "$installer" "$arc" "$st" >"$tmp/reinstall.log" 2>&1; then
    echo 'installer replaced an existing destination' >&2; exit 1
fi
grep -F 'destination must not exist' "$tmp/reinstall.log" >/dev/null
for f in LICENSE README.md THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt UPSTREAM_REV \
    share/skill/SKILL.md share/skill/.version share/skill/std.sig share/skill/pkg.sig \
    share/migrations/UPGRADE.md share/migrations/api-diff.txt std-store/sysroot.k2; do
    [[ -f "$st/$f" && -s "$st/$f" && ! -L "$st/$f" ]] || { printf 'missing package member: %s\n' "$f" >&2; exit 1; }
done
[[ "$(cat "$st/UPSTREAM_REV")" == "$(git -C "$src" rev-parse HEAD)" ]]
python3 -B "$here/source-receipt.py" verify --patches "$here/patches" \
    --upstream "$(git -C "$src" rev-parse HEAD)" --tree "$(git -C "$src" write-tree)" \
    "$st/share/native-kit/compiler-source.json"
codesign --verify --strict "$st/blood"
codesign --verify --strict "$st/blood-dev"
bash "$here/verify-macho.sh" "$st/blood" "$st/blood-dev"
unset BLOOD_STD_STORE B2_STD_STORE
export HOME="$tmp/home" BLOOD_THREADS=1 BLOOD_JOBS=1
cd "$tmp/empty"
[[ "$("$st/blood" --json --version | jq -er '.version')" == "$(cat "$st/share/skill/.version")" ]]
"$st/blood-dev" --version
"$st/blood-dev" --help >/dev/null
sh "$src/tools/check-packaged-std.sh" "$st/blood"
sh "$src/tools/smoke-real-pkg.sh" "$st/blood" "$src/pkg/toml"
BLOOD="$st/blood" bash "$here/test-compiler-modes.sh"
BLOOD="$st/blood" bash "$here/test-dev-backends.sh"
BLOOD_COMPILER="$st/blood" BLOOD_STD_STORE="$st/std-store" bash "$here/test-intel-direct-build.sh"
BLOOD_COMPILER="$st/blood" BLOOD_STD_STORE="$st/std-store" bash "$here/test-intel-optional-program.sh"
BLOOD_COMPILER="$st/blood" BLOOD_STD_STORE="$st/std-store" bash "$here/test-intel-direct-tests.sh"
python3 -B "$here/tests/dev-macho/test.py" "$src" "$st/blood"
python3 -B "$here/tests/dev-selected-snapshot/test.py" "$src" "$st/blood"
python3 -B "$here/tests/dev-macho-publisher/test.py" "$src" "$st/blood"
python3 -B "$here/tests/dev-selected-module/test.py" "$src" "$st/blood"
python3 -B "$here/tests/dev-program/test.py" --source "$src" --blood "$st/blood"
python3 -B "$here/tests/dev-program-published/test.py" --source "$src" --blood "$st/blood"
python3 -B "$here/tests/dev-signed-intel-worker/test.py" "$src" "$st/blood"
printf 'PASS: extracted compiler release, std-store, upstream release payload and TOML test suite\n'
