# Intel port validation receipts

The following checks distinguish source-level results, cross-emitted object results,
and actual runtime validation. The target is a full upstream Blood compiler plus native-kit
on genuine x86_64 macOS 14.8.2 (23J126), with the existing 14.0 deployment floor.

## Intel Sonoma candidate with 40 patches

Patch 0040 corrects a shared Darwin worker test. It reads the host architecture
independently of the launcher, then checks the exact worker argument, paths,
backtrace setting and idle timeout in both normal and quiet mode. The native
bootstrap also runs this probe before packaging. The launcher itself is unchanged.

Replaying all 40 patches on `932e591be5ac93db64bb9fdc52c7ca8322485431` produces
tree `651849c2b7b438e9cd0173ec58682dced8340f16` and source receipt SHA-256
`ce81db5a0540595e555b55587a8c530ddee77dbd4a349f6264fa7512795f5446`.
The independent scanner reproduced the complete 2,544-test roster byte for byte.
On Intel Sonoma 14.8.2 (23J126), the installed 39-patch compiler reproduced
the original failure and ran all 82 Darwin backend tests successfully on
the corrected source, uncached. These are development checks. The full
qualifier needs a newly compiled [local Intel seed](compiler/README-bootstrap.md#rebuild-on-an-intel-mac)
or a matching [Devin transfer](compiler/DEVIN-14.8.2-TRANSFER.md).

## Previous 39-patch compiler

The new optional direct Program route changes the actual compiler. The **39** ordered patches
against `932e591be5ac93db64bb9fdc52c7ca8322485431` reconstruct Git tree
`aae8988ac86ef0889450a2837badcb0e1c622230`, canonical source receipt SHA-256
`3c7b32f68d0fc81a4f7618e071b49f9a1f7869e583669620edaa48fda024e3f0`.
The [39-patch export](https://github.com/fassivemruzzfan/native-kit/actions/runs/51847527838)
was used for commit `38d2d014f65332c413791a11fe33356612971f75`. On Intel Sonoma
14.8.2 the native self-build, SDK verification, extracted clients and selected
tests passed. After 875 query and 166 store tests, the Darwin suite stopped
at 81/82 because the probe expected the ARM worker argument on Intel. The run
issued no qualification. The [optional Intel direct backend](compiler/DEV-BACKENDS.md)
still requires explicit opt-in.

## Previous 38-patch compiler: observed native evidence, not a 39-patch result

- Compiler input: `19b03a34d480bfd78d245d14f05a76490e5277c0`. Its **38** ordered patches against upstream `932e591be5ac93db64bb9fdc52c7ca8322485431` reconstruct Git tree `6c769c8e5b8f81d2bc5af33158205bf2e889ad6b`. Canonical source receipt SHA-256: `225594050041925d445ab0843f21c10baee8add877707bffc8e729fcb8cd00b3`. The [Devin Linux export](https://github.com/fassivemruzzfan/native-kit/actions/runs/51814991683) is a bootstrap input. Use the [Devin receiver](compiler/DEVIN-14.8.2-TRANSFER.md), not the historical main launcher.
- On physical Intel macOS 14.8.2 (23J126), the candidate's standalone AVFoundation H.264/HEVC fallback and independent FFmpeg frame checks passed. No full compiler or SDK qualification is implied. Only a genuine complete native run's `qualification.json` qualifies its exact commit.
- WebKit preflight passed on the same physical 14.8.2 host at [2123c175](https://github.com/fassivemruzzfan/native-kit/commit/2123c175fdfef64397f7f7fd4d124ca7fef1c9e9): transparent, nonfocused rendering; four independently decoded pixels; named and ephemeral profile isolation; successful cleanup and the removed marker absent after reopening in a new process. Subset receipt SHA-256: `bcdd22569395a462e92a39fab57ca2e4041a3cac5e3a5ddd1a17e98f6f6b55c1`. All six native dependency checks also passed. These are preflights, not the full self-hosted compiler, packaged SDK or corpus result.
- Two independent clean native builds produced byte-identical `blood` (`0a1c26ffffaff365508d3dd9a578769559d11f7a8541a681ed0a256209863bc4`) and `blood-dev` (`d5dedf515a148adb08275fe27028f0a44cb5ac2362ae92411b873e10c67d885d`). The self-built compiler passed all 25 Intel-targeted regressions; the separately installed archive passed six sanitizer mode/profile checks. The pinned [0729f42 SDK test correction](https://github.com/fassivemruzzfan/native-kit/commit/0729f42d4b86a721ea2e6fc16825fd05cf905566) then passed full native SDK `make verify`, extracted clients including Swift, and live checks of 443 required system imports across sixteen providers. Tested SDK ZIP SHA-256: `b68ebe76e4b267a557fe65426f49eeed92e122e961c63f7851e16f7d32da12ec`.
- The [Apple-linker format check](https://github.com/fassivemruzzfan/native-kit/commit/4f11a90e6f967b67e86513490feb8f8149f656aa) passed with actual chained and classic fixtures, all expected validity decisions and native Program execution. The [paired plugin reload](https://github.com/fassivemruzzfan/native-kit/commit/6d1ff575a7c15b8d6fb6b3c1957fef72692937da) ran real Mach-O dev and release host/plugins (state 10 → 11 → 14). Whole-source `load .` checked 152 packages; the first 148 distinct upstream cases all ran natively, uncached, on that fence. These are 38-patch diagnostics; they do not substitute for any case in the new full gate.
- [Earlier Devin CI](https://github.com/fassivemruzzfan/native-kit/actions/runs/51776925822) passed the compiler and SDK on hosted **macOS 26 Intel**, with a different patch set. It is not the Sonoma receipt.

## Earlier source and host controls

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

## Historical main source and cross-machine evidence (not macOS execution)

- The earlier main-branch compiler input was the 32-patch tree `c01988f3775b52c1413eac1387fc2f089a0ba217`, pinned fork implementation [80e348d](https://github.com/fassivemruzzfan/native-kit/commit/80e348da1891603099b9e566b3be628bd81874c0). The [dedicated Linux transfer](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240) **passed**: 279 authenticated Intel Darwin IR shards, exact source tree and canonical receipt; qualification gates added later retain the identical compiler patch queue. The [standard transfer ZIP](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240/artifacts/17859710162) is 165,734,447 bytes, SHA256 `3352317b1c2438354cd4eb408bebd644503b7575858e261de08f2a4342e9d28a`; inner IR tar SHA256 `749c1f302de06a20431761d63d6a83343c7cbb9b1cb5700b12592b984f788d45`. [Source/transfer receipt ZIP](https://github.com/fassivemruzzfan/native-kit/actions/runs/51806805240/artifacts/17859625635) includes canonical source receipt SHA256 `52b1999743267385073ca1d2cec063380b5aba27386fc12f006cae6a7272194f`, matched against independent local Git tree. This is a verified build input, not an installed compiler or native runtime pass.
- The original untouched `blood new demo` checked Darwin Program and selected Test were lowered to genuine direct x86_64 bodies, not synthetic replacement functions. Actual cross publication produced signed Program and Test Mach-O images with 561 and 544 verified runtime provider exports respectively. Independent inspection verified original direct body bytes, all relocation occurrences, immutable slots and signature pages. Actual x86_64 Linux CPU controls used real emitted retain/drop/check implementations and verified the greeting string registers, 40-byte main return including actual stdout failure, correct Test case dispatch and assertion failure on a deliberately changed literal. These are not Apple dyld/process execution or the actual Intel Sonoma CLI warm-edit gate.
- Exact qualification requires fresh native Program and Test cold/warm/patch, real selected worker/host refusal, compiler/SDK package/client tests, cross-process WebKit profile isolation and pixels, 2,544 original upstream direct test identities, the real compiler-rt sanitizer modes and mandatory system import bindings against the live Intel Sonoma runtime. Source/build tests and later-OS diagnostics cannot satisfy these gates.
- The historical 26-patch sysroot-adjusted Linux export passed; its native diagnostic is separate. Previous native runner allocation losses are infrastructure failures, not code results. The exact 14.8.2 (23J126) host remains required before issuing a qualification receipt.

## Real runtime gates

- Primary acceptance is now [exact physical Intel macOS 14.8.2](compiler/SONOMA-14.8.2.md), not later macOS versions. Historical later-OS results below do not substitute for the current branch’s exact-host qualification.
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
