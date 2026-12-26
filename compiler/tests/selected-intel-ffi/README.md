# Selected-test packages with a native initializer

`test-intel-direct-tests.sh` runs this through the extracted compiler and matching std-store. Both the Pure Blood test (which never calls C) and the HostEffectful FFI test live in a package with a C initializer. On Intel macOS, a required resident JIT must decline both without running the initializer or recording a child or worker case. With JIT explicitly off, each **signed** test child must run exactly once and initialize exactly once. The foreign call reads state initialized by the real C constructor, not a test double.

For a standalone run that keeps the per-request JSON, initializations, capture rows and runner metrics:

```
python3 -B compiler/tests/selected-intel-ffi/check.py \
  --blood /path/to/bin/blood --store /path/to/bin/std-store --work /new/private/evidence
```

`--linux-control` is a distinct mode on actual x86-64 Linux. It executes ordinary LLVM-built native tests to establish both case tiers and one real constructor run per child. It cannot take the Intel macOS acceptance path or certify the port.
