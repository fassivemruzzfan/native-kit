#!/usr/bin/env python3
"""Optional x86 CPU unit test for an authentic cold-published Blood starter Test.

Requires upstream real Test artifacts (*.cold.o, edges.pack, helpers.pack, test-entry.ll),
original compiler-generated runtime IR (the provider's actual RtInput service module), and LLVM 19.
Runs original x86 objects, NOT the final signed Mach-O program or macOS/dyld. Removes the
process constructor. Runtime arguments which should never be used for this immutable-string
fixture use explicit fail-closed tripwires. The real assertion diagnostics are not stubbed.
Never use this in place of actual execution on Intel macOS 14.8.2.
"""
import argparse, hashlib, json, os, platform, re, subprocess as sp, tempfile
from pathlib import Path


def need(condition, message):
    if not condition: raise ValueError(message)


def h(data): return hashlib.sha256(data).hexdigest()


class Packet:
    def __init__(self, data): self.data, self.at = data, 0
    def num(self):
        for shift in range(0, 64, 7):
            need(self.at < len(self.data), 'short packet')
            b = self.data[self.at]; self.at += 1
            if shift == 0: val = 0
            val |= (b & 127) << shift
            if not b & 128:
                need((not shift or b != 0) and val < 2**64, 'noncanonical length')
                return val
        raise ValueError('overlong packet integer')
    def bytes(self):
        n = self.num()
        need(n <= len(self.data) - self.at,'short packet string')
        start = self.at; self.at += n
        return self.data[start:self.at]
    def end(self): need(self.at == len(self.data),'trailing packet data')


