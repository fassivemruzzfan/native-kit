"""Load the compiler's actual Mach-O instruction bytes in an ELF ABI harness.
This is not dyld or macOS. Only optional OS calls in the parking module are simulated;
the compiled ownership routines, direct statements, all three park helpers and buffer
data definition are the production compiler's actual emitted code."""
import os, platform, struct, subprocess, tempfile
from pathlib import Path
def convert(inp,dest):
 data=inp.read_bytes()
 def get(fmt,a):return struct.unpack_from('<'+fmt,data,a)
 assert get('IiiI',0)[1:]==(0x1000007,3,1)
 n,=get('I',16);off=32;sections={}
 for _ in range(n):
  cmd,size=get('II',off)
  if cmd==25:
   for i in range(get('I',off+64)[0]):
    b=off+72+80*i;sect=data[b:b+16].rstrip(b'\0').decode()
    sections[i+1]=(sect,*get('QQIIII',b+32))
  if cmd==2:symoff,nsyms,stroff,_=get('IIII',off+8)
  off+=size
 syms={}
 for n in range(nsyms):
  idx,ty,sec,_,val=get('IBBHQ',symoff+n*16);name=data[stroff+idx:data.index(b'\0',stroff+idx)].decode()
  key=name[1:] if ty&1 and name.startswith('_') else '.L'+dest.stem+'_'+str(n)
  syms[n]=(key,ty,sec,val)
 lines=[]
 for si,(name,addr,length,offset,alignment,rptr,count) in sections.items():
  if not length:continue
  assert name in ('__text','__const')
  lines+=['.text' if name=='__text' else '.section .rodata','.p2align '+str(alignment)]
  rels={}
  for j in range(count):
   i,b=get('II',rptr+8*j);assert b>>27&1
   rels[i]=(syms[b&0xffffff][0],b>>28,1<<(b>>25&3))
  labels={}
  for sym,ty,sec,val in syms.values():
   if sec==si:labels.setdefault(val-addr,[]).append((sym,ty))
  i=0
  while i<length:
   for sym,ty in labels.get(i,[]):
    if ty&1:lines.append('.globl '+sym)
    lines.append(sym+':')
   if i in rels:
    sym,typ,l=rels[i]; a=int.from_bytes(data[offset+i:offset+i+l],'little',signed=True)
    if typ==0:assert l==8; lines.append(f'.quad {sym}+({a})')
    elif typ in (1,2):assert l==4;lines.append(f'.long {sym} - . - 4 + ({a})')
    else: assert typ==4 and l==4; lines.append(f'.long {sym}@GOTPCREL - 4 + ({a})')
    i+=l
   else:lines.append('.byte '+str(data[offset+i]));i+=1
 lines+=['.section .note.GNU-stack,"",@progbits'];dest.write_text('\n'.join(lines)+'\n')


def verify_linux_cpu(ev, cc, env):
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
        raise RuntimeError('Linux x86-64 is required for --linux-cpu-control')
    with tempfile.TemporaryDirectory(prefix='blood-program-cpu-') as tmp:
        w = Path(tmp)
        def run(cmd): subprocess.run(list(map(str,cmd)),check=True,cwd=w,env=env,timeout=60)
        for name in ('e_empty','e_park','e_retain','e_drop'):convert(ev/(name+'.o'), w/(name+'.s'))
        actual=(ev/'provider-1.ll').read_text().splitlines(); sentinel=next(l for l in actual if l.startswith('@__blood_buf_empty = hidden '))
        (w/'sentinel.ll').write_text(sentinel+'\n')
        for path in [ev/'typed.ll',ev/'provider-0.ll',w/'sentinel.ll']:run([cc,'-Wno-override-module','-O2','-c',path,'-o',w/(path.stem+'.o')])
        (w/'main.c').write_text('''
        #include <stdint.h>
        #include <stdio.h>
        #include <stdlib.h>
        #include <string.h>
        typedef uint64_t U;
        extern U e_retain(U),e_drop(U),e_park(U),e_empty(void);
        extern unsigned char __blood_buf_empty[];
        static unsigned target, nerr,nsleep,ncall, expect_arg, mode;
        static int hit_wait(volatile unsigned *p, unsigned long long exp, unsigned long sz, unsigned flags){ if(p!=&target || exp!=3 || sz!=4 || flags) abort(); ++ncall;return mode==2?-1:0; }
        static int hit_wake(volatile unsigned *p,unsigned long sz,unsigned flags){if(p!=&target || sz!=4 || flags)abort(); ++ncall;return 0;}
        long long __wrap_dlsym(long long handle,const char *n){if(handle!=-2) abort(); if(!mode)return 0; if(!strcmp(n,"os_sync_wait_on_address"))return (intptr_t)hit_wait; if(!strcmp(n,"os_sync_wake_by_address_any")||!strcmp(n,"os_sync_wake_by_address_all"))return (intptr_t)hit_wake;abort();}
        long long __wrap_dlerror(void){++nerr;return 0;}
        int __wrap_usleep(unsigned us){if(us!=1000)abort();++nsleep;return 0;}
        int main(void){
         if((void*)e_empty()!=__blood_buf_empty || (e_empty()&63)) return 1;
         U *rc=malloc(16);*rc=1;void *handle=rc;
         if(e_retain((U)&handle) || *rc!=2 || e_drop((U)&handle) || *rc!=1 || e_drop((U)&handle))return 2;
         target=2;mode=0;if(e_park((U)&target) || nerr!=3 || nsleep!=0 || ncall)return 3;
         target=3;if(e_park((U)&target)|| nerr!=6 || nsleep!=1 || ncall)return 4;
         mode=1;if(e_park((U)&target)||ncall!=3||nsleep!=1||nerr!=6)return 5;
         mode=2;if(e_park((U)&target)||ncall!=6||nsleep!=2||nerr!=6)return 6;
         puts("PASS: actual emitted x86 native statements, type-derived Shared<u64> RC 1->2->1->free, aligned empty-buffer identity, Darwin parking available/absent/error controls. Linux ABI harness; not Darwin.");
         return 0;
        }
        ''')
        run([cc,'-O2','main.c',*sorted(w.glob('*.s')),'typed.o','provider-0.o','sentinel.o','-Wl,--wrap=dlsym,--wrap=dlerror,--wrap=usleep','-o','control'])
        run([w/'control'])
