# Intel Darwin direct Program runtime gate

This is a bounded compiler/provider test, not a substitute for accepting public `--dev --no-fallback`. It builds an entry point against the **patched upstream compiler sources** and has that entry emit direct x86-64 Mach-O objects. The Program runtime, TLS accessors, parking implementation and type-specific retain/drop implementations come from that same compiler. The small C sources are drivers only; they define no Blood runtime hooks.

On an actual Intel Mac with Xcode Command Line Tools:

```sh
python3 compiler/tests/dev-program/test.py --source /path/to/patched-blood --blood /path/to/blood
```

The gate compiles and signs the provider and executable with a macOS 14.0 deployment target and strict undefined-symbol treatment. Omitting the provider must fail, as must removing only the typed ownership companion. It verifies both emitted Mach-O kinds, import shapes and the provider’s exact exports, signature and CPU using the upstream verifier, including rejection with the opposite architecture. Native runs additionally exercise checked arithmetic and fatal traps, source sites, unwind/TLS access on independent pthreads, real allocation and ownership, aligned empty-buffer identity, nonblocking parking, and a mixed-argument variadic transfer through the provider entry thunk. Test duration and memory depend on the installed compiler and host, not the application being compiled.

For a **cross-link-only** check on Linux, supply a cross-capable Clang, ld64.lld and an independently obtained x86_64 Darwin system link interface. The script does not download an SDK and prints the input interface's SHA-256. It never claims that this ran macOS or tested Sonoma's dynamic libraries.

```sh
python3 compiler/tests/dev-program/test.py --source /path/to/patched-blood --blood /path/to/seed \
  --clang /path/to/clang --linker /path/to/ld64.lld --interface /path/to/libSystem.tbd --linux-cpu-control
```

A platform mismatch, unexpected export, unresolved runtime symbol or successful negative link is a failure. The ordinary cold objects intentionally use the system linker's raw names. Published images separately use address getters and stable 16-byte entries; the generic ELF resident provider, Linux futex syscall and ARM64 veneer encoding are not interchangeable.

On an x86-64 Linux host, the optional `--linux-cpu-control` step translates only Mach-O relocation records to corresponding ELF relocations. It executes the emitted instruction bytes with the compiler-emitted typed ownership routines, aligned sentinel, and Darwin parking implementation. Its OS-call adapter tests optional symbols both present and absent (including equality, inequality and error); this is not a macOS or dyld run. It requires a Clang with a native x86-64 Linux backend.


The gate also relinks the very same Program objects and export list using ld64's ordinary flags.
Signed chained-fixup and classic-binding providers with explicit library ordinals must pass.
A signed flat-namespace image and two-level images containing a process-wide dynamic lookup
must fail, including a classic lazy call. All negatives retain the expected CPU, install name,
CodeDirectory and exports; none are loaded. Both the symbol table and the dyld binding records
are tested independently. The format check allows weak imports bound to an explicit dependency,
not implicit host, flat, or global weak lookup. A passing cross-format run does not establish
that dyld executed these bytes on Intel macOS.

On the actual Intel macOS 14.8.2 CLT, the default Apple linker 1115.7.3
silently emitted a classic-binding image for the existing dynamic-chain
negative despite the chained flag. The harness checks the actual output:
when it is classic, it preserves the first signed image as a diagnostic and
retries the identical link with Apple's installed `-ld_classic` selector
(954.16 on the observed host). The second image must contain genuine chained
fixups and pass signature verification. The original production provider
verifier must then reject it for the same dynamic-lookup policy as before.
No classic fallback counts as the chained test, no test is skipped, and the
alternate linker is not requested when the normal linker already emits
genuine chained fixups. This changes test generation only, not production
linking, acceptance policy or deployment.
