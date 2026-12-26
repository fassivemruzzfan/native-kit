#!/usr/bin/env python3
"""Check a thin, relocatable Intel SDK before publishing. No Apple tool or SDK needed.

Checks metadata, not CPU instructions, OS symbol availability, or execution.
The independent SDK audit and native client acceptance tests are still required.
"""
import argparse
from pathlib import Path
import plistlib
import re
import struct
import sys

from audit_sonoma import AuditError, archive, chunk, cstr, leb_end, need, parse, words

LIB_ID = '@rpath/libbnk.dylib'
API = ('_bnk_call', '_bnk_read', '_bnk_view', '_bnk_version', '_bnk_request', '_blood_last_trap_msg',
       '_blood_thread_enter', '_blood_thread_leave', '_blood_last_trap_code', '_blood_cdylib_last_trap')


def public_symbols(header):
    # Blood's generated C header emits one extern prototype per line. Check every
    # bnk_/blood_ declaration, not just wrappers reached by the examples; do not
    # let a missing declaration silently shrink the preexisting public contract.
    src = re.sub(rb'/\*.*?\*/', b'', header, flags=re.S)
    names = {'_' + s.decode('ascii') for s in re.findall(
        rb'(?m)^[ \t]*extern[ \t]+[^();\n]*?\b((?:bnk|blood)_[A-Za-z0-9_]+)[ \t]*\(', src)}
    missing = set(API) - names
    need(not missing, 'public header missing ABI declarations: ' + ', '.join(sorted(missing)))
    return sorted(names)


def metadata(path, kind):
    b = path.read_bytes()
    # parse() independently checks the CPU subtype, platform and deployment floor;
    # reject universal files even if one slice would pass that audit.
    need(words('<I', b)[0] == 0xfeedfacf, f'{path}: expected thin 64-bit Mach-O')
    need(words('<I', b, 12)[0] == kind, f'{path}: wrong Mach-O file type (expected {kind})')
    ident, deps, imports, _ = parse(b)
    count, = words('<I', b, 16)
    pos, rpaths, trie = 32, [], b''
    for _ in range(count):
        cmd, size = words('<II', b, pos)
        part = chunk(b, pos, size)
        if cmd == 0x8000001c:  # LC_RPATH
            off, = words('<I', part, 8)
            need(off >= 12, 'invalid rpath string offset')
            rpaths.append(cstr(part, off))
        elif cmd == 0x80000033:  # LC_DYLD_EXPORTS_TRIE
            trie = chunk(b, *words('<II', part, 8))
        elif cmd in (0x22, 0x80000022):  # LC_DYLD_INFO[_ONLY]
            off, n = words('<II', part, 40)
            if n:
                trie = chunk(b, off, n)
        pos += size
    return ident, deps, imports, rpaths, trie


def exported(trie, symbol):
    """Find a regular, *local* export in dyld's trie, not a hidden nlist symbol."""
    at, rest = 0, symbol
    while trie:
        end, size = leb_end(trie, at)
        payload = chunk(trie, end, size)
        if not rest:
            if not payload:
                return False
            _, flags = leb_end(payload, 0)
            return not (flags & (0x03 | 0x08))  # regular kind and not a reexport
        at = end + size
        children = chunk(trie, at, 1)[0]
        at += 1
        for _ in range(children):
            edge = cstr(trie, at)
            need(edge, 'empty export trie edge')
            at, child = leb_end(trie, at + len(edge.encode()) + 1)
            if rest.startswith(edge):
                at, rest = child, rest[len(edge):]
                break
        else:
            return False
    return False


def os_lib(name):
    # No build-tree/Homebrew libraries or accidental absolute references to our own dylib.
    return name.startswith(('/usr/lib/', '/System/Library/')) and '..' not in Path(name).parts


def client(path, rpath='@loader_path/lib'):
    _, loads, _, paths, _ = metadata(path, 2)
    need(LIB_ID in loads, f'{path}: missing {LIB_ID} dependency')
    need(rpath in paths, f'{path}: missing client rpath {rpath}; got {paths}')


def static_client(path):
    _, loads, _, _, _ = metadata(path, 2)
    need(not any(Path(x).name == 'libbnk.dylib' for x in loads),
         f'{path}: Swift executable used the dynamic SDK instead of the packaged static XCFramework')


def package(root):
    libdir = root/'lib'
    header = (root/'include/bnk.h').read_bytes()
    public_api = public_symbols(header)
    _, deps, _, _, _ = metadata(root/'bin/bnk', 2)
    need(all(map(os_lib, deps)), f'CLI has non-system dependencies: {deps}')
    ident, deps, _, _, trie = metadata(libdir/'libbnk.dylib', 6)
    need(ident == LIB_ID, f'dylib install name is not relocatable: {ident!r}')
    need(all(map(os_lib, deps)), f'dylib has non-system dependencies: {deps}')
    for symbol in public_api:
        need(exported(trie, symbol), f'dylib does not export {symbol} locally')
    _, deps, imports, paths, node_trie = metadata(libdir/'bnk.node', 8)
    need(LIB_ID in deps and all(name == LIB_ID or os_lib(name) for name in deps),
         f'Node has wrong/missing packaged dependency: {deps}')
    need(paths == ['@loader_path'], f'Node requires its sibling dylib; invalid rpaths: {paths}')
    for symbol in ('_bnk_call', '_bnk_read'):
        need((LIB_ID, symbol, False) in imports, f'Node does not bind {symbol} to its packaged dylib')
    need(exported(node_trie, '_napi_register_module_v1'), 'Node bundle does not export its N-API initializer')
    xc = root/'CBloodNativeKit.xcframework'
    expected = dict(LibraryIdentifier='macos-x86_64', LibraryPath='libCBloodNativeKit.a',
                    HeadersPath='Headers', SupportedArchitectures=['x86_64'], SupportedPlatform='macos')
    info = plistlib.loads((xc/'Info.plist').read_bytes())
    need(info.get('AvailableLibraries') == [expected], 'wrong/missing Intel XCFramework slice')
    slc = xc/expected['LibraryIdentifier']
    need((slc/'Headers/bnk.h').read_bytes() == header,
         'static and dynamic public headers differ')
    raw = (slc/expected['LibraryPath']).read_bytes()
    need(raw.startswith(b'!<arch>\n'), 'static library is not a thin archive')
    members = archive(raw, required_symbols=public_api)  # verifies all members, even those no Swift call pulls in
    return members


def main():
    args = argparse.ArgumentParser(description=__doc__)
    commands = args.add_mutually_exclusive_group(required=True)
    commands.add_argument('--package', type=Path)
    commands.add_argument('--dynamic-client', type=Path)
    commands.add_argument('--static-client', type=Path)
    opt = args.parse_args()
    if opt.package:
        n = package(opt.package)
        print(f'Intel SDK metadata passed: CLI, dylib exports, Node bindings, static C symbols and {n} archive members.')
    elif opt.dynamic_client:
        client(opt.dynamic_client)
    else:
        static_client(opt.static_client)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, struct.error, plistlib.InvalidFileException) as error:
        sys.exit(f'Intel SDK package check failed: {error}')
