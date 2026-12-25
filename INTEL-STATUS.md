# Intel port validation receipts

The following checks distinguish source-level results, cross-emitted object results,
and actual runtime validation. The target is a full upstream Blood compiler plus native-kit
on genuine x86_64 macOS 14.8.2 (23J126), with the existing 14.0 deployment floor.

| Check | Result |
| --- | --- |
| Upstream Blood source pin | `932e591be5ac93db64bb9fdc52c7ca8322485431` |
| Official Linux Blood 0.0.22 seed | Downloaded, SHA-256 matched the pinned upstream manifest |
| Full compiler patch queue | Applied in order to fresh pinned checkout; `git diff --check` passed |
| Native-kit source check and lint | Seed query-v2 check passed all seven packages, 39 definitions and no diagnostics; lint passed 0 findings. The unpatched 0.0.22 seed did not recognize the ARC exception flag; the compatibility check omitted it only in a temporary manifest, and the port changes the compiler to permit that exact safe flag. |
| Compiler target floor, synchronization/ABI regressions | Focused Blood tests and native Linux ABI/filesystem/threading fixture passed; Intel-only runtime behavior requires actual native execution |
| Trap metadata relocation repair | Unpatched seed's 31-shard ABI fixture failed Mach-O assembly; fixed templates assembled all 31 and linked together with platform imports unresolved. Same repair in 36-shard native-kit CLI IR assembled all 36 at the 14.0 target; this does not replace the rebuilt compiler or complete Apple-linked SDK. |
| Intel crash context / terminal ABI | Real Linux native signal-frame and six-mode crash fixtures passed; cross-emitted Intel Darwin handler register reads match Apple SDK x86_64 layouts. Native Darwin execution remains a gate. Independent POSIX pthread-key exhaustion test reproduced an untracked altstack replacement and verified the cleanup fix in native Linux. |
| Portable IR bundle | Five patched-source Linux tests passed, including actual disk-backed exports: relocated 12 ObjC sources + 2 headers byte-identical, all 36 IR shards, exact 23 native link arguments (zlib + 11 framework pairs). Independent strict synthetic Intel Mach-O link accepted relocated framework fixture; actual Apple link/run is a CI gate. |
| Sonoma audit | Synthetic real x86_64 Mach-O fixture controls passed, including wrong platform/arch, missing or mismatched providers, and final SDK provenance |
| Compiler developer and release modes | Actual Linux end-user ThinLTO and PGO real training/merge/use, rejected corrupt profile, preserved accepted store, and restored normal LLVM dev execution. The direct Intel Mach-O publisher now independently passes cross-image, code-signature-page and x86 hardware cold/warm dispatch controls. Public strict Intel direct selection remains disabled pending integrated Program runtime, native dyld/APFS and test-worker gates. See [developer mode contract](compiler/DEV-BACKENDS.md). |
| Installer | Six unit controls passed. Requires native Intel and official tested package for end-to-end installation. |
| Local full compiler self-build | Linux cloud host has 9.7 GiB RAM and no swap; full seed source build exited 137. Separate allocator-controlled retry received SIGKILL without diagnostic; cause cannot be identified from exit alone. Public CI uses a 16 GiB Linux host. A guarded disposable test-body projection is opt-in and never substitutes for the full native self-build/test source. |

## Verified source and cross-machine evidence (not macOS execution)

- Exact compiler input is the 32-patch tree `c01988f3775b52c1413eac1387fc2f089a0ba217`, pinned fork implementation [80e348d](https://github.com/fassivemruzzfan/native-kit/commit/80e348da1891603099b9e566b3be628bd81874c0). The [dedicated Linux transfer](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240) exports its Intel Darwin IR; qualification gates added later retain the identical compiler patch queue.
- The original untouched `blood new demo` checked Darwin Program and selected Test were lowered to genuine direct x86_64 bodies, not synthetic replacement functions. Actual cross publication produced signed Program and Test Mach-O images with 561 and 544 verified runtime provider exports respectively. Independent inspection verified original direct body bytes, all relocation occurrences, immutable slots and signature pages. Actual x86_64 Linux CPU controls used real emitted retain/drop/check implementations and verified the greeting string registers, 40-byte main return including actual stdout failure, correct Test case dispatch and assertion failure on a deliberately changed literal. These are not Apple dyld/process execution or the actual Intel Sonoma CLI warm-edit gate.
- Exact qualification requires fresh native Program and Test cold/warm/patch, real selected worker/host refusal, compiler/SDK package/client tests, cross-process WebKit profile isolation and pixels, 2,544 original upstream direct test identities, the real compiler-rt sanitizer modes and mandatory system import bindings against the live Intel Sonoma runtime. Source/build tests and later-OS diagnostics cannot satisfy these gates.
- The historical 26-patch sysroot-adjusted Linux export passed; its native diagnostic is separate. Previous native runner allocation losses are infrastructure failures, not code results. The exact 14.8.2 (23J126) host remains required before issuing a qualification receipt.

## Real runtime gates

- Primary acceptance is now [exact physical Intel macOS 14.8.2](compiler/SONOMA-14.8.2.md), not later macOS versions. The exact target host is not currently connected.
- The later native Intel 15.8.3 job assembled the full compiler IR but failed its final `-lm` link ([receipt](https://github.com/fassivemruzzfan/native-kit/actions/runs/51625902076/job/159613631160)). Explicit SDK discovery is now implemented; a real cross-driver control confirmed the failure and repair, and the [native seed continuation](https://github.com/fassivemruzzfan/native-kit/actions/runs/51803542751) is pending.

- **Native standalone media passed** on genuine Intel macOS 26.7.3 (Apple Clang 21): [Actions receipt](https://github.com/fassivemruzzfan/native-kit/actions/runs/51618110002/job/159546847146). The native retry and enforced software H.264 and HEVC test outputs passed independent FFmpeg decoding and frame-content checks. This does not certify hardware encoders, Sonoma 14.0, or the full SDK.
- **Hosted full-source Linux bootstrap passed** on an earlier port snapshot, including a 279-shard Intel cross-IR export: [Actions receipt](https://github.com/fassivemruzzfan/native-kit/actions/runs/51611109626/job/159523310330). Native Intel compiler acceptance remains independent. The earlier native link failed with an external function-name subtraction relocation and inline assembly error ([sanitized exact diagnostic](https://github.com/fassivemruzzfan/native-kit/actions/runs/51620823655/job/159555934094)), the same failure reproduced and corrected by patch 0006. A whole updated native compiler run is still required. The second hosted Linux bootstrap with 0006 applied also passed, exporting 279 shards ([corrected candidate](https://github.com/fassivemruzzfan/native-kit/actions/runs/51616103641/job/159540072087)); its native link/run is a separate gate.
- Full compiler/SDK Actions run: [workflow history](https://github.com/fassivemruzzfan/native-kit/actions/workflows/intel.yml).
- Standalone native AVFoundation fallback: [workflow history](https://github.com/fassivemruzzfan/native-kit/actions/workflows/media-intel.yml).
- Only a green native compiler and SDK run supports an Intel macOS 15 execution claim. Actual
  macOS 14.0 runtime, final SDK strong/weak import audit, and physical Intel hardware encoder
  support are separate verification obligations. Sonoma cloud runner availability is not
  established by a deployment load command.
- No prebuilt Intel artifact is certified until the actual workflow publishes its validated,
  checksummed compiler and SDK package.
