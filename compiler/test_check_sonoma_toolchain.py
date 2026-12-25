#!/usr/bin/env python3
"""Checks parsing/failures. Optional genuine native Linux controls are not Sonoma results."""
import contextlib
import io
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_sonoma_toolchain as C


class Controls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='toolchain controls ')
        self.addCleanup(self.temp.cleanup)
        self.w = Path(self.temp.name)

    def test_production_manifest_and_missing_source(self):
        files, flags, links = C.runtime_manifest(C.ROOT)
        self.assertEqual(set(files), {s.relative_to(C.ROOT/'runtime').as_posix()
                                      for s in (C.ROOT/'runtime/native').glob('*.m')})
        self.assertIn('-Werror', flags)
        self.assertIn('WebKit', links)
        self.assertIn('-lz', links)
        (self.w/'runtime').mkdir()
        shutil.copyfile(C.ROOT/'runtime/package.blood', self.w/'runtime/package.blood')
        with self.assertRaisesRegex(ValueError, 'missing'):
            C.runtime_manifest(self.w)

    def test_header_identity_required(self):
        (self.w/'node_api.h').touch()
        p = self.w/'node_version.h'
        p.write_text('#define NODE_MAJOR_VERSION 24\n#define NODE_MINOR_VERSION 12\n#define NODE_PATCH_VERSION 3\n')
        self.assertEqual(C.node_header_version(self.w), '24.12.3')
        p.write_text(p.read_text() + '#define NODE_MAJOR_VERSION 25\n')
        with self.assertRaisesRegex(ValueError, 'MAJOR'):
            C.node_header_version(self.w)
        p.write_text('')
        (self.w/'node_api.h').unlink()
        with self.assertRaisesRegex(ValueError, 'node_api.h'):
            C.node_header_version(self.w)

    def test_failed_probe_is_recorded_and_stops_later_steps(self):
        report = {}
        with patch.object(C, 'host_sdk', return_value={'synthetic': True}), \
             patch.object(C, 'objc', side_effect=ValueError('broken link')), patch.object(C, 'swift') as swift:
            self.assertFalse(C.check(report))
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['steps']['native_runtime'], {'status': 'failed', 'error': 'broken link'})
        self.assertEqual(list(report['steps']), ['sdk', 'native_runtime'])
        swift.assert_not_called()

    def test_refuses_existing_report(self):
        p = self.w/'report.json'
        p.write_text('keep')
        r = subprocess.run([sys.executable, '-B', C.__file__, '--report', p], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(p.read_text(), 'keep')

    @unittest.skipUnless(platform.system() == 'Linux', 'non-Darwin fail-closed control')
    def test_linux_cannot_be_a_prereqs_pass(self):
        p = self.w/'report.json'
        r = subprocess.run([sys.executable, '-B', C.__file__, '--report', p], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        self.assertEqual(r.returncode, 1)
        data = json.loads(p.read_text())
        self.assertEqual(data['status'], 'failed')
        self.assertEqual(list(data['steps']), ['sdk'])
        self.assertEqual(data, json.loads(r.stdout))

    @unittest.skipUnless(os.getenv('NATIVE_KIT_LINUX_PROBE_CONTROLS') == '1', 'opt-in Linux component check')
    def test_real_linux_addon_and_media(self):
        self.assertEqual((platform.system(), platform.machine()), ('Linux', 'x86_64'))
        ctx = dict(env=dict(os.environ), work=self.w, cc=os.environ.get('CC', 'cc'), flags=[])
        with self.subTest(component='Native Node-API ABI and .mts'):
            self.assertEqual(C.node(ctx, portable=True)['mts_result'], 42)
        with self.subTest(component='actual H.264/AAC encode/independent decode'):
            self.assertEqual(C.media(ctx)['decoded'], ['aac', 'h264'])


if __name__ == '__main__':
    unittest.main()
