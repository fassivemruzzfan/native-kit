#!/usr/bin/env python3
"""Exercise a strict, file-backed Intel compiler worker with real signed publisher products."""
import argparse
import importlib.util
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent

def load_publisher(path):
    s=importlib.util.spec_from_file_location("dev_macho_publisher_gate",str(path))
    mod=importlib.util.module_from_spec(s); s.loader.exec_module(mod); return mod

def stage(source,work,publisher):
    load_publisher(publisher).stage(source,work)
    fixture=work/'compiler/fixture'
    # The originating helper also stages unrelated K2-cache tests. The worker
    # deliberately excludes those: new cache-only enum branches are not a JIT dependency.
    for name in ('emit_dev_intel_index','emit_dev_intel_index_tests'):
        q=fixture/(name+'.blood')
        if q.is_file():q.unlink()
    fbs=work/'binfmt/src'
    (fbs/'constants.blood').unlink()
    for name in ('endian','macho64','codesign'):
        shutil.copyfile(source/f'pkg/binfmt/{name}.blood',fbs/f'{name}.blood')
    for name in ('fallback','provider-type'):
        (fixture/f'{name}.blood').unlink()
    for name in ('dev/wx','dev/cases','dev/packet','dev/selected_snapshot',
                 'dev_arm64/channel','dev_arm64/worker','dev_arm64/jit','dev_arm64/packet','dev_arm64/provision',
                 'dev_arm64/intel_jit_layout','dev_arm64/intel_jit_map','dev_arm64/intel_jit_worker','dev_arm64/intel_provider_imports'):
        shutil.copyfile(source/f'compiler/{name}.blood',fixture/(name.replace('/','_')+'.blood'))
    # Leave build/provision itself to Stage E. Keep the production pinned-fd walker,
    # checked exports, signature verification, dylib loader, packet transport
    # and client/worker code verbatim; only unrelated compiler front-end is omitted.
    prov=(source/'compiler/dev_arm64/provision.blood').read_text()
    def getdef(txt,marker):
        if txt.count(marker)!=1:raise ValueError('upstream definition changed: '+marker)
        at=txt.index(marker);return txt[at:txt.index('\n}',at)+2]+'\n'
    first=prov.index('priv fn runtime_digest('); end=prov.index('/// Store optimized std',first)
    pint=next(x for x in prov.splitlines() if x.startswith('pub const DEV_DYLIB'))
    capsule=next(x for x in prov.splitlines() if x.startswith('pub struct Provisioned '))
    rdecl='@derive(Eq, bind.Pack)\n'+getdef(prov,'struct ProviderReceipt {')
    (fixture/'dev_arm64_provision.blood').write_text('namespace blood.dev_arm64;\n'+pint+'\n'+capsule+'\n'+rdecl+getdef(prov,'priv fn hash_input<T:')+prov[first:end])
    (fixture/'sorted.blood').write_text('namespace compiler;\n'+getdef((source/'compiler/bir/digest.blood').read_text(),'pub fn sorted_text('))
    sel=next(line for line in (source/'compiler/dev/unit.blood').read_text().splitlines() if line.startswith('pub struct Fallback '))
    (fixture/'fallback.blood').write_text('namespace blood.dev;\n'+sel+'\n')
    for name in ('probe','fixture'):
        shutil.copyfile(HERE/(name+'.blood'),fixture/(name+'.blood'))
    # The actual native client and spawned supervisor run this same executable.
    shutil.copyfile(HERE/'entry.blood',fixture/'entry.blood')
    p=work/'compiler/package.blood';p.write_text(p.read_text().replace('caps: [.Fs,.Process]','caps: [.Env,.Fs,.Process,.Clock,.Stdio]'))

