#!/usr/bin/env python3
"""Real Intel Darwin Program object/provider ABI, cold-link + architecture-qualified execution.
Linux requires an explicitly identified independent libSystem .tbd; it can only cross-link.
The positive fixture never supplies dummy runtime hooks or uses dynamic_lookup. Signed negative fixtures are verified, never executed.
"""
import argparse, hashlib, json, os, platform, shutil, struct, subprocess, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def run(cmd, cwd, env, ok=True, timeout=120):
    result=subprocess.run(list(map(str,cmd)),cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    if ok and result.returncode:
        raise RuntimeError(f'exit {result.returncode}: '+' '.join(map(str,cmd))+'\n'+result.stdout.decode(errors='replace'))
    return result

def macho(path, wanted):
    data=path.read_bytes(); magic,cpu,_,typ,n,_sz,_,_=struct.unpack_from('<IiiIIIII',data)
    if (magic,cpu,typ)!=(0xfeedfacf,0x01000007,wanted): raise RuntimeError('wrong Intel Mach-O kind: '+str(path))
    off=32; minos=None; signed=False
    for _ in range(n):
        cmd,size=struct.unpack_from('<II',data,off)
        if cmd==0x32: platform_id,minos=struct.unpack_from('<II',data,off+8); assert platform_id==1
        if cmd==0x1d: signed=True
        off+=size
    if wanted!=1 and (minos != 14<<16 or not signed): raise RuntimeError('missing 14.0 floor or signature: '+str(path))

def obj_imports(path):
    b=path.read_bytes();n=struct.unpack_from('<I',b,16)[0];off=32
    for _ in range(n):
        cmd,size=struct.unpack_from('<II',b,off)
        if cmd==2:
            sy,nsy,st,nst=struct.unpack_from('<IIII',b,off+8);res=set()
            for i in range(nsy):
                name,typ,_,_,_=struct.unpack_from('<IBBHQ',b,sy+16*i)
                if typ==1:
                    if name>=nst: raise RuntimeError('invalid undefined nlist index')
                    res.add(b[st+name:b.index(b'\0',st+name,st+nst)].decode('ascii'))
            return res
        off+=size
    raise RuntimeError('missing symbol table')

def build_fixture(src, blood, top, work, env):
    stage=top/'workspace'; run([src/'tools/stage-bootstrap-ws.sh',stage,src],top,env)
    shutil.copyfile(HERE/'lower_x64_eproof.blood',stage/'compiler/asm/lower_x64_eproof.blood')
    shutil.copyfile(HERE/'e_provider_proof.blood',stage/'compiler/dev_arm64/e_provider_proof.blood')
    base=[blood,'--db',top/'db']
    run(base+['load','--stage-only','.'],stage,env,timeout=900)
    output=run(base+['--json','build','compiler.e_sources','--opt=0','-o',top/'emit-source'],stage,env,timeout=1800)
    info=json.loads(output.stdout); assert info['ok']
    run([top/'emit-source'],work,env,timeout=120)

def verify(a, work, env):
    native=not a.interface
    if native:
        if platform.system()!='Darwin' or platform.machine()!='x86_64' or int(platform.mac_ver()[0].split('.')[0])<14:
            raise SystemExit('Execution requires Intel macOS 14+; use --interface for cross-link-only evidence.')
        translated = run(['/usr/sbin/sysctl','-in','sysctl.proc_translated'],work,env,ok=False)
        if translated.stdout.strip()==b'1':
            raise SystemExit('Rosetta is not a native Intel macOS execution witness.')
    cc=str(a.clang); flags=['-target','x86_64-apple-macosx14.0','-O2','-Wno-override-module']
    if not native: flags+=['-DCROSS_LINK_INTERFACE_ONLY=1']
    for i in range(3):
        run([cc,*flags,'-c',f'provider-{i}.ll','-o',f'p{i}.o'],work,env)
    run([cc,*flags,'-c','typed.ll','-o','typed.o'],work,env)
    mods=['p0.o','p1.o','p2.o','typed.o','provider-edges.o']
    syms=(work/'provider.exports').read_text().splitlines()
    assert len(syms)==len(set(syms)) and all(n in syms for n in ('_blood_dev_run','_blood_dev_blame','_blood_dev_cell_alloc','_blood_dev_rt_tls_address','_blood_dev_arena_wm_address','_blood_dev_trap_division_by_zero','_blood_dev_park_wait'))
    run([cc,*flags,'-c',HERE/'main.c','-o','driver.o'],work,env)
    run([cc,*flags,'-c',HERE/'host.c','-o','host.o'],work,env)
    bodies=['e_math.o','e_site.o','e_unwind.o','e_blame.o','e_heap.o','e_empty.o','e_retain.o','e_drop.o','e_park.o']
    for name in mods+bodies: macho(work/name,1)
    need={'e_math.o':{'___blood_trap_integer_overflow','___blood_trap_division_by_zero'},
          'e_blame.o':{'___blood_blame','___blood_trap_ensures_violation'},
          'e_unwind.o':{'_blood_dev_rt_tls_address'},'e_heap.o':{'___blood_cell_alloc'},
          'e_empty.o':{'___blood_buf_empty'},'e_park.o':{'_blood_dev_park_wait','_blood_dev_park_wake_one','_blood_dev_park_wake_all'}}
    for name,want in need.items():
        if not want <= obj_imports(work/name): raise RuntimeError(f'native program fixture missing {name} imports: {want-obj_imports(work/name)}')
    if obj_imports(work/'e_park.o') != need['e_park.o'] or any(n.startswith('_os_sync_') or n=='_syscall' for n in obj_imports(work/'p0.o')): raise RuntimeError('direct Darwin park imported an ineligible OS or Linux syscall symbol')
    for name,prefix in [('e_retain.o','___blood_retain_'),('e_drop.o','___blood_drop_')]:
        if not any(n.startswith(prefix) for n in obj_imports(work/name)): raise RuntimeError('missing typed ownership symbol: '+name)
    if native:
        ld=[cc,*flags]; dylib=ld+['-dynamiclib','-Wl,-undefined,error','-Wl,-adhoc_codesign','-Wl,-install_name,@rpath/libblood_rt_dev.dylib','-Wl,-exported_symbols_list,provider.exports']
        exe=ld+['-Wl,-undefined,error','-Wl,-adhoc_codesign','-Wl,-rpath,@executable_path']; platform_lib=[]
    else:
        if not a.linker: raise SystemExit('--linker is required for a cross control')
        ld=[a.linker,'-arch','x86_64','-platform_version','macos','14.0','14.0','-undefined','error','-adhoc_codesign']
        dylib=ld+['-dylib','-install_name','@rpath/libblood_rt_dev.dylib','-exported_symbols_list','provider.exports']
        exe=ld+['-rpath','@executable_path']; platform_lib=[a.interface.resolve()]
    # No Program provider and no permissive undefined-symbol flag. Native body imports must fail.
    negative_ld=ld+(['-dynamiclib','-Wl,-undefined,error'] if native else ['-dylib'])
    bad=run(negative_ld+[*bodies,*platform_lib,'-o','missing.dylib'],work,env,ok=False)
    if bad.returncode==0 or not any(n in bad.stdout for n in [b'__blood_cell_alloc',b'__blood_trap_division_by_zero',b'blood_dev_rt_tls_address']):
        raise RuntimeError('missing-provider control did not diagnose actual runtime imports: '+bad.stdout.decode(errors='replace'))
    bad_glue=run(negative_ld+[m for m in mods if m!='typed.o']+['driver.o',*bodies,*platform_lib,'-o','missing-glue.dylib'],work,env,ok=False)
    if bad_glue.returncode==0 or not any(x in bad_glue.stdout for x in (b'__blood_retain_',b'__blood_drop_')):
        raise RuntimeError('omitting the real type-layout-derived companion did not diagnose missing ownership routines')
    lib='libblood_rt_dev.dylib'
    run(dylib+[*mods,'driver.o',*bodies,*platform_lib,'-o',lib],work,env)
    run(exe+['host.o',lib,*platform_lib,'-o','proof'],work,env)
    macho(work/lib,6); macho(work/'proof',2)
    if hasattr(a,'writer') and a.writer:
        from provider_policy import build_policy_controls
        build_policy_controls(work, env, native, cc, flags, dylib, [*mods, 'driver.o', *bodies, *platform_lib], run)
        shutil.copyfile(work/lib,work/'verify-provider.dylib')
        result = run([a.writer],work,env,ok=False)
        if result.returncode:
            raise RuntimeError(f'linked Program provider verification exited {result.returncode}: '
                               + result.stdout.decode(errors='replace'))
        # exact provider symtab + exports trie + signature; wrong CPU is rejected.

    if native:
        for name in (lib,'proof'): run(['/usr/bin/codesign','--verify','--strict',name],work,env)
        run([work/'proof'],work,env)
        for arg,need in [('zero','division'),('overflow','overflow'),('blame','callee')]:
            result=run([work/'proof',arg],work,env,ok=False,timeout=15)
            if result.returncode in (0,80,81,82) or need not in result.stdout.decode(errors='replace').lower(): raise RuntimeError(f'wrong {arg} failure: {result.returncode} {result.stdout!r}')
        print('PASS: real Intel macOS Program cold bodies, two-way ABI, TLS isolation, optional park, strict negative link and observed trap failures.')
    else:
        print('PASS: strict Intel Mach-O Program provider/executable + missing-provider rejection; system interface SHA-256',hashlib.sha256(a.interface.read_bytes()).hexdigest())
        print('Linux cross-link only; not native Darwin execution, SDK certification or public --dev routing.')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--blood',type=Path,required=True)
    p.add_argument('--linux-cpu-control',action='store_true',help='execute emitted AMD64 ownership and parking instructions in a separate Linux CPU ABI driver, never as Darwin')
    p.add_argument('--clang',default='/usr/bin/clang');p.add_argument('--linker',type=Path);p.add_argument('--interface',type=Path)
    a=p.parse_args();env=os.environ.copy()
    for k in ['BLOOD_DEV_STRICT','BLOOD_DEV_JIT','BLOOD_DB','B2_DB','DYLD_INSERT_LIBRARIES','DYLD_LIBRARY_PATH']: env.pop(k,None)
    env.update(BLOOD_JOBS='1',BLOOD_THREADS='1',BLOOD_CPU='generic',BLOOD_OBJ_CACHE='0',BLOOD_BACKTRACE='0')
    with tempfile.TemporaryDirectory(prefix='blood-intel-program-') as d:
        top=Path(d);work=top/'evidence';work.mkdir();(top/'home').mkdir();env['HOME']=str(top/'home')
        build_fixture(a.source.resolve(),a.blood.resolve(),top,work,env);a.writer=top/'emit-source';verify(a,work,env)
        if a.linux_cpu_control:
            from linux_cpu_control import verify_linux_cpu
            verify_linux_cpu(work,a.clang,env)
