#!/usr/bin/env python3
"""Control tests with real Intel Mach-O files, but **invented** libraries, not Apple SDK evidence.

On macOS: python3 compiler/test_audit_sonoma.py
On Linux: LLVM_BIN=/usr/lib/llvm-19/bin python3 compiler/test_audit_sonoma.py
"""
import contextlib
import importlib.util
import io
import json
import os
import plistlib
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

here = Path(__file__).resolve().parent
module_path = here / 'audit_sonoma.py'
if not module_path.exists():  # standalone staging before installing alongside compiler sources
    module_path = here / 'sonoma-audit.py'
spec = importlib.util.spec_from_file_location('audit_sonoma', module_path)
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


class Controls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sonoma-audit-controls-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        if sys.platform == 'darwin':
            self.cc, self.ld, self.ar = [A.command(['/usr/bin/xcrun', '--find', name])
                                        for name in ('clang', 'ld', 'ar')]
            self.mc = None
        else:
            def tool(name):
                search = os.environ.get('LLVM_BIN')
                return shutil.which(name, path=search) or shutil.which(name + '-19', path=search)
            self.mc, self.ld, self.ar = map(tool, ('llvm-mc', 'ld64.lld', 'llvm-ar'))
            if not all((self.mc, self.ld, self.ar)):
                self.fail('Set LLVM_BIN to an LLVM bin directory containing llvm-mc, ld64.lld and llvm-ar')
        self.base = self.make_sdk('base', '14.0')
        self.later = self.make_sdk('later', '14.4')
        self.f = self.base / 'usr/lib/libFixture.tbd'
        self.future = self.later / 'usr/lib/libFixture.tbd'
        self.other = self.base / 'usr/lib/libOther.tbd'

    def make_sdk(self, dirname, ver):
        sdk = self.root / dirname
        lib = sdk / 'usr/lib'
        lib.mkdir(parents=True)
        (sdk / 'System/Library/Frameworks').mkdir(parents=True)
        config = dict(Version=ver, CanonicalName='macosx' + ver, SupportedTargets={'macosx': {'Archs': ['x86_64']}})
        (sdk / 'SDKSettings.json').write_text(json.dumps(config))
        # Synthetic identity only: the library exports below remain entirely invented.
        coreservices = sdk / 'System/Library/CoreServices'
        coreservices.mkdir(parents=True)
        (coreservices / 'SystemVersion.plist').write_bytes(plistlib.dumps({
            'ProductBuildVersion': '23A334' if ver == '14.0' else 'other-fixture',
        }))
        for stem, exports in dict(libFixture=['_fixture_ok'] + (['_future'] if ver == '14.4' else []),
                                  libOther=['_other', '_future'], libSystem=['_unused_system', 'dyld_stub_binder'],
                                  libobjc=['_unused_objc']).items():
            (lib / (stem + '.tbd')).write_text(
                '--- !tapi-tbd\ntbd-version: 4\ntargets: [ x86_64-macos ]\n'
                f"install-name: '/usr/lib/{stem}.dylib'\nexports:\n  - targets: [ x86_64-macos ]\n"
                f"    symbols: [ {', '.join(exports)} ]\n...\n")
        return sdk

    def asm(self, text, obj, arch='x86_64'):
        source = obj.with_suffix('.s')
        source.write_text(text)
        triple = arch + '-apple-macos14.0'
        if self.mc:
            A.command([self.mc, '-triple=' + triple, '-filetype=obj', source, '-o', obj])
        else:
            A.command([self.cc, '-target', triple, '-c', source, '-o', obj])
        return obj

    def dylib(self, name, syms, providers, flags=(), arch='x86_64'):
        image, obj = self.root / (name + '.dylib'), self.root / (name + '.o')
        self.asm(f'.section __DATA,__data\n.p2align 3\n.globl _test_{name}\n_test_{name}:\n  .quad 0\n'
                 + ''.join('  .quad ' + sym + '\n' for sym in syms), obj, arch)
        A.command([self.ld, '-arch', arch, '-platform_version', 'macos', '14.0', '14.0', '-dylib',
                   '-install_name', '@rpath/' + image.name, '-o', image, *flags, obj, *providers])
        return image

    def audit(self, files, sdk):
        # Use the production lookup, linking, post-link rebinding, inspection and gate.
        # The only substitution picks llvm-mc/ld64.lld for synthetic controls on Linux.
        parent = self

        class LLVMProbe(A.Prober):
            def __init__(self, sdk, work):
                self.sdk, self.work, self.ld, self.env = sdk, work, parent.ld, os.environ.copy()

            def assemble(self, text):
                return parent.asm(text, self.work / 'refs.o')

        args = type('Args', (), dict(self_test=False, files=files, sdk=sdk, module_map=None))()
        with mock.patch.object(A, 'Prober', LLVMProbe if self.mc else A.Prober), contextlib.redirect_stdout(io.StringIO()):
            A.run(args)

    def test_classic_chained_and_local(self):
        for name, fmt in [('classic', '-no_fixup_chains'), ('chained', '-fixup_chains')]:
            refs = [('/usr/lib/libFixture.dylib', '_fixture_ok'), ('/usr/lib/libOther.dylib', '_other')]
            providers = [self.f, self.other]
            if name == 'classic':
                # Apple's classic linker requests dyld_stub_binder even for data-only fixtures.
                # Force the same explicit strong reference on both Apple's ld and LLVM lld.
                refs.append(('/usr/lib/libSystem.dylib', 'dyld_stub_binder'))
                providers.append(self.base / 'usr/lib/libSystem.tbd')
            image = self.dylib(name, [s for _, s in refs], providers, [fmt])
            self.assertEqual(A.parse(image.read_bytes())[2], {(p, s, False) for p, s in refs})
            self.audit([image], self.base)
        client = self.dylib('client', ['_test_chained'], [image])
        self.audit([client, image], self.base)
        with self.assertRaisesRegex(A.AuditError, 'local provider.*missing'):
            self.audit([client], self.base)

    def test_wrong_provider_and_wrong_sdk(self):
        bad = self.dylib('late', ['_future', '_other'], [self.future, self.other])
        # _future exists in another fake 14.0 library, but NOT in the recorded provider.
        with self.assertRaisesRegex(A.AuditError, '(?s)_future'):
            self.audit([bad], self.base)
        with self.assertRaisesRegex(A.AuditError, 'exact macosx14.0'):
            self.audit([bad], self.later)

    def test_prerelease_missing_and_wrong_build_identity(self):
        metadata = self.base / 'System/Library/CoreServices/SystemVersion.plist'
        A.sdk_metadata(self.base)
        for build in ('23A5326c', '23A344', '15A240d', None):
            with self.subTest(build=build):
                payload = {'ProductBuildVersion': build} if build else {}
                metadata.write_bytes(plistlib.dumps(payload))
                with self.assertRaisesRegex(A.AuditError, 'final macOS 14.0 SDK build 23A334'):
                    A.sdk_metadata(self.base)
        metadata.write_bytes(b'<broken')
        with self.assertRaisesRegex(A.AuditError, 'invalid macOS SDK build metadata'):
            A.sdk_metadata(self.base)
        metadata.unlink()
        with self.assertRaisesRegex(A.AuditError, 'missing macOS SDK build metadata'):
            A.sdk_metadata(self.base)

    def test_force_load_catches_unused_member(self):
        self.dylib('member', ['_fixture_ok'], [self.f])
        arc = self.root / 'libTest.a'
        ar = [self.ar] if not self.mc else [self.ar, '--format=darwin']
        A.command([*ar, 'rcs', arc, self.root / 'member.o'])
        headers = self.root / 'Headers'
        headers.mkdir()
        (headers / 'module.modulemap').write_text('module Test {\n link "Fixture"\n}\n')
        self.assertEqual(A.archive(arc.read_bytes()), 1)
        self.audit([arc], self.base)
        bad = self.asm('.section __DATA,__data\n.globl _unused\n_unused:\n  .quad _unavailable\n',
                       self.root / 'unused.o')
        A.command([*ar, 'rs', arc, bad])
        self.assertEqual(A.archive(arc.read_bytes()), 2)
        with self.assertRaisesRegex(A.AuditError, '_unavailable'):
            self.audit([arc], self.base)

    def test_arch_and_truncation(self):
        arm_obj = self.asm('.section __TEXT,__text\n.globl _unit\n_unit:\n  ret\n', self.root / 'arm.o', arch='arm64')
        with self.assertRaisesRegex(A.AuditError, 'not generic x86_64'):
            A.parse(arm_obj.read_bytes(), object_only=True)
        with self.assertRaisesRegex(A.AuditError, 'truncated'):
            A.parse(b'\x00')


if __name__ == '__main__':
    unittest.main()
