#!/usr/bin/env python3
"""Publish both the genuine selected starter Main and Test from source-checked cold snapshots.
Run the parent starter-source/check.py first. Results stay in its private work directory.
"""
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import platform
import re
import shutil
import shlex
import subprocess
import sys

HERE=Path(__file__).resolve().parent

def need(v,reason):
    if not v:raise RuntimeError(reason)

def digest(p):return sha256(p.read_bytes()).hexdigest()

def run(cmd,cwd,env,log,*,status=0,limit=1800):
    r=subprocess.run([str(x) for x in cmd],cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=limit)
    log.write_bytes(r.stdout);need(r.returncode==status,f'{log.name}: status {r.returncode}: '+r.stdout[-1250:].decode(errors='replace'));return r.stdout

def write_cross_driver(driver,cc,ld,iface):
    cross=shlex.join([str(cc),'--target=x86_64-apple-macosx14.0'])
    flags=shlex.join(['-mlinker-version=700','-fuse-ld='+str(ld),'-nostdlib'])
    driver.write_text('#!/bin/sh\nset -eu\ncase " $* " in\n  *" -c "*|*" -E "*|*" --version "*|*" -dumpmachine "*|*" -print-resource-dir "*) exec '+cross+' "$@";;\n  *) exec '+cross+' '+flags+' "$@" '+shlex.quote(str(iface))+';;\nesac\n');driver.chmod(0o700)

