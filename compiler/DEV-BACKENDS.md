# Developer builds on Intel macOS

Use `blood build --dev app.main -o app` normally. Like the pinned upstream
compiler's default build policy, the Intel port uses LLVM to make native machine
code. It is not an interpreter or an ARM/Rosetta wrapper. An explicit
`BLOOD_DEV_BACKEND=llvm` selects the same policy. Upstream's selected-test
default for Intel macOS is LLVM too.

**Different feature:** the hidden debugging switch `--no-fallback` demands an
upstream *direct development image* instead of the normal LLVM output. The
upstream direct x64 emitter is for Linux x86-64 (ELF, Linux worker); the
direct Mach-O emitter and development JIT are for Apple Silicon. Neither is an
Intel macOS publisher. Selecting a direct backend for an ordinary supported Intel
`--dev` executable falls back to LLVM; adding `--no-fallback` must instead fail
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
