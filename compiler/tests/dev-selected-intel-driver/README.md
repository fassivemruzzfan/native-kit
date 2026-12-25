# Selected Intel Test driver

Target qualification is **native x86_64 macOS Sonoma 14.8.2**. A binary linked with a 14.0 deployment floor, a different Sonoma patch, newer macOS, Rosetta, a Linux run, or an SDK presence check is not runtime evidence for this target.

The compiler patch joins checked K2 Test products to the existing signed resident x86_64 worker. An ordinary Program may not be used as a test. The host's source Test lineage, ordered cases and dispatch count are checked. Singletons, cohorts and cache hits each get a new mode-0500 private executable inode. It is sealed to both its own digest and the exact authenticated provider used to compile it. A stale generation cannot run a new provider, even if that new dylib and its receipt otherwise verify.

Explicit JIT + host effects or callbacks is refused, never mistaken for native JIT. JIT-off / eligible host cases use their signed Test executable. A result lost after commit is not permission to replay an observable test. Captures and stats label the actual execution route. Special seed/Tape behavior follows upstream: native seed-only cases can run in the resident worker; ordinary seeded tests accepting a Tape use the VM, and explicitly forcing native is refused.

## Run

From the kit root, on actual Intel 14.8.2 with its Xcode command-line tools:

1. `python3 compiler/tests/dev-selected-intel-driver/test.py PATCHED_BLOOD_SOURCE NATIVE_HOST_BLOOD` compiles the production implementation with the genuine Mach-O publisher and strict provider verifier; checks 32 routing states, the immutable Test role, both actual native lanes, wrong provider, a self-consistent replacement provider, and a replaced image. It uses two independently built local fixtures. No downloaded test executable.
2. With the **self-built patched compiler** (not a bootstrap seed) and its sealed matching standard store: `BLOOD_COMPILER=/absolute/path/to/blood BLOOD_STD_STORE=/absolute/path/to/store sh compiler/tests/dev-selected-intel-driver/query-macx64-test.sh`. Checks a real project, cold/warm Program builds, poisoned V1, failed-build atomicity, independent singleton vs cohort routes, actual signed vs JIT receipts, seed values 7/8/9, Tape, host refusal, and empty selection. The separate release qualification command should retain its own per-invocation evidence for the exact OS. The public direct backend remains opt-in; neither gate changes the user's default backend.

On Linux x86_64 `test.py … --linux-smoke` is explicitly a **portability control only**: signed Mach-O products are regenerated and validated; real ELF fixture providers test file identity, digest pinning, and same-directory replacement rejection. It does not run Darwin or qualify a release. `python3 compiler/tests/dev-selected-intel-driver/test_verifier.py` checks the verifier itself rejects mixed, stale and contradictory evidence.
