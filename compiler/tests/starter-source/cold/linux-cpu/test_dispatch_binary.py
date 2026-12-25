#!/usr/bin/env python3
"""Pinned x86 code-generation probe: check case-zero routing across the real image/dylib.
No image execution or signing operation; always run native OS acceptance separately. The
byte gates cover this build's optimized code shape, not an exhaustively general x86 decoder.
"""
import argparse, hashlib, json, re, struct, sys
from pathlib import Path


def req(v, reason):
    if not v: raise ValueError(reason)


def u32(buf,i): return struct.unpack_from('<I',buf,i)[0]
def i32(buf,i): return struct.unpack_from('<i',buf,i)[0]


class Mach:
    def __init__(self,d,kind):
        self.data=d
        m,c,t,k,n,nb,*_=struct.unpack_from('<8I',d)
        req((m,c,t,k)==(0xfeedfacf,0x01000007,3,kind) and nb<=len(d)-32,'bad Intel Mach-O header')
        p,end=32,32+nb; sections=[]; st=None
        for _ in range(n):
            req(p+8<=end,'short load command'); c,size=struct.unpack_from('<II',d,p)
            req(size>=8 and size%8==0 and size<=end-p,'bad command extent')
            if c==0x19:
                req(size>=72,'short segment'); ns=u32(d,p+64)
                req(72+80*ns==size,'bad section count')
                for j in range(ns):
                    a=p+72+80*j
                    fields=tuple(d[a+i:a+i+16].split(b'\0',1)[0] for i in (0,16))
                    secva,slen,fo=struct.unpack_from('<QQI',d,a+32)
                    sections.append((*fields,secva,slen,fo))
            if c==2:
                req(size==24 and st is None,'bad LC_SYMTAB')
                st=struct.unpack_from('<IIII',d,p+8)
            p+=size
        req(p==end and st is not None,'missing load commands or symbols')
        so,sn,ss,sl=st
        req(so+16*sn<=len(d) and ss+sl<=len(d),'symbols outside file')
        self.table={}
        for j in range(sn):
            idx,ty,si,_,va=struct.unpack_from('<IBBHQ',d,so+16*j)
            if (ty&0xe0) or (ty&0xe)!=0xe or not 0<si<=len(sections): continue
            req(idx<sl,'bad string index');z=d.find(b'\0',ss+idx,ss+sl)
            req(z!=-1,'unterminated symbol')
            name=d[ss+idx:z].decode(errors='strict')
            s=sections[si-1]
            self.table.setdefault(name,[]).append((va,s))
    def named(self,name,n=0,code=True):
        sy=self.table.get(name,[])
        req(len(sy)==1,'not a unique defined symbol '+name)
        va,(sect,seg,base,size,start)=sy[0]
        if not code: return va
        off=va-base; req((seg,sect)==(b'__TEXT',b'__text') and 0<=off<=size-n and start+off+n<=len(self.data),'not in code: '+name)
        return va,start+off
    def match(self,pattern):
        a=[n for n in self.table if re.fullmatch(pattern,n)]
        req(len(a)==1,'not unique: '+pattern); return a[0]


