#!/usr/bin/env python3
"""Run the real Blood-written MH_OBJECT against a separately compiled C provider.
Default: native Intel macOS only. --linux-smoke: cross-link proof only.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
UNIT = 'test "Intel Mach-O object emits unrelaxed external GOT slots'
SRC = 'compiler/asm/'


def definition(text, opening):
    # These pinned top-level definitions end with an unindented closing brace.
    if text.count(opening) != 1:
        raise ValueError('upstream fixture dependency changed: ' + opening)
    start = text.index(opening)
    return text[start:text.index('\n}', start) + 2] + '\n'


def stage(source, work):
    asm = work / SRC
    binfmt = work / 'binfmt/src'
    asm.mkdir(parents=True)
    binfmt.mkdir(parents=True)
    (work / 'workspace.blood').write_text('Workspace { members: ["compiler","binfmt"] }\n')
    (work / 'compiler/package.blood').write_text('Package { name: "blood", trust: .Compiler, entry: "compiler.main", deps: [Dep { name: "binfmt" }], caps: [.Fs], batches: [Batch { name: "asm", include: ["compiler/asm/"] }] }\n')
    (work / 'binfmt/package.blood').write_text('Package { name: "binfmt", src: "src", caps: [] }\n')
    # Copy the production writers and byte sink exactly, not reimplementations.
    for name in ['obj_elf64.blood', 'obj_macho64.blood']:
        shutil.copyfile(source / SRC / name, asm / name)
    shutil.copyfile(source / 'pkg/binfmt/endian.blood', binfmt / 'endian.blood')
    layouts = (source / 'compiler/codegen/layout.blood').read_text()
    (asm / 'layout.blood').write_text('namespace compiler\n' + '\n'.join(
        definition(layouts, 'pub fn ' + name + '(') for name in ['align_up','checked_add','checked_mul']))
    constants = (source / 'pkg/binfmt/macho64.blood').read_text()
    names = ['MH_MAGIC_64','MH_OBJECT','CPU_TYPE_X86_64','CPU_TYPE_ARM64',
             'LC_SEGMENT_64','LC_SYMTAB','LC_BUILD_VERSION','PLATFORM_MACOS']
    (binfmt / 'constants.blood').write_text('namespace binfmt\n' + '\n'.join(
        re.search(r'^pub const ' + name + r':[^\n]+', constants, re.M).group(0) for name in names) + '\n')
    (asm / 'got_tests.blood').write_text('namespace compiler;\n' + definition((source / SRC / 'asm_tests.blood').read_text(), UNIT))
    shutil.copyfile(HERE / 'probe.blood', asm / 'probe.blood')


def inspect_probe(path):
    b = path.read_bytes()
    magic, cpu, _, kind, ncmd = struct.unpack_from('<5I', b)
    assert (magic, cpu, kind) == (0xfeedfacf, 0x1000007, 6), 'not a thin Intel Mach-O dylib'
    p, text, got, minos, provider = 32, None, None, None, False
    for _ in range(ncmd):
        cmd, size = struct.unpack_from('<II', b, p)
        if cmd == 0x19:  # LC_SEGMENT_64
            nsect = struct.unpack_from('<I', b, p + 64)[0]
            for s in range(p + 72, p + 72 + 80*nsect, 80):
                name, segment = (v.rstrip(b'\0') for v in struct.unpack_from('<16s16s', b, s))
                addr, length, off = struct.unpack_from('<QQI', b, s + 32)
                if (name,segment) == (b'__text',b'__TEXT'): text = addr, b[off:off+length]
                if name == b'__got' and segment in (b'__DATA_CONST',b'__DATA'): got = addr, length
        elif cmd == 0x32:  # LC_BUILD_VERSION
            os_id, m = struct.unpack_from('<II', b, p + 8)
            if os_id == 1: minos = m
        elif cmd == 0xc:  # LC_LOAD_DYLIB
            q = p + struct.unpack_from('<I', b, p + 8)[0]
            provider |= b[q:p+size].split(b'\0')[0] == b'@rpath/libprovider.dylib'
        p += size
    assert minos == 14 << 16 and provider and text and got, 'platform floor, provider or sections missing'
    addr, code = text
    assert code[:6] == bytes.fromhex('48 83 ec 08 ff 15') and code[10:13] == bytes.fromhex('48 8b 0d')
    assert code[17:24] == bytes.fromhex('ff d1 48 83 c4 08 c3')
    targets = [addr + i + 4 + struct.unpack_from('<i', code, i)[0] for i in (6, 13)]
    assert targets[0] == targets[1] and got[0] <= targets[0] <= got[0] + got[1] - 8, 'call and address load must reach the same GOT cell'


def execute(args, work):
    source, blood = args.source.resolve(), str(args.blood.resolve())
    stage(source, work)
    home = work / 'home'; home.mkdir()
    env = os.environ.copy()
    for k in ('BLOOD_STD_STORE','B2_STD_STORE','BLOOD_DB','B2_DB','BLOOD_DEV_STRICT','BLOOD_DEV_JIT','DYLD_LIBRARY_PATH','DYLD_INSERT_LIBRARIES','DYLD_FALLBACK_LIBRARY_PATH'):
        env.pop(k,None)
    env.update(HOME=str(home), LC_ALL='C', BLOOD_JOBS='1', BLOOD_THREADS='1', BLOOD_CPU='generic', BLOOD_OBJ_CACHE='0', BLOOD_DEV_BACKEND='llvm')
    def run(cmd, report=False):
        r = subprocess.run(list(map(str,cmd)), cwd=work, env=env, check=False, stdout=subprocess.PIPE if report else None)
        if r.returncode and r.stdout: print(r.stdout.decode(errors='replace'))
        r.check_returncode()
        return json.loads(r.stdout) if report else None
    prefix = [blood, '--db', work/'db', '--json']
    result = run(prefix+['test', '-k', 'Intel Mach-O object emits unrelaxed'], True)
    assert result['ok'] and result['passed']==1, 'expected exactly one successful real upstream test'
    result = run(prefix+['build','--dev','compiler.main','-o',work/'writer'],True)
    assert result['ok'], 'production object writer was not built'
    run([work/'writer'])
    provider = work/'provider.c'
    provider.write_text('static int calls; int ext(void) { return 37 + ++calls; }\n')
    flags = ['-target','x86_64-apple-macosx14.0']
    clang = args.clang or os.environ.get('BLOOD_CC') or 'clang'
    if args.linux_smoke:
        run([clang]+flags+['-fno-stack-protector','-c',provider,'-o','provider.o'])
        ld = [args.ld64, '-arch','x86_64','-platform_version','macos','14.0','14.0','-dylib']
        run(ld+['-install_name','@rpath/libprovider.dylib','provider.o','-o','libprovider.dylib'])
        run(ld+['-install_name','@rpath/libprobe.dylib','blood-got.o','libprovider.dylib','-o','libprobe.dylib'])
    else:
        run([clang]+flags+['-dynamiclib','-install_name','@rpath/libprovider.dylib',provider,'-o','libprovider.dylib'])
        run([clang]+flags+['-dynamiclib','-install_name','@rpath/libprobe.dylib','blood-got.o','libprovider.dylib','-o','libprobe.dylib'])
    inspect_probe(work/'libprobe.dylib')
    if args.linux_smoke:
        print('PASS: Linux control; the Blood-written object links as an Intel Mach-O and its two instructions address one GOT cell. Not a native run.')
    else:
        (work/'main.c').write_text('extern int probe(void); int main(void) { return probe() == 39 ? 0 : 1; }\n')
        run([clang]+flags+['main.c','libprobe.dylib','-Wl,-rpath,@executable_path','-o','harness'])
        run([work/'harness'])
        print('PASS: native Intel object-writer regression; Apple-linked Blood indirect call and loaded function address called a C provider twice.')


if __name__ == '__main__':
    if not __debug__: raise SystemExit('refusing to run acceptance checks with Python assertions disabled')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path,help='patched full upstream source checkout')
    p.add_argument('blood',type=Path,help='extracted native Blood executable')
    p.add_argument('--linux-smoke',action='store_true')
    p.add_argument('--clang'); p.add_argument('--ld64',default='ld64.lld')
    a = p.parse_args()
    host = (platform.system(),platform.machine())
    if a.linux_smoke:
        if host != ('Linux','x86_64'): p.error('Linux x86_64 control only')
    elif host != ('Darwin','x86_64') or int(platform.mac_ver()[0].split('.')[0]) < 14 or subprocess.run(['sysctl','-in','sysctl.proc_translated'],stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip() == b'1':
        p.error('requires a physical Intel Mac on macOS 14+, not Rosetta')
    with tempfile.TemporaryDirectory(prefix='native-kit-macho-got-') as tmp:
        execute(a, Path(tmp))
