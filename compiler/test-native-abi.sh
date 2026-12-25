#!/usr/bin/env bash
# Compile Blood with the installed sysroot, then compile and run a real C client.
# Default is a hardware Intel macOS acceptance gate; the explicitly requested
# Linux check exercises the harness/ABI only and cannot count as a Darwin pass.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
case "${1:-}" in
  '') [[ $# -eq 0 && $(uname -sm) == 'Darwin x86_64' ]] ||
        { echo 'requires native Intel macOS 14+' >&2; exit 2; }
      [[ $(sysctl -in sysctl.proc_translated 2>/dev/null || true) != 1 ]] ||
        { echo 'Rosetta does not count as a native Intel run' >&2; exit 2; }
      os=$(sw_vers -productVersion)
      [[ ${os%%.*} -ge 14 ]] || { echo 'macOS 14+ required' >&2; exit 2; }
      target=macos-x64; cc=$(xcrun --sdk macosx --find clang); symbol_prefix=_
      sdk=$(xcrun --sdk macosx --show-sdk-path)
      [[ $sdk = /* && -r "$sdk/usr/lib/libSystem.tbd" ]] || { echo 'invalid selected macOS SDK' >&2; exit 2; }
      export MACOSX_DEPLOYMENT_TARGET=14.0
      flags=(-arch x86_64 -mmacosx-version-min=14.0 -isysroot "$sdk"); libs=();;
  --linux-smoke) [[ $# -eq 1 && $(uname -sm) == 'Linux x86_64' ]] ||
        { echo '--linux-smoke requires Linux x86_64' >&2; exit 2; }
      echo 'Linux-only harness smoke; NOT a Darwin acceptance run.'
      target=linux-x64; cc=${CC:-clang}; symbol_prefix=; flags=(); libs=(-pthread -ldl -lm);;
  *) echo "usage: bash $0 [--linux-smoke]" >&2; exit 2;;
esac
blood=$(command -v "${BLOOD:-blood}") || { echo 'BLOOD must name the installed compiler' >&2; exit 1; }
blood=$(cd "$(dirname "$blood")" && pwd -P)/$(basename "$blood")
export BLOOD_OBJ_CACHE=0 BLOOD_LTO=off BLOOD_CPU=generic
work=$(mktemp -d "${TMPDIR:-/tmp}/native-kit-abi.XXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/fixture/src"
cp "$here/tests/c-abi/package.blood" "$work/fixture/"
cp "$here/tests/c-abi/src/"*.blood "$work/fixture/src/"
(cd "$work/fixture" && "$blood" --db "$work/db" build intelabi --emit staticlib --opt 1 \
    --target "$target" --emit-header "$work/fixture.h" -o "$work/libfixture.a")
test -s "$work/fixture.h"
nm -g "$work/libfixture.a" > "$work/symbols"
for symbol in probe_mixed probe_wide probe_spill probe_variadic probe_cb probe_callback probe_stat probe_directory probe_timeout probe_concurrent; do
    awk -v sym="$symbol_prefix$symbol" 'NF>=2 && $(NF-1)=="T" && $NF==sym {n++} END {exit n!=1}' "$work/symbols" ||
        { echo "Expected one defined external function: $symbol" >&2; exit 1; }
done
# The C callbacks are resolved by the client's own object when linking the archive.
"$cc" ${flags[@]+"${flags[@]}"} -std=c11 -O2 -Wall -Wextra -Werror -I "$work" \
    "$here/tests/c-abi/driver.c" "$here/tests/c-abi/runtime.c" "$work/libfixture.a" ${libs[@]+"${libs[@]}"} -o "$work/consumer"
if [[ $target == macos-x64 ]]; then
    bash "$here/verify-macho.sh" "$work/libfixture.a" "$work/consumer"
fi
(cd "$work" && BLOOD_THREADS=4 ./consumer)
