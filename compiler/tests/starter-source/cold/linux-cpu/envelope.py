"""Specific test-only ELF envelopes for just the two recognized upstream starter objects.
Machine text, rodata and all actual relocation fields are read, not re-derived.
The target under test produced Mach-O. These two extra objects test CPU calling conventions
against genuine host std; they are not products, installers, nor evidence of Apple execution.
"""
import hashlib, struct, re, sys
from pathlib import Path
if not __debug__: raise SystemExit('this checked-object parser requires Python without -O')
if len(sys.argv)!=3: raise SystemExit('usage: envelope.py source-object-directory private-cpu-directory')
original=Path(sys.argv[1]);out=Path(sys.argv[2]);h={'greet':'93f8235a063fdcde7cb7a95af2a9e49d7cf72f59fb61d6288737cfd77b31e5cf','main':'f839ea556340eb62729534afa1a6c4fdd5cf400d8781296f92c5c35bf232c730'}
for k,digest in h.items():
 b=(original/(k+'.o')).read_bytes()
 assert hashlib.sha256(b).hexdigest()==digest
 U=lambda fmt,off:struct.unpack_from('<'+fmt,b,off)
 magic,cpu,sub,typ,nc,sz,flags,pad=U('8I',0);assert (magic,cpu,sub,typ)==(0xfeedfacf,0x1000007,3,1)
 sec=[];st=None;at=32
 for i in range(nc):
  cmd,sz=U('2I',at)
  if cmd==0x19:
   ns=U('I',at+64)[0]
   for j in range(ns):
    off=at+72+80*j
    nm=b[off:off+16].split(b'\0')[0]
    vm,ln,fo,al,ro,n=U('QQIIII',off+32)
    assert nm in (b'__text',b'__const') and fo+ln<=len(b) and al<=5
    sec.append((nm,vm,b[fo:fo+ln],al,ro,n))
  if cmd==2:st=U('4I',at+8)
  at+=sz
 assert st and len(sec)==2
 so,ns,ss,nst=st;syms=[];asmlines=[];imports=set();total=0
 for j in range(ns):
  index,ty,sct,desc,val=U('IBBHQ',so+16*j);name=b[ss+index:b.index(0,ss+index,ss+nst)].decode()
  assert re.fullmatch(r'[a-zA-Z0-9_$\.]+',name)
  if ty==0x0e:
   assert name=='x64data0' and sct==2
   alias='.L_'+k+'_'+str(j)
  else:
   assert ty in (0x0f,1) and name.startswith('_')
   alias='"'+name[1:]+'"'
   if ty==1:
    assert sct==0; asmlines.append('.extern '+alias);imports.add(name[1:])
   else:
    assert name.startswith('_blood$demo_demo.'+k+'$') and sct==1 and val==0
    asmlines.extend(['.globl '+alias,'.type '+alias+',@function'])
  syms.append((alias,ty,sct,val))
 for j,(nm,vm,contents,al,ro,nr) in enumerate(sec,1):
  raw=out/(k+('.text.raw' if j==1 else '.ro.raw'));raw.write_bytes(contents)
  asm='.Lsec_'+k+str(j);asmlines.extend(['.text' if j==1 else '.section .rodata,"a",@progbits','.p2align '+str(al),asm+':'])
  for a,ty,sct,v in syms:
   if sct==j:
    assert vm<=v<=vm+len(contents)
    asmlines.append('.set '+a+','+asm+'+'+str(v-vm))
    if ty==0x0f:asmlines.append('.size '+a+','+str(len(contents)))
  if contents:asmlines.append('.incbin "'+raw.name+'"')
  for z in range(nr):
   off,r=U('iI',ro+z*8);oid=r&0xffffff;pc=(r>>24)&1;wid=(r>>25)&3;ext=(r>>27)&1;rt=r>>28
   assert j==1 and 0<=off<=len(contents)-4 and contents[off:off+4]==b'\0'*4 and pc and wid==2 and ext and rt in (1,4)
   role={1:'R_X86_64_PC32',4:'R_X86_64_GOTPCREL'}[rt]
   asmlines.append(f'.reloc {asm}+{off},{role},{syms[oid][0]}-4')
   total+=1
 assert total==({'greet':2,'main':6}[k]);asmlines.append('.section .note.GNU-stack,"",@progbits')
 (out/(k+'.S')).write_text('\n'.join(asmlines)+'\n');(out/(k+'.imports')).write_text('\n'.join(sorted(imports))+'\n')
