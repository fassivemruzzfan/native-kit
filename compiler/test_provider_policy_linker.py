"""Read-only format/alternate-linker controls; no generated dylib is loaded."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_audit_sonoma

spec=importlib.util.spec_from_file_location("provider_policy",Path(__file__).resolve().parent/"tests/dev-program/provider_policy.py")
P=importlib.util.module_from_spec(spec);spec.loader.exec_module(P)


class LinkerChoice(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        self.path=self.work/"policy-dynamic-chain.dylib"
        # These bytes are a mocked abstract decision witness, not a Mach-O
        # fixture or forged image. Real format parsing is exercised below.
        self.path.write_bytes(b"first linker output")
        self.relink=Mock(side_effect=lambda:self.path.write_bytes(b"alternate output"))
        self.verify=Mock()

    def test_genuine_chain_no_retry(self):
        with patch.object(P,'fixup_encoding',return_value='chained'):
            for native in (True,False):
                P.ensure_dynamic_chain(self.path,native,self.relink,self.verify)
        self.relink.assert_not_called();self.verify.assert_not_called()
        self.assertEqual(list(self.work.iterdir()),[self.path])

    def test_native_classic_retry_requires_chain_and_preserves_original(self):
        with patch.object(P,'fixup_encoding',side_effect=['classic','chained']):
            P.ensure_dynamic_chain(self.path,True,self.relink,self.verify)
        self.relink.assert_called_once_with();self.verify.assert_called_once_with()
        self.assertEqual(self.path.read_bytes(),b"alternate output")
        self.assertEqual((self.work/'policy-dynamic-chain-first-classic.dylib').read_bytes(),b"first linker output")

    def test_failed_retry_is_never_success(self):
        with patch.object(P,'fixup_encoding',side_effect=['classic','classic']):
            with self.assertRaisesRegex(RuntimeError,'mandatory dynamic-chain'):
                P.ensure_dynamic_chain(self.path,True,self.relink,self.verify)
        self.verify.assert_called_once_with()

    def test_linux_control_never_substitutes_classic(self):
        with patch.object(P,'fixup_encoding',return_value='classic'):
            with self.assertRaisesRegex(RuntimeError,'genuine chained'):
                P.ensure_dynamic_chain(self.path,False,self.relink,self.verify)
        self.relink.assert_not_called();self.verify.assert_not_called()
        self.assertEqual(list(self.work.iterdir()),[self.path])

    def test_alternate_link_or_signature_failure_propagates(self):
        for which in ('relink','verify'):
            with self.subTest(which=which), tempfile.TemporaryDirectory() as t:
                path=Path(t)/self.path.name;path.write_bytes(b'abstract output')
                retry=Mock(); sign=Mock()
                (retry if which=='relink' else sign).side_effect=RuntimeError('real command failed')
                with patch.object(P,'fixup_encoding',return_value='classic'):
                    with self.assertRaisesRegex(RuntimeError,'real command failed'):
                        P.ensure_dynamic_chain(path,True,retry,sign)


class RealEncoding(unittest.TestCase):
    def test_ordinary_linker_really_emits_both_formats(self):
        # Reuse the previously native-validated ordinary aligned data fixture
        # from the SDK audit, with an explicitly named library provider.
        fixture=test_audit_sonoma.Controls()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for expected, flag in [('classic','-no_fixup_chains'),('chained','-fixup_chains')]:
            refs=['_fixture_ok','_other']
            deps=[fixture.f,fixture.other]
            if expected=='classic':
                refs+=['dyld_stub_binder'];deps+=[fixture.base/'usr/lib/libSystem.tbd']
            image=fixture.dylib('policy_'+expected,refs,deps,[flag])
            self.assertEqual(P.fixup_encoding(image),expected)


if __name__=="__main__": unittest.main()
