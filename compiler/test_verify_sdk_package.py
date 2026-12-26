#!/usr/bin/env python3
"""Real Mach-O package-shape controls; synthetic code, not a native SDK/runtime pass."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import verify_sdk_package as V


class PackageControls(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix='intel sdk layout ')
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        if sys.platform == 'darwin':
            self.cc, self.ld, self.ar = [subprocess.check_output(['xcrun','--find',x], text=True).strip()
                                        for x in ('clang', 'ld', 'ar')]
            self.mc = None
            self.sdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
        else:
            def tool(x):
                return shutil.which(x, path=os.getenv('LLVM_BIN')) or shutil.which(x+'-19')
            self.mc, self.ld, self.ar = map(tool, ('llvm-mc', 'ld64.lld', 'llvm-ar'))
            if not all((self.mc,self.ld,self.ar)):
                self.fail('Set LLVM_BIN to llvm-mc, ld64.lld and llvm-ar')
        self.kit = self.tmp/'Relocated SDK'
        self.lib = self.kit/'lib'
        self.lib.mkdir(parents=True)
        self.xc = self.kit/'CBloodNativeKit.xcframework'
        self.slice = self.xc/'macos-x86_64'
        (self.slice/'Headers').mkdir(parents=True)
        for path in (self.kit/'include/bnk.h', self.slice/'Headers/bnk.h'):
            path.parent.mkdir(exist_ok=True)
            path.write_text(''.join(f'extern void {name[1:]}(void);\n' for name in V.API))
        (self.xc/'Info.plist').write_bytes(plistlib.dumps(dict(AvailableLibraries=[
            dict(LibraryIdentifier='macos-x86_64',LibraryPath='libCBloodNativeKit.a',
                 SupportedArchitectures=['x86_64'], SupportedPlatform='macos', HeadersPath='Headers')])))
        self.cli = self.kit/'bin/bnk'
        self.cli.parent.mkdir()
        self.obj = self.asm('main', self.funcs(['_main']))
        self.ldo(self.cli, self.obj, '-e', '_main')
        self.a = self.slice/'libCBloodNativeKit.a'
        self.add_member(self.asm('staticApi', self.funcs(V.API)))
        self.public = self.lib/'libbnk.dylib'
        self.node = self.lib/'bnk.node'
        self.build_lib()
        self.addon()

    @staticmethod
    def funcs(names):
        return '.text\n' + ''.join(f'.globl {s}\n{s}:\n ret\n' for s in names)

    def cmd(self,*args):
        result = subprocess.run(args,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def asm(self, name, text, floor='14.0', arch='x86_64'):
        s, o = self.tmp/(name+'.s'), self.tmp/(name+'.o')
        s.write_text(text)
        triple = arch+'-apple-macos'+floor
        if self.mc:
            self.cmd(self.mc, '-triple='+triple, '-filetype=obj', s, '-o', o)
        else:
            self.cmd(self.cc, '-target', triple, '-c', s, '-o', o)
        return o

    def ldo(self,out,obj,*args,floor='14.0'):
        # Apple's ld requires dynamic executables to link libSystem. LLVM controls need no SDK.
        extra = [] if self.mc else ['-syslibroot', self.sdk, '-L'+self.sdk+'/usr/lib', '-lSystem']
        self.cmd(self.ld,'-arch','x86_64','-platform_version','macos',floor,floor,
                 '-o',out,obj,*args,*extra)

    def add_member(self, obj):
        fmt = ['--format=darwin'] if self.mc else []
        self.cmd(self.ar,*fmt,'rcs',self.a,obj)

    def build_lib(self,symbols=None,install=V.LIB_ID,floor='14.0'):
        api = self.asm('api',self.funcs(symbols or V.API),floor)
        self.ldo(self.public,api,'-dylib','-install_name',install,floor=floor)

    def addon(self,rpath='@loader_path',provider=True):
        # Data relocations, not lazy stubs, make the _bnk_* provider unambiguous.
        needs = ['_bnk_call', '_bnk_read']
        text = self.funcs(['_napi_register_module_v1'])+'.data\n' + ''.join(' .quad '+s+'\n' for s in needs)
        obj = self.asm('node',text)
        args = ['-rpath',rpath] if rpath else []
        self.ldo(self.node,obj,'-bundle','-undefined','dynamic_lookup',*args,*([self.public] if provider else []))

    def test_relocated_good_and_missing_header(self):
        self.assertEqual(V.package(self.kit),1)
        (self.slice/'Headers/bnk.h').write_bytes(b'different')
        with self.assertRaisesRegex(V.AuditError,'headers differ'):
            V.package(self.kit)

    def test_public_header_cannot_shrink_or_advertise_undefined_functions(self):
        paths = [self.kit/'include/bnk.h', self.slice/'Headers/bnk.h']
        old = paths[0].read_text()
        for path in paths:
            path.write_text(old.replace('extern void blood_thread_leave(void);', '/* extern void blood_thread_leave(void); */'))
        with self.assertRaisesRegex(V.AuditError, 'header missing .*_blood_thread_leave'):
            V.package(self.kit)
        for path in paths:
            path.write_text(old + 'extern void bnk_future(void);\n')
        with self.assertRaisesRegex(V.AuditError, 'does not export _bnk_future'):
            V.package(self.kit)
        self.build_lib([*V.API, '_bnk_future'])
        with self.assertRaisesRegex(V.AuditError, 'static SDK missing .*_bnk_future'):
            V.package(self.kit)

    def test_deployment_floor_and_unused_archive_member(self):
        self.build_lib(floor='14.4')
        with self.assertRaisesRegex(V.AuditError,'post-14.0'):
            V.package(self.kit)
        self.build_lib()
        self.add_member(self.asm('unused', self.funcs(['_unused']),floor='15.0'))
        with self.assertRaisesRegex(V.AuditError,'archive member unused.o.*post-14.0'):
            V.package(self.kit)

    def test_provider_and_loader_path(self):
        for path in (None,'@executable_path','/tmp/checkout'):
            with self.subTest(rpath=path):
                self.addon(rpath=path)
                with self.assertRaisesRegex(V.AuditError,'invalid rpaths'):
                    V.package(self.kit)
        self.addon(provider=False)
        with self.assertRaisesRegex(V.AuditError,'missing packaged dependency'):
            V.package(self.kit)
        self.build_lib(install='/tmp/checkout/libbnk.dylib')
        with self.assertRaisesRegex(V.AuditError,'install name is not relocatable'):
            V.package(self.kit)

    def test_required_exports(self):
        self.build_lib([s for s in V.API if s != '_bnk_request'])
        with self.assertRaisesRegex(V.AuditError,'does not export _bnk_request'):
            V.package(self.kit)
        all_syms = self.asm('hiddenApi',self.funcs(V.API))
        self.ldo(self.public,all_syms,'-dylib','-install_name',V.LIB_ID,'-unexported_symbol','_bnk_request')
        with self.assertRaisesRegex(V.AuditError,'does not export _bnk_request'):
            V.package(self.kit)
        self.build_lib()
        self.ldo(self.node,self.obj,'-bundle','-rpath','@loader_path','-needed_library',self.public)
        with self.assertRaisesRegex(V.AuditError,'does not bind _bnk_call'):
            V.package(self.kit)

    def test_static_archive_must_define_full_c_abi(self):
        # A valid dylib/Node pair and matching headers cannot cover a hollow archive.
        # Replace the member in-place (same name) inside this test's disposable archive.
        others = [name for name in V.API if name != '_bnk_request']
        cases = [self.funcs(['_unused']), self.funcs(others) + '.data\n.quad _bnk_request\n',
                 self.funcs(others) + '.text\n_bnk_request:\n ret\n']
        for body in cases:
            self.add_member(self.asm('staticApi', body))
            with self.assertRaisesRegex(V.AuditError, 'static SDK missing .*_bnk_request'):
                V.package(self.kit)
        self.add_member(self.asm('otherMember', self.funcs(['_bnk_request'])))
        self.assertEqual(V.package(self.kit), 2)  # definitions may span archive members

    def test_final_static_and_dynamic_consumers(self):
        V.static_client(self.cli)
        with self.assertRaisesRegex(V.AuditError,'missing .* dependency'):
            V.client(self.cli)
        direct = self.asm('client', self.funcs(['_main'])+'.data\n .quad _bnk_call\n')
        self.ldo(self.cli,direct,'-e','_main',self.public,'-rpath','@loader_path/lib')
        V.client(self.cli)
        with self.assertRaisesRegex(V.AuditError,'instead of the packaged static'):
            V.static_client(self.cli)
        self.ldo(self.cli,direct,'-e','_main',self.public)
        with self.assertRaisesRegex(V.AuditError,'missing client rpath'):
            V.client(self.cli)


if __name__ == '__main__':
    unittest.main()
