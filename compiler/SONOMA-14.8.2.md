# Qualifying Intel macOS 14.8.2

**No runtime pass is implied by this file.** A compiler built with
`MACOSX_DEPLOYMENT_TARGET=14.0`, a Linux cross build, a translated process, and a
green hosted Intel 15/26 job do not prove this target. The final gate requires
macOS **14.8.2 (23J126)**, a native x86_64 process, GenuineIntel and no reported
hypervisor. The [historical Intel image manifest](https://github.com/actions/runner-images/releases/tag/macos-14%2F20251125.0031)
records the same product/build. These are local OS identity checks, not hardware
attestation. No self-hosted runner, persistent credentials, OS reinstall, release
publication, or user data collection is required by the gate.

## Current compiler with 40 patches

The [current patch queue](../INTEL-STATUS.md) includes a test-only change to
the Darwin worker probe. Even a test-only edit changes the source receipt.
Build a [fresh seed on Intel](README-bootstrap.md#rebuild-on-an-intel-mac)
from a trusted compiler package and run the manual qualifier below, or use a
matching full export from the [Devin workflow](../.github/workflows/devin-sonoma-transfer.yml)
with [its receiver](DEVIN-14.8.2-TRANSFER.md). The receiver accepts a later
`--qualify-commit` only when every compiler and IR input matches.

## Historical main transfer: 32 patches, not the Devin port

The pinned producer [completed successfully](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240).
Download the [original Actions transfer ZIP](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240/artifacts/17859710162) from an already signed-in GitHub browser (or transfer that exact ZIP from another device). Its published SHA256 is `3352317b1c2438354cd4eb408bebd644503b7575858e261de08f2a4342e9d28a`, 165,734,447 bytes. The source tree is `c01988f3775b52c1413eac1387fc2f089a0ba217`. No GitHub token or runner registration is needed by the launcher. Actions artifacts expire; this link is a bootstrap input, **not a runnable compiler release**.

With the prerequisites below already installed on the actual Intel Sonoma Mac, use the public fork's local launcher:

```sh
git clone https://github.com/fassivemruzzfan/native-kit
cd native-kit
bash compiler/qualify-native-kit-14.8.2.sh "/path/to/the-downloaded-transfer.zip"
```

The launcher also accepts the auto-expanded folder or the original inner tar with its adjacent SHA256SUMS.txt. It clones the public repository into a new private folder, selects gate revision `ff9ceb03d28fa0de2a2c8109522a38b7a8a312fc`, verifies its compiler patches match producer `80e348da1891603099b9e566b3be628bd81874c0`, and checks the receiver's actual archive bytes before building. It never uploads local logs, installs tools, changes the OS, or publishes a release.

## General/manual qualification instructions

On that Mac use a full checkout of the commit you want to test. Install the
working build/test prerequisites before starting (see the [exact compatible toolchain](SONOMA-1482-TOOLCHAIN.md)): Apple developer tools with
Clang/Swift and a macOS SDK, Python 3, Git, Bash, make, jq, Node with executable
TypeScript support and its N-API headers, Rust, FFmpeg and ffprobe (including
libx264). Use a logged-in graphical session: the unmodified native-kit SDK
exercises AppKit/WebKit as well as media, not just command-line linking.
The source build is substantial; allow ample local RAM, disk and time. No
sudo, paid CI or automatic package installation is performed by these commands.

```sh
# Checks host identity ONLY, does not run the port or produce a success receipt.
python3 -B compiler/qualify_sonoma_1482.py --check-host

# Use an exact matching transfer from bootstrap.sh emit-linux (IR),
# seed-intel or cross-arm (seed). Keep its SHA256SUMS.txt adjacent.
# Use a NEW path OUTSIDE this checkout for each full run.
python3 -B compiler/qualify_sonoma_1482.py \
  /absolute/transfer/blood-x86_64-ir.tar.gz /absolute/work/native-kit-14.8.2-run-1
```

The command clones the local committed revision into fresh work; it does not ship
uncommitted changes. It verifies the transfer via the existing bootstrap checks,
links IR when necessary, self-hosts the complete pinned compiler on this Mac,
seals std, creates the release tarball and installs its exact bytes in a fresh
prefix. It uses that installation for the C ABI and relocated-IR probes, the
entire `make verify` SDK suite, exported SDK ZIP clients, direct-build cold/warm/
patch/last-good and cache controls, selected tests, and the pinned upstream core
compiler/ownership test selections. The compiler corpus ingests the complete test-bearing source with
`load --stage-only .` in a separate process, then performs a real ordinary full `load .`
on that same fresh database and exact staged source fence. The stage-only receipt
is not a source check. All 152 workspace packages must match, and full evaluation
must have nonzero checked work without a seal hit. A native seed previously linked from an authenticated transfer can be used via the existing
seed input route. With separately verified original native link evidence, supply
`--linked-seed-provenance /absolute/path/to/linked-seed-provenance.json` to the qualifier.
The qualifier binds the supplementary witness, the actual seed digest, the
physical host and the freshly rebuilt compiler source receipt. It still performs
every native self-build, package and corpus gate; it does not claim another IR link.

The native compiler self-host stage, both source-load commands and frozen test
invocations use the upstream `BLOOD_QUERY_CACHE_MB=64` decoded block/object cache
budget; this does not cap total RSS, select tests, or change the default compiler
engine. Each original suite then runs uncached on that exact frozen checked head. Use a fresh, durable private
workspace outside the checkout (not an automatically purged temporary directory).
Each executed stage now leaves its actual invocation, streams, exit status, and
atomic result receipt; the successfully completed pre-corpus gates seal a separate
prefix checkpoint, then the checked source and each passing original suite
receive their own checkpoints. These are recovery evidence, not a completed
native qualification. Only the final `qualification.json` after all original
tests and package checks constitutes a full clean run. The current independent parser roster requires **2,544 direct declarations**: query 875, store 166, ARM/Intel Darwin backend 82, x64 backend 129, ownership 1,188, query-v2 driver 99, std core 4 and the upstream std service-wiring regression 1. Focused runs are split at file boundaries (up to 160 direct tests); only the upstream ownership run requests all reaching callers. Every required name and complete uncached observation is checked. Optional transitive foreign-OS exclusions are reported by the compiler. These are declarations whose bodies ran, not proof that OS/architecture-guarded assertions for a different platform ran on Intel.

The installed compiler also builds an ordinary upstream `--export-rt` executable and two
`--emit dylib --state-type app.State` plugin versions in both dev and release modes.
Each running host loads both versions, preserves its state across them (10 → 11 → 14),
and checks shared runtime thread identity and allocation behavior. A changed layout must
produce a different state ABI sidecar, and this incompatible plugin is not loaded. This
is explicit host-driven reload, not an automatic file watcher or the C SDK `cdylib`.
`compiler/test-hot-reload.py` can run this focused check against an installed package;
its separate `--linux-reference` mode cannot satisfy the native qualification.

The final Mach-O inventory is not a claim
that every future API or every platform-specific upstream test was exercised.

The selected test gate requires both count-checked raw child rows and matching
Intel runner metrics. It covers a real resident assertion failure (exactly one
execution), signed-exec, host effects and explicit host-JIT refusal, an uncaptured
two-member worker group, and distinct native seeds 7/8/9. Upstream's **ordinary
non-prop** `std.Tape` is VM-only: it must run there, reproduce a genuine failure
via its replay token and refuse forced native. This VM result never counts as a
JIT success. Direct backend selection remains explicitly experimental unless
separately enabled and tested for public use.

Only after **every** mandatory stage passes does the runner write
`WORK/qualification.json` with host build, fork/patch identity, completed stages,
upstream test counts, and hashes for the tested archives/logs/selected evidence.
A completed `WORK/release/` is self-contained: it holds the compiler tarball,
SDK ZIP and its checksum sidecar, the exact standalone `install-intel.py` tested
by the gate, and `SHA256SUMS.txt`. From that folder, follow the
[download/install steps](README-bootstrap.md#install-the-downloaded-compiler-on-an-intel-mac);
no source checkout is needed. Per-stage diagnostics are in `WORK/logs/`.
On failure the work and first failed stage are retained, but there is no final
qualification report. Nothing is automatically uploaded. Full logs may contain
local paths; inspect them before sharing.

Before starting the expensive self-build, the qualifier now runs a separate,
bounded WebKit check using the actual Objective-C bridge and window code. It
requires the [current user's logged-in Quartz console session](https://developer.apple.com/documentation/coregraphics/cgsessioncopycurrentdictionary%28%29),
loads only a generated loopback page in a transparent window, checks that this
window does not take focus, decodes its red/blue PNG independently, and checks
a committed IndexedDB marker after restarting the host. A second fresh named
profile and an ephemeral one must not see it. The check removes the writer and
reopens that same test UUID at the same origin in a fresh process: its marker
must now be absent. Both temporary profiles are then removed. Each removal
initializes WebKit with an ephemeral configuration without opening a window or
enumerating profiles. The check deletes only its own
random [WebKit named data stores](https://webkit.org/blog/14423/building-profiles-with-new-webkit-api/)
and does not ask for screen-recording access, open another app's windows, or
inspect login data. Run it separately on the target with:

```sh
python3 -B compiler/check_webkit_runtime.py --report webkit-runtime.json
```

The JSON records the OS build and actual WebKit framework version. This fast
check is neither a Blood tool/CLI test nor the released SwiftUI embedding test;
both remain mandatory in the full qualification. A different Intel macOS
version requires an explicit `--other-intel-smoke` and never certifies 14.8.2.

For fast source-level regression checks on any OS:

```sh
python3 -B compiler/test_intel_acceptance.py -v
python3 -B compiler/test_sonoma_corpus.py -v
```

For isolated native selected-test debugging with a matching installed compiler:

```sh
python3 -B compiler/qualify_selected_intel.py --blood /absolute/install/blood \
  --evidence /absolute/new-evidence
```

Only this last, **subset** command has `--other-intel-smoke`; it cannot create a
full 14.8.2 report. Toolchain preflights and unit tests are not release evidence.

When a compiler patch intentionally changes a covered test, regenerate the reviewed
`compiler/sonoma-corpus.json` from the complete patched source with the independent
`blood-source-scan` built by `compiler/host-projection/build-scanner.sh`:
`python3 -B compiler/generate_sonoma_corpus.py /path/to/patched-blood /path/to/blood-source-scan`.
Compare the generated roster with the old one; **do not** generate expectations from
the compiler being qualified. Neither the scanner nor its build dependencies are required on the Sonoma Mac.

### Check real imports against the running OS

The full qualifier builds a tiny separate Intel executable for **each recorded Apple
provider** of the finished compiler, CLI, dylib and non-Swift client binaries in
its inventory. It also checks the actual cold direct Program and its pinned
provider while the extracted-compiler test still holds them, saving their hashes
and bindings in `direct-program-imports.json`. Each executable contains only a table of non-lazy pointers and a
loop that checks every required pointer for null. The gate rechecks the
[Mach-O two-level binding](https://github.com/apple-oss-distributions/dyld/blob/main/doc/man/man3/dlsym.3)
for the original provider and symbol spelling before actually starting that
executable on 14.8.2. Linking against a newer SDK alone does not pass. No input
product, arbitrary user path or third-party dylib is loaded by the probe; the
only external dependencies allowed are that recorded public system provider and
libSystem. Legitimate re-exports by the named provider are allowed.

`compiler/check_sonoma_imports.py` prints a per-provider JSON report to the
qualification log. Weak imports/weak-only loads are reported, not required.
Local products, the Node host namespace, runtime string lookups, Objective-C
selectors, and static-archive-only paths are outside this check; use the SDK,
client and native execution gates for those. Source-level API-availability
warnings are checked separately under the selected Apple SDK.

### Installed compiler sanitizer modes

On the exact Intel host, the full qualifier also runs the **installed** Blood
compiler in development and release for each of `--asan`, `--tsan` and
`--ubsan`. These are the upstream LLVM/Clang routes, not the experimental
direct-image backend. In an isolated checkout of a small valid Blood + C +
Objective-C package, each program must compute its expected mode-specific
answer and its selected test must execute once, uncached, with both foreign
frontends confirming the same instrumentation. The unoptimized Blood, C and
Objective-C objects must carry real memory-check hooks for ASan/TSan. For UBSan,
only the C and Objective-C objects must carry the signed-add abort handler;
[upstream deliberately leaves Blood IR unchanged for UBSan](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/compiler/codegen/sanitizer.blood).
The checks use no invalid accesses, overflow or races, and do not claim leak coverage.

For every mode/profile pair the new executable must strongly link the matching
`libclang_rt.*_osx_dynamic.dylib`. The executable itself enumerates its loaded
dyld images. The loaded file must be the same file as the selected Clang's
x86_64 compiler-rt dylib, not merely have the same filename. The mode report
records the selected compiler, SDK, Xcode version when available, program and
runtime hashes. A strict direct request must refuse without replacing the warm
LLVM executable; incompatible combinations (two sanitizers, bootstrap IR with
a sanitizer, VM or page-guarded tests with a sanitizer) must fail explicitly.
[Apple documents its three sanitizer flags and the 64-bit macOS requirement for TSan](https://developer.apple.com/documentation/xcode/diagnosing-memory-thread-and-crash-issues-early).
No Xcode libraries are copied into the release.

To run just this subset on the target:
```sh
python3 -B compiler/check_sonoma_sanitizers.py --blood /absolute/installed/blood \
  --report /absolute/new-compiler-sanitizers.json
```
A Linux x86_64 developer may exercise the clean build/test, instrumentation and
argument controls with the separate `--linux-smoke` option and matching Linux
Clang/compiler-rt. A Linux result never qualifies Darwin and contains no dyld
evidence. The subset alone does not qualify the port on any OS.
