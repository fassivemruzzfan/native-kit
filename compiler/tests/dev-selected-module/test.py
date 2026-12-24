#!/usr/bin/env python3
"""Independently link and check a signed Intel direct-BIR selected module.
The native run verifies the real Darwin worker. Linux is a separately labeled
cross / shared-kernel control; it does not execute the Darwin module.
"""
import argparse
import os
from pathlib import Path
import platform
import shutil
import socket
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
STUB = """--- !tapi-tbd
tbd-version: 4
targets: [ x86_64-macos ]
install-name: /usr/lib/libSystem.B.dylib
exports:
  - targets: [ x86_64-macos ]
    symbols: [ _getenv, _write, _usleep, _raise, dyld_stub_binder ]
...
"""

def stage(src,w):
    dev,bf=w/"compiler/dev",w/"binfmt/src"; dev.mkdir(parents=True);bf.mkdir(parents=True)
    (w/"workspace.blood").write_text('Workspace { members: ["compiler","binfmt"] }\n')
    (w/"compiler/package.blood").write_text('Package { name: "blood", trust: .Compiler, entry: "compiler.main", deps: [Dep { name: "binfmt" }], caps: [.Fs,.Env,.Process,.Clock,.Stdio], batches: [Batch { name: "dev", include: ["compiler/dev/"] }, Batch { name: "worker-probe", include: ["compiler/entry.blood"] }] }\n')
    (w/"binfmt/package.blood").write_text('Package { name: "binfmt", src: "src", caps: [] }\n')
    for name in ("selected_module","selected_snapshot","cases","worker","packet","wx"):
        shutil.copyfile(src/f"compiler/dev/{name}.blood",dev/f"{name}.blood")
    for name in ("endian","macho64","codesign"):
        shutil.copyfile(src/f"pkg/binfmt/{name}.blood",bf/f"{name}.blood")
    # Keep exact upstream hash/failure definitions needed by worker.blood. Only the
    # compiler.DefHash conversion at the end is not part of this bounded closure.
    h=(src/"compiler/ir/hash.blood").read_text().split("pub fn Hash.of_def(",1)[0].rstrip().splitlines()
    while h and h[-1].lstrip().startswith("///"): h.pop()
    (dev/"hash.blood").write_text("\n".join(h)+"\n")
    decl=next(line for line in (src/"compiler/dev/unit.blood").read_text().splitlines() if line.startswith("pub struct Fallback "))
    (dev/"fallback.blood").write_text("namespace blood.dev;\n"+decl+"\n")
    shutil.copyfile(HERE/"probe.blood",w/"compiler/entry.blood")

def run(cmd,w,env,reason=None,passfd=()):
    p=subprocess.run(list(map(str,cmd)),cwd=w,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                     pass_fds=passfd,timeout=900)
    if reason is None and p.returncode!=0:
        raise RuntimeError(f"{cmd[0]} ({p.returncode}): {(p.stdout+p.stderr).decode(errors='replace')}")
    if reason is not None and (p.returncode==0 or reason.encode() not in p.stderr):
        raise RuntimeError(f"expected {reason!r}; status {p.returncode}, stderr {p.stderr!r}")
    return p

