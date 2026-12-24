#!/usr/bin/env python3
"""Selected-test signed snapshot gate. Default runs on native Intel macOS.
--linux-smoke checks real cross-linked files and explicit host/strict refusals;
never substitutes a Linux execution result for a Darwin result.
"""
import argparse
import os
import pathlib
import platform
import shutil
import struct
import subprocess
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SYSTEM_STUB = """--- !tapi-tbd
tbd-version: 4
targets: [ x86_64-macos ]
install-name: /usr/lib/libSystem.B.dylib
exports:
  - targets: [ x86_64-macos ]
    symbols: [ _write, _getenv, dyld_stub_binder ]
...
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=pathlib.Path, help="fully patched upstream Blood source")
    p.add_argument("blood", type=pathlib.Path, help="extracted compiler executable")
    p.add_argument("--linux-smoke", action="store_true")
    p.add_argument("--clang", default=os.environ.get("BLOOD_CC", "clang"))
    p.add_argument("--ld64", default="ld64.lld")
    p.add_argument("--extra-image", action="append", default=[], type=pathlib.Path,
                   help="also verify the producer's cold or warm signed image (no launch)")
    args = p.parse_args()
    source, blood = args.source.resolve(), args.blood.resolve()
    host = platform.system(), platform.machine()
    want = ("Linux", "x86_64") if args.linux_smoke else ("Darwin", "x86_64")
    if host != want:
        raise SystemExit(f"this mode requires {want}, got {host}")
    if not args.linux_smoke:
        translated = subprocess.run(["/usr/sbin/sysctl","-in","sysctl.proc_translated"],
                                    capture_output=True, text=True)
        if translated.stdout.strip() == "1":
            raise SystemExit("native Intel host required; refusing Rosetta")
    with tempfile.TemporaryDirectory(prefix="blood-selected-") as tmp:
        r = pathlib.Path(tmp).resolve()
        bfmt, comp = r/"binfmt/src", r/"compiler/src"
        bfmt.mkdir(parents=True); comp.mkdir(parents=True); (r/"home").mkdir()
        (r/"workspace.blood").write_text('Workspace { members: ["compiler","binfmt"] }\n')
        (r/"binfmt/package.blood").write_text('Package { name: "binfmt", src: "src", caps: [] }\n')
        (r/"compiler/package.blood").write_text('Package { name: "blood", trust: .Compiler, src: "src", entry: "compiler.main", deps: [Dep { name: "binfmt" }], caps: [.Fs,.Env,.Process,.Clock,.Stdio] }\n')
        for name in ("endian", "macho64", "codesign"):
            shutil.copyfile(source/f"pkg/binfmt/{name}.blood", bfmt/f"{name}.blood")
        shutil.copyfile(source/"compiler/dev/selected_snapshot.blood", comp/"selected_snapshot.blood")
        shutil.copyfile(HERE/"probe.blood", comp/"probe.blood")
        env = os.environ.copy()
        for key in tuple(env):
            if key.startswith("DYLD_") or key in ("BLOOD_DB","B2_DB","BLOOD_STD_STORE","B2_STD_STORE","BLOOD_DEV_STRICT","BLOOD_DEV_JIT"):
                env.pop(key)
        env.update(HOME=str(r/"home"),BLOOD_DEV_BACKEND="llvm",BLOOD_JOBS="1",BLOOD_THREADS="1",BLOOD_OBJ_CACHE="0",BLOOD_CPU="generic")
        def run(program, *rest, error=None):
            proc = subprocess.run([str(program), *map(str, rest)], cwd=r, env=env,
                                  capture_output=True, text=True)
            if error is None:
                if proc.returncode != 0: raise RuntimeError(f"{program} ({proc.returncode}): {proc.stdout}{proc.stderr}")
            elif proc.returncode == 0 or error not in proc.stderr:
                raise RuntimeError(f"wrong rejection ({proc.returncode}): {proc.stdout}{proc.stderr}, wanted {error!r}")
        exe, probe = r/"selected", r/"probe"
        run(blood, "--db", r/"db", "build", "--dev", "compiler.main", "-o", probe)
        if args.linux_smoke:
            (r/"libSystem.tbd").write_text(SYSTEM_STUB)
            run(args.clang,"-target","x86_64-apple-macosx14.0","-fno-stack-protector","-c",HERE/"case.c","-o","case.o")
            run(args.ld64,"-arch","x86_64","-platform_version","macos","14.0","14.0","-adhoc_codesign","-fixup_chains","case.o","libSystem.tbd","-o",exe)
        else:
            run(args.clang,"-target","x86_64-apple-macosx14.0","-Wl,-adhoc_codesign",HERE/"case.c","-o",exe)
            run("/usr/bin/codesign","--verify","--strict",exe)
        run(probe,"verify",exe)
        run(probe,"non-darwin-control" if args.linux_smoke else "native",exe)
        for extra in args.extra_image: run(probe,"verify",extra.resolve())
        original = exe.read_bytes()
        def bad(name, mut, error):
            b=bytearray(original); mut(b); dest=r/name; dest.write_bytes(b)
            run(probe,"verify",dest,error=error)
        def commands(b):
            off=32
            for _ in range(struct.unpack_from("<I",b,16)[0]):
                cmd,size=struct.unpack_from("<II",b,off); yield cmd,off,size; off+=size
        def first(b,want):
            return next(off for cmd,off,size in commands(b) if cmd==want)
        def badtext(b): b[struct.unpack_from("<Q",b,first(b,0x80000028)+8)[0]] ^= 1
        def badwx(b):
            off=next(off for cmd,off,size in commands(b) if cmd==0x19 and b[off+8:off+15]==b"__TEXT\0")
            struct.pack_into("<I",b,off+56,7)
        bad("a64",lambda b: struct.pack_into("<I",b,4,0x0100000c),"expected an Intel x86_64 executable")
        bad("wrongkind",lambda b: struct.pack_into("<I",b,12,6),"expected an Intel x86_64 executable")
        bad("wrongos",lambda b: struct.pack_into("<I",b,first(b,0x32)+12,0x000f0000),"expected macOS 14.0")
        bad("badentry",lambda b: struct.pack_into("<Q",b,first(b,0x80000028)+8,len(b)+1),"outside executable code")
        bad("unsigned-byte-edit",badtext,"invalid selected image signature")
        bad("maxwx",badwx,"writable executable memory")
        bad("trailing",lambda b: b.extend(b"x"),"bytes outside the selected image signature")
        print(f"PASS: {'Linux cross/static control; no Darwin execution' if args.linux_smoke else 'native Intel dyld per-case status/stdout/stderr and isolation'}. Seven independent invalid images rejected; verified {1+len(args.extra_image)} signed images. Resident-only selection was not downgraded.")

if __name__ == "__main__":
    main()
