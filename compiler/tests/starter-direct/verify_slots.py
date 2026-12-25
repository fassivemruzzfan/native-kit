#!/usr/bin/env python3
"""Certify the *named app bodies* in the signed --dev image, not merely any two std bodies.

Caller separately runs codesign, dyld, the executable output and the K2 mutation gates.
With --controls, exercise failures on copies only; never change the accepted executable.
"""
import argparse
import json
from pathlib import Path
import re
import struct


MEMBERS = {'program': ('main', 'greet'), 'test': ('greets', 'greet')}
APP = re.compile(rb'_blood\$demo_demo\.(main|greets|greet)\$[0-9a-f]{32}(\.entry)?\Z')
DISPATCH = bytes.fromhex('4d031b41ffe30f0b')
LEA, NOP = bytes.fromhex('4c8d1d'), bytes.fromhex('0f1f4000')


class Refusal(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Refusal(reason)


def table(data, at, count, stride):
    require(0 <= at <= len(data) and 0 <= count <= (len(data) - at) // stride,
            'out-of-bounds Mach-O table')


def rows(data, product):
    names = MEMBERS[product]
    require(len(data) >= 32, 'truncated Mach-O header')
    magic, cpu, subtype, kind, commands, used, flags, _ = struct.unpack_from('<8I', data)
    require((magic, cpu, subtype, kind) == (0xfeedfacf, 0x01000007, 3, 2)
            and flags & 0x200085 == 0x200085, 'not a thin generic Intel PIE executable')
    require(used <= len(data)-32 and commands <= used//8, 'bad load command extent')
    p, end, sections, symtab, deployment = 32, 32+used, [], None, None
    for _ in range(commands):
        require(end-p >= 8, 'truncated load command')
        cmd, n = struct.unpack_from('<II', data, p)
        require(n >= 8 and n % 8 == 0 and n <= end-p, 'bad load command size')
        if cmd == 0x19:  # LC_SEGMENT_64, section_64
            require(n >= 72, 'truncated segment')
            seg = data[p+8:p+24].split(b'\0', 1)[0]
            nsect, = struct.unpack_from('<I', data, p+64)
            require(72+80*nsect == n, 'bad section extent')
            for i in range(nsect):
                q = p+72+80*i
                s = data[q:q+16].split(b'\0', 1)[0]
                require(data[q+16:q+32].split(b'\0',1)[0] == seg, 'mismatched segment')
                addr, size, off = struct.unpack_from('<QQI',data,q+32)
                sections.append(((seg,s),addr,size,off))
        elif cmd == 0x02:  # LC_SYMTAB
            require(n == 24 and symtab is None, 'bad symbol table command')
            symtab = struct.unpack_from('<4I',data,p+8)
        elif cmd == 0x32:  # LC_BUILD_VERSION
            require(n >= 24 and deployment is None, 'bad build version')
            deployment = struct.unpack_from('<II',data,p+8)
        p += n
    require(p == end and symtab is not None and deployment == (1, 14 << 16),
            'missing symbol table or wrong macOS deployment floor')
    role = {}
    for secname in ((b'__TEXT',b'__text'), (b'__DATA',b'__blood_tbl')):
        found = [(i+1, a, n, off) for i, (k,a,n,off) in enumerate(sections) if k == secname]
        require(len(found) == 1,'missing or duplicate section '+repr(secname))
        idx, a, n, off = found[0]
        table(data,off,n,1)
        role[secname[1]] = (idx, a, n, off)
    syms, nsyms, strings, slen = symtab
    table(data,syms,nsyms,16)
    table(data,strings,slen,1)
    matched, disp = {}, None
    for i in range(nsyms):
        off = syms+16*i
        ns, typ, sec, _, va = struct.unpack_from('<IBBHQ',data,off)
        if typ != 0x0e:  # Only local, defined N_SECT. Imports/provider aliases are not app bodies.
            continue
        require(ns < slen,'invalid symbol name')
        z = data.find(b'\0',strings+ns,strings+slen)
        require(z >= 0,'unterminated symbol name')
        text = bytes(data[strings+ns:z])
        if text == b'_blood_dispatch':
            require(disp is None and sec == role[b'__text'][0], 'invalid shared dispatcher')
            disp = va
            continue
        m = APP.fullmatch(text)
        if m is None or m[1].decode('ascii') not in names:
            continue
        require(sec == role[b'__text'][0], 'app address is not in executable code')
        key = (m[1].decode('ascii'), 'entry' if m[2] else 'body')
        require(key not in matched,'duplicate app body or entry')
        matched[key] = (va, text.decode('ascii'), off)
    require(disp is not None and len(matched) == len(names)*2,
            f'{product} needs local bodies and entries for {names}')
    return role, matched, disp


def in_section(role, key, addr, n):
    _, base, size, off = role[key]
    rel = addr-base
    require(0 <= rel <= size and n <= size-rel, 'address outside '+key.decode())
    return off+rel


def inspect(data, product='program'):
    role, matched, dispatcher = rows(data, product)
    names = MEMBERS[product]
    dq = in_section(role,b'__text',dispatcher,8)
    require(data[dq:dq+8] == DISPATCH,'not the local Intel slot dispatcher')
    out, private = {}, {}
    for label in names:
        ent, ename, eq = matched[label,'entry']
        body, name, bq = matched[label,'body']
        require(ename == name+'.entry' and len({ent,body,dispatcher}) == 3,
                'stale body name or aliased function')
        ep = in_section(role,b'__text',ent,16)
        bp = in_section(role,b'__text',body,2)
        require(data[ep:ep+3] == LEA and data[ep+7] == 0xe9 and data[ep+12:ep+16] == NOP,
                'not an immutable Intel entry')
        cell = ent + 7 + struct.unpack_from('<i',data,ep+3)[0]
        dest = ent + 12 + struct.unpack_from('<i',data,ep+8)[0]
        require(cell % 8 == 0 and dest == dispatcher,'entry did not select the common dispatcher')
        cp = in_section(role,b'__blood_tbl',cell,8)
        require(cell + struct.unpack_from('<q',data,cp)[0] == body,
                'app dispatch cell does not resolve to its own native body')
        require(data[bp:bp+2] != b'\x0f\x0b' and data[bp:bp+2] != b'\0\0',
                'unallocated or trapping app body')
        out[label] = dict(name=name,entry=ent,cell=cell,body=body)
        private[label] = dict(entry_file=ep,cell_file=cp,body_row=bq,entry_row=eq)
    require(len({v[k] for v in out.values() for k in ('entry','body')}) == 4 and
            len({v['cell'] for v in out.values()}) == len(names), 'app members share an entry, body or cell')
    return out, private


def negative_controls(original, paths, product='program'):
    rejects = []
    def must_reject(label, where, edit):
        bad = bytearray(original)
        bad[where:where+len(edit)] = edit
        try:
            inspect(bad,product)
        except Refusal:
            rejects.append(label)
            return
        raise Refusal('negative control passed: '+label)
    for key in MEMBERS[product]:
        p = paths[key]
        must_reject(key+' provider-only',p['body_row']+4,b'\x01')  # N_UNDF | N_EXT
        must_reject(key+' other section',p['entry_row']+5,b'\x00')
        must_reject(key+' stale cell',p['cell_file'],bytes(8))
        must_reject(key+' damaged entry',p['entry_file'],b'\x90')
    return rejects


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('image',type=Path)
    ap.add_argument('--controls',action='store_true')
    ap.add_argument('--role',choices=tuple(MEMBERS),default='program',
                    help='program requires demo.main and greet; test requires demo.greets and greet')
    args = ap.parse_args()
    data = args.image.read_bytes()
    app, paths = inspect(data,args.role)
    print(json.dumps(dict(app=app, rejected=negative_controls(data,paths,args.role) if args.controls else []),
                     sort_keys=True))
if __name__ == '__main__':
    try:
        main()
    except (OSError,Refusal) as e:
        raise SystemExit(str(e))
