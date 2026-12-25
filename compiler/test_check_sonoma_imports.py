#!/usr/bin/env python3
"""Real Mach-O controls with invented providers; Linux is not a Sonoma runtime test."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import check_sonoma_imports as live
import test_audit_sonoma as fixtures


class Controls(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.Controls()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        sdklib = self.fx.base/'usr/lib'
        system = (sdklib/'libSystem.tbd').read_text().replace('libSystem.dylib', 'libSystem.B.dylib').replace('_unused_system', '_unused_system, _wrong_provider_only')
        (sdklib/'libSystem.B.tbd').write_text(system)
        fixture = self.fx.f.read_text().replace('_fixture_ok', '_fixture_ok, "_fstat$INODE64"')
        self.fx.f.write_text(fixture)
        self.work = self.fx.root/'work'
        self.work.mkdir()
        fx = self.fx
        class NativeTools(live.LiveProbe):
            def assemble(self, body):
                return fx.asm(body, self.work/'refs.o')
        self.probe = object.__new__(NativeTools)
        self.probe.sdk, self.probe.work, self.probe.ld, self.probe.env = fx.base, self.work, fx.ld, os.environ.copy()

    def test_plan_and_build_retain_macho_spelling_and_exact_provider(self):
        self.fx.f.write_text(self.fx.f.read_text().replace('_fixture_ok', '_fixture_ok, dyld_stub_binder'))
        names = {'_fixture_ok','_fstat$INODE64','dyld_stub_binder'}
        image = self.fx.dylib('concrete', sorted(names), [self.fx.f], ['-fixup_chains'])
        groups, skipped, rows = live.plan([image])
        lib = '/usr/lib/libFixture.dylib'
        self.assertEqual(groups[lib],dict(load_required=True,strong=names,weak=set()))
        self.assertFalse(skipped)
        self.assertEqual(rows, [dict(file='concrete.dylib',imports=3,
                                     sha256=live.hashlib.sha256(image.read_bytes()).hexdigest())])
        probe = self.probe.build(lib,names,'14.0')
        _,loads,found,_ = live.mach.parse(probe.read_bytes())
        self.assertIn(lib,loads)
        self.assertEqual({(lib,n,False) for n in names},found)

    def test_runtime_cannot_accidentally_validate_a_different_system_library(self):
        # Truly present in the selected SDK, but in the wrong recorded provider.
        with self.assertRaisesRegex(live.mach.AuditError, '_future'):
            self.probe.build('/usr/lib/libFixture.dylib',{'_future'},'14.0')
        # Implicitly needed libSystem *can* satisfy this SDK link. The post-link ordinal check
        # (rather than a global symbol search or a successful link) must still reject it.
        with self.assertRaisesRegex(live.mach.AuditError, 'not bound strongly to its recorded provider'):
            self.probe.build('/usr/lib/libFixture.dylib',{'_wrong_provider_only'},'14.0')

    def test_weak_symbol_and_weak_load_stay_optional(self):
        fx = self.fx
        obj = fx.asm('.section __DATA,__data\n.weak_reference _fixture_ok\n.quad _fixture_ok\n'
                     '.quad _other\n.quad "_fstat$INODE64"\n', self.work/'optional.o')
        out = self.work/'optional.dylib'
        live.mach.command([fx.ld,'-arch','x86_64','-platform_version','macos','14.0','14.0','-dylib',
                     '-fixup_chains','-o',out,'-install_name','@rpath/optional.dylib',obj,fx.f,'-weak_library',fx.other])
        groups,_,_ = live.plan([out])
        a,b = groups['/usr/lib/libFixture.dylib'],groups['/usr/lib/libOther.dylib']
        self.assertEqual(a,dict(load_required=True,strong={'_fstat$INODE64'},weak={'_fixture_ok'}))
        self.assertEqual(b,dict(load_required=False,strong=set(),weak={'_other'}))
        second = fx.dylib('required',['_other'],[fx.other])
        both,_,_ = live.plan([out,second])
        self.assertEqual(both['/usr/lib/libOther.dylib'],dict(load_required=True,strong={'_other'},weak=set()))

    def test_untrusted_or_ambiguous_provider_never_run(self):
        fx = self.fx
        for bad in ['/tmp/thirdparty', '/usr/lib/../local/thirdparty.dylib',
                    '/System/Library/PrivateFrameworks/Thing.framework/Thing','/usr/lib//libX.dylib']:
            self.assertFalse(live.apple_path(bad))
        fx.f.write_text(fx.f.read_text().replace('/usr/lib/libFixture.dylib','/tmp/unknown.dylib'))
        img = fx.dylib('outside',['_fixture_ok'],[fx.f])
        with self.assertRaisesRegex(live.mach.AuditError,'non-system install name'):
            live.plan([img])
        for unsafe in ['x"\n.globl _main','x\\n','_bang;retq','']:
            with self.assertRaises(live.mach.AuditError):
                live.asm({unsafe})

    def test_local_provider_separate_from_system(self):
        fx = self.fx
        loc = fx.dylib('local',['_fixture_ok'],[fx.f])
        app = fx.dylib('client',['_test_local','_other'],[loc,fx.other])
        groups,skipped,_=live.plan([app,loc])
        self.assertNotIn('@rpath/local.dylib',groups)
        self.assertEqual(skipped['@rpath/local.dylib'],1)

    def test_wrong_host_fails_before_reading_input(self):
        with mock.patch.object(live,'read_host',side_effect=ValueError('wrong host')), \
             mock.patch.object(live,'plan',side_effect=AssertionError('opened input')):
            with self.assertRaisesRegex(ValueError,'wrong host'):
                live.audit([Path('never')])

    @unittest.skipUnless(sys.platform=='linux' and os.uname().machine=='x86_64','Linux CPU control only')
    def test_exact_probe_machine_logic_touches_all_cells(self):
        cc=shutil.which('cc')
        self.assertTrue(cc)
        def cpu_control(body):
            assembly = self.work/'refs.S'
            assembly.write_text(body.replace('.section __DATA,__data','.data')+'\n.section .note.GNU-stack,"",@progbits\n')
            c = self.work/'wrap.c'
            c.write_text('int _one, _two; extern int _main(void); int main(void){ return _main(); }\n')
            exe=self.work/'trusted-refs'
            live.mach.command([cc,'-o',exe,c,assembly])
            return exe
        body=live.asm({'_one','_two'})
        live.enter(cpu_control(body),self.work)
        # Only the last pointer is null: an entry checking just the first cell would give a false pass.
        with self.assertRaisesRegex(live.mach.AuditError,'74'):
            live.enter(cpu_control(body.replace('.quad "_two"','.quad 0')),self.work)

    @unittest.skipUnless(sys.platform=='darwin' and os.uname().machine=='x86_64','actual Darwin dyld control only')
    def test_selected_host_can_bind_real_system_imports(self):
        sdk=Path(live.mach.command(['/usr/bin/xcrun','--sdk','macosx','--show-sdk-path'])).resolve()
        ver=live.mach.command(['/usr/bin/xcrun','--sdk','macosx','--show-sdk-version'])
        p=live.LiveProbe(sdk,self.work)
        live.enter(p.build(live.SYSTEM,{'_getpid','dyld_stub_binder'},ver),self.work)


if __name__=='__main__':
    unittest.main()