def proof(a, rt, env):
    need(platform.machine().lower() in ('x86_64','amd64'), 'requires an x86_64 CPU')
    def read(path):
        d = path.read_bytes()
        need(len(d)<64*1024*1024,'artifact exceeds test limit')
        return d
    helpers = Packet(read(a/'helpers.pack'))
    picked = {}
    types = dict(enter=r'blood\$entry\.report\$[0-9a-f]{32}',
                 retain=r'__blood_retain_t_Str_[0-9a-f]{32}', drop=r'__blood_drop_t_Str_[0-9a-f]{32}')
    for _ in range(helpers.num()):
        data = helpers.bytes(); src = data.decode()
        for k, pat in types.items():
            matches = re.findall(r'^define [^\n]* @('+pat+r')\(',src,re.M)
            if matches:
                need(len(matches)==1 and k not in picked,'nonunique helper '+k)
                picked[k] = (matches[0],data)
    helpers.end(); need(set(picked)==set(types),'missing selected provider pieces')
    ds, entry = picked['enter']
    need(entry==read(a/'test-entry.ll'), 'packed provider entry differs from cold entry')
    case = re.findall(rb'^  %\w+ = call fastcc i8 @(blood\$demo_demo\.greets\$[0-9a-f]{32})\(\)',entry,re.M)
    need(len(set(case))==1 and b'i64 0, label %bb_1' in entry,'bad original selected case-zero dispatch')
    case = case[0].decode()
    pack = Packet(read(a/'edges.pack')); opts={}; slots={}
    expected = {n for n in (picked['retain'][0],picked['drop'][0],'__blood_dev_check')}
    for _ in range(pack.num()):
        sym,tag=pack.bytes().decode('ascii'),pack.num()
        need(tag in (0,1,2),'bad provider target')
        if tag==0: slots[sym]=pack.num(); continue
        name=pack.bytes().decode('ascii')
        if tag==1 and sym.startswith('_') and sym[1:] in expected:
            need(sym[1:] not in opts and re.fullmatch(r'blood_dev_unit_[0-9a-f]{64}',name),'bad cold alias')
            opts[sym[1:]]=name
    pack.end(); need(set(opts)==expected and set(slots.values())=={0,1}
                   and len(slots)==2 and '_'+case in slots,'wrong published suite')
    src_rt=read(rt)
    need(re.search(rb'^define hidden void @__blood_dev_check\(',src_rt,re.M) is not None
         and b'call void @_exit(i32 1)' in src_rt,'missing actual runtime check')
    d=Path.cwd()
    def run(tool,*args):
        p=sp.run([tool,*map(str,args)],env=env,stdout=sp.PIPE,stderr=sp.PIPE,timeout=60)
        if p.returncode: raise RuntimeError(tool+': '+p.stderr.decode(errors='replace'))
    selected=[]
    for k in picked:
        f=d/(k+'.ll');f.write_bytes(picked[k][1])
        if picked[k][1] not in [x.read_bytes() for x in selected]: selected.append(f)
    # Remove only the full program signal/TLS constructor from this function-scoped CPU test.
    run('llvm-extract','--delete','--glob=llvm.global_ctors',rt,'-o','no-process-init.bc')
    run('opt','--passes=internalize,globaldce','--internalize-public-api-list=__blood_dev_check',
        'no-process-init.bc','-o','check.bc')
    run('llvm-link',*selected,'check.bc','-o','linked.bc')
    run('opt','--passes=internalize,globaldce',
        '--internalize-public-api-list='+','.join([*expected,ds]),'linked.bc','-S','-o','real.ll')
    ir=(d/'real.ll').read_text()
    deep={}
    for k,t in (('clone',r'\{ i64, i64, i64 \}'),('free',r'i8')):
        syms=re.findall(r'^declare .*fastcc '+t+r' @"?(blood\$std\.rt\.str_'+k+r'_val\$[0-9a-f]{32})"?\(',ir,re.M)
        need(len(syms)==1,'unexpected owned string ABI'); deep[k]=syms[0]
    # Map the authentic provider crossing names, rather than replacing either application body.
    for target,name in opts.items():
        ty='void (i64,ptr,i64,i64,i64,i64,i64,ptr)' if target=='__blood_dev_check' else 'void (ptr)'
        ir+='\n@'+name+' = alias '+ty+', ptr @'+target+'\n'
    (d/'mapped.ll').write_text(ir); run('llc','-O=2','-relocation-model=pic','-filetype=obj','mapped.ll','-o','mapped.o')
    abi='target triple = "x86_64-apple-darwin"\ndeclare hidden fastcc i8 @'+ds+'(i64)\ndeclare void @_exit(i32) noreturn\n'
    for n,which in ((0,'zero'),(1,'one')):
        abi+=f'define i32 @cpu_case_{which}() {{\n %v = call fastcc i8 @{ds}(i64 {n})\n %z = zext i8 %v to i32\n ret i32 %z\n}}\n'
    for dec,code in [('void @__blood_trap_bounds_check(ptr %p)',94),
                      ('hidden fastcc {i64,i64,i64} @'+deep['clone']+'(i64 %a,i64 %b,i64 %c)',95),
                      ('hidden fastcc i8 @'+deep['free']+'(i64 %a,i64 %b)',96)]:
        abi+='define '+dec+' cold noreturn { call void @_exit(i32 '+str(code)+') unreachable }\n'
    (d/'host.ll').write_text(abi); run('llc','-filetype=obj','host.ll','-o','host.o')
    original=read(a/'greet.cold.o'); lit=b'hello from demo\n'
    need(original.count(lit)==1,'not the untouched stock greeting')
    changed=original.replace(lit,b'jello from demo\n')
    need(sum(x!=y for x,y in zip(original,changed))==1, 'expected exactly one data byte')
    (d/'changed.o').write_bytes(changed)
    trials=[]
    for name,f,entrypoint,code in [('original',a/'greet.cold.o','zero',0),('changed-literal',d/'changed.o','zero',1),
                                   ('invalid-index-to-tripwire',a/'greet.cold.o','one',94)]:
        p=sp.run(['llvm-jitlink','--entry=_cpu_case_'+entrypoint,str(a/'greets.cold.o'),str(f),'mapped.o','host.o'],
                 env=env,stdout=sp.PIPE,stderr=sp.PIPE,timeout=60)
        diag=p.stderr.decode(errors='replace')
        need(p.returncode==code,(name,p.returncode,diag))
        if name=='changed-literal':
            need('assert failed in demo:demo.greets' in diag and '"jello from demo\n" != "hello from demo\n"' in diag,'wrong real assertion')
        else: need(not p.stdout and not p.stderr,'unexpected diagnostic from clean trial')
        trials.append(dict(case=name,rc=code,stderr=diag))
    return dict(host=platform.system()+' x86_64 CPU; NOT Darwin qualification',
                hidden_test_symbol=case,dispatch=ds,slots=slots,provider_imports=opts,
                source_sha256={x:h(read(a/x)) for x in ['test.macho','greet.cold.o','greets.cold.o','helpers.pack','edges.pack']},
                provider_runtime_ir_sha256=h(src_rt), trials=trials)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('artifacts',type=Path); ap.add_argument('runtime_ir',type=Path)
    ap.add_argument('--llvm-bin',type=Path); args=ap.parse_args()
    artifact,runtime=args.artifacts.resolve(),args.runtime_ir.resolve()
    env=os.environ.copy()
    if args.llvm_bin: env['PATH']=str(args.llvm_bin.resolve())+os.pathsep+env['PATH']
    original=Path.cwd()
    try:
        with tempfile.TemporaryDirectory(prefix='blood-selected-cpu-') as temp:
            os.chdir(temp)
            try: result=proof(artifact,runtime,env)
            finally: os.chdir(original)
        print(json.dumps(result,sort_keys=True,indent=2))
    except (OSError,ValueError,RuntimeError,sp.SubprocessError) as e: raise SystemExit(str(e))
