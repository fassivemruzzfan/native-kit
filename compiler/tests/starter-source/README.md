# Unchanged starter: authenticated Darwin source to actual editable x86 objects

This extra compiler-developer witness complements the native direct-CLI acceptance. It does
**not** qualify an OS version, prove dyld behavior or certify successful installation.

    python3 compiler/tests/starter-source/check.py \
        --source /absolute/path/to/patched/Blood --blood /absolute/path/to/official/host/blood \
        --work /absolute/new/private/directory

On an x86-64 Linux host, add `--llvm-bin /absolute/path/to/matching/llvm/bin` to run the
actual greeting's freestanding instructions on the CPU *only when its original object has no
undefined imports*. This requires llvm-nm, llvm-objdump, ld64.lld and host cc. No Darwin
syscalls or dyld behavior are emulated. If the greeting genuinely calls the typed retain helper, add `--system-interface /path/to/libSystem.tbd`. The original emitted ownership implementation and its transitive closure are strictly linked from the independent upstream reference IR. The literal-only CPU harness maps only the new image at its verified unslid address with no writable image pages, checks the sole indirect call resolves to the genuine linked retain, refuses a wrong helper address, and exercises the scalar return registers. No Darwin bindings are provided or emulated, and no fake retain callback is injected. The full mapped app and Apple loader still need the native gate.

The host compiler and host Clang must work normally; the pinned upstream Linux v0.0.22
compiler needs compatible LLVM/Clang (19 was used). Source builds may use several GiB of
RAM and take minutes. The script uses a new private workspace and keeps the original generated
source, ordinary independent reference IR and executable, authentic query caches, and machine
evidence. It never edits the supplied source checkout or compiler. The
`BLOOD_DEV_BACKEND=llvm` setting is for building the two **host probes**, not for generating
the demo machine code being tested.

The source producer walks the original scaffold through the real pinned QuerySession. It
independently selects `.Link(demo.main)` and `.Test(demo.greets)`, requires the ordered Test
case and its distinct dispatch, opens the checked full close, and seals canonical Darwin
Program UnitInputs for main, greets, and greet against their `DevRow`s. A second, smaller
host binary checks actual selected-root/lineage/row membership, target, stamped digest and
exact pack round-trip again, then calls the production `dev_lower_input` and Intel Mach-O
object writer. A flipped byte must fail even with the otherwise unchanged real row and link.
No hand-generated BIR or LLVM-produced application body is accepted as a substitute.

On the physical Intel macOS 14.8.2 runner, use the full direct CLI and installer tests.
Cold, warm and edited executables must contain actual named local app bodies/dispatch cells
and run through the real system loader, including the fallible 40-byte main return path.
