#!/bin/bash
# Local entry point for the public native-kit compiler transfer from Actions 51806805240.
# Producer verified the inner SHA; GitHub reports the outer ZIP hash/size.
# No native result is implied; this launcher performs receiver-side checks and starts qualification. No sudo, account/runner registration,
# release publication or automatic dependency installation. Never runs IR on a non-qualifying Mac.
set -euo pipefail
umask 077
case "$#" in 1) ;; *) printf '%s\n' "Usage: bash $0 path/to/transfer.zip-or-extracted-folder" >&2; exit 2;; esac
download=$1
# Never silently qualify the frozen 32-patch main build when invoked from a
# checkout carrying a different compiler. Standalone copies remain historical.
script_dir=$(cd "$(dirname "$0")" && pwd -P)
if test -d "$script_dir/patches"; then
  queue=$(git -C "$script_dir" rev-parse --verify 'HEAD:compiler/patches' 2>/dev/null || true)
  if [[ $queue != 637443461545a83971646731725eb44b25304cf1 ]]; then
    printf '%s\n' 'This historical launcher tests only the 32-patch main build, not this checkout.' \
      'For the Devin port use compiler/receive_devin_transfer.py; see compiler/DEVIN-14.8.2-TRANSFER.md.' >&2
    exit 2
  fi
fi
[[ "$(uname -sm)" == 'Darwin x86_64' ]] && [[ "$(/usr/bin/sw_vers -productVersion)" == 14.8.2 ]] &&
  [[ "$(/usr/bin/sw_vers -buildVersion)" == 23J126 ]] ||
  { printf '%s\n' 'Requires native Intel macOS 14.8.2 (23J126); no alternate OS will be certified.' >&2; exit 1; }
[[ -f "$download" || -d "$download" ]] || { printf '%s\n' 'Select the original transfer ZIP, its extracted folder, or the intact inner tar.gz.' >&2; exit 2; }
src=80e348da1891603099b9e566b3be628bd81874c0
gate=ff9ceb03d28fa0de2a2c8109522a38b7a8a312fc
control=07eaea46c17f7fdb4d33a9ad6a13f7d1c98b0aa5
up=932e591be5ac93db64bb9fdc52c7ca8322485431
tree=c01988f3775b52c1413eac1387fc2f089a0ba217
receipt256=52b1999743267385073ca1d2cec063380b5aba27386fc12f006cae6a7272194f
zipbytes=165734447
ziphash=3352317b1c2438354cd4eb408bebd644503b7575858e261de08f2a4342e9d28a
irhash=749c1f302de06a20431761d63d6a83343c7cbb9b1cb5700b12592b984f788d45
base=$(mktemp -d "$HOME/native-kit-1482.XXXXXXXX")
printf 'Private work folder: %s\n' "$base"
kit="$base/kit"
# Download only public source; do not use credentials or write global Git settings.
GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
  git -c credential.helper= clone --quiet --no-checkout https://github.com/fassivemruzzfan/native-kit "$kit"
git -C "$kit" checkout --quiet --detach "$gate"
[[ "$(git -C "$kit" rev-parse HEAD)" == "$gate" ]]
git -C "$kit" merge-base --is-ancestor "$src" "$gate"
git -C "$kit" diff --exit-code --quiet "$src" "$gate" -- compiler/patches
[[ "$(git -C "$kit" show "$control:.github/sonoma-1482-transfer.pin")" == "$src" ]]
python3 -B "$kit/compiler/qualify_sonoma_1482.py" --check-host
# The extraction helper comes from the exact transfer workflow control commit.
git -C "$kit" show "$control:.github/sonoma-transfer/verify.py" > "$base/verify-transfer.py"
archive=blood-x86_64-ir.tar.gz
if [[ -d "$download" || "${download##*/}" == "$archive" ]]; then
  # Safari may expand the outer ZIP. Only the two known, regular files matter;
  # the externally published inner digest still pins every input byte.
  if [[ -d "$download" ]]; then from="$download"; else from=$(dirname "$download"); fi
  for name in "$archive" SHA256SUMS.txt; do
    [[ -f "$from/$name" && ! -L "$from/$name" ]] || { printf 'Missing regular file: %s\n' "$name" >&2; exit 1; }
  done
  mkdir "$base/transfer"
  cp "$from/$archive" "$base/transfer/$archive"
  cp "$from/SHA256SUMS.txt" "$base/transfer/SHA256SUMS.txt"
  printf '%s\n' 'Checking the inner archive directly (download was already expanded).'
else
  python3 -B "$base/verify-transfer.py" unzip "$download" "$base/transfer" "$zipbytes" "$ziphash"
fi
( cd "$base/transfer"
  printf '%s  %s\n' "$irhash" "$archive" | cmp - SHA256SUMS.txt
  /usr/bin/shasum -a 256 -c SHA256SUMS.txt
)
input="$base/transfer/$archive"
( cd "$base"
  /usr/bin/tar -xOf "$input" ir/COMPILER-SOURCE.json > COMPILER-SOURCE.json
  printf '%s  COMPILER-SOURCE.json\n' "$receipt256" | /usr/bin/shasum -a 256 -c -
  python3 -B "$kit/compiler/source-receipt.py" verify --patches "$kit/compiler/patches" \
    --upstream "$up" --tree "$tree" "$base/COMPILER-SOURCE.json"
)
printf 'Verified pinned bootstrap input only; beginning real Sonoma tests.\n'
# The runner creates a new result dir. A failed run has logs but no qualification.json.
exec python3 -B "$kit/compiler/qualify_sonoma_1482.py" "$input" "$base/result"
