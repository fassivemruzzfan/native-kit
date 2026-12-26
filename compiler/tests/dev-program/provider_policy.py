"""Relink real Program objects under ordinary signed ld64 namespace/import policies.

Only the positive controls can be loaded. Never execute negative fixture dylibs.
"""
from pathlib import Path
import shutil
import struct


def fixup_encoding(path):
    """Inspect ordinary linker output; do not infer format from requested flags."""
    b = path.read_bytes()
    if len(b) < 32:
        raise RuntimeError("truncated policy Mach-O")
    magic, cpu, _, kind, ncmd, nbytes, _, _ = struct.unpack_from('<8I', b)
    if (magic, cpu, kind) != (0xfeedfacf, 0x01000007, 6) or nbytes > len(b)-32:
        raise RuntimeError("expected a complete thin Intel Mach-O policy dylib")
    pos, end, chain, classic = 32, 32+nbytes, False, False
    for _ in range(ncmd):
        if pos+8 > end:
            raise RuntimeError("truncated policy Mach-O command")
        cmd, size = struct.unpack_from('<II', b, pos)
        if size < 8 or size % 8 or pos+size > end:
            raise RuntimeError("invalid policy Mach-O command size")
        if cmd == 0x80000034:  # LC_DYLD_CHAINED_FIXUPS
            if chain or size != 16:
                raise RuntimeError("ambiguous chained fixup command")
            off, length = struct.unpack_from('<II', b, pos+8)
            if length < 28 or off < end or off+length > len(b):
                raise RuntimeError("missing actual chained fixup data")
            chain = True
        elif cmd == 0x80000022:  # LC_DYLD_INFO_ONLY
            if size != 48:
                raise RuntimeError("invalid classic dyld command")
            for at in (16, 24, 32):  # normal, weak, lazy binds; not export-only metadata
                off, length = struct.unpack_from('<II', b, pos+at)
                if length:
                    if off < end or off+length > len(b):
                        raise RuntimeError("truncated classic binding data")
                    classic = True
        pos += size
    if pos != end or chain == classic:
        raise RuntimeError("expected one actual chained or classic binding format")
    return 'chained' if chain else 'classic'


def ensure_dynamic_chain(path, native, relink, verify_signature):
    """Only Apple's observed classic fallback may retry; retain it as diagnostics."""
    encoding = fixup_encoding(path)
    if encoding == 'chained':
        return
    if not native or encoding != 'classic':
        raise RuntimeError("dynamic-chain linker output did not contain genuine chained fixups")
    backup = path.with_name('policy-dynamic-chain-first-classic.dylib')
    if backup.exists():
        raise RuntimeError("refusing to overwrite original policy diagnostic")
    # The normal Apple ld on the physical Sonoma target returned actual
    # classic binds despite -fixup_chains. Its bundled ld-classic supports
    # this ordinary existing fixture without changing sources or imports.
    shutil.copyfile(path, backup)
    print("Apple ld emitted classic binds for dynamic-chain; preserving first image and retrying with -ld_classic", flush=True)
    relink()
    verify_signature()
    if fixup_encoding(path) != 'chained':
        raise RuntimeError("Apple ld and ld-classic both failed to emit the mandatory dynamic-chain control")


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
        argv = [*base, *ldargs(encoding), *ldargs(namespace), *ldargs('-undefined', undefined),
                *inputs, *extra, '-o', output]
        run(argv, work, env)
        image = Path(work) / output
        def verify_signature():
            if native:
                run(['/usr/bin/codesign', '--verify', '--strict', image], work, env)
        verify_signature()
        if tag == 'dynamic-chain':
            ensure_dynamic_chain(image, native,
                                 lambda: run([*argv, '-Wl,-ld_classic'], work, env),
                                 verify_signature)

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