def native1482():
    if platform.system()!='Darwin' or platform.machine()!='x86_64':return False
    def val(args):
        p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10);return p.returncode,p.stdout.strip()
    return (val(['/usr/bin/sw_vers','-productVersion'])==(0,b'14.8.2') and
            val(['/usr/sbin/sysctl','-n','machdep.cpu.vendor'])==(0,b'GenuineIntel') and
            val(['/usr/sbin/sysctl','-n','hw.machine'])==(0,b'x86_64') and
            val(['/usr/sbin/sysctl','-in','sysctl.proc_translated'])[1] in (b'',b'0'))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--previous',type=Path,required=True,help='private work directory left by ../check.py')
    ap.add_argument('--blood',type=Path,required=True,help='the same trusted host compiler')
    ap.add_argument('--cc',type=Path,required=True,help='real Darwin Clang, or an explicit strict target-cross compiler driver; host compiler remains BLOOD_CC')
    ap.add_argument('--linker',type=Path,help='optional true ld64.lld to pair with --cc and --system-interface')
    ap.add_argument('--system-interface',type=Path,help='real Darwin libSystem.tbd, strict cross-link only; never an Apple runtime')
    ap.add_argument('--native-run',action='store_true',help='also run both images with the actual Apple loader, exclusively on native Intel macOS 14.8.2')
    a=ap.parse_args();w=a.previous.resolve();b=a.blood.resolve();cc=a.cc.resolve();sw=w/'probe-src';db=w/'probe-db'
    if bool(a.linker)!=bool(a.system_interface):ap.error('supply both --linker and --system-interface for the generated cross driver')
    if a.native_run and a.linker:ap.error('cannot combine cross-link tools with --native-run')
    if a.native_run and not native1482():ap.error('--native-run requires real Intel macOS 14.8.2 (not Rosetta)')
    for f in (b,cc,w/'evidence.json',w/'app/demo/main.blood',w/'reference-host',sw/'compiler/emit/dev/starter_lower.blood'):
        need(f.is_file(),'missing prerequisite '+str(f))
    ev=json.loads((w/'evidence.json').read_text());need(digest(w/'app/demo/main.blood')==ev['source_sha256'],'source changed')
    # Verify selected rows/checked inputs, objects and Output facets before reopening their
    # current manifest through the pinned compiler's independent cache reader.
    for mode,labels in [('main',['main','greet']),('test',['case','greet'])]:
        for rel in [f'{l}.{x}' for l in labels for x in ('row','uin','o','objpack')]+['selection.link','query/selection.index']:
            key=mode+'/'+rel;need(digest(w/key)==ev['objects_and_seals'][key],'changed prior evidence: '+key)
    top=w/'signed-cold';top.mkdir(mode=0o700);log=top/'logs';log.mkdir(mode=0o700)
    origin=cc
    if a.linker:
        # Preserve ld64.lld's invocation name. It is commonly a symlink to a multi-call lld.
        ld=a.linker.absolute();iface=a.system_interface.resolve();need(ld.is_file() and iface.is_file(),'missing Darwin linker or interface')
        driver=top/'cross-clang';write_cross_driver(driver,cc,ld,iface);cc=driver
    env=os.environ.copy()
    for name in list(env):
        if name.startswith(('BLOOD_STARTER_','BLOOD_DEV_','B2_DEV_','DYLD_')) or name in ('BLOOD_QUERY_V2_COLD','BLOOD_TEST_DONE','BLOOD_EXPERIMENTAL_MACX64_DIRECT'):
            env.pop(name,None)
    env.update(HOME=str(w/'home'),LC_ALL='C',BLOOD_JOBS='1',BLOOD_THREADS='1',BLOOD_STD_STORE='0',BLOOD_OBJ_CACHE='0',BLOOD_CPU='generic',BLOOD_LTO='off',BLOOD_DEV_BACKEND='llvm')
    for f,dest in [('starter_restore','query/session'),('starter_test_restore','query/session'),('starter_publish','emit/dev'),('starter_test_publish','emit/dev')]:
        # Do not touch upstream/checkouts; sw is the private staging copy made by ../check.py.
        dest=sw/'compiler'/dest/(f+'.blood');data=(HERE/(f+'.blood')).read_bytes()
        need(not dest.exists() or dest.read_bytes()==data,'different test-only source already staged: '+str(dest));dest.write_bytes(data)
    host=top/'checked-publisher'
    result=json.loads(run([b,'--db',db,'--json','build','--dev','--opt','0','blood.emit.starter_publish_main','-o',host],sw,env,log/'build'))
    need(result['ok'] and result['route']=='query-v2','host verifier was not built by normal compiler')
    result={'native_14_8_2_execution':False,'host_probe_sha256':digest(host),'cc_driver_sha256':digest(cc),'products':{}}
    if a.linker:result['cross_only']={'clang':digest(origin),'linker':digest(ld),'system_interface':digest(iface)}
    providers={}
    for mode in ('main','test'):
        orig=w/mode;dest=top/mode;dest.mkdir(mode=0o700);shutil.copytree(orig/'query',dest/'query')
        m=list((dest/'query/close-cache').glob('m-*.bin'));need(len(m)==1,'no single original close manifest')
        key=m[0].stem[2:];need(re.fullmatch('[a-f0-9]{64}',key),'bad manifest name')
        store=w/('original/k2-cache/build/cursor' if mode=='main' else 'test-cursor')
        e={**env,'BLOOD_STARTER_OUT':str(dest),'BLOOD_STARTER_STORE':str(store),'BLOOD_STARTER_KEY':key,'BLOOD_STARTER_CC':str(cc),'BLOOD_STARTER_MODE':'main' if mode=='main' else 'test-publish','BLOOD_DEV_STATS':str(log/(mode+'-stats'))}
        print(run([host],top,e,log/(mode+'-publish')).decode().strip(),flush=True)
        image=dest/('app.macho' if mode=='main' else 'test.macho');pp=Path((dest/'provider.path').read_text()).resolve();pr=pp/'libblood_rt_dev.dylib'
        need(dest in pp.parents and pr.is_file() and (pp/'receipt').is_file(),'provider is not inside its private namespace')
        proofs=json.loads(run([sys.executable,'-B',HERE/'body_bytes.py',dest,*(['--test'] if mode=='test' else []),'--controls'],top,env,log/(mode+'-signed-bodies')))
        rec={'image':digest(image),'provider':digest(pr),'provider_receipt':digest(pp/'receipt'),'manifest':digest(m[0]),'objects':digest(dest/'objects.pack'),'helpers':digest(dest/'helpers.pack'),'provider_pin':digest(dest/'provider.pin'),'directory':digest(dest/'directory.pack'),'checked_bodies':proofs}
        if mode=='test':rec['entry_ir']=digest(dest/'test-entry.ll');rec['runtime_ir']=digest(dest/'test-runtime.ll')
        result['products'][mode]=rec;providers[mode]=pr
    if a.native_run:
        for mode,pr in providers.items():
            for i,p in enumerate((pr,top/mode/('app.macho' if mode=='main' else 'test.macho'))):
                run(['/usr/bin/codesign','--verify','--strict',p],top,env,log/f'{mode}-codesign-{i}')
        app=top/'main/app.macho'
        need(run([app],top,env,log/'native-stdout')==b'hello from demo\n','unexpected native main stdout')
        # Darwin owns the actual file description; this is real EBADF, not a fabricated rc.
        def failure(exe):
            with open('/dev/null','rb') as read_only:
                q=subprocess.run([str(exe)],cwd=top,env=env,stdout=read_only,stderr=subprocess.PIPE,timeout=30)
            need(q.returncode==1 and b'<stdout>' in q.stderr,'real native EBadF path did not fail as expected');return q.stderr
        msg=failure(app);need(failure(w/'reference-host')==msg,'native strict failure differs from ordinary compiler');(log/'native-stderr').write_bytes(msg)
        done=top/'test-complete';run([top/'test/test.macho','0'],top,{**env,'BLOOD_TEST_DONE':str(done)},log/'native-case')
        need(done.read_bytes()==b'BLOOD_TEST_DONE1','selected case did not receive genuine completion')
        rejected=top/'bad-cli-complete';run([top/'test/test.macho','nan'],top,{**env,'BLOOD_TEST_DONE':str(rejected)},log/'native-invalid-case',status=2)
        need(not rejected.exists(),'invalid case accepted');result['native_14_8_2_execution']=True
    (top/'evidence.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    print('PASS: real original Main and Test source, exact signed machine bodies and provider imports; '+('also executed on native Intel 14.8.2.' if a.native_run else 'cross/format-only. No native execution was requested or claimed.'))
if __name__=='__main__':main()
