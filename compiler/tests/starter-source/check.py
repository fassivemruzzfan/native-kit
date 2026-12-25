#!/usr/bin/env python3
"""Reproduce source -> real K2 .Link/.Test facets -> direct Intel Darwin machine objects.

The two host tools carry disjoint compiler closures to bound memory, not mock implementations.
Cross mode is not a native Darwin compiler/installation/dyld acceptance test.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(cmd, root, env, log, *, fail=False, timeout=1800):
    cmd = [str(x) for x in cmd]
    r = subprocess.run(cmd, cwd=root, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=timeout)
    log.write_bytes(r.stdout)
    if (r.returncode == 0) == fail:
        raise RuntimeError(f'{cmd[0]}: status {r.returncode}: '+r.stdout[-1800:].decode(errors='replace'))
    return r.stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', required=True, type=Path, help='actual pinned + patched Blood checkout')
    p.add_argument('--blood', required=True, type=Path, help='official seed or native Blood compiler')
    p.add_argument('--work', required=True, type=Path, help='new private output directory; retained')
    p.add_argument('--llvm-bin', type=Path, help='optional Linux x86 CPU-only greeting oracle via matching llvm-nm/objdump and ld64.lld')
    p.add_argument('--system-interface',type=Path,help='optional authentic Darwin libSystem.tbd for the genuine strict-linked ownership closure (never a native SDK/OS claim)')
    a = p.parse_args()
    if a.system_interface and not a.llvm_bin:p.error('--system-interface requires --llvm-bin')
    src=a.source.resolve(); b=a.blood.resolve(); t=a.work.resolve()
    if not (src/'compiler/emit/dev/intel_program_darwin_tests.blood').is_file() or not b.is_file():
        p.error('missing patched compiler or host executable')
    t.mkdir(mode=0o700) # always refuse an existing workspace, even an empty one
    w=t/'app';w.mkdir(); sw=t/'probe-src'; db=t/'probe-db'; home=t/'home';home.mkdir()
    log=t/'logs';log.mkdir()
    env={**os.environ, 'HOME':str(home),'LC_ALL':'C','BLOOD_JOBS':'1','BLOOD_THREADS':'1',
         'BLOOD_STD_STORE':'0','BLOOD_OBJ_CACHE':'0','BLOOD_DEV_BACKEND':'llvm',
         'BLOOD_DEV_STRICT':'0','BLOOD_CPU':'generic','BLOOD_LTO':'off'}
    for k in ['BLOOD_DEV_STATS','B2_DEV_STATS','BLOOD_DEV_FRESH','B2_DEV_FRESH','BLOOD_QUERY_V2_COLD',
              'BLOOD_EXPERIMENTAL_MACX64_DIRECT','BLOOD_STARTER_PRODUCT','BLOOD_STARTER_MODE','BLOOD_DEV_PROVISION']:
        env.pop(k,None)
    run([b,'new','demo'],w,env,log/'new')
    original=digest(w/'demo/main.blood')
    shutil.copytree(src/'std',w/'std')
    (w/'workspace.blood').write_text('Workspace { members: ["std", "demo"] }\n')
    (w/'package.blood').write_text('Package { name: "source-witness"\nentry: "demo.main"\ncaps: [.Stdio] }\n')
    sdb=t/'original'
    def build(db_,cwd,extra,logname):
        raw=run([b,'--db',db_,'--json','build',*extra],cwd,env,log/logname)
        result=json.loads(raw)
        if not (result.get('ok') and result.get('route')=='query-v2'): raise RuntimeError('wrong source selection receipt')
    run([b,'--db',sdb,'load','--stage-only','.'],w,env,log/'app-stage')
    build(sdb,w,['--emit-ir','--target','x86_64-apple-darwin','demo.main','-o',t/'reference-ir'],'reference-ir')
    # Fresh selected-build cursor over the unchanged checkout. Do not use the ordinary
    # branch owner or forge a v27 seal from the seed's older/v26 selection envelope.
    build(sdb,w,['--dev','--opt','0','demo.main','-o',t/'reference-host'],'host-app')
    if run([t/'reference-host'],w,env,log/'host-output')!=b'hello from demo\n': raise RuntimeError('wrong stock app')
    cursor=sdb/'k2-cache/build/cursor'
    if not (cursor/'HEAD').is_file(): raise RuntimeError('host did not create a genuine selected cursor')
    run([src/'tools/stage-bootstrap-ws.sh',sw,src],t,env,log/'stage-bootstrap')
    for rel in ['starter_producer.blood','starter_test_input.blood']:
        shutil.copyfile(HERE/rel,sw/'compiler/query/session'/rel)
    for rel in ['starter_lower.blood','starter_test_lower.blood']:
        shutil.copyfile(HERE/rel,sw/'compiler/emit/dev'/rel)
    run([b,'--db',db,'load','--stage-only','.'],sw,env,log/'probe-stage')
    capture=t/'capture';lower=t/'lower'
    build(db,sw,['--dev','--opt','0','blood.query.starter_capture_main','-o',capture],'front-build')
    for mode in ['main','test']:
        dest=t/mode;dest.mkdir();(dest/'query').mkdir()
        cur=cursor if mode=='main' else t/'test-cursor'
        if mode=='test': shutil.copytree(cursor,cur)
        e={**env,'BLOOD_STARTER_PRODUCT':mode,'BLOOD_STARTER_STORE':str(cur),'BLOOD_STARTER_SOURCE':str(w),'BLOOD_STARTER_OUT':str(dest)}
        print(run([capture],t,e,log/(mode+'-capture')).decode().strip(),flush=True)
        if not len(list((dest/'query/close-cache').glob('m-*.bin')))==1: raise RuntimeError('missing authenticated full close')
    build(db,sw,['--dev','--opt','0','blood.emit.starter_lower_main','-o',lower],'lower-build')
    evidence={}
    for mode,labels in [('main',['main','greet']),('test',['case','greet'])]:
        root=t/mode
        e={**env,'BLOOD_STARTER_MODE':mode,'BLOOD_STARTER_OUT':str(root)}
        print(run([lower],t,e,log/(mode+'-lower')).decode().strip(),flush=True)
        for name in [f'{l}.{ext}' for l in labels for ext in ['row','uin','o','objpack']]+['selection.link','query/selection.index']:
            evidence[f'{mode}/{name}']=digest(root/name)
        for l in labels:
            hdr=(root/(l+'.o')).read_bytes()[:16]
            if hdr!=bytes.fromhex('cffaedfe070000010300000001000000'): raise RuntimeError('not generic Intel MH_OBJECT')
    neg=t/'changed-source';neg.mkdir()
    for n in ['selection.link','selected-root','main.row','main.uin','greet.row','greet.uin']:
        shutil.copyfile(t/'main'/n,neg/n)
    z=neg/'greet.uin';v=bytearray(z.read_bytes());v[-1]^=1;z.write_bytes(v)
    msg=run([lower],t,{**env,'BLOOD_STARTER_OUT':str(neg)},log/'corrupt-refused',fail=True)
    if b'stamp mismatch' not in msg and b'unit schema mismatch' not in msg: raise RuntimeError('wrong rejection')
    if a.llvm_bin:
        if (platform.system(),platform.machine())!=('Linux','x86_64'):p.error('--llvm-bin CPU oracle is only for a Linux x86_64 host')
        ld=a.llvm_bin.resolve();greet=t/'main/greet.o'
        names=run([ld/'llvm-nm','-j',greet],t,env,log/'greet-nm').decode().splitlines()
        syms=[n for n in names if re.fullmatch(r'_blood\$demo_demo\.greet\$[0-9a-f]{32}',n)]
        if len(syms)!=1: raise RuntimeError('could not identify authentic greeting')
        imports=run([ld/'llvm-nm','--undefined-only','-j',greet],t,env,log/'greet-imports').decode().splitlines()
        if imports and a.system_interface:
            if len(imports)!=1 or not re.fullmatch(r'___blood_retain_t_Str_[0-9a-f]{32}',imports[0]):raise RuntimeError('refusing unknown CPU dependencies')
            iface=a.system_interface.resolve()
            print('Strict-link-only system interface SHA-256:',digest(iface),flush=True)
            raw=(log/'main-lower').read_text()
            lens=re.findall(r'^greet: [^\n]*?, (\d+) code bytes, \d+ relocations$',raw,re.M)
            if len(lens)!=1:raise RuntimeError('absent unique typed-code length receipt')
            linked=t/'original-all.bc'; closure=t/'real-retain.bc'; ro=t/'real-retain.o'; image=t/'direct-with-real-retain.macho'
            run([ld/'llvm-link',*sorted((t/'reference-ir').glob('*.ll')),'-o',linked],t,env,log/'reference-link')
            run([ld/'opt','-passes=internalize,globaldce','-internalize-public-api-list='+imports[0][1:],linked,'-o',closure],t,env,log/'retain-transitive')
            run([ld/'clang','-target','x86_64-apple-macosx14.0','-O2','-c',closure,'-o',ro],t,env,log/'retain-build')
            depnames=run([ld/'llvm-nm','--defined-only','-j',ro],t,env,log/'retain-only-definitions').decode()
            if re.search(r'blood\$demo_demo\.(greet|main)\$',depnames):raise RuntimeError('LLVM reference dependency includes an app body')
            run([ld/'ld64.lld','-arch','x86_64','-no_pie','-no_fixup_chains','-dead_strip','-undefined','error','-e',syms[0],'-platform_version','macos','14.0','14.0',greet,ro,iface,'-o',image],t,env,log/'strict-retain-link')
            table=run([ld/'llvm-nm','-n',image],t,env,log/'linked-retain-addresses').decode()
            def va(name):
                hits=re.findall(r'^([0-9a-fA-F]+) [A-Za-z] '+re.escape(name)+r'$',table,re.M)
                if len(hits)!=1:raise RuntimeError('missing uniquely linked '+name)
                return '0x'+hits[0]
            ccpu=t/'literal-path-only'
            run(['cc','-O2','-Wall',HERE/'real-retain-cpu.c','-o',ccpu],t,env,log/'literal-cpu-build')
            fn,ret,lit=va(syms[0]),va(imports[0]),va('x64data0')
            print(run([ccpu,image,fn,lens[0],ret,lit],t,env,log/'real-retain-executed').decode(),end='',flush=True)
            run([ccpu,image,fn,lens[0],hex(int(ret,16)+1),lit],t,env,log/'wrong-retain-refused',fail=True)
        elif imports:
            print('greeting imports real ownership code. Supply --system-interface to check its CPU-only literal path without a fake retain stub.',flush=True)
        else:
            image=t/'greet.image';harness=t/'capture-registers'
            run([ld/'ld64.lld','-arch','x86_64','-e',syms[0],'-platform_version','macos','14.0','14.0','-o',image,greet],t,env,log/'greet-link')
            dump=run([ld/'llvm-objdump','--macho','--private-headers',image],t,env,log/'greet-loads')
            entry=re.findall(rb'^\s*entryoff\s+([0-9]+)\s*$',dump,re.M)
            if len(entry)!=1: raise RuntimeError('missing uniquely identified entry')
            run(['cc','-O2','-Wall','-Werror',HERE/'cpu-greeting.c','-o',harness],t,env,log/'cpu-build')
            print(run([harness,image,entry[0].decode()],t,env,log/'cpu-only').decode(),end='',flush=True)
    if digest(w/'demo/main.blood')!=original: raise RuntimeError('scaffold was modified')
    (t/'evidence.json').write_text(json.dumps({'source_sha256':original,'objects_and_seals':evidence,
        'scope':'unsigned native objects from real Darwin inputs, not native Darwin execution'},sort_keys=True,indent=2)+'\n')
    print('PASS: actual source-scoped Intel Darwin Program+Test direct objects, with corrupt-facet refusal. Native 14.8.2 is a separate gate.')


if __name__=='__main__':main()
