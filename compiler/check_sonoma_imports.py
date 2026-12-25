#!/usr/bin/env python3
"""Resolve strong system imports of final native-kit products using the running Intel 14.8.2 dyld.

Only freshly assembled pointer-table probes are executed. Never load or run a supplied image.
This is a symbol availability check, not an execution test for the product, a selector, or a JIT.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
import sys
import tempfile

import audit_sonoma as mach
from intel_acceptance import read_host

SYSTEM = '/usr/lib/libSystem.B.dylib'
# A load command may itself be optional even when its nlist entry is not marked weak.
OPTIONAL_LOAD = {0x80000018}  # LC_LOAD_WEAK_DYLIB. A strong lazy binding is still required.


def apple_path(name):
    p = PurePosixPath(name)
    return (p.as_posix() == name and '..' not in p.parts and
            re.fullmatch(r'[A-Za-z0-9_./+-]+', name) and
            (name.startswith('/usr/lib/') or name.startswith('/System/Library/Frameworks/')))


def plan(files):
    systems, skipped, rows = {}, defaultdict(int), []
    for file in files:
        data = file.read_bytes()
        loads = []
        _, _, imports, _ = mach.parse(data, load_records=loads)
        flags, = mach.words('<I', mach.intel_slice(data), 24)
        mach.need(flags & 0x80 and not flags & 0x100, f'{file.name}: not two-level Mach-O')
        kinds = defaultdict(set)
        for cmd, name in loads:
            kinds[name].add(cmd)
            if name.startswith(('@rpath/', '@loader_path/', '@executable_path/')):
                continue  # Explicitly not materialized/loaded by this check.
            mach.need(apple_path(name), f'{file.name}: refusing non-system install name {name!r}')
            entry = systems.setdefault(name, dict(load_required=False, strong=set(), weak=set()))
            entry['load_required'] |= cmd not in OPTIONAL_LOAD
        for lib, symbol, weak in imports:
            if lib not in systems or lib not in kinds:
                skipped[lib] += 1  # Coalesced/self/host, or product-local @path.
                continue
            optional = weak or kinds[lib] <= OPTIONAL_LOAD
            systems[lib]['weak' if optional else 'strong'].add(symbol)
        rows.append(dict(file=file.name, imports=len(imports), sha256=hashlib.sha256(data).hexdigest()))
    # A second product's strong reference makes the shared pair mandatory.
    for group in systems.values():
        group['weak'] -= group['strong']
    mach.need(any(x['strong'] for x in systems.values()), 'no ordinary strong Apple imports in the inputs')
    return systems, dict(sorted(skipped.items())), rows


def asm(symbols):
    # Each cell is a non-lazy address reference with the *Mach-O* spelling, including
    # special names like dyld_stub_binder (which dlsym's implicit '_' cannot express).
    # Touch each cell so even page-in linking must materialize it. Never call/read through it.
    out = ['.text', '.globl _main', '_main:', ' leaq Lbnkrefs(%rip),%rdi',
           f' movl ${len(symbols)},%ecx', ' testl %ecx,%ecx', ' je Lgood', 'Lnext:',
           ' cmpq $0,(%rdi)', ' je Lnull', ' addq $8,%rdi', ' decl %ecx', ' jne Lnext',
           'Lgood:', ' movl $73,%eax', ' retq', 'Lnull:', ' movl $74,%eax', ' retq',
           '.section __DATA,__data', '.p2align 3', 'Lbnkrefs:']
    for sym in sorted(symbols):
        # Do not interpret any import as assembler instructions or directives.
        mach.need(len(sym) <= 4096 and re.fullmatch(r'[A-Za-z_.$][A-Za-z_0-9.$:]*', sym),
                  f'unsupported Mach-O symbol name {sym!r}')
        out.append(f' .quad "{sym}"')
    # Empty groups still need to establish the required dylib is loadable.
    out.append(' .quad 0')
    return '\n'.join(out) + '\n'


class LiveProbe(mach.Prober):
    def build(self, lib, symbols, sdk_version):
        obj = self.assemble(asm(symbols))
        deps = ['-needed_library', self.stub(lib)]
        if lib != SYSTEM:
            deps.append(self.stub(SYSTEM))
        dst = self.work/'trusted-refs'
        mach.command([self.ld, '-arch', 'x86_64', '-platform_version', 'macos', '14.0', sdk_version,
                      '-undefined', 'error', '-syslibroot', self.sdk, '-Z',
                      '-L' + str(self.sdk/'usr/lib'), '-F' + str(self.sdk/'System/Library/Frameworks'),
                      '-no_implicit_dylibs', '-ignore_auto_link', '-e', '_main',
                      '-o', dst, obj, *deps], env=self.env)
        ident, loads, found, _ = mach.parse(dst.read_bytes())
        mach.need(ident is None and lib in loads and set(loads) <= {lib, SYSTEM},
                  f'{lib}: generated probe has unexpected providers: {loads}')
        # The Apple linker is not permitted to satisfy a missing symbol from another
        # loaded library. A weak or self/flat match cannot satisfy a mandatory bind.
        actual = {s for p, s, w in found if p == lib and not w}
        mach.need(not symbols - actual, f'{lib}: not bound strongly to its recorded provider: {sorted(symbols-actual)}')
        return dst


def enter(path, work):
    # This path is produced by LiveProbe.build in a fresh private directory. There is
    # no user-provided DYLD/LD/SDK override, inherited injection, or user dylib input.
    mach.need(path == work/'trusted-refs' and not path.is_symlink(), 'not the generated reference executable')
    child = subprocess.run([str(path)], cwd=work, env={'PATH':'/usr/bin:/bin', 'HOME':str(work),
                           'TMPDIR':str(work), 'LC_ALL':'C', 'SYSTEM_VERSION_COMPAT':'0'},
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
    mach.need(child.returncode == 73,
              f'dyld reference probe exited {child.returncode}; ' +
              child.stderr.decode('utf-8', 'replace')[-2000:])


def audit(files):
    host = read_host()  # exact target, never an SDK-version or Linux mock in the CLI
    groups, skipped, inputs = plan(files)
    sdk = Path(mach.command(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'])).resolve()
    version = mach.command(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-version'])
    mach.need(re.fullmatch(r'[0-9]+(?:\.[0-9]+){0,2}', version) and (sdk/'usr/lib/libSystem.tbd').is_file(),
              'missing selected Apple macOS SDK')
    report = {}
    with tempfile.TemporaryDirectory(prefix='bnk-sonoma-imports-') as tmp:
        work = Path(tmp).resolve()
        p = LiveProbe(sdk, work)
        for lib, g in sorted(groups.items()):
            if g['load_required']:
                try:
                    enter(p.build(lib, g['strong'], version), work)
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    raise mach.AuditError(f'{lib}: {exc}') from exc
            report[lib] = dict(required_load_executed=g['load_required'], strong_resolved=sorted(g['strong']),
                               optional_not_required=sorted(g['weak']))
    return dict(format='sonoma-14.8.2-live-system-imports-v1', host=host, selected_sdk=version,
                inputs=inputs, providers=report, other_namespaces_not_loaded=skipped,
                scope='Actual strong two-level system imports only. No optional/dynamic lookup, selector, '
                      'local-provider, Node-host, archive-only or product behavior claim.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('image', nargs='+', type=Path, help='trusted final executables, dylibs and bundles; not .o or .a')
    args = p.parse_args()
    print(json.dumps(audit(args.image), indent=2, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, struct.error, subprocess.SubprocessError) as exc:
        sys.exit('Live Sonoma import check stopped: ' + str(exc))
