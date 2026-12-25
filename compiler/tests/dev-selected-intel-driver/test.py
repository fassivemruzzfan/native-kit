#!/usr/bin/env python3
"""Exercise the actual selected Test converter and the complete resident routing truth table."""
import argparse
import importlib.util
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path); p.add_argument('blood',type=Path)
    p.add_argument('--linux-smoke',action='store_true'); p.add_argument('--cc',default='cc')
    p.add_argument('--worker',type=Path,default=HERE.parent/'dev-signed-intel-worker')
    p.add_argument('--publisher',type=Path,default=HERE.parent/'dev-macho-publisher/test.py')
    a=p.parse_args()
    wanted=('Linux','x86_64') if a.linux_smoke else ('Darwin','x86_64')
    if (platform.system(),platform.machine())!=wanted: p.error(f'requires {wanted}')
    if not a.linux_smoke and (platform.mac_ver()[0]!='14.8.2' or subprocess.run(['/usr/sbin/sysctl','-in','sysctl.proc_translated'],capture_output=True).stdout.strip()==b'1'):
        p.error('requires native Intel macOS 14.8.2, not a neighboring release or Rosetta')
    src=a.source.resolve(); blood=a.blood.resolve(); worker=a.worker.resolve()
    spec=importlib.util.spec_from_file_location('strict_gate',worker/'test.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    with tempfile.TemporaryDirectory(prefix='intel-selected-role-') as tmp:
        w=Path(tmp).resolve();work=w/'src';g.stage(src,work,a.publisher.resolve());fx=work/'compiler/fixture'
        if not (fx/'dev_arm64_intel_provider_imports.blood').is_file():
            raise RuntimeError('actual strict Intel provider verifier was not staged')
        shutil.copyfile(src/'compiler/dev_arm64/intel_test_image.blood',fx/'selected.blood')
        shutil.copyfile(HERE/'role.blood',fx/'role.blood')
        actual=(src/'compiler/runner/intel_selected_exec.blood').read_text()
        mark='pub fn intel_test_resident_policy('; assert actual.count(mark)==1
        at=actual.index(mark); (fx/'policy.blood').write_text('namespace blood.runner;\n'+actual[at:actual.index('\n}',at)+2]+'\n')
        e=fx/'entry.blood';s=e.read_text();k='        if mode=="make-fixtures"';assert s.count(k)==1
        e.write_text(s.replace(k,'        if mode=="selected-role"{return blood.dev_arm64.check_selected_role(path,std.sys.Env.arg(2) ?? return 90u8)}\n'+k))
        prov=w/'providers/c0ffee';prov.mkdir(parents=True,mode=0o700);prov.parent.chmod(0o700)
        home=w/'home';home.mkdir()
        env=os.environ.copy()
        for k in list(env):
            if k.startswith('DYLD_') or k in ('BLOOD_STD_STORE','B2_STD_STORE','BLOOD_DB','B2_DB','BLOOD_DEV_JIT','BLOOD_DEV_STRICT','BLOOD_BACKTRACE','BLOOD_DEV_CAPTURE_PID'):
                env.pop(k)
        env.update(HOME=str(home),BLOOD_CPU='generic',BLOOD_JOBS='1',BLOOD_THREADS='1',BLOOD_DEV_BACKEND='llvm',BLOOD_OBJ_CACHE='0')
        tool=w/'probe';g.run([blood,'--db',w/'db','--all-errors','build','--dev','compiler.main','-o',tool],work,env)
        lib=prov/'libblood_rt_dev.dylib'; alt=w/'alternate-provider'; marker=w/'marker.c'
        marker.write_text('__attribute__((used)) static const char selected_test_generation[]="second provider fixture";\n')
        for out,extra in [(lib,[]),(alt,[marker])]:
            if a.linux_smoke:
                g.run([a.cc,'-O2','-shared','-fPIC',worker/'fixture.c',*extra,'-o',out],w,env)
            else:
                g.run(['/usr/bin/xcrun','clang','-arch','x86_64','-mmacosx-version-min=14.0','-O2','-dynamiclib','-Wl,-install_name,@rpath/libblood_rt_dev.dylib','-Wl,-undefined,error','-Wl,-adhoc_codesign',worker/'fixture.c',*extra,'-o',out],w,env)
                g.run(['/usr/bin/codesign','--verify','--strict','--all-architectures',out],w,env)
            out.chmod(0o500)
        if lib.read_bytes()==alt.read_bytes(): raise RuntimeError('expected distinct actual providers')
        g.run([tool,'make-fixtures',prov],w,env);g.run([tool,'selected-role',prov,w],w,env)
        print('32 route states, unique mode-0500 selected inode, sealed digest, ordinary-Program rejection and self-consistent replacement provider refusal passed; '+('Linux control only.' if a.linux_smoke else 'native Intel 14.8.2 resident and signed JIT-off cases passed.'))
if __name__=='__main__': main()