def lcs(b):
    p=32
    for _ in range(struct.unpack_from("<I",b,16)[0]):
        cmd,size=struct.unpack_from("<II",b,p); yield cmd,p,size; p+=size

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("blood",type=Path)
    p.add_argument("--linux-smoke",action="store_true")
    p.add_argument("--clang",default=os.environ.get("BLOOD_CC","clang"))
    p.add_argument("--ld64",default="ld64.lld")
    p.add_argument("--objects",type=Path,help="reuse genuine Stage B cold-entry.o and cold-callee.o from dev-cold-objects/emit.sh")
    p.add_argument("--emitter",type=Path,default=HERE.parent/"dev-cold-objects/emit.sh")
    a=p.parse_args(); src=a.source.resolve(); blood=a.blood.resolve()
    want=("Linux","x86_64") if a.linux_smoke else ("Darwin","x86_64")
    if (platform.system(),platform.machine())!=want: raise SystemExit(f"requires {want}")
    if not a.linux_smoke and subprocess.run(["/usr/sbin/sysctl","-in","sysctl.proc_translated"],capture_output=True,text=True).stdout.strip()=="1":
        raise SystemExit("requires a native Intel host; refusing Rosetta")
    env=os.environ.copy()
    for k in list(env):
        if k.startswith("DYLD_") or k in ("BLOOD_STD_STORE","B2_STD_STORE","BLOOD_DB","B2_DB","BLOOD_DEV_STRICT","BLOOD_DEV_JIT"):
            env.pop(k)
    with tempfile.TemporaryDirectory(prefix="blood-intel-module-") as t:
        w=Path(t).resolve();stage(src,w);(w/"home").mkdir()
        env.update(HOME=str(w/"home"),BLOOD_DEV_BACKEND="llvm",BLOOD_JOBS="1",BLOOD_THREADS="1",BLOOD_OBJ_CACHE="0",BLOOD_CPU="generic")
        if a.objects: objs=a.objects.resolve()
        else:
            objs=w/"direct-objects"; objs.mkdir(); run(["sh",a.emitter.resolve(),src,blood,objs],w,env)
        objects=[objs/"cold-entry.o",objs/"cold-callee.o"]
        for o in objects:
            h=struct.unpack_from("<4I",o.read_bytes())
            if h[0]!=0xfeedfacf or h[1]!=0x1000007 or h[3]!=1: raise RuntimeError(f"not Intel MH_OBJECT: {o}")
        out=w/"selected.dylib"; probe=w/"probe"
        run([blood,"--db",w/"db","build","--dev","compiler.main","-o",probe],w,env)
        inputs=w/"case.o"
        target=["-target","x86_64-apple-macosx14.0","-fno-stack-protector","-fPIC"]
        run([a.clang,*target,"-c",HERE/"case.c","-o",inputs],w,env)
        if a.linux_smoke: (w/"libSystem.tbd").write_text(STUB)
        def link(path,extras=(),exports=("_blood_dev_selected_main",)):
            if a.linux_smoke:
                flags=[a.ld64,"-arch","x86_64","-platform_version","macos","14.0","14.0","-dylib","-adhoc_codesign","-fixup_chains","-install_name","@rpath/libblood-selected.dylib"]
                for e in exports: flags+=["-exported_symbol",e]
                run([*flags,inputs,*objects,*extras,w/"libSystem.tbd","-o",path],w,env)
            else:
                flags=[a.clang,*target,"-dynamiclib","-Wl,-adhoc_codesign","-Wl,-install_name,@rpath/libblood-selected.dylib"]
                for e in exports: flags+=["-Wl,-exported_symbol,"+e]
                run([*flags,inputs,*objects,*extras,"-o",path],w,env)
        link(out); run([probe,"verify",out],w,env)
        if a.linux_smoke:
            run([probe,"linux-control",out,"-1"],w,env)
            so=w/"linux-control.so"
            run([a.clang,"-shared","-fPIC","-DPORTABLE_ELF_CONTROL",HERE/"case.c","-o",so],w,env)
            run([probe,"linux-elf-control",so],w,env)
        else:
            run(["/usr/bin/codesign","--strict","--verify",out],w,env)
            child_env={k:v for k,v in env.items() if k in ("PATH","HOME","TMPDIR")}
            left,right=socket.socketpair()
            with left,right:
                run([probe,"--internal-intel-selected-module",out,right.fileno()],w,child_env,passfd=(right.fileno(),))
        # Separately signed, semantically wrong images; not just corruption tests.
        too_many=w/"two-exports.dylib";link(too_many,exports=("_blood_dev_selected_main","__cold_provider"))
        run([probe,"verify",too_many],w,env,"entry/export mismatch")
        (w/"init.c").write_text("static volatile int a; __attribute__((constructor)) static void start(void) { ++a; }\n")
        run([a.clang,*target,"-c","init.c","-o","init.o"],w,env)
        ctor=w/"constructor.dylib";link(ctor,extras=(w/"init.o",))
        run([probe,"verify",ctor],w,env,"load-time callbacks")
        orig=out.read_bytes()
        def reject(name,edit,why):
            b=bytearray(orig);edit(b);q=w/name;q.write_bytes(b);run([probe,"verify",q],w,env,why)
        def damage(b):
            for cmd,off,size in lcs(b):
                if cmd!=0x19: continue
                for i in range(struct.unpack_from("<I",b,off+64)[0]):
                    s=off+72+80*i
                    if b[s:s+7]==b"__text\0":
                        b[struct.unpack_from("<I",b,s+48)[0]]^=1;return
            raise RuntimeError("missing module code")
        reject("arm",lambda b:struct.pack_into("<I",b,4,0x100000c),"two-level Intel")
        reject("bad-code",damage,"invalid selected module signature")
        reject("trailing",lambda b:b.extend(b"x"),"trailing selected module bytes")
        print("PASS:", "Linux cross/static + genuine shared fork-kernel ELF control; did not execute Darwin" if a.linux_smoke else "native Intel signed-module worker with compiler-lowered direct bodies",
              "(two pass/output windows; failure, signal, timeout; five invalid module rejections).")
if __name__=="__main__": main()
