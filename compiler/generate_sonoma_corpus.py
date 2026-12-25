#!/usr/bin/env python3
"""Maintainer-only: SCANNER from host-projection/build-scanner.sh, patched SOURCE. Print a roster.

Independent AST declaration enumeration; never run this generator from the native qualification gate.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
from sonoma_corpus import SCOPES, WIRING, files_for, names_hash


def roster(src, scanner):
    groups = {}
    for key in SCOPES:
        specs = []; batch = []; names = []
        def finish():
            if not names or len(names) != len(set(names)):
                raise ValueError('empty/ambiguous roster: ' + key)
            specs.append(dict(files=list(batch),tests=len(names),direct_sha256=names_hash(names)))
            batch.clear(); names.clear()
        for path in files_for(src,key):
            data = (src/path).read_bytes(); ns = None; labels = []
            nodes = subprocess.check_output([str(scanner)],input=data).decode('ascii').splitlines()
            for row in nodes:
                kind, start, end = row.split('\t'); text = data[int(start):int(end)].decode('utf8')
                if kind == 'namespace_item':
                    m = re.fullmatch(r'namespace\s+([A-Za-z_][.A-Za-z0-9_]*)\s*;?',text)
                    if not m: raise ValueError('unrecognized namespace: ' + path)
                    ns = m[1]
                elif kind == 'test_item':
                    # This pin uses ordinary quoted titles without Blood-only escapes or skip/target metadata.
                    m = re.match(r'\s*(?:@timeout\(secs: [0-9]+\)\s*)?(?:test|prop)\s+("[^"\\\n]*")',text)
                    if not m or ns is None or '$$' in m[1]: raise ValueError('review test title/attribute: '+path)
                    title = json.loads(m[1]); label = ns+'.'+title
                    if key != 'wiring' or title == WIRING: labels.append(label)
            # No --all-reaching on focused files. Size the independent focused invocations so
            # the packaged compiler doesn't have to plan/link the entire >2,500-test selection at once.
            # Retain upstream's single full ownership invocation with --all-reaching.
            if key != 'ownership' and names and len(names)+len(labels) > 160: finish()
            batch.append(path); names.extend(labels)
        finish(); groups[key]=specs
    return dict(format='native-kit-compiler-corpus-v1',scopes=groups)


if __name__ == '__main__':
    if len(sys.argv) != 3: sys.exit('usage: generate_sonoma_corpus.py PATCHED_BLOOD_SOURCE PINNED_SCANNER')
    print(json.dumps(roster(Path(sys.argv[1]),Path(sys.argv[2]).resolve()),sort_keys=True,indent=2))
