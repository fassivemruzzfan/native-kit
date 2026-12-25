#!/usr/bin/env python3
"""Exercise the actual native-kit build prerequisites. Not an OS or product certification."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FLOOR = '14.0'
TRIPLE = 'x86_64-apple-macos' + FLOOR
SCOPE = 'Prerequisites only; not a compiler bootstrap, SDK acceptance result, or exact-host attestation.'


def require(ok, why):
    if not ok:
        raise ValueError(why)


def run(args, env=None, cwd=None):
    # Keep compiler warnings out of commands whose stdout is machine-readable.
    p = subprocess.run([str(x) for x in args], cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, timeout=300)
    if p.returncode:
        raise ValueError(f'{Path(args[0]).name} exited {p.returncode}: {(p.stderr or p.stdout)[-6000:].strip()}')
    return p.stdout.strip()


def runtime_manifest(root):
    text = (root / 'runtime/package.blood').read_text()
    def array(key):
        rows = re.findall(r'(?m)^\s*' + key + r':\s*(\[[^\]]*\])', text)
        require(len(rows) == 1, 'expected exactly one manifest field: ' + key)
        vals = json.loads(rows[0])
        require(isinstance(vals, list) and vals and all(isinstance(x, str) for x in vals)
                and len(set(vals)) == len(vals), 'empty/duplicate/malformed manifest array: ' + key)
        return vals
    sources, flags, libs, frameworks = map(array, ('c_sources', 'c_flags', 'libs', 'frameworks'))
    for src in sources:
        require(re.fullmatch(r'native/[a-zA-Z0-9_-]+\.m', src) and (root / 'runtime' / src).is_file(),
                'missing or unexpected native source: ' + src)
    args = ['-l' + lib for lib in libs]
    for fw in frameworks:
        args += ['-framework', fw]
    return sources, flags, args


def host_sdk(ctx):
    require(sys.version_info >= (3, 9), 'the complete SDK test suite needs Python 3.9 or later')
    require(platform.system() == 'Darwin' and platform.machine() == 'x86_64', 'native Intel macOS required')
    translated = subprocess.run(['/usr/sbin/sysctl', '-in', 'sysctl.proc_translated'], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    require(translated.stdout.strip() in ('', '0') and run(['/usr/sbin/sysctl', '-n', 'machdep.cpu.vendor']) == 'GenuineIntel',
            'Rosetta and non-Intel CPUs cannot qualify the Intel toolchain')
    # Xcode and standalone CLT use different directory layouts. Prefer the
    # selected toolchain, not a hardcoded SDK path or a global xcode-select change.
    xcrun = '/usr/bin/xcrun'
    ctx['cc'] = run([xcrun, '--find', 'clang'])
    sdk = Path(run([xcrun, '--sdk', 'macosx', '--show-sdk-path']))
    ver = run([xcrun, '--sdk', 'macosx', '--show-sdk-version'])
    require(ver.split('.')[0].isdigit() and int(ver.split('.')[0]) >= 14 and
            (sdk / 'usr/lib/libSystem.tbd').is_file(), 'selected SDK does not provide Sonoma or libSystem')
    ctx['env'].update(SDKROOT=str(sdk), MACOSX_DEPLOYMENT_TARGET=FLOOR)
    ctx['flags'] = ['-target', TRIPLE, '-isysroot', str(sdk)]
    return dict(host=run(['/usr/bin/sw_vers', '-productVersion']), machine=platform.machine(),
                sdk=ver, sdk_build=run([xcrun, '--sdk', 'macosx', '--show-sdk-build-version']),
                clang=run([ctx['cc'], '--version']).splitlines()[0], python=platform.python_version())


def objc(ctx):
    src, flags, links = runtime_manifest(ROOT)
    # No fake framework stubs or weak/flat undefined-symbol escape hatch.
    # Compile all production .m sources. The runner only calls the real host byte-buffer ABI.
    driver = ctx['work'] / 'toolchain_driver.m'
    driver.write_text('''#include <stdint.h>
#include <stddef.h>
#include <string.h>
extern uint64_t bnk_host_save(const void *, size_t);
extern uint64_t bnk_host_read(void *, size_t);
int main(void) {
    const unsigned char in[] = {0x23, 0, 0xfe}; unsigned char out[sizeof(in)] = {0};
    if (bnk_host_save(in, sizeof(in)) != sizeof(in) || bnk_host_read(out, 1) != sizeof(in)) return 1;
    if (bnk_host_read(out, sizeof(out)) != sizeof(in) || memcmp(in, out, sizeof(in))) return 2;
    return bnk_host_read(out, sizeof(out)) == 0 ? 0 : 3;
}
''')
    exe = ctx['work'] / 'native-host'
    run([ctx['cc'], *ctx['flags'], *flags, '-Werror=unguarded-availability',
         *[ROOT / 'runtime' / s for s in src], driver, *links, '-lm', '-o', exe], ctx['env'])
    run([exe], ctx['env'])
    require(run(['/usr/bin/lipo', '-archs', exe]) == 'x86_64', 'host probe is not thin Intel')
    return dict(source_count=len(src), sources=src, deployment_target=FLOOR, buffered_bytes=3)


def node_header_version(directory):
    require((directory / 'node_api.h').is_file(), 'missing node_api.h; set NODE_INCLUDE to the matching Node 24 headers')
    text = (directory / 'node_version.h').read_text()
    parts = []
    for label in ('MAJOR', 'MINOR', 'PATCH'):
        got = re.findall(r'(?m)^\s*#\s*define\s+NODE_' + label + r'_VERSION\s+([0-9]+)\s*$', text)
        require(len(got) == 1, 'invalid Node header version: ' + label)
        parts.append(got[0])
    return '.'.join(parts)


def node(ctx, portable=False):
    env, w = ctx['env'], ctx['work']
    n = json.loads(run(['node', '-p', 'JSON.stringify({v:process.versions.node,a:process.arch,'
                        'p:process.platform,n:process.versions.napi,exe:process.execPath})'], env))
    require(n['a'] == 'x64' and n['p'] == ('linux' if portable else 'darwin') and
            n['v'].split('.')[0] == '24', 'use x64 Node 24 on the active OS')
    inc = Path(env.get('NODE_INCLUDE') or (Path(n['exe']).parent.parent / 'include/node'))
    require(node_header_version(inc) == n['v'], 'headers do not match the active Node binary; set NODE_INCLUDE')
    source, addon, mts = w / 'addon.c', w / 'abi.node', w / 'probe.mts'
    source.write_text('''#include <node_api.h>
NAPI_MODULE_INIT() {
    napi_value n; (void)exports;
    return napi_create_int32(env, 42, &n) == napi_ok ? n : NULL;
}
''')
    ld = ['-shared', '-fPIC'] if portable else ['-bundle', '-undefined', 'dynamic_lookup']
    run([ctx['cc'], *ctx['flags'], *ld, '-Wall', '-Wextra', '-Werror', '-I' + str(inc),
         source, '-o', addon], env)
    mts.write_text("""import { createRequire } from 'node:module';
