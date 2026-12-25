#!/usr/bin/env python3
"""Isolated Linux x86 CPU control for the pinned starter's original Intel instructions.
No Darwin binding is implemented and no LLVM demo function may survive into this executable.
Only for already built output of ../check.py; never a macOS release test.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys

HERE=Path(__file__).resolve().parent
P=argparse.ArgumentParser(description=__doc__);P.add_argument('--previous',type=Path,required=True);P.add_argument('--blood',type=Path,required=True);P.add_argument('--llvm-bin',type=Path,required=True);a=P.parse_args()
if (platform.system(),platform.machine())!=('Linux','x86_64'):P.error('CPU control requires native Linux x86_64')
w=a.previous.resolve();tools=a.llvm_bin.resolve();b=a.blood.resolve();actual=w/'signed-cold/main';pack=actual/'helpers.pack'
if not pack.is_file() or not (w/'signed-cold/evidence.json').is_file():P.error('complete signed-cold source publication first')
d=w/'signed-cold/linux-cpu';d.mkdir(mode=0o700)
def need(v,m):
    if not v:raise RuntimeError(m)

def run(args,*,fail=False,cwd=None):
    r=subprocess.run([str(x) for x in args],cwd=cwd or d,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=1200)
    if (r.returncode==0)==fail:raise RuntimeError(f'{args[0]}: status {r.returncode}: {r.stderr[-1000:]!r} {r.stdout[-500:]!r}')
    return r.stdout.decode()

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
env=os.environ.copy();env['PATH']=str(tools)+os.pathsep+env['PATH'];env.update(HOME=str(w/'home'),BLOOD_DEV_BACKEND='llvm',BLOOD_JOBS='1',BLOOD_THREADS='1',BLOOD_STD_STORE='0',BLOOD_OBJ_CACHE='0',BLOOD_CPU='generic',BLOOD_LTO='off',LC_ALL='C')
for k in list(env):
    if k.startswith(('BLOOD_STARTER_','B2_DEV_','DYLD_')) or k in ('BLOOD_DEV_STRICT','BLOOD_DEV_STATS','BLOOD_EXPERIMENTAL_MACX64_DIRECT','BLOOD_TEST_DONE'):
        env.pop(k,None)
first=json.loads((w/'evidence.json').read_text());need(digest(w/'app/demo/main.blood')==first['source_sha256'],'scaffold changed')
signed=json.loads((w/'signed-cold/evidence.json').read_text());need(digest(actual/'app.macho')==signed['products']['main']['image'],'published source image changed')
need(digest(actual/'provider.pin')==signed['products']['main']['provider_pin'] and digest(pack)==signed['products']['main']['helpers'],'provider input changed')
run([sys.executable,'-B',HERE.parent/'body_bytes.py',actual,'--controls'])
run([sys.executable,'-B',HERE/'envelope.py',w/'main',d]); imports=set()
for fn in ('main','greet'):
    run([tools/'clang','-c',fn+'.S','-o',fn+'.elf.o']); imports.update((d/(fn+'.imports')).read_text().splitlines())
    for name,rawname in [('text','text'),('rodata','ro')]:
        dst=d/(fn+'.from-elf.'+rawname);run([tools/'llvm-objcopy','--dump-section=.'+name+'='+str(dst),fn+'.elf.o'])
        need(dst.read_bytes()==(d/(fn+'.'+rawname+'.raw')).read_bytes(),'instruction/literal stream changed in test envelope')
main='blood$demo_demo.main$7d204cdde68f948af75a794a55799e8d';greet='blood$demo_demo.greet$7b588ae521c08f4386f981cba327ece2'
# Let the ordinary compiler generate real host std, process ABI and error handling; then remove
# BOTH LLVM app definitions. It is not a substitute implementation of either body under test.
ir=d/'host-ir';out=run([b,'--db',w/'original','--json','build','--emit-ir','--target','x86_64-unknown-linux-gnu','demo.main','-o',ir],cwd=w/'app')
need(json.loads(out)['ok'],'stock host I/O reference could not be emitted')
run([tools/'llvm-link',*sorted(ir.glob('*.ll')),'-S','-o','host-original.ll'])
run([tools/'llvm-extract','--delete','--func='+main,'--func='+greet,'-S','host-original.ll','-o','without-app.ll'])
lines=[];kept=set()
for line in (d/'without-app.ll').read_text().splitlines():
    # Make existing typed String helpers strong enough for external native objects to reference.
    m=re.match(r'^define weak_odr hidden \w+ @([A-Za-z0-9_]+)\(',line)
    if m and m[1] in imports:
        kept.add(m[1]);line=line.replace('define weak_odr hidden ','define hidden ',1)
    lines.append(line)
need(len(kept)==3,'unexpected host ownership closure')
(d/'host-std-entry-only.ll').write_text('\n'.join(lines)+'\n');run([tools/'clang','-target','x86_64-unknown-linux-gnu','-O2','-c','host-std-entry-only.ll','-o','host-std-entry-only.o'])
entries=set(run([tools/'llvm-nm','--defined-only','-j','host-std-entry-only.o']).splitlines())
need(not any(n.startswith('blood$demo_demo.') for n in entries) and 'main' in entries,'LLVM reference app body survived, or entry lost')
need(main in run([tools/'llvm-nm','-u','-j','host-std-entry-only.o']).splitlines(),'host entry lost direct main binding')
raw=pack.read_bytes();at=0
def var():
 global at
 n=0
 for i in range(10):
  need(at<len(raw),'truncated packet');by=raw[at];at+=1;n|=(by&127)<<(7*i)
  if not by&128:
   if (i and not by) or n>=2**64:raise ValueError('noncanonical length')
   return n
 raise ValueError('bad length')
n=var();need(1<=n<=256,'module count');mods=[]
for i in range(n):
 size=var();need(1<=size<=67108864 and at+size<=len(raw),'module extent')
 data=raw[at:at+size];at+=size;p=d/f'actual-darwin-provider-{i}.ll';p.write_bytes(data);mods.append(p)
need(at==len(raw),'trailing helper data')
run([tools/'llvm-link',*mods,'-S','-o',d/'actual-darwin-helpers.ll'])
text=(d/'actual-darwin-helpers.ll').read_text()
def names(lines):
 return {a or b for a,b in re.findall(r'^define\s+[^\n@]*?@(?:"([^"]+)"|([A-Za-z0-9_.$]+))\(',lines,re.M)}
defs=names(text);host=set(run([tools/'llvm-nm','--defined-only','-j',d/'host-std-entry-only.o']).splitlines())
if any(x.startswith('blood$demo_demo.') for x in defs):raise RuntimeError('provider helper text contains an LLVM demo body')
drop='__blood_drop_t_Res_Unit_2e6ed7e464933912204f36ba0990c598'
want={drop}
for it in range(12):
 if not want<=defs:raise RuntimeError('missing actual typed compiler code: '+str(want-defs))
 ex=run([tools/'llvm-extract','--func='+drop,*['--func='+x for x in sorted(want-{drop})],'-S',d/'actual-darwin-helpers.ll','-o','-'])
 if names(ex)!=want:raise RuntimeError('not the exact typed closure requested')
 fixed=[]
 for line in ex.splitlines():
  if line.startswith('define '):line=re.sub(r'^define (?:(?:internal|private|linkonce_odr|weak_odr|hidden|dso_local|available_externally) )*','define hidden ',line,count=1)
  fixed.append(line)
 (d/'actual-extra-glue.ll').write_text('\n'.join(fixed)+'\n')
 run([tools/'clang','-target','x86_64-unknown-linux-gnu','-O2','-c','actual-extra-glue.ll','-o','actual-extra-glue.o'])
 sy=set(run([tools/'llvm-nm','-u','-j','actual-extra-glue.o']).splitlines())
 missing={name for name in sy-host-want if name.startswith('__blood_') and name in defs and re.match(r'__blood_(drop|rehome|retain|dispose)_',name)}
 if not missing:break
 want|=missing
else:raise RuntimeError('typed ownership closure grew unexpectedly')
(d/'actual-extra-symbols.txt').write_text('\n'.join(sorted(want))+'\n')
run(['cc','-std=c11','-O2','-Wall','-Werror','-c',HERE/'guard.c','-o','guard.o'])
link=[tools/'clang','-fuse-ld=lld','-Wl,-z,defs','-Wl,--wrap='+main,'guard.o','host-std-entry-only.o','actual-extra-glue.o']
last=['-ldl','-lm','-lpthread','-o']
run(link+['main.elf.o','greet.elf.o']+last+['hardware-app'])
run(link+['main.elf.o']+last+['missing-greet'],fail=True);run(link+['greet.elf.o']+last+['missing-main'],fail=True)
# Shell provides genuine OS redirection (no fake stdout or errno callback). There is no
# command interpolation: all executable paths are normal positional arguments.
script='set -eu; "$1" 3>ok.guard >ok.stdout 2>ok.stderr; a=0; "$1" 3>bad.guard 1</dev/null 2>bad.stderr || a=$?; "$2" >ref.stdout 2>ref.stderr; b=0; "$2" 1</dev/null 2>ref.error || b=$?; test "$a" = 1; test "$b" = 1; cmp ok.stdout ref.stdout; cmp bad.stderr ref.error; test ! -s ok.stderr; test ! -s ref.stderr'
run(['bash','-c',script,'_',d/'hardware-app',w/'reference-host'])
need((d/'ok.stdout').read_bytes()==b'hello from demo\n' and (d/'ok.guard').read_bytes()==b'0\n' and (d/'bad.guard').read_bytes()==b'1\n','wrong return/output')
need(b'code: 9' in (d/'bad.stderr').read_bytes() and b'<stdout>' in (d/'bad.stderr').read_bytes(),'wrong real errno/source diagnostic')
print('PASS Linux CPU only: both original Darwin machine bodies; no LLVM app definitions, true compiler-emitted provider glue and host I/O. Both 40-byte hidden results and both 32-byte canaries intact, RDI/RAX identity, stdout and EBADF byte-identical. No Darwin execution.')
