#!/usr/bin/env python3
"""Verify a conventional IR transfer without running it. It is not a macOS execution receipt."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile

AR = "blood-x86_64-ir.tar.gz"
UPSTREAM = "932e591be5ac93db64bb9fdc52c7ca8322485431"

def need(ok, why):
    if not ok: raise ValueError(why)

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def unzip(archive,dest,size,sha):
    need(archive.stat().st_size==size and 0<size<=2*1024**3 and digest(archive)==sha,"original artifact ZIP bytes differ")
    dest.mkdir()
    with zipfile.ZipFile(archive) as z:
        files=[i for i in z.infolist() if not i.is_dir()]
        need(len(files)==2 and {i.filename for i in files}=={AR,"SHA256SUMS.txt"},"unexpected or duplicate ZIP member")
        for i in files:
            limit=4096 if i.filename=="SHA256SUMS.txt" else 2*1024**3
            need(0<i.file_size<=limit and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG),"unexpected ZIP member type/size")
            with z.open(i) as src,(dest/i.filename).open("xb") as out: shutil.copyfileobj(src,out)

def contents(arc):
    limits={"ir/COMPILER-SOURCE.json":256*1024,"ir/UPSTREAM_REV":128,"ir/MANIFEST.txt":8*1024**2}
    found={}; names=set(); shards=set(); total=0
    with tarfile.open(arc,"r|gz") as t:
        for m in t:
            p=PurePosixPath(m.name); total+=m.size
            need(p.parts and p.parts[0]=="ir" and ".." not in p.parts and str(p)==m.name and
                 m.name not in names and (m.isdir() or m.isreg()),"unsafe or duplicate IR member")
            names.add(m.name)
            need(len(names)<=20000 and total<=16*1024**3,"unexpected IR archive limits")
            if m.name in limits:
                need(m.isreg() and 0<m.size<=limits[m.name],"invalid receipt or manifest size/type")
                found[m.name]=t.extractfile(m).read()
            if len(p.parts)==2 and m.isreg() and re.fullmatch(r"[0-9]{4}-[^/\s]+\.ll",p.name):
                need(m.size>0,"empty shard"); shards.add(p.name)
            if m.name=="ir/bootstrap.sh":
                need(m.isreg() and m.size>0,"missing standalone bootstrap script")
    need(set(found)==set(limits) and "ir/bootstrap.sh" in names,"incomplete IR archive")
    need(found["ir/UPSTREAM_REV"]==(UPSTREAM+"\n").encode(),"incorrect upstream revision")
    manifest=found["ir/MANIFEST.txt"].decode("utf-8").splitlines()
    need([l for l in manifest if l.startswith("target: ")]==["target: x86_64-apple-darwin"],"wrong target")
    flags=[l.split() for l in manifest if l.startswith("cflags: ")]
    need(len(flags)==1 and any(re.fullmatch(r"--target=x86_64-apple-macosx14\.0(?:\.0)?",f) for f in flags[0]),"wrong deployment")
    declared=[l.split()[0] for l in manifest if re.match(r"^[0-9]{4}-[^\s/]+\.ll [0-9]+(?: |$)",l)]
    need(bool(shards) and len(declared)==len(shards) and set(declared)==shards,"shard listing mismatch")
    return found["ir/COMPILER-SOURCE.json"],len(shards)

def inspect(transfer,kit,src,out,expected,origin):
    need(re.fullmatch(r"[0-9a-f]{40}",expected),"invalid fork source commit")
    def git(repo,*args):
        return subprocess.check_output(["git","-C",str(repo),*args],text=True).strip()
    need(git(kit,"rev-parse","HEAD")==expected and git(src,"rev-parse","HEAD")==UPSTREAM,"checkout mismatch")
    subprocess.run(["git","-C",str(src),"diff","--quiet"],check=True)
    tree=git(src,"write-tree")
    arc=transfer/AR; sums=transfer/"SHA256SUMS.txt"
    need({i.name for i in transfer.iterdir()}=={AR,"SHA256SUMS.txt"} and not arc.is_symlink() and
         arc.is_file() and not sums.is_symlink() and sums.is_file() and sums.stat().st_size<=4096,"unexpected transfer files")
    sha=digest(arc)
    need(sums.read_bytes()==(sha+"  "+AR+"\n").encode(),"inner transfer SHA256SUMS mismatch")
    receipt,shards=contents(arc)
    out.mkdir()
    p=out/"COMPILER-SOURCE.json"; p.write_bytes(receipt)
    subprocess.run([sys.executable,"-B",str(kit/"compiler/source-receipt.py"),"verify",
                    "--patches",str(kit/"compiler/patches"),"--upstream",UPSTREAM,"--tree",tree,str(p)],check=True)
    data={"format":"native-kit-sonoma-1482-linux-transfer-v1","scope":"Linux x86_64 IR only; no macOS runtime qualification",
          "fork_commit":expected,"upstream_commit":UPSTREAM,"patched_git_tree":tree,"patch_count":len(json.loads(receipt)["patches"]),
          "shards":shards,"target":"x86_64-apple-darwin","deployment":"14.0","source_receipt_sha256":digest(p),
          "transfer_sha256":sha,"original_run":origin}
    (out/"SONOMA-TRANSFER.json").write_text(json.dumps(data,sort_keys=True,indent=2)+"\n")
    print(json.dumps(data,sort_keys=True))

if __name__=="__main__":
    try:
        if len(sys.argv)==6 and sys.argv[1]=="unzip":
            unzip(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]),sys.argv[5])
        elif len(sys.argv)==8 and sys.argv[1]=="inspect":
            inspect(*(Path(s).resolve() for s in sys.argv[2:6]),sys.argv[6],int(sys.argv[7]))
        else: sys.exit("usage: verify.py unzip ZIP DEST SIZE SHA | inspect TRANSFER KIT UPSTREAM RECEIPTS FORK_SHA ORIGINAL_RUN")
    except (ValueError,OSError,tarfile.TarError,zipfile.BadZipFile,subprocess.CalledProcessError) as e: sys.exit(str(e))
