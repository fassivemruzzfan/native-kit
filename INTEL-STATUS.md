# Intel port validation receipts

The following checks distinguish source-level results, cross-emitted object results,
and actual runtime validation. The target is a full upstream Blood compiler plus native-kit
on genuine x86_64 macOS 14.0+.

| Check | Result |
| --- | --- |
| Upstream Blood source pin | `932e591be5ac93db64bb9fdc52c7ca8322485431` |
| Official Linux Blood 0.0.22 seed | Downloaded, SHA-256 matched the pinned upstream manifest |
| Full compiler patch queue | Applied in order to fresh pinned checkout; `git diff --check` passed |
| Native-kit source check and lint | Seed query-v2 check passed all seven packages, 39 definitions and no diagnostics; lint passed 0 findings. The unpatched 0.0.22 seed did not recognize the ARC exception flag; the compatibility check omitted it only in a temporary manifest, and the port changes the compiler to permit that exact safe flag. |
| Compiler target floor, synchronization/ABI regressions | Focused Blood tests and native Linux ABI/filesystem/threading fixture passed; Intel-only runtime behavior requires actual native execution |
| Trap metadata relocation repair | Unpatched seed's 31-shard ABI fixture failed Mach-O assembly; fixed templates assembled all 31 and linked together with platform imports unresolved. Same repair in 36-shard native-kit CLI IR assembled all 36 at the 14.0 target; this does not replace the rebuilt compiler or complete Apple-linked SDK. |
| Sonoma audit | Synthetic real x86_64 Mach-O fixture controls passed, including wrong platform/arch, missing or mismatched providers, and final SDK provenance |
| Installer | Six unit controls passed. Requires native Intel and official tested package for end-to-end installation. |
| Local full compiler self-build | Linux cloud host has 9.7 GiB RAM and no swap; full seed source build exited 137. Public CI uses a 16 GiB Linux host. |

## Real runtime gates

- Full compiler/SDK Actions run: [workflow history](https://github.com/fassivemruzzfan/native-kit/actions/workflows/intel.yml).
- Standalone native AVFoundation fallback: [workflow history](https://github.com/fassivemruzzfan/native-kit/actions/workflows/media-intel.yml).
- Only a green native compiler and SDK run supports an Intel macOS 15 execution claim. Actual
  macOS 14.0 runtime, final SDK strong/weak import audit, and physical Intel hardware encoder
  support are separate verification obligations. Sonoma cloud runner availability is not
  established by a deployment load command.
- No prebuilt Intel artifact is certified until the actual workflow publishes its validated,
  checksummed compiler and SDK package.
