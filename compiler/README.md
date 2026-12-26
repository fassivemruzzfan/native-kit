# Blood compiler source port

Native Kit uses Blood itself, not a rewritten API. The Intel target needs changes to its
upstream compiler, runtime and standard library; SDK-only changes cannot support it.

This port tracks a full upstream MIT-licensed source checkout at:
`https://github.com/anomalyco/blood.git`, commit
`932e591be5ac93db64bb9fdc52c7ca8322485431`. The ordered patches under
`patches/` apply to exactly this commit. Original upstream licenses and notices remain
in that checkout. The bootstrap starts with upstream's checksummed Blood 0.0.22 seed.

The Intel target is `macos-x64` (`x86_64-apple-darwin`), with 14.0 deployment
floor (Darwin 23). x86 hardware and runtime behavior differ from arm64. The target
patch adjusts deployment parsing, static archives, native linker architecture, and
the compiler's sealed std archives. Keep the x86-64 generic CPU baseline for the
portable compiler and SDK distribution.

**Primary runtime qualification: Intel macOS 14.8.2 (23J126).** Use the [Devin transfer receiver](DEVIN-14.8.2-TRANSFER.md) for this branch, then see the [exact Sonoma qualification](SONOMA-14.8.2.md) and [compatible toolchain](SONOMA-1482-TOOLCHAIN.md). The 14.0 deployment floor remains, but 15/26 CI is only diagnostic, not Sonoma execution.

**Status:** implementation in progress. Source-side checks are not proof of a usable
Intel compiler. Acceptance requires bootstrapping full upstream sources, self-building
natively, building a standalone program and running its tests, building all Native Kit
adapters, testing the SDK and real WebKit/media behavior, and auditing each distributed
Mach-O image and static archive for the Intel architecture and Sonoma deployment floor.
An Intel macOS 15 runner is not genuine macOS 14 runtime evidence. Sonoma hosted runners
are retired; macOS 14 runtime verification requires a separate Intel Mac with Sonoma.

For the normal LLVM developer build and the optional upstream direct-image limitation, see [developer build support](DEV-BACKENDS.md).

See [bootstrap instructions](README-bootstrap.md) and the [Sonoma import audit](SONOMA-AUDIT.md).