def run(args,w,env,fd=()):
    p=subprocess.run([str(x) for x in args],cwd=w,env=env,capture_output=True,pass_fds=fd,timeout=900)
    if p.returncode: raise RuntimeError(f"{args[0]} status={p.returncode}\n{(p.stdout+p.stderr).decode(errors='replace')}")
    return p.stdout

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('blood',type=Path);p.add_argument('--linux-smoke',action='store_true')
    p.add_argument('--cc',default='cc');p.add_argument('--publisher',type=Path,default=HERE.parent/'dev-macho-publisher/test.py')
    a=p.parse_args(); want=('Linux','x86_64') if a.linux_smoke else ('Darwin','x86_64')
    if (platform.system(),platform.machine())!=want: p.error(f'requires {want}')
    if not a.linux_smoke and (int(platform.mac_ver()[0].split('.')[0])<14 or subprocess.run(['/usr/sbin/sysctl','-in','sysctl.proc_translated'],capture_output=True).stdout.strip()==b'1'):p.error('requires native Intel macOS 14+')
    src=a.source.resolve();blood=a.blood.resolve()
    with tempfile.TemporaryDirectory(prefix='intel-signed-worker-') as tmp:
        w=Path(tmp).resolve(); work=w/'source';home=w/'home';home.mkdir()
        stage(src,work,a.publisher)
        env=os.environ.copy()
        for k in list(env):
            if k.startswith('DYLD_') or k in ('BLOOD_STD_STORE','B2_STD_STORE','BLOOD_DB','B2_DB','BLOOD_DEV_JIT','BLOOD_DEV_STRICT'):
                env.pop(k)
        env.update(HOME=str(home),BLOOD_CPU='generic',BLOOD_JOBS='1',BLOOD_THREADS='1',BLOOD_DEV_BACKEND='llvm',BLOOD_OBJ_CACHE='0')
        out=w/'probe';run([blood,'--db',w/'db','--all-errors','build','--dev','compiler.main','-o',out],work,env)
        # Production opens the final component of a private signed provider directory
        # by saved recipe identity; no user-supplied path reaches global dlsym.
        parent=w/'providers';parent.mkdir(mode=0o700); prov=parent/'c0ffee';prov.mkdir(mode=0o700)
        lib=prov/'libblood_rt_dev.dylib'
        if a.linux_smoke:
            run([a.cc,'-O2','-fPIC','-shared',HERE/'fixture.c','-o',lib],w,env)
        else:
            run(['/usr/bin/xcrun','clang','-arch','x86_64','-mmacosx-version-min=14.0','-O2','-dynamiclib','-Wl,-install_name,@rpath/libblood_rt_dev.dylib','-Wl,-undefined,error','-Wl,-adhoc_codesign',HERE/'fixture.c','-o',lib],w,env)
            run(['/usr/bin/codesign','--verify','--strict','--all-architectures',lib],w,env)
        lib.chmod(0o500);run([out,'make-fixtures',prov],w,env)
        if not a.linux_smoke:
            for name in ['cold.macho','warm.macho']:
                run(['/usr/bin/codesign','--verify','--strict','--all-architectures',w/name],w,env)
        run([out,'negative-controls',w/'cold.macho',w/'warm.macho'],w,env)
        a1,b1=socket.socketpair()
        with a1,b1:run([out,'fixture',w/'cold.macho',w/'warm.macho',lib,b1.fileno()],w,env,(b1.fileno(),))
        if a.linux_smoke:
            run([out,'decline-nondarwin',prov],w,env)
            print('Linux x86 ABI control passed: signed publisher cold 41 -> warm 42 -> retained 41; 15 children including fail/signal/deadline; file-backed r-x/r--/rw-/r-- confirmed; invalid signed requests refused. Not native macOS execution.')
        else:
            env['BLOOD_WORKER_IDLE_MS']='5000'
            run([out,'native-worker',prov],w,env)
            print('Native Intel Darwin signed-file W^X worker passed: same authenticated worker PID, cold/warm/replay, isolated cases, signal/deadline and strict pre-commit refusal.')
if __name__=='__main__':main()
