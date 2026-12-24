#!/usr/bin/env bash
# Check actual machine slices and deployment metadata; not a substitute for
# executing on Sonoma or comparing imported symbols to a Sonoma 14.0 SDK.
set -euo pipefail
[[ $# -gt 0 ]] || { echo "usage: bash compiler/verify-macho.sh MACHO [MACHO ...]" >&2; exit 2; }
for p in "$@"; do
    [[ -f "$p" ]] || { echo "missing $p" >&2; exit 1; }
    archs=$(lipo -archs "$p")
    [[ "$archs" = x86_64 ]] || { echo "$p: wanted x86_64 only, got $archs" >&2; exit 1; }
    # otool understands both Mach-O files and archive member load commands.
    # All encountered version commands must be macOS <= 14.0; unknown/empty
    # metadata fails rather than silently passing an unsuitable binary.
    if ! otool -l "$p" | awk '
        function check(v, a,n) {
            n=split(v,a,".")
            if (n<2 || a[1]!~/^[0-9]+$/ || a[2]!~/^[0-9]+$/ ||
                (n>2 && a[3]!~/^[0-9]+$/)) bad=1
            if ((a[1]+0)>14 || ((a[1]+0)==14 && ((a[2]+0)>0 || (a[3]+0)>0))) bad=1
            found++
            print "deployment minos=" v
        }
        $1=="cmd" { mode=$2; next }
        mode=="LC_BUILD_VERSION" && $1=="platform" && ($2!="1" && toupper($2)!="MACOS") {bad=1}
        mode=="LC_BUILD_VERSION" && $1=="minos" { check($2) }
        mode=="LC_VERSION_MIN_MACOSX" && $1=="version" { check($2) }
        END { exit (!found || bad) }
    '; then
        echo "$p: not a verified macOS 14.0-or-earlier deployment target" >&2
        exit 1
    fi
    # These APIs were only added in Sonoma 14.4; portability patches must
    # dynamically resolve any optional use and supply a fallback.
    imports=$(nm -u "$p")
    if grep -Eq '(^|[[:space:]])_os_sync_(wait_on_address|wake_by_address)' <<< "$imports"; then
        echo "$p: direct os_sync import (14.4+) found" >&2
        exit 1
    fi
    printf 'PASS: %s (x86_64, macOS deployment metadata <=14.0)\n' "$p"
done