const n: number = createRequire(import.meta.url)('./abi.node');
if (n !== 42) throw Error('unexpected compiled Node-API return');
console.log(n);
""")
    require(run(['node', mts], env) == '42', 'Node-API or native .mts execution failed')
    return dict(node=n['v'], napi=n['n'], arch=n['a'], matched_headers=True, mts_result=42)


def swift(ctx):
    w = ctx['work'] / 'swift probe'
    source = w / 'Sources/Check'
    source.mkdir(parents=True)
    (w / 'Package.swift').write_text('''// swift-tools-version: 5.9
import PackageDescription
let package = Package(name: "Probe", platforms: [.macOS(.v14)],
                      targets: [.executableTarget(name: "Check")])
''')
    (source / 'main.swift').write_text('''import AppKit
import SwiftUI
import WebKit
@MainActor struct Probe: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { NSView() }
    func updateNSView(_ view: NSView, context: Context) {}
}
// Type-check the example's Sonoma-only selector; the smoke must not change app focus.
@MainActor func activation(_ app: NSApplication) { app.activate() }
let webClass: AnyClass = WKWebView.self
print(NSStringFromClass(webClass))
''')
    out = run(['swift', 'run', '--package-path', w, '-c', 'release', 'Check'], ctx['env'])
    require(out.splitlines()[-1:] == ['WKWebView'], 'SwiftPM/SwiftUI/WebKit host link/run failed')
    return dict(swift=run(['swift', '--version'], ctx['env']).splitlines()[0], tools_version='5.9',
                deployment_target=FLOOR, runtime_class='WKWebView')


def rust(ctx):
    env = ctx['env']
    rustc = env.get('RUSTC') or shutil.which('rustc') or str(Path.home() / '.cargo/bin/rustc')
    meta = run([rustc, '-vV'], env)
    ver = re.search(r'(?m)^release: (\d+)\.(\d+)\.(\d+)', meta)
    require(ver and tuple(map(int, ver.groups())) >= (1, 85, 0) and
            'host: x86_64-apple-darwin' in meta.splitlines(), 'use native x86_64-apple-darwin Rust 1.85+')
    # Use metadata (no libbnk exists before the full SDK build).
    run([rustc, '--edition', '2021', '-Dwarnings', '--emit=metadata', ROOT / 'examples/embed.rs',
         '-o', ctx['work'] / 'embed.rmeta'], env)
    return dict(rustc='.'.join(ver.groups()), target='x86_64-apple-darwin', actual_client='examples/embed.rs (metadata only)')


def media(ctx):
    env, probe = ctx['env'], ctx['work'] / 'codecs.mp4'
    run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=4',
         '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '0.5', '-c:v', 'libx264', '-c:a', 'aac', probe], env)
    data = json.loads(run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', probe], env))
    require(sorted(s['codec_name'] for s in data['streams']) == ['aac', 'h264'], 'FFmpeg fixture is not H.264/AAC')
    run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', probe, '-f', 'null', '-'], env)
    return dict(ffmpeg=run(['ffmpeg', '-version'], env).splitlines()[0],
                ffprobe=run(['ffprobe', '-version'], env).splitlines()[0], decoded=['aac', 'h264'])


def check(report):
    report.update(schema=1, status='failed', scope=SCOPE, steps={})
    with tempfile.TemporaryDirectory(prefix='native-kit-toolchain-') as folder:
        ctx = {'work': Path(folder), 'env': dict(os.environ)}
        for title, action in [('sdk', host_sdk), ('native_runtime', objc), ('swiftpm', swift),
                              ('node_api', node), ('rust_client', rust), ('media_tools', media)]:
            try:
                report['steps'][title] = dict(status='passed', details=action(ctx))
            except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
                report['steps'][title] = dict(status='failed', error=str(exc))
                return False
    report['status'] = 'passed'
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, help='write JSON to this NEW file, including on probe failure')
    a = p.parse_args()
    if a.report and (a.report.exists() or a.report.is_symlink() or not a.report.parent.is_dir()):
        p.error('report needs an existing parent directory and a new filename')
    report = {}
    ok = check(report)
    output = json.dumps(report, indent=2) + '\n'
    if a.report:
        with a.report.open('x', encoding='utf-8') as f:
            f.write(output)
    sys.stdout.write(output)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
