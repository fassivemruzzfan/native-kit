# Selected tests on signed Intel images

This is an internal building block. It does **not** enable direct dev mode or
provide the resident test JIT. The standalone run_intel_provider_snapshot route
rejects a requested resident JIT before doing any work. After handing the
window to the system, errors are committed failures: never rerun it implicitly.

The producer supplies the expected whole-image BLAKE3 receipt and canonical
provider root, not values asserted by a test case. Preflight checks a signed,
thin x86_64 PIE for macOS 14.0, verifies its CodeDirectory page hashes and exact
file extent, and requires its entry to lie in RX code. Maximum and initial
segment permissions may not be both writable and executable. The image may
depend only on libSystem and the compiler's receipt-pinned, absolute-RPATH
provider. The source is copied once into a freshly created private directory
and made mode 0500 before Apple's loader starts any cases. Each case gets its
own process, argv, explicit env/cwd, deadline, stdout, stderr and exit status.
The existing Darwin ARM worker now rejects other CPUs at client and worker
entry, before MAP_JIT; the Linux memfd/pidfd worker is untouched.

From the fork after applying the compiler patch:

    python3 compiler/tests/dev-selected-snapshot/test.py PATCHED_BLOOD EXTRACTED_BLOOD

The native gate refuses Linux and Rosetta. It really launches two cases and
expects distinct exit codes, full per-case binary streams and the supplied
environment. On x86_64 Linux the explicitly limited cross gate is:

    python3 compiler/tests/dev-selected-snapshot/test.py PATCHED_BLOOD BLOOD --linux-smoke --clang clang --ld64 ld64.lld

Use repeated --extra-image PATH to verify real cold/warm publisher outputs
without claiming a native launch. The Linux control checks two upstream-producer
files when supplied, the independent ad-hoc signed LLD x86_64 executable, seven
typed rejection paths and explicit non-Darwin / no-resident-fallback behavior.
No Apple SDK, Mach-O binary, or bootstrap compiler is redistributed here.
