#!/usr/bin/env python3
"""Portable controls only; no synthesized native passes."""
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zlib

import check_webkit_runtime as W


def png(path, left, right):
    def chunk(tag, data):
        return (struct.pack('>I',len(data))+tag+data+
                struct.pack('>I',zlib.crc32(tag+data)&0xffffffff))
    pixels = (b'\x00'+left*96+right*96)*128
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',192,128,8,2,0,0,0))+
                     chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b''))


class Controls(unittest.TestCase):
    def test_loopback_fixture_only(self):
        # Disable ambient proxies for this offline localhost test.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with W.local_page() as url:
            self.assertTrue(url.startswith('http://127.0.0.1:'))
            with opener.open(url, timeout=3) as response:
                self.assertEqual(response.read(), W.PAGE)
            with self.assertRaises(urllib.error.HTTPError) as err:
                opener.open(url+'/outside', timeout=3)
            self.assertEqual(err.exception.code, 404)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires FFmpeg for real independent PNG decode')
    def test_real_decoder_rejects_blank_stale_or_swapped(self):
        red, blue = b'\xff\0\0', b'\0\0\xff'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'view.png'
            png(p,red,blue)
            self.assertEqual(W.pixels(p,dict(os.environ))['independently_checked_pixels'],4)
            for left,right in ((red,red),(blue,blue),(blue,red)):
                png(p,left,right)
                with self.assertRaisesRegex(ValueError,'wrong-color'):
                    W.pixels(p,dict(os.environ))

    def test_fresh_process_boundaries_and_scoped_cleanup(self):
        calls = []
        def phase(exe,env,mode,*args):
            calls.append((mode,args))
            return {}
        with patch.object(W,'phase',phase),patch.object(W,'pixels',return_value={}):
            W.exercise('fixture',{},Path('/unused'),{})
        self.assertEqual([mode for mode,_ in calls],['session','write','read','other','ephemeral',
                         'remove','after-remove','remove','remove'])
        self.assertEqual(calls[5][1], (calls[1][1][1],))  # delete the exact writer
        self.assertEqual(calls[6][1], calls[1][1])  # same origin, profile and token
        roles=calls[1:5]
        self.assertEqual(len({a[0] for _,a in roles}),1) # same exact origin
        self.assertEqual(len({a[2] for _,a in roles}),1) # same exact marker
        ids=[a[1] for _,a in roles]
        self.assertEqual(ids[0],ids[1]); self.assertNotEqual(ids[0],ids[2]); self.assertEqual(ids[3],'-')
        self.assertEqual([a[0] for _,a in calls[-2:]], [ids[0],ids[2]])

    def test_successful_no_op_removal_fails_and_still_cleans_both(self):
        modes=[]
        def leaking(exe,env,mode,*args):
            modes.append(mode)
            if mode == 'after-remove':
                raise ValueError('old marker survived')
            return {}  # includes apparently successful deletion callback
        steps={}
        with patch.object(W,'phase',leaking),patch.object(W,'pixels',return_value={}):
            with self.assertRaisesRegex(ValueError,'old marker'):
                W.exercise('fixture',{},Path('/unused'),steps)
        self.assertEqual(modes[-4:],['remove','after-remove','remove','remove'])
        self.assertNotIn('reopened-without-marker',steps)
        self.assertIn('cleanup-2',steps)

    def test_negative_profiles_abort_and_preserve_primary_error(self):
        modes=[]
        def failing(exe,env,mode,*args):
            modes.append(mode)
            if mode in ('other','remove'):
                raise ValueError('leakage' if mode=='other' else 'cleanup error')
            return {}
        steps={}
        with patch.object(W,'phase',failing),patch.object(W,'pixels',return_value={}):
            with self.assertRaisesRegex(ValueError,'leakage'):
                W.exercise('fixture',{},Path('/unused'),steps)
        self.assertEqual(modes,['session','write','read','other','remove','remove'])
        self.assertEqual(len(steps['cleanup-errors']),2)

    def test_no_quartz_means_no_profile_work(self):
        with patch.object(W,'phase',side_effect=ValueError('no GUI')) as phase:
            with self.assertRaisesRegex(ValueError,'no GUI'):
                W.exercise('fixture',{},Path('/unused'),{})
            phase.assert_called_once_with('fixture',{},'session')

    @unittest.skipIf(platform.system() == 'Darwin','Linux fail-closed test')
    def test_wrong_host_writes_no_success_and_cannot_overwrite_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'report.json'
            args = [sys.executable,'-B',W.__file__,'--report',p]
            r = subprocess.run(args,capture_output=True,text=True)
            self.assertEqual(r.returncode,1)
            data=p.read_bytes()
            self.assertEqual(json.loads(data)['status'],'failed')
            self.assertEqual(json.loads(data)['steps'],{})
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,2)
            self.assertEqual(p.read_bytes(),data)


if __name__ == '__main__':
    unittest.main()
