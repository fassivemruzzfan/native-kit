#!/usr/bin/env python3
"""Genuine Program runtime -> signed editable image -> Program -> native bodies -> runtime.
The fixture uses pinned Blood production functions for lowering, normalizing, linking, validation,
publication, and the compiler cache receipt. It is not public CLI eligibility or self-bootstrap.
"""
import argparse, hashlib, json, os, platform, shlex, shutil, subprocess, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def run(cmd,cwd,env,timeout=120,ok=True):
    r=subprocess.run(list(map(str,cmd)),cwd=cwd,env=env,timeout=timeout,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if ok and r.returncode: raise RuntimeError(f'{r.returncode}: '+shlex.join(list(map(str,cmd)))+'\n'+r.stdout.decode(errors='replace'))
    return r

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,required=True);ap.add_argument('--blood',type=Path,required=True)
    ap.add_argument('--clang',type=Path,default=Path('/usr/bin/clang'));ap.add_argument('--linker',type=Path);ap.add_argument('--interface',type=Path)
    a=ap.parse_args(); src=a.source.resolve();blood=a.blood.resolve();cc=a.clang.resolve();e=os.environ.copy();native=a.interface is None
    for name in ('BLOOD_DEV_STRICT','BLOOD_DEV_JIT','BLOOD_DB','B2_DB','DYLD_INSERT_LIBRARIES','DYLD_LIBRARY_PATH'): e.pop(name,None)
    with tempfile.TemporaryDirectory(prefix='blood-program-image-') as d:
        top=Path(d).resolve();ws=top/'workspace';work=top/'proof';work.mkdir();home=top/'home';home.mkdir();e.update(HOME=str(home),BLOOD_CPU='generic',BLOOD_THREADS='1',BLOOD_JOBS='1',BLOOD_OBJ_CACHE='0',BLOOD_BACKTRACE='0')
        if native:
            if platform.system()!='Darwin' or platform.machine()!='x86_64' or int(platform.mac_ver()[0].split('.')[0])<14 or run(['/usr/sbin/sysctl','-in','sysctl.proc_translated'],work,e,ok=False).stdout.strip()==b'1':
                raise SystemExit('Native acceptance requires x86_64 macOS 14+ without Rosetta; supply --interface for a cross-format witness.')
            driver=cc
        else:
            if not a.linker:raise SystemExit('--linker is required for cross-link-only verification')
            linker=a.linker.resolve();iface=a.interface.resolve(); driver=top/'cross-cc'; common=shlex.join([str(cc),'-target','x86_64-apple-macosx14.0']);linkflags=shlex.join(['-mlinker-version=700',f'-fuse-ld={linker}','-nostdlib'])
            driver.write_text('#!/bin/sh\nset -eu\ncase " $* " in\n *" -c "*) exec '+common+' "$@";;\n *) exec '+common+' '+linkflags+' "$@" '+shlex.quote(str(iface))+';;\nesac\n');driver.chmod(0o700)
            print('Cross-link-only; system interface SHA-256',hashlib.sha256(iface.read_bytes()).hexdigest(),flush=True)
        run([src/'tools/stage-bootstrap-ws.sh',ws,src],top,e);old=HERE.parent/'dev-program'
        for inp,out in [(old/'lower_x64_eproof.blood','asm/lower_x64_eproof.blood'),(old/'e_provider_proof.blood','dev_arm64/e_provider_proof.blood'),(HERE/'lower_x64_epublished.blood','asm/lower_x64_epublished.blood'),(HERE/'emit_fixture.blood','emit/dev/e_combined.blood')]:shutil.copyfile(inp,ws/'compiler'/out)
        front=top/'emitter';args=[blood,'--db',top/'db'];run(args+['load','--stage-only','.'],ws,e,timeout=900)
        if not json.loads(run(args+['--json','build','compiler.e_combined_proof','--opt=0','-o',front],ws,e,timeout=1800).stdout)['ok']:raise RuntimeError('emitter did not build')
        # The cold-object test separately exercises the mixed variadic Body. All nine bodies
        # here are genuine editable Program slots, including checked add/divide at the end.
        c=(old/'main.c').read_text();marker='  /* This tail call';assert c.count(marker)==1;c=c[:c.index(marker)]+'  return e_math(9,2)==6 ? 0 : 91;\n}\n';(work/'driver.c').write_text(c)
        flags=['-target','x86_64-apple-macosx14.0','-O2','-S','-emit-llvm'];flags+=[] if native else ['-DCROSS_LINK_INTERFACE_ONLY=1']
        run([cc,*flags,'driver.c','-o','helper.0.ll'],work,e)
        for name,strval in [('e.root',top/'provider-cache'),('e.path',work/'active'),('e.cc',driver)]: (work/name).write_text(str(strval))
        r=run([front],work,e,ok=False)
        if r.returncode:raise RuntimeError(f'combined publisher exited {r.returncode}: '+((work/'e.error').read_text() if (work/'e.error').is_file() else r.stdout.decode(errors='replace')))
        p=Path((work/'e.rpath').read_text())/'libblood_rt_dev.dylib';digest=(work/'e.digest').read_text();assert len(digest)==64 and p.is_file() and (p.parent/'receipt').is_file()
        if native:
            for f in (p,work/'active'):run(['/usr/bin/codesign','--verify','--strict',f],work,e)
            run([work/'active'],work,e)
            for arg,word in [('zero','division'),('overflow','overflow'),('blame','callee')]:
                r=run([work/'active',arg],work,e,ok=False)
                if r.returncode!=101 or word not in r.stdout.decode(errors='replace').lower():raise RuntimeError(f'wrong observable {arg} trap: {r.returncode} {r.stdout!r}')
            print('PASS: Intel macOS dyld actually executed the signed published image, real Program runtime, nine editable BIR bodies, TLS, ownership, parking and checked traps.')
        else:
            print('PASS: actual production provisioner, signed 14.0 Intel MH_DYLIB + MH_EXECUTE, verified provider content/exports, typed selected receipt and C2 pin/commit/reopen; no native Darwin execution.')
if __name__=='__main__':main()
