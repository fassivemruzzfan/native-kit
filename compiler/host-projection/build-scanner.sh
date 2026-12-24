#!/usr/bin/env bash
# Linux bootstrap helper only. Checked-out upstream sources are always read-only.
set -euo pipefail
[[ $# -eq 2 || $# -eq 4 ]] || { echo "usage: $0 FULL_PATCHED_BLOOD_CHECKOUT NEW_BUILD_DIR [RUNTIME_GIT_CHECKOUT GRAMMAR_GIT_CHECKOUT]" >&2; exit 2; }
dir=$(cd "$(dirname "$0")" && pwd -P)
src=$(cd "$1" && pwd -P)
mkdir "$2"; out=$(cd "$2" && pwd -P)
# Public upstream, immutable source-only pins, or caller-supplied matching checkouts.
R=da6fe9beb4f7f67beb75914ca8e0d48ae48d6406  # tree-sitter v0.25.10
G=53868306130cb4039580b2d12bf9d57684f93ab8  # published Blood grammar
fetch() {
  git init --quiet "$2"
  GIT_TERMINAL_PROMPT=0 git -C "$2" fetch --quiet --depth=1 --no-tags "$1" "$3"
  git -C "$2" -c advice.detachedHead=false checkout --quiet --detach FETCH_HEAD
}
if [[ $# -eq 4 ]]; then r=$(cd "$3" && pwd -P); g=$(cd "$4" && pwd -P)
else
  r="$out/runtime"; g="$out/grammar"
  fetch https://github.com/tree-sitter/tree-sitter.git "$r" "$R"
  fetch https://github.com/anomalyco/tree-sitter-blood.git "$g" "$G"
fi
[[ "$(git -C "$r" rev-parse HEAD)" == "$R" && "$(git -C "$g" rev-parse HEAD)" == "$G" ]]
# Reject mutable local replacements of either third-party dependency.
git -C "$r" diff --quiet HEAD -- lib
git -C "$g" diff --quiet HEAD -- grammar.js src
cmp "$src/editors/tree-sitter/grammar.js" "$g/grammar.js"
[[ "$(sha256sum "$src/editors/tree-sitter/grammar.js" | cut -d' ' -f1)" == bab0fbf1c46e19cad5e2f18588ee0cd6071f73b98b110fb43ad7cbdcbf41ba1a ]]
[[ "$(sha256sum "$g/src/parser.c" | cut -d' ' -f1)" == c334a62616b50f25513569ee4f4c17a46d62a5b19cec4b4b37934076c1586382 ]]
[[ "$(sha256sum "$src/editors/tree-sitter/src/scanner.c" | cut -d' ' -f1)" == 3ea13b3d93bcbf96cf2db34eda295cc3c8113c69bd9a13fc8cbd13f55656dc50 ]]
# The grammar matches byte-for-byte; use the source pin's scanner rather than the older mirror's scanner.
cc=${CC:-cc}
"$cc" -std=gnu11 -O1 -I"$r/lib/include" -I"$r/lib/src" -c "$r/lib/src/lib.c" -o "$out/runtime.o"
"$cc" -O0 -I"$g/src" -c "$g/src/parser.c" -o "$out/grammar.o"
"$cc" -O1 -I"$g/src" -c "$src/editors/tree-sitter/src/scanner.c" -o "$out/scanner.o"
"$cc" -std=gnu11 -O1 -I"$r/lib/include" "$dir/scan.c" "$out/runtime.o" "$out/grammar.o" "$out/scanner.o" -o "$out/blood-source-scan"
printf '%s\n' 'namespace demo;' 'test "keep grammar working" { assert true }' | "$out/blood-source-scan" | grep -q '^test_item'