def inspect(im,pr):
    exe,prov=Mach(im,2),Mach(pr,6)
    cs=prov.match(r'_blood\$demo_demo\.greets\$[0-9a-f]{32}')
    gs=prov.match(r'_blood\$demo_demo\.greet\$[0-9a-f]{32}')
    ds=prov.match(r'_blood\$entry\.report\$[0-9a-f]{32}')
    dv,df=prov.named(ds,30);cv,cf=prov.named(cs,17); bh=prov.named('___blood_dev_entries',code=False)
    gv=prov.named(gs,17)[0]; trap=prov.named('___blood_trap_bounds_check',2)[0]
    rv,rf=prov.named('_blood_dev_run',19); pm=prov.named('_main',2)[0]
    mv,mf=exe.named('_main',19); sc=exe.named(cs+'.entry',16)[0];sg=exe.named(gs+'.entry',16)[0]
    # The toolchain's stock direct-publish wrapper passes the image's entry-table pointer in r8.
    req(im[mf:mf+3]==b'\x48\x8d\x0d' and im[mf+7:mf+10]==b'\x4c\x8d\x05' and im[mf+14]==0xe9,'executable entry setup changed')
    base=mv+14+i32(im,mf+10)
    req(base==sg,'image did not pass slot zero base')
    req(pr[rf:rf+3]==b'\x48\x89\x0d' and pr[rf+7:rf+10]==b'\x4c\x89\x05'
        and rv+14+i32(pr,rf+10)==bh and pr[rf+14]==0xe9 and rv+19+i32(pr,rf+15)==pm,
        'provider did not install the image entry base before starting its own main')
    # Stock generated dispatch: zero -> direct case veneer; all other values -> real bounds trap.
    req(pr[df:df+8]==bytes.fromhex('554889e54885ff75') and pr[df+9]==0xe8,'no compiler case-zero selector')
    bad=df+9+struct.unpack_from('<b',pr,df+8)[0]
    req(bad==df+18 and pr[df+14:df+18]==bytes.fromhex('31c05dc3'),'bad case branches or success return')
    req(dv+14+i32(pr,df+10)==cv,'case zero not routed to original case veneer')
    req(pr[bad:bad+3]==b'\x48\x8d\x3d' and pr[bad+7]==0xe8 and dv+(bad-df)+12+i32(pr,bad+8)==trap,
        'invalid case did not call the real bounds trap')
    req(pr[cf:cf+3]==bytes.fromhex('4c8b1d') and cv+7+i32(pr,cf+3)==bh and pr[cf+7:cf+10]==bytes.fromhex('4d8d9b')
        and pr[cf+14:cf+17]==bytes.fromhex('41ffe3'),'wrong selected provider veneer')
    ent_offset=i32(pr,cf+10)
    req(ent_offset>0 and ent_offset%16==0 and base+ent_offset==sc,'provider routes to a different application slot')
    return (dict(canonical_dispatch=ds,dispatch_va=dv,case=cs,test_veneer_va=cv,entry_base=base,
                 entry_global=bh,slot=ent_offset//16,slot_va=sc,provider_main_va=pm,real_invalid_case_trap_va=trap),
            dict(df=df,cf=cf,rf=rf,mf=mf,cv=cv,gv=gv,dv=dv,bad=bad))


def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('image',type=Path)
    ap.add_argument('provider',type=Path); ap.add_argument('--controls',action='store_true')
    a=ap.parse_args(); im=a.image.read_bytes();pr=a.provider.read_bytes()
    r,t=inspect(im,pr); rejected=[]
    if a.controls:
        for name,part,off,val in (
          ('case condition inverted',1,t['df']+7,b'\x74'),
          ('case calls genuine wrong helper',1,t['df']+10,struct.pack('<i',t['gv']-(t['dv']+14))),
          ('unknown case returns',1,t['bad']+7,b'\xc3'),
          ('veneer loads wrong globals',1,t['cf']+3,b'\0'*4),
          ('veneer points to other valid slot',1,t['cf']+10,b'\0'*4),
          ('provider publishes wrong table',1,t['rf']+10,b'\0'*4),
          ('image passes wrong entry base',0,t['mf']+10,b'\0'*4)):
            v=bytearray((im,pr)[part]); v[off:off+len(val)]=val
            try: inspect(im,bytes(v)) if part else inspect(bytes(v),pr)
            except (struct.error,UnicodeError,ValueError): rejected.append(name)
            else: raise ValueError('permitted control: '+name)
    print(json.dumps(dict(report=r,rejected=rejected,sha256_image=hashlib.sha256(im).hexdigest(),
                          sha256_provider=hashlib.sha256(pr).hexdigest(),scope='cross-binary structural proof only'),indent=2))
if __name__=='__main__':
    try: main()
    except (ValueError,OSError,struct.error) as e: sys.exit(str(e))
