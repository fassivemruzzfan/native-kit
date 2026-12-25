# Full cold publication from the original source products

Optional developer witness, not a substitute for the fork's native installer, bootstraps, public CLI or exact-OS release jobs. These probes operate only on the private work directory produced by `../check.py` and never mutate the supplied upstream source, linked GitHub fork or installed compiler. Their normal host-probe build can consume several GiB; they are intentionally not added to every CI run.

Run [the source-facet check](../README.md) first. Use the same `--blood` compiler and do **not** move the retained working tree between these steps. The original authenticated store/branch is part of the proof. A second `signed-cold` directory is never overwritten automatically.

**Cross-link only, without fetching any SDK or redistributing system files:**

```
python3 compiler/tests/starter-source/cold/check.py --previous /path/to/source-work \
  --blood /path/to/trusted/host/blood --cc /path/to/llvm/bin/clang \
  --linker /path/to/llvm/bin/ld64.lld --system-interface /path/to/real/libSystem.tbd
```

Alternatively pass a previously configured strict Darwin cross-driver as `--cc` and omit `--linker` and `--system-interface`. The upstream provisioner enforces normal two-level linkage and rejects missing imports. The linker does not substitute an executable process, SDK or runtime for testing on macOS. Normal host-compiler builds still use the host `BLOOD_CC` or default host clang.

**Actual Intel macOS 14.8.2 only:**

```
python3 compiler/tests/starter-source/cold/check.py --previous /path/to/source-work \
  --blood /path/to/native/blood --cc /usr/bin/clang --native-run
```

`--native-run` refuses other systems and Rosetta. It checks the real Apple code signature for both products and both providers. Darwin must launch the Program twice: success prints the stock line, and opening fd 1 read-only produces the ordinary compiler's exact nonzero error/diagnostic. The genuine Test executes index `0` and creates the original runner's `BLOOD_TEST_DONE1` sentinel. A bogus index argument must return 2 without creating a sentinel. Do not mark a native release qualified on the basis of cross output or this optional helper alone.

**What's checked in both modes:** an independent reader reopens the current `v5` close under its current `v27` seal, the original live owner, buckets and proven selected root. There is no synthesized app fragment. Test's `.Test` selection remains `.Tests` in the request; upstream intentionally uses its canonical `.Link` identity for close-cache storage and emits the canonical dispatch unit in the provider's entry IR. The closed projection and real production provisioner and signed Mach-O writer run on all selected units. Main and greet (and the selected case and greet) must be real distinct editable bodies. Test's case zero must bind to an actual direct object. These small staged probes do not enable public backend selection or bypass the normal host gate.

`body_bytes.py` independently matches every unchanged native instruction byte and literal of the genuine cold `MH_OBJECT` to its signed `MH_EXECUTE` body, then checks the destination of every relocated field: an actual local constant, the correct rebased immutable app entry, a two-level binding to an actual provider definition, or the original system comparator. It verifies every SHA-256 code page of the two ad-hoc signatures, and rejects a changed signed byte and a substituted source-body byte. It is specific to the covered unchanged starter, not a generic certificate verifier or loader. Products, provider receipts, source/object hashes and logs are retained in `signed-cold/`. The signed runtime provider remains in its recorded private cache path; moving only the executable is not a valid retest.

**Additional *Linux CPU only* check for the original 40-byte Result ABI:**

```
python3 compiler/tests/starter-source/cold/linux-cpu/check.py \
  --previous /path/to/source-work --blood /path/to/host/blood --llvm-bin /path/to/matching/llvm/bin
```

This accepts only the two pinned direct object hashes. A narrow test-only ELF envelope keeps identical raw instructions/literals and transcribes every real relocation to the corresponding host encoding. SysV and the CPU are real, but the std I/O and process entry are the host compiler's Linux output. Both LLVM **app** definitions are removed and all imports must resolve; omitting either native body fails. The missing native-only result-drop implementation is obtained from the real selected Darwin helper set. An isolated caller checks hidden `RDI`/`RAX` identity, a 40-byte result plus 32 guard bytes on each side on both paths, and ordinary compiler stdout and real `EBADF` diagnostics byte-for-byte. No Darwin process or dyld behavior is simulated. A new upstream snapshot or genuinely changed app should refuse rather than silently generalize this fixture.

An independent Test CPU slice can use LLVM 19 `llvm-jitlink` on the two authentic selected objects and real compiler-emitted provider entry and runtime IR:

```
python3 compiler/tests/starter-source/cold/linux-cpu/test_case_cpu.py \
  /path/to/source-work/signed-cold/test /path/to/source-work/signed-cold/test/test-runtime.ll \
  --llvm-bin /path/to/matching/llvm/bin
```

It tests only the immutable-string case. Original case zero returns 0; changing one byte of the greeting triggers the genuine source-named assertion and returns 1. Unreachable deep heap operations and invalid case bounds are explicit fail-closed tripwires, not evidence of those services or of Darwin. The actual signed Test/Apple loader still needs the native check above.

For the recorded LLVM 19 cross-linker instruction shape only, `linux-cpu/test_dispatch_binary.py TEST_IMAGE PROVIDER_DYLIB --controls` additionally inspects the real optimized dispatcher's case branch, its selected-case veneer and the entry-table base, with seven refusal controls. This is not required for a different Apple linker, and does not run Darwin.
