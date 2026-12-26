# Developer builds on Intel macOS

Use `blood build --dev app.main -o app` normally. Like the pinned upstream
compiler's default build policy, the Intel port uses LLVM to make native machine
code. It is not an interpreter or an ARM/Rosetta wrapper. An explicit
`BLOOD_DEV_BACKEND=llvm` selects the same policy. Upstream's selected-test
default for Intel macOS is LLVM too.

**Different feature:** the hidden debugging switch `--no-fallback` demands an
upstream *direct development image* instead of the normal LLVM output. The
upstream direct x64 emitter is for Linux x86-64 (ELF, Linux worker); the
direct Mach-O emitter and development JIT are for Apple Silicon. Neither upstream path is an
Intel macOS publisher. Without the experimental opt-in below, selecting a direct backend for an
ordinary supported Intel `--dev` executable falls back to LLVM; adding
`--no-fallback` must instead fail
and leave any previous executable intact. Don't use `--no-fallback` for ordinary
Intel development. This is a limitation of the optional fast backend, not the
removal of the public developer build mode. Full compiler source and native
self-hosting do not imply direct-backend or JIT parity with Apple Silicon.

Sources at the pinned upstream revision:
[backend selection](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/compiler/emit/native/dev.blood),
[x64 eligibility](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/compiler/emit/dev/x64.blood),
[Linux worker](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/compiler/dev_x64/arena.blood),
[arm64 Mach-O format](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/compiler/dev_arm64/macho.blood)
and [Apple Silicon's explicit fast-backend test](https://github.com/anomalyco/blood/blob/932e591be5ac93db64bb9fdc52c7ca8322485431/tools/query-arm64-test.sh).

`compiler/test-dev-backends.sh` is an acceptance test with the extracted Intel
compiler. Its `--linux-smoke` path is a Linux control, not a substitute for
running the Intel package on macOS.

## Experimental Intel direct route

The default above is unchanged. An experimental K2 switch routes explicitly
requested `x64` builds, or strict acceptance builds, through the private Intel
Mach-O Program emitter on a native Intel Mac running macOS 14 or later. The
running compiler itself reads the CPU vendor, OS version and Rosetta status. Setting a target triple on another platform is not enough.
The full public direct path is not certified until the native package passes
the build **and** selected-test acceptance gates.

For an eligible ordinary optional build, opt in and name the backend explicitly:

```sh
BLOOD_EXPERIMENTAL_MACX64_DIRECT=1 BLOOD_DEV_BACKEND=x64 \
  blood build --dev app.main -o app
```

The switch alone does not change the default LLVM route. If the direct image
legitimately declines (for example a legal CRC-32 program requiring the LLVM
intrinsic), this optional request uses the ordinary LLVM backend. With
`--no-fallback` or `BLOOD_DEV_STRICT=1` and the opted-in `x64` request, such a
decline is a refusal and a previous LLVM executable stays intact. Target,
physical host, signing, package and cache proofs still apply. Do not enable
this route for regular users by default or call it qualified before the native
package runs `test-intel-optional-program.sh` as well as the strict gates.

Maintainers can exercise the build gate with matching package contents:

```sh
BLOOD_COMPILER=/absolute/path/to/blood \
BLOOD_STD_STORE=/absolute/path/to/std-store \
bash compiler/test-intel-direct-build.sh
```

The gate sets `BLOOD_EXPERIMENTAL_MACX64_DIRECT=1` in its private workspace. It
checks actual signed output from `blood new demo`, unchanged/bodily edited
builds, type- and flag-refusal preservation, finished-receipt separation and
a live native C header change. Direct Program lowering does not mean the
provider/runtime uses no external toolchain: its separate dylib is proved and
linked. A Linux control, a Mach-O object, or a signed subprocess is not proof
of a working Intel JIT.

Run the selected-test gate with the same extracted compiler and store.

```sh
BLOOD_COMPILER=/absolute/path/to/blood \
BLOOD_STD_STORE=/absolute/path/to/std-store \
bash compiler/test-intel-direct-tests.sh
```

With the experimental switch enabled, K2 freezes a signed image for one test
before releasing its cache lock. Isolated tests can use the Intel worker.
`BLOOD_DEV_JIT=1` requires that worker and refuses host and FFI cases.
`BLOOD_DEV_JIT=0` runs the signed snapshot in a separate process. A failure
after worker submission ends the invocation to avoid repeating test effects.
The package gate checks the execution lane and case count alongside the verdict.
