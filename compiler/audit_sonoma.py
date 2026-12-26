#!/usr/bin/env python3
"""Check Intel Mach-O imports against their actual providers in an exact macOS 14.0 SDK.

--inspect only inventories inputs. It makes no compatibility claim and also works on Linux.
--sdk requires Apple command-line tools and an Apple-supplied MacOSX14.0.sdk.
No third-party Python modules or downloaded SDKs required. See compiler/SONOMA-AUDIT.md.
"""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import sys
import tempfile
from xml.parsers.expat import ExpatError


class AuditError(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise AuditError(reason)


def chunk(b, pos, size):
    need(0 <= pos <= len(b) and 0 <= size <= len(b) - pos, 'truncated binary')
    return b[pos:pos + size]


def words(fmt, b, pos=0):
    return struct.unpack(fmt, chunk(b, pos, struct.calcsize(fmt)))


def cstr(b, pos):
    need(0 <= pos < len(b), 'string offset out of range')
    end = b.find(b'\x00', pos)
    need(end >= pos, 'unterminated Mach-O string')
    return b[pos:end].decode('utf-8')


TARGET = 14 << 16
CPU = 0x01000007
LOAD = {0xc, 0x80000018, 0x8000001f, 0x20, 0x80000023}
SPECIAL = {0: '<self>', -1: '<main>', -2: '<flat>', -3: '<weak-lookup>'}


def intel_slice(b):
    magics = {b'\xca\xfe\xba\xbe': ('>', False), b'\xca\xfe\xba\xbf': ('>', True),
              b'\xbe\xba\xfe\xca': ('<', False), b'\xbf\xba\xfe\xca': ('<', True)}
    if b[:4] not in magics:
        return b
    endian, wide = magics[b[:4]]
    count, = words(endian + 'I', b, 4)
    fmt = endian + ('IIQQII' if wide else 'IIIII')
    chunks = [words(fmt, b, 8 + i * struct.calcsize(fmt)) for i in range(count)]
    found = [(ofs, n) for cpu, sub, ofs, n, *_ in chunks if cpu == CPU and sub & 0xffffff == 3]
    need(len(found) == 1, 'universal input does not have exactly one generic x86_64 slice')
    return chunk(b, *found[0])


def leb_end(b, start, signed=False):
    i, value = start, 0
    while i < len(b) and i - start < 10:
        byte = b[i]
        value |= (byte & 127) << (7 * (i - start))
        i += 1
        if byte < 128:
            if signed and byte & 64:
                value -= 1 << (7 * (i - start))
            return i, value
    raise AuditError('malformed bind LEB128')


def classic(b, record, lazy=False, coalesce=False):
    # Normal and lazy dyld bytecode identify bindings even in stripped binaries.
    i, ordinal, name, weak = 0, -3 if coalesce else 0, None, False
    while i < len(b):
        op, imm = b[i] & 0xf0, b[i] & 15
        i += 1
        if op == 0:
            if not lazy:
                need(not any(b[i:]), 'unsupported binding data after DONE')
                return
            ordinal, name, weak = 0, None, False
        elif op == 0x10:
            ordinal = imm
        elif op == 0x20:
            i, ordinal = leb_end(b, i)
        elif op == 0x30:
            ordinal = imm - 16 if imm else 0
        elif op == 0x40:
            name = cstr(b, i)
            i += len(name.encode()) + 1
            weak = bool(imm & 1)
        elif op == 0x50:
            pass
        elif op in (0x60, 0x70, 0x80):
            i, _ = leb_end(b, i, signed=(op == 0x60))
        elif op in (0x90, 0xa0, 0xb0, 0xc0):
            if op in (0xa0, 0xc0):
                i, arg = leb_end(b, i)
                if op == 0xc0:
                    i, _ = leb_end(b, i)
                    if not arg:
                        continue
            need(name is not None, 'bind without a symbol')
            record(ordinal, name, weak)
        else:
            raise AuditError(f'unsupported classic binding opcode {op:#x}')


def chained(b, record):
    version, _, offset, strings, count, kind, encoding = words('<7I', b)
    need(version == 0 and encoding == 0 and kind in (1, 2, 3), 'unsupported chained imports format')
    stride = {1: 4, 2: 8, 3: 16}[kind]
    chunk(b, offset, count * stride)
    pool = chunk(b, strings, len(b) - strings)
    for i in range(count):
        v, = words('<Q' if kind == 3 else '<I', b, offset + i * stride)
        bits = 16 if kind == 3 else 8
        ordinal = v & ((1 << bits) - 1)
        if ordinal > ((1 << bits) - 16):
            ordinal -= 1 << bits
        record(ordinal, cstr(pool, v >> (32 if kind == 3 else 9)), bool(v & (1 << bits)))


def parse(data, object_only=False, *, load_records=None, missing_object_symbols=None):
    b = intel_slice(data)
    magic, cpu, cpu_sub, typ, count, command_bytes, _, _ = words('<8I', b)
    need((magic, cpu, cpu_sub & 0xffffff) == (0xfeedfacf, CPU, 3),
         'not generic x86_64 64-bit Mach-O (x86_64h alone is not sufficient)')
    need(typ == 1 if object_only else typ in (2, 6, 8), f'unexpected Mach-O filetype {typ}')
    commands = chunk(b, 32, command_bytes)
    pos, ident, loads, mins, bind_data, chain, table = 0, None, [], [], [], None, None
    for _ in range(count):
        cmd, sz = words('<2I', commands, pos)
        need(sz >= 8 and sz % 8 == 0, 'invalid load command size')
        part = chunk(commands, pos, sz)
        pos += sz
        if cmd in LOAD or cmd == 0xd:
            name_off, = words('<I', part, 8)
            need(name_off >= 24, 'invalid dylib name')
            lib = cstr(part, name_off)
            if cmd == 0xd:
                need(ident is None, 'duplicate install name')
                ident = lib
            else:
                loads.append(lib)
                if load_records is not None:
                    load_records.append((cmd, lib))
        elif cmd == 0x32:
            platform, version = words('<II', part, 8)
            need(platform == 1, f'non-macOS platform {platform}')
            mins.append(version)
        elif cmd in (0x24, 0x25, 0x2f, 0x30):
            need(cmd == 0x24, 'non-macOS legacy deployment command')
            mins.append(words('<I', part, 8)[0])
        elif cmd == 0x80000034:
            need(chain is None, 'duplicate chained fixups')
            chain = words('<II', part, 8)
        elif cmd in (0x22, 0x80000022):
            need(not bind_data, 'duplicate dyld info')
            _, _, bo, bs, wo, ws, lo, ls, _, _ = words('<10I', part, 8)
            bind_data = [(bo, bs, False, False), (wo, ws, False, True), (lo, ls, True, False)]
        elif cmd == 2:
            need(table is None, 'duplicate symbol table')
            table = words('<4I', part, 8)
    need(pos == len(commands), 'load command count/size mismatch')
    need(len(mins) == 1 and mins[0] <= TARGET, f'missing, ambiguous, or post-14.0 deployment target: {mins}')
    if object_only:
        if missing_object_symbols and table:
            # Check actual external section definitions in object members. The ranlib
            # index, an undefined reference, a common symbol and local debug names
            # are not implementations of the SDK ABI. Runtime tests check behavior.
            off, n, so, ss = table
            strs = chunk(b, so, ss)
            for at, ntyp, sect, _, _ in struct.iter_unpack('<IBBHQ', chunk(b, off, n * 16)):
                if not (ntyp & 0xe0) and (ntyp & 0x0f) == 0x0f and sect:  # N_SECT | N_EXT
                    missing_object_symbols.discard(cstr(strs, at))
                    if not missing_object_symbols:
                        break
        return
    need((typ == 6) == (ident is not None), 'unexpected or missing dylib ID')
    found, defined = set(), set()

    def record(ordinal, name, weak):
        need(bool(name), 'empty imported symbol')
        if ordinal in SPECIAL:
            provider = SPECIAL[ordinal]
        else:
            need(1 <= ordinal <= len(loads), f'invalid library ordinal {ordinal} for {name}')
            provider = loads[ordinal - 1]
        found.add((provider, name, weak))

    if table is not None:
        off, n, so, ss = table
        strs = chunk(b, so, ss)
        for at, ntyp, sect, desc, value in struct.iter_unpack('<IBBHQ', chunk(b, off, n * 16)):
            if ntyp & 0xe0 or not ntyp & 1:
                continue  # STABS or non-external
            kind = ntyp & 0xe
            if kind in (0, 0xc):  # N_UNDF or prebound-undefined N_PBUD
                ordinal = desc >> 8
                record(ordinal - 256 if ordinal >= 254 else ordinal, cstr(strs, at), bool(desc & 0x40))
            elif kind in (2, 0xe, 0xa):  # absolute, section or indirect definition
                defined.add(cstr(strs, at))
            else:
                raise AuditError(f'unsupported external nlist type {kind:#x}')
    need(chain is not None or bind_data or table is not None, 'no inspectable binding information')
    if chain is not None:
        chained(chunk(b, *chain), record)
    for off, size, lazy, coalesce in bind_data:
        if size:
            classic(chunk(b, off, size), record, lazy, coalesce)
    return ident, loads, found, defined


def archive(data, *, required_symbols=()):
    missing = set(required_symbols)
    raw = intel_slice(data)
    need(raw.startswith(b'!<arch>\n'), 'unsupported static archive')
    at, members = 8, 0
    while at < len(raw):
        h = chunk(raw, at, 60)
        need(h[58:] == b'`\n', 'malformed archive header')
        name = h[:16].decode('ascii').strip()
        size = int(h[48:58].decode('ascii').strip())
        body = chunk(raw, at + 60, size)
        at += 60 + size + (size % 2)
        if name.startswith('#1/'):
            n = int(name[3:])
            name = chunk(body, 0, n).rstrip(b'\0').decode()
            body = body[n:]
        if name in ('/', '//', '/SYM64/') or name.startswith('__.SYMDEF'):
            continue
        try:
            parse(body, object_only=True, missing_object_symbols=missing)
        except AuditError as e:
            raise AuditError(f'archive member {name}: {e}') from e
        members += 1
    need(at == len(raw) and members, 'truncated or empty archive')
    need(not missing, 'static SDK missing external definitions: ' + ', '.join(sorted(missing)))
    return members


def sdk_metadata(sdk):
    j, p = sdk / 'SDKSettings.json', sdk / 'SDKSettings.plist'
    if j.is_file():
        d = json.loads(j.read_text())
    elif p.is_file():
        d = plistlib.loads(p.read_bytes())
    else:
        raise AuditError('SDKSettings.json/plist missing: supply the genuine Apple macOS 14.0 SDK')
    need(d.get('Version') in ('14.0', '14.0.0') and d.get('CanonicalName') == 'macosx14.0',
         f"exact macosx14.0 SDK required; found {d.get('CanonicalName')}, version {d.get('Version')}")
    targets = d.get('SupportedTargets', {}).get('macosx', {})
    need('x86_64' in targets.get('Archs', []), 'SDK does not declare macosx x86_64 support')
    # Marketing version and canonical name are shared by beta Sonoma SDKs.
    # This is the build *inside the SDK*, not the Xcode or host macOS build.
    build_file = sdk / 'System/Library/CoreServices/SystemVersion.plist'
    need(build_file.is_file(), 'missing macOS SDK build metadata (SystemVersion.plist)')
    try:
        release = plistlib.loads(build_file.read_bytes())
    except (ValueError, TypeError, plistlib.InvalidFileException, ExpatError) as exc:
        raise AuditError('invalid macOS SDK build metadata (SystemVersion.plist)') from exc
    build = release.get('ProductBuildVersion') if isinstance(release, dict) else None
    need(build == '23A334', f'final macOS 14.0 SDK build 23A334 required; found {build!r}')


def command(args, env=None):
    r = subprocess.run(list(map(str, args)), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    if r.returncode:
        raise AuditError(f'{Path(args[0]).name} failed ({r.returncode}):\n{r.stderr.strip() or r.stdout.strip()}')
    return r.stdout.strip()


class Prober:
    def __init__(self, sdk, work):
        self.sdk = sdk
        self.work = work
        self.cc = command(['/usr/bin/xcrun', '--find', 'clang'])
        self.ld = command(['/usr/bin/xcrun', '--find', 'ld'])
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('DYLD_') and
                    k not in ('SDKROOT', 'LIBRARY_PATH', 'LD_LIBRARY_PATH', 'CCC_OVERRIDE_OPTIONS')}
        self.env['MACOSX_DEPLOYMENT_TARGET'] = '14.0'
        self.env['SDKROOT'] = str(sdk)

    def assemble(self, asm):
        s, obj = self.work / 'refs.s', self.work / 'refs.o'
        s.write_text(asm)
        command([self.cc, '-target', 'x86_64-apple-macos14.0', '-isysroot', self.sdk, '-c', s, '-o', obj],
                env=self.env)
        return obj

    def link(self, args, name):
        out = self.work / name
        # Use ld directly, without host default library/framework search paths or Clang's
        # implicit libraries. Disallow automatic object-provided library directives.
        command([self.ld, '-arch', 'x86_64', '-platform_version', 'macos', '14.0', '14.0',
                 '-dylib', '-undefined', 'error', '-syslibroot', self.sdk, '-Z',
                 '-L' + str(self.sdk / 'usr/lib'), '-F' + str(self.sdk / 'System/Library/Frameworks'),
                 '-no_implicit_dylibs', '-ignore_auto_link', '-install_name', '@rpath/' + name, '-o', out,
                 *args], env=self.env)
        return out

    def stub(self, install):
        need(install.startswith(('/usr/lib/', '/System/Library/Frameworks/', '/System/Library/PrivateFrameworks/'))
             and '..' not in Path(install).parts, f'not an OS-provided install name: {install}')
        rel = install[1:]
        trimmed = re.sub(r'(\.framework)/Versions/[^/]+/', r'\1/', rel)
        for x in dict.fromkeys((rel, trimmed)):
            p = self.sdk / (x.removesuffix('.dylib') + '.tbd')
            if p.is_file() and self.sdk in p.resolve().parents:
                return p
        raise AuditError(f'SDK has no public link stub for {install}; refusing to search the host')

    def against(self, lib, provider, symbols):
        # Data references ensure symbols have to be bound. Verify the new Mach-O actually
        # contains the original exact install names, not matches in another system library.
        lines = ['.section __DATA,__data', '.p2align 3', '.globl _bnk_sonoma_audit_refs',
                 '_bnk_sonoma_audit_refs:', '  .quad 0']
        for symbol in sorted(symbols):
            need(symbol.isascii() and all(32 <= ord(c) < 127 for c in symbol), 'unsupported symbol encoding')
            escaped = symbol.replace('\\', '\\\\').replace('"', '\\"')
            lines.append(f'  .quad "{escaped}"')
        obj = self.assemble('\n'.join(lines) + '\n')
        out = self.link([obj, '-needed_library', provider], 'symbols.dylib')
        _, deps, found, _ = parse(out.read_bytes())
        need(lib in deps, f'provider has a different install name than {lib}: {deps}')
        matched = {s for p, s, w in found if p == lib and not w}
        missing = symbols - matched
        need(not missing, f'{lib}: not bound strongly to the declared provider: {sorted(missing)[:30]}')

    def force_archive(self, path, module):
        # Every member is included, including code not touched by a trivial Swift client.
        # Use the same link directives the generated XCFramework advertises to Swift/Clang.
        text = module.read_text()
        flags = []
        for line in text.splitlines():
            if not line.strip().startswith('link '):
                continue
            m = re.fullmatch(r'\s*link\s+(?:(framework)\s+)?"([A-Za-z0-9_+.\-]+)"\s*', line)
            need(m is not None, f'unrecognized module map link directive: {line}')
            framework, lib = m.groups()
            lib = f'/System/Library/Frameworks/{lib}.framework/{lib}' if framework else f'/usr/lib/lib{lib}.dylib'
            flags.append(self.stub(lib))
        return self.link(['-force_load', path, *flags, self.stub('/usr/lib/libobjc.dylib'),
                          self.stub('/usr/lib/libSystem.dylib')], 'archive-' + str(self.archive_index) + '.dylib')


def self_test():
    # This built-in check is intentionally SDK-independent; it is NOT a Sonoma audit.
    l = b'/usr/lib/libSystem.B.dylib\0'
    size = (24 + len(l) + 7) & ~7
    dep = struct.pack('<6I', 0xc, size, 24, 0, 0, 0) + l.ljust(size - 24, b'\0')
    version = struct.pack('<6I', 0x32, 24, 1, TARGET, TARGET, 0)
    chain_header = struct.pack('<7I', 0, 28, 32, 36, 1, 1, 0)
    chain = chain_header + bytes(4) + struct.pack('<I', 1) + b'_getpid\0'
    commands = dep + version + struct.pack('<4I', 0x80000034, 16, 32 + size + 24 + 16, len(chain))
    data = struct.pack('<8I', 0xfeedfacf, CPU, 3, 2, 3, len(commands), 0, 0) + commands + chain
    need(parse(data)[2] == {('/usr/lib/libSystem.B.dylib', '_getpid', False)}, 'fixture import mismatch')
    for bad in (data[:36], data[:4] + struct.pack('<I', 0x0100000c) + data[8:],
                data[:32 + size + 12] + struct.pack('<I', TARGET + 1) + data[32 + size + 16:]):
        try:
            parse(bad)
        except AuditError:
            continue
        raise AuditError('malformed, ARM or post-14.0 fixture falsely accepted')
    print('PASS: inventory parser fixture controls (no SDK or runtime validation)')


def run(args):
    if args.self_test:
        need(not args.files, '--self-test does not take inputs')
        return self_test()
    need(args.files, 'pass compiler binaries, SDK, clients, library and .a files to audit')
    sdk = args.sdk.resolve() if args.sdk else None
    if sdk:
        sdk_metadata(sdk)
    with tempfile.TemporaryDirectory(prefix='native-kit-sonoma-audit-') as folder:
        prober = Prober(sdk, Path(folder)) if sdk else None
        images, providers = [], {}
        for filename in args.files:
            p = filename.resolve(strict=True)
            try:
                data = p.read_bytes()
                if intel_slice(data).startswith(b'!<arch>\n'):
                    n = archive(data)
                    print(f'{p}: {n} independently checked x86_64 macOS archive members')
                    if not prober:
                        continue
                    prober.archive_index = len(images)
                    module = args.module_map or p.parent / 'Headers/module.modulemap'
                    need(module.is_file(), f'no XCFramework module map for force-link: {module}')
                    data = prober.force_archive(p, module).read_bytes()
                ident, loads, found, defined = parse(data)
                print(f'{p}: {len(found)} imports ({sum(w for _, _, w in found)} weak), providers: {", ".join(loads)}')
                if ident and filename.suffix != '.a':
                    need(ident not in providers or p == providers[ident], f'duplicate local provider for {ident}')
                    providers[ident] = p
                images.append((p, loads, found, defined))
            except (ValueError, OSError) as exc:
                raise AuditError(f'{p}: {exc}') from exc
        if not prober:
            print('INVENTORY ONLY. No 14.0 SDK symbol or runtime check performed.')
            return
        groups = defaultdict(set)
        node_host = 0
        for p, loads, found, defined in images:
            for lib in loads:
                groups[lib]  # Include load commands even if there is no imported symbol.
            specific = {sym for provider, sym, _ in found if provider not in SPECIAL.values()}
            for lib, symbol, weak in found:
                if lib == '<weak-lookup>' and symbol in specific:
                    continue  # A concrete provider for this coalesced import will also be checked.
                if lib in ('<self>', '<weak-lookup>') and symbol in defined:
                    continue
                if lib in ('<flat>', '<main>') and p.suffix == '.node' and re.fullmatch(r'_(?:napi_|node_api_)[A-Za-z0-9_]+', symbol):
                    node_host += 1
                    continue
                need(lib not in SPECIAL.values(), f'{p}: unresolved non-OS namespace: {symbol} from {lib}')
                groups[lib].add(symbol)  # Deliberately check weak imports strictly as well.
        for lib, syms in sorted(groups.items()):
            if lib.startswith('@'):
                need(lib in providers, f'local provider {lib} missing: pass the corresponding dylib as an input')
                file = providers[lib]
            else:
                file = prober.stub(lib)
            try:
                prober.against(lib, file, syms)
            except AuditError as e:
                raise AuditError(f'checking {lib} ({len(syms)} distinct imports): {e}') from e
        print(f'PASS: {sum(map(len, groups.values()))} distinct provider/symbol pairs verified against the '
              f'14.0 Intel SDK or supplied local dylibs; {node_host} Node-host imports classified separately.')
        print('This does not establish execution on macOS 14.0, Objective-C selector availability, dlsym results, '
              'Node host exports, transitive rpath packaging, or the behavior of weak-import fallbacks.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sdk', type=Path, metavar='MacOSX14.0.sdk')
    mode.add_argument('--inspect', action='store_true', help='inventory only, never certifies 14.0 symbols')
    mode.add_argument('--self-test', action='store_true')
    cli.add_argument('--module-map', type=Path, help='link directives for a static archive; default is adjacent Headers/module.modulemap')
    cli.add_argument('files', type=Path, nargs='*')
    try:
        run(cli.parse_args())
    except (OSError, ValueError, struct.error) as exc:
        sys.exit(f'audit failed: {exc}')
