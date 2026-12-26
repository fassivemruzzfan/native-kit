"""Apple otool format: do not cut real provider paths at whitespace."""
import subprocess
import unittest
from pathlib import Path

PARSER = Path(__file__).resolve().parent/'tests/starter-direct/provider-rpath.awk'


def read(text):
    return subprocess.run(['awk', '-f', str(PARSER)], text=True,
                          input=text, capture_output=True, check=False)


def command(path):
    return f'Load command 13\n          cmd LC_RPATH\n      cmdsize 80\n         path {path} (offset 12)\n'


class ProviderRpath(unittest.TestCase):
    def test_path_is_preserved(self):
        for path in ('/private/tmp/regular', '/Users/a b/Intel Build (offset 99)/a\tb tail  '):
            r = read(command(path))
            self.assertEqual((r.returncode,r.stdout), (0,path+'\n'))

    def test_only_one_absolute_provider(self):
        good = command('/correct')
        for text in ('', good+good, good.replace('LC_RPATH','LC_LOAD_DYLIB'), command('@rpath/anything'),
                     good.replace('(offset 12)',''), good.replace('path /correct (offset 12)',''),
                     good+'    cmd LC_RPATH\n', good+' path /duplicate (offset 12)\n'):
            r = read(text)
            self.assertNotEqual(r.returncode, 0, text)
            self.assertEqual(r.stdout, '', text)

if __name__ == '__main__': unittest.main()
