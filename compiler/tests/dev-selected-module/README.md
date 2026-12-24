# Direct signed-module worker

This **separate** resident route lets dyld load an authenticated, ad-hoc-signed,
thin Intel test *dylib*, then uses the pinned upstream fork/capture supervisor to
run selected cases in disposable children. Its receipt label is **dyld-resident**,
not JIT. No public selection knob changes. Explicit resident-JIT requests and
host/FFI cases are refused; an error after the commit boundary is not retryable.

The compiler is expected to link genuine direct x86 Mach-O test objects into a
module for macOS 14.0 with one C-ABI entry, int blood_dev_selected_main(int,
char **, char **). The verifier checks the exact producer digest, per-page
ad-hoc signature, thin Intel ABI, deployment, W^X, ordinary in-text export
with no resolver, both symbol directories, and exact dynamic-library
dependencies. This contract only accepts self-contained, initialization-free
modules linked to libSystem. It refuses constructors, ObjC initialization,
additional libraries, search paths, unknown loader commands or altered bytes.
A later Program-runtime adapter must supply real header/entry-table pointers
for callbacks and symbolization; do not replace them with null pointers.

Only a separately spawned single-threaded worker with an authenticated
same-UID parent Unix socket may load a module. A private frozen copy and a
direct-handle symbol lookup keep the publisher's current path and process-wide
symbol table out of the call. No anonymous executable pages are requested.
Every case retains separate environment/cwd, deadlines, result index and
captured binary output. Two successive case windows reuse the loaded image;
test globals are private in each child.

## Run the gate

    python3 compiler/tests/dev-selected-module/test.py PATCHED_SOURCE EXTRACTED_BLOOD

Native mode requires native Intel macOS (rejects Rosetta); the script creates a
real Unix socket pair and launches the separate worker. It links two real Blood
BIR objects from the fork's **compiler/tests/dev-cold-objects/emit.sh** with an
independently compiled C dispatch entry; all kernel, dyld, code signing and
subprocess behaviors are host-native.

    python3 compiler/tests/dev-selected-module/test.py PATCHED_SOURCE HOST_BLOOD --linux-smoke --clang clang --ld64 ld64.lld

Linux verifies the real signed Mach-O containing the direct BIR objects and
rejects two separately signed, semantically wrong dylibs plus three malformed
images. A separate ELF control exercises the genuine upstream fork scheduler:
two two-case windows, exact binary streams, explicit env, an ordinary failure,
a signaled case, a timed-out case and private globals. It is **not** evidence
of Darwin execution. Either mode may reuse objects from the Stage B emitter
with --objects DIR. Full public K2 scheduling and seeded Tape parity are outside
this focused gate.

Apple references: [dlopen and RTLD_FIRST](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man3/dlopen.3.html);
[Mach-O load-command and section definitions](https://github.com/apple-oss-distributions/xnu/blob/main/EXTERNAL_HEADERS/mach-o/loader.h).
