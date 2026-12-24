#!/usr/bin/env python3
"""Refuse a reduced or changed source tree at the native, selfhost, cross-IR and release gates."""
import gzip, hashlib, json, pathlib, sys
if len(sys.argv)!=3:raise SystemExit("usage: verify-full.py ORIGINAL_STAGED_TREE HOST_RECEIPT.json.gz")
root=pathlib.Path(sys.argv[1]).resolve(strict=True)
if (root/'.native-kit-host-seed-only').exists():raise SystemExit('REFUSED: this is a disposable host seed workspace')
with gzip.open(sys.argv[2],'rb') as blob:
    data=blob.read(16*1024*1024+1)
if len(data)>16*1024*1024:raise SystemExit('receipt is too large')
row=json.loads(data)
if row.get('schema')!=1 or not isinstance(row.get('files'),dict):raise SystemExit('unknown receipt')
h=hashlib.sha256();n=0
for f in sorted(root.rglob('*')):
    if f.is_symlink():raise SystemExit('symlink in compiler source')
    if f.is_dir():continue
    if not f.is_file():raise SystemExit('non-regular compiler source')
    h.update(f.relative_to(root).as_posix().encode()+b'\0'+hashlib.sha256(f.read_bytes()).digest());n+=1
if n!=row['counts']['files'] or h.hexdigest()!=row['source_tree_sha256']:raise SystemExit('REFUSED: not the exact original pre-projection staged tree')
print(f'Full original stage verified: {n} files, SHA-256 {h.hexdigest()}')
