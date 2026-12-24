"""Relink real Program objects under ordinary signed ld64 namespace/import policies.

Only the positive controls can be loaded. Never execute negative fixture dylibs.
"""
from pathlib import Path
import struct


def build_policy_controls(work, env, native, cc, flags, dylib, inputs, run):
    def ldargs(*args):
        return ['-Wl,' + ','.join(args)] if native else list(args)

    base = list(map(str, dylib))
    if native:
        base.remove('-Wl,-undefined,error')
    else:
        pos = base.index('-undefined')
        if base[pos + 1] != 'error':
            raise ValueError('unexpected baseline undefined-symbol treatment')
        del base[pos:pos + 2]

    # A data reference gives a normal/chained bind; a function call alone exercises classic lazy
    # binding. The exported list and full compiler runtime stay identical between the controls.
    sources = {
        'data': 'extern long e2_optional_data; __attribute__((used)) static void *const ref = &e2_optional_data;\n',
        'call': 'extern long e2_optional_call(void); __attribute__((used,noinline)) static long ref(void){return e2_optional_call();}\n',
    }
    for tag, source in sources.items():
        (work / ('policy-' + tag + '.c')).write_text(source)
        run([cc, *flags, '-c', 'policy-' + tag + '.c', '-o', 'policy-' + tag + '.o'], work, env)

    for tag, encoding, namespace, undefined, ref in [
        ('strict-chain', '-fixup_chains', '-twolevel_namespace', 'error', None),
        ('strict-classic', '-no_fixup_chains', '-twolevel_namespace', 'error', None),
        ('flat', '-no_fixup_chains', '-flat_namespace', 'error', None),
        ('dynamic-chain', '-fixup_chains', '-twolevel_namespace', 'dynamic_lookup', 'data'),
        ('dynamic-classic', '-no_fixup_chains', '-twolevel_namespace', 'dynamic_lookup', 'data'),
        ('lazy-classic', '-no_fixup_chains', '-twolevel_namespace', 'dynamic_lookup', 'call'),
    ]:
        output = 'policy-' + tag + '.dylib'
        extra = ['policy-' + ref + '.o'] if ref else []
        run([*base, *ldargs(encoding), *ldargs(namespace), *ldargs('-undefined', undefined),
             *inputs, *extra, '-o', output], work, env)
        if native:
            run(['/usr/bin/codesign', '--verify', '--strict', Path(work) / output], work, env)

        # Check that the linker really placed the deliberately unspecified optional symbol in
        # the requested classic stream; a classic eager-only test does not cover lazy binds.
        if tag in ('dynamic-classic', 'lazy-classic'):
            b = (Path(work) / output).read_bytes()
            pos = 32
            verified = False
            for _ in range(struct.unpack_from('<I', b, 16)[0]):
                cmd, size = struct.unpack_from('<II', b, pos)
                if cmd in (0x22, 0x80000022):
                    field, symbol = (16, b'_e2_optional_data\0') if tag == 'dynamic-classic' else (32, b'_e2_optional_call\0')
                    off, length = struct.unpack_from('<II', b, pos + field)
                    verified = symbol in b[off:off + length]
                pos += size
            if not verified:
                raise RuntimeError('linker did not emit the expected classic bind stream: ' + tag)
