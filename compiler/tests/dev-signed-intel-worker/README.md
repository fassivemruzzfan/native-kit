# Signed Intel selected-test worker (macOS 14+)

This is a private compiler/worker API, not an enabled backend. The ordinary ARM
wire format and compiler flags are unchanged. Intel has its own internal flag,
endpoint hash domain, typed publisher receipt and packet decoder. The worker
authenticates the peer, pins the Program provider and verifies its Intel signed
export set and loaded owner. Only the established local READY/commit boundary
can launch an isolated test. A missing answer after commit is never a reason
to run a case again. Host/FFI cases are not eligible.

The worker maps a private O_RDONLY copy of the verified signed executable:
never modifies text, never allocates anonymous executable memory, and never
requests a writable executable page. The fixed emitter's bind and local rebase
records are validated before any install. The import plan must exactly match the
compiler's typed receipt. Private GOT/immutable entry pointers are bound before
the GOT is frozen read-only. Text is file-backed RX, data RW/NX and LINKEDIT
read-only. An old complete generation stays installed if preparation fails.

Dependencies: native-kit compiler patches 0013 (publisher), 0014 (verified
snapshot), 0015 (receipt), and 0018 (arch-checked provider). This patch is in
upstream Blood source format; keep the test files alongside one another in
`compiler/tests/dev-signed-intel-worker` of the kit.

Run `python3 compiler/tests/dev-signed-intel-worker/test.py PATCHED_BLOOD_SOURCE HOST_BLOOD`
on a physical Intel Mac running 14 or later with Xcode command-line tools.
There are two gates: actual signed machine instructions in the guarded installer,
then the same program through the native on-demand IPC supervisor with warm
and retained generations (same worker PID). Native run also checks real kernel
page protections from the test child. Hardened-runtime or filesystem rejections
are failures, never instructions to weaken platform policy.

`--linux-smoke` is a separately labeled x86 ABI portability gate, not a Darwin
or Apple signing-policy run. It regenerates cold/warm MH_EXECUTEs from the pinned
compiler and exercises their x86 code with a small ELF fixture Program provider:
15 isolated children, 41→42→original 41, captured function addresses, host
function bind, binary stdout, ordinary failure, signal and deadline, and live
file-backed page permissions. Four malformed specimens are independently signed
by the ordinary fixture writer and rejected by the structural decoder: wrong
bind, local rebase, chain page and library ordinal. It also checks corrupted
signature, unknown digest and refusal of the public Darwin worker API on Linux.
The suite does not use externally downloaded or prebuilt binaries as fixtures.
Public Test selection and the full selected-property/Tape acceptance matrix are
separate gates; passing this test alone is not full compiler parity.
