#!/usr/bin/env python3
"""Audit signed editable bodies and the exact symbols of every object relocation.
Specific to the pinned unmodified starter; never loads an image or executes arbitrary bytes.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct


class Refused(ValueError): pass


def need(test, why):
    if not test: raise Refused(why)


def span(d, off, n):
    need(0 <= off <= len(d) and 0 <= n <= len(d)-off,'invalid span')
    return d[off:off+n]


def nums(fmt,d,o): return struct.unpack(fmt,span(d,o,struct.calcsize(fmt)))


def cname(d):
    p=d.find(b'\0');need(p>=0,'unterminated name');return d[:p].decode('ascii')


def cd_pages(data, sig):
    off,n=sig; raw=span(data,off,n); magic,size,count=nums('>3I',raw,0)
    need(magic==0xfade0cc0 and 12+8*count<=size<=len(raw),'bad signature bundle')
    cds=[v for k,v in [nums('>2I',raw,12+8*i) for i in range(count)] if k==0]
    need(len(cds)==1,'no unique primary CodeDirectory');at=cds[0]
    magic,sz,ver,flags,hashes,ident,special,slots,limit,hs,ht,_,bits=nums('>9I4B',raw,at)
    cd=span(raw,at,sz)
    need(magic==0xfade0c02 and flags&2 and limit==off and (hs,ht,bits)==(32,2,12)
         and slots==(limit+4095)//4096 and 0<ident<hashes and sz>=hashes+32*slots,'bad unsigned/signed extent')
    for i in range(slots):
        need(span(cd,hashes+32*i,32)==sha256(data[4096*i:min(4096*i+4096,limit)]).digest(),'CodeDirectory page mismatch')
    return slots


class Mach:
    def __init__(self,d,typ):
        self.d=d;magic,cpu,sub,k,n,sz,flags,_=nums('<8I',d,0)
        need((magic,cpu,sub&0x00ffffff,k)==(0xfeedfacf,0x01000007,3,typ),'wrong Mach-O identity')
        if typ==2:need(flags&0x200085==0x200085,'not a strict PIE')
        if typ==6:need(flags&0x180==0x80,'not two-level dylib')
        p=32;end=32+sz;span(d,p,sz);self.sec={};self.segs={};self.sym={};self.syms=[];tab=None;cs=None; self.fix=None; self.deps=[]; self.deployment=None
        for _ in range(n):
            cmd,sz=nums('<2I',d,p);need(8<=sz<=end-p and sz%8==0,'malformed load command')
            block=span(d,p,sz)
            if cmd==0x19:
                need(len(block)>=72,'bad segment extent'); sn=cname(block[8:24]);v,vm,fo,fs=nums('<4Q',block,24);cnt,=nums('<I',block,64)
                self.segs[sn]=(v,vm,fo,fs);need(72+80*cnt==sz,'bad sections')
                for i in range(cnt):
                    q=72+80*i;nm=cname(block[q:q+16]);seg=cname(block[q+16:q+32]); a,ln,so,al,ro,nr=nums('<QQIIII',block,q+32)
                    key=nm if nm not in self.sec else seg+','+nm
                    need(key not in self.sec,'duplicate named section');self.sec[key]=(len(self.sec)+1,a,ln,so,al,ro,nr,seg)
            elif cmd==2:
                need(tab is None and sz==24,'duplicate symbol table');tab=nums('<4I',block,8)
            elif cmd==0x80000034:self.fix=nums('<2I',block,8)
            elif cmd==0x1d:cs=nums('<2I',block,8)
            elif cmd==0x32:self.deployment=nums('<II',block,8)
            elif cmd==0xc:
                o,=nums('<I',block,8);self.deps.append(cname(block[o:]))
            p+=sz
        need(p==end and tab is not None,'missing load commands');so,n,ss,nn=tab;strings=span(d,ss,nn);span(d,so,n*16)
        for i in range(n):
            k,t,s,desc,val=nums('<IBBHQ',d,so+16*i);name=cname(strings[k:]);row=(name,t,s,val);self.syms.append(row)
            if name:self.sym.setdefault(name,[]).append(row)
        self.pages=0
        if typ!=1:
            need(self.deployment==(1,14<<16) and cs is not None,'unsigned or wrong target floor');self.pages=cd_pages(d,cs)
    def file(self,s,va,n):
        _,base,l,off,_,_,_,_=self.sec[s];need(base<=va and n<=base+l-va,'target outside '+s);return off+va-base
    def one(self,n):
        rows=self.sym.get(n,());need(len(rows)==1,'missing/duplicate '+n);return rows[0]
    def text(self,s):
        q=self.sec[s];return span(self.d,q[3],q[2])
    def target(self,va):
        need(self.fix is not None,'missing dyld chained fixups');f=span(self.d,*self.fix);v,so,im,ns,n,k,p=nums('<7I',f,0)
        need((v,k,p)==(0,1,0),'unexpected chained imports'); cell=self.file('__got',va,8);word,=nums('<Q',self.d,cell);i=word&0xffffff
        need(va%8==0 and word>>63==1 and i<n and not (word>>24)&0x7ffffff,'invalid pointer bind')
        raw,=nums('<I',f,im+4*i);ord_=raw&255;need(1<=ord_<=len(self.deps) and not(raw&256),'invalid library ordinal')
        return self.deps[ord_-1],cname(f[ns+(raw>>9):])
    def ref(self,va):
        word,=nums('<Q',self.d,self.file('__blood_refs',va,8));need(not word>>63 and not(word>>36)&0x7fff,'unexpected local pointer rebase')
        return self.segs['__TEXT'][0]+(word&((1<<36)-1))


def units(image,provider,objs):
    a,p=Mach(image,2),Mach(provider,6)
    out={};controls=[]
    for label,d in objs.items():
        o=Mach(d,1); names=[r[0] for r in o.syms if r[1]==0xf and re.fullmatch(r'_blood\$demo_demo\.'+label+r'\$[0-9a-f]{32}',r[0])]
        need(len(names)==1,'wrong source definition');name=names[0];_,kind,s,body=a.one(name)
        need((kind,s)==(0x0e,a.sec['__text'][0]),'provider-only or wrong-section body')
        text=o.text('__text');lit=o.text('__const');base=a.file('__text',body,len(text));actual=bytearray(span(a.d,base,len(text)))
        pool=(len(text)+15)&~15
        if lit:need(span(a.d,a.file('__text',body+pool,len(lit)),len(lit))==lit,'literal pool differs from original')
        q=o.sec['__text'];rels=[];seen=set()
        for i in range(q[6]):
            at,raw=nums('<iI',d,q[5]+8*i);sym=raw&0xffffff; bits=raw>>24;need(bits in (0x1d,0x4d) and sym<len(o.syms),'unexpected Intel relocation type')
            need(0<=at<=len(text)-4 and not set(range(at,at+4))&seen,'overlap or out-of-bounds relocation');seen.update(range(at,at+4))
            need(text[at:at+4]==bytes(4),'noncanonical object addend');delta,=nums('<i',actual,at);dest=body+at+4+delta;actual[at:at+4]=bytes(4)
            sym,kind,section,v=o.syms[sym]
            if bits==0x1d:
                objlit=o.sec['__const'];need(kind==0xe and section==objlit[0] and v>=objlit[1] and dest==body+pool+v-objlit[1],'incorrect local literal destination')
            elif sym.startswith('_blood$demo_demo.'):
                need(kind==1 and a.ref(dest)==a.one(sym+'.entry')[3],'incorrect internal app GOT destination')
            elif sym=='_memcmp':
                need(kind==1 and a.target(dest)==('/usr/lib/libSystem.B.dylib',sym),'wrong libSystem comparator')
            else:
                need(kind==1 and a.target(dest)==('@rpath/libblood_rt_dev.dylib',sym),'incorrect bound runtime name or ordinal')
                defs=[r for r in p.sym.get(sym,[]) if r[1]&15==15 and r[2]==p.sec['__text'][0]];need(len(defs)==1,'crossing absent from actual provider')
            rels.append((at,sym));controls.append(base+at)
        need(bytes(actual)==text,'signed instruction bytes differ from real compiler object')
        controls.append(base);out[label]=dict(code_bytes=len(text),literal_bytes=len(lit),relocations=rels)
    return dict(bodies=out,image_signed_pages=a.pages,provider_signed_pages=p.pages),controls


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('artifacts',type=Path);ap.add_argument('--test',action='store_true');ap.add_argument('--controls',action='store_true');a=ap.parse_args()
    root=a.artifacts.resolve();provider=Path((root/'provider.path').read_text()).resolve();need(root in provider.parents,'provider outside its artifact tree')
    image=(root/('test.macho' if a.test else 'app.macho')).read_bytes();pr=(provider/'libblood_rt_dev.dylib').read_bytes()
    objects={n:(root/(n+'.cold.o')).read_bytes() for n in (('greet','greets') if a.test else ('greet','main'))}
    info,controls=units(image,pr,objects)
    if a.controls:
        damaged=bytearray(image);damaged[controls[-1]]^=1
        try:units(damaged,pr,objects)
        except Refused as e:need('CodeDirectory page mismatch' in str(e),'wrong signature refusal')
        else:raise Refused('changed signed code accepted')
        # Change original compiler byte, not the image or its signature.
        n=next(iter(objects));b=bytearray(objects[n]);tmp=Mach(b,1);b[tmp.sec['__text'][3]]^=1
        try:units(image,pr,{**objects,n:bytes(b)})
        except Refused as e:need('instruction bytes' in str(e),'wrong object-byte refusal')
        else:raise Refused('different source object accepted')
        info['refused']=['changed signed code','incorrect compiler object body']
    print(json.dumps(info,sort_keys=True))
if __name__=='__main__':main()
