#!/usr/bin/env python3
"""Create a disposable stage1 from a freshly patched/staged Blood tree. No external Python libraries."""
import argparse, collections, gzip, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile
from pathlib import Path
def hash_(b):return hashlib.sha256(b).hexdigest()
COMMENTS={"line_comment","doc_comment","block_comment","comment"}
def scan(bin,src):
    if len(src)>16*1024*1024:return None
    try:r=subprocess.run([str(bin)],input=src,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)
    except subprocess.TimeoutExpired:return None
    if r.returncode==1:return None
    if r.returncode!=0:raise RuntimeError("syntax scanner failed: "+str(r.returncode))
    rows=[];last=0
    for line in r.stdout.decode("ascii").splitlines():
        kind,sa,sb=line.split("\t");a,z=int(sa),int(sb)
        if not (last<=a<=z<=len(src)) or not kind:raise ValueError("invalid scanner range")
        rows.append((kind,a,z)); last=z
    return rows
def project(bin,src):
    rows=scan(bin,src)
    if rows is None:return src,[],"parse-refused"
    spans=[];pending_doc=False; surviving=[]
    for kind,a,b in rows:
        if kind=="doc_comment":pending_doc=True; surviving.append((kind,src[a:b]));continue
        if kind in COMMENTS:surviving.append((kind,src[a:b]));continue
        has_doc=pending_doc;pending_doc=False
        if kind!="test_item" or has_doc:surviving.append((kind,src[a:b]));continue
        spans.append((a,b))
    if not spans:return src,[],"unchanged"
    prev=0;parts=[]
    for a,b in spans:
        parts.extend((src[prev:a],b"\n"*src[a:b].count(b"\n")));prev=b
    parts.append(src[prev:]); result=b"".join(parts)
    second=scan(bin,result)
    if second is None or [(k,result[a:b]) for k,a,b in second]!=surviving:return src,[],"post-parse-refused"
    if src.count(b"\n")!=result.count(b"\n"):raise ValueError("source line count changed")
    return result,spans,"projected"
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--scanner',type=Path,required=True)
    ap.add_argument('--source',type=Path,required=True);ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--receipt',type=Path,required=True);args=ap.parse_args()
    src=args.source.resolve(strict=True); scanner=args.scanner.resolve(strict=True)
    dst=args.out.resolve(); receipt=args.receipt.resolve()
    if not all((src/k).is_file() for k in ['package.blood','workspace.blood','compiler/package.blood','std/package.blood']) or (src/'.git').exists():ap.error('source must be an independent upstream bootstrap workspace, not a checkout')
    if dst==src or dst in src.parents or src in dst.parents or dst.exists() or src in receipt.parents or dst in receipt.parents or receipt.exists() or receipt==dst:ap.error('fresh, independent destination and receipt required')
    dst.parent.resolve(strict=True);receipt.parent.resolve(strict=True)
    if not os.access(scanner,os.X_OK):ap.error('scanner not executable')
    # Incomplete copies are not consumable as build inputs.
    tmp=Path(tempfile.mkdtemp(prefix=".native-kit-host-shadow-",dir=dst.parent)); rec_tmp=None
    counts=collections.Counter();rows={}; whole=hashlib.sha256(); projected=hashlib.sha256()
    try:
        for f in sorted(src.rglob('*')):
            rel=f.relative_to(src);to=tmp/rel
            if f.is_symlink():raise ValueError("symlink is not valid in this pinned compiler input: "+str(rel))
            if f.is_dir():to.mkdir();continue
            if not f.is_file():raise ValueError('non-regular stage input: '+str(rel))
            old=f.read_bytes(); before=hash_(old);new=old;after=before
            if rel.parts[0] in ('compiler','std') and rel.name.endswith('_tests.blood'):
                new,spans,status=project(scanner,old);counts[status]+=1
                if spans:
                    after=hash_(new);rows[rel.as_posix()]=[before,after,spans];counts['items']+=len(spans)
            if new is old:shutil.copy2(f,to)
            else:to.write_bytes(new);shutil.copystat(f,to)
            if hash_(to.read_bytes())!=after:raise ValueError("written digest changed")
            tag=rel.as_posix().encode()+b'\0'
            whole.update(tag+bytes.fromhex(before));projected.update(tag+bytes.fromhex(after))
            counts['files']+=1;counts['original_bytes']+=len(old);counts['projected_bytes']+=len(new)
        if not counts['items']:raise ValueError('no test items projected: refusing ineffective fallback')
        report={'schema':1, 'source_tree_sha256':whole.hexdigest(),'stage1_tree_sha256':projected.hexdigest(),'scanner_sha256':hash_(scanner.read_bytes()),'counts':dict(counts),'files':rows}
        data=gzip.compress(json.dumps(report,sort_keys=True,separators=(',',':')).encode(),compresslevel=9,mtime=0)
        with tempfile.NamedTemporaryFile(prefix='.host-seed-receipt-',dir=receipt.parent,delete=False) as rf:
            rec_tmp=Path(rf.name);rf.write(data)
        # A sentinel makes mixing the provisional checkout into the native/test gates detectable.
        (tmp/'.native-kit-host-seed-only').write_text("Temporary reduced Linux host-bootstrap input only. Never run or report tests, package, or native self-build here.\n",encoding='ascii')
        os.rename(tmp,dst);os.rename(rec_tmp,receipt);rec_tmp=None
        print('projected host seed only:',json.dumps(dict(counts),sort_keys=True),'receipt_sha256='+hash_(data),flush=True)
    finally:
        if tmp.exists():shutil.rmtree(tmp)
        if rec_tmp and rec_tmp.exists():rec_tmp.unlink()
if __name__=="__main__":main()
