"""Portable real-pipe tests; these do not run WebKit or qualify Sonoma."""
import os
import subprocess
import sys
import unittest

from integration import ReplyLines, Server


class BrowserIO(unittest.TestCase):
    def pipe(self):
        rd, wr = os.pipe()
        r, w = os.fdopen(rd, 'rb', buffering=0), os.fdopen(wr, 'wb', buffering=0)
        self.addCleanup(r.close)
        self.addCleanup(w.close)
        return ReplyLines(r), w

    def test_coalesced(self):
        lines, w = self.pipe()
        w.write(b'{"id":1}\n{"id":2}\n')
        self.assertEqual(lines.read('first'), {'id': 1})
        self.assertEqual(lines.read('second', timeout=.01), {'id': 2})

    def test_timeout_partial_then_complete(self):
        lines, w = self.pipe()
        w.write(b'{"value":')
        with self.assertRaisesRegex(TimeoutError, 'preview_capture'):
            lines.read('preview_capture', timeout=.04)
        w.write(b'42}\n')
        self.assertEqual(lines.read('retry'), {'value': 42})

    def test_eof_not_a_reply(self):
        lines, w = self.pipe()
        w.write(b'{"partial":')
        w.close()
        with self.assertRaisesRegex(EOFError, 'preview_open'):
            lines.read('preview_open')

    def test_abort_reaps_stalled_child(self):
        s = Server()
        s.process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        s.stop(abort=True)
        self.assertIsNotNone(s.process.poll())
        self.assertTrue(s.process.stdin.closed and s.process.stdout.closed)


if __name__ == '__main__':
    unittest.main()
