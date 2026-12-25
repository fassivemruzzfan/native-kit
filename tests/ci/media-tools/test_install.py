import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install


class Response(io.BytesIO):
    status = 200
    def geturl(self):
        return install.BASE + "osx-64/example-1-a.conda"


class LockTests(unittest.TestCase):
    def test_published_lock(self):
        rows = install.read_lock(install.LOCK)
        self.assertEqual(len(rows), 74)
        self.assertEqual(sum(s.startswith("osx-64/ffmpeg-") for s, _ in rows), 1)
        self.assertTrue(any(s.startswith("osx-64/x264-") for s, _ in rows))
        self.assertTrue(any(s.startswith("osx-64/x265-") for s, _ in rows))
        self.assertEqual(len({s.rsplit("/", 1)[-1].replace("%21","!") for s, _ in rows}), len(rows))

    def test_local_bin_dir_file_preserves_spaces_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(prefix="media tools ") as tmp:
            root = Path(tmp)
            dest, wrappers = root / "tool path", root / "test-bin"
            wrappers.mkdir()
            install.write_bin_dir(dest, wrappers)
            self.assertEqual(dest.read_text(), str(wrappers.resolve()) + "\n")
            with self.assertRaises(FileExistsError):
                install.write_bin_dir(dest, root)
            self.assertEqual(dest.read_text(), str(wrappers.resolve()) + "\n")

    def test_bad_arch_origin_hash_and_duplicates(self):
        row = install.BASE + "osx-64/ffmpeg-1-a.conda#" + "f" * 64
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "lock"
            for s in (row.replace("osx-64","osx-arm64"), row.replace("https://","http://"),
                      row.replace("osx-64/","osx-64/../"), row.replace("ffmpeg","%2Fffmpeg"),
                      row[:-1], row+"\n"+row):
                with self.subTest(s=s):
                    lock.write_text("@EXPLICIT\n" + s)
                    with self.assertRaises(ValueError):
                        install.read_lock(lock)

    def test_rejects_corrupt_bytes_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("urllib.request.urlopen", return_value=Response(b"not the pinned content")):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    install.fetch(("osx-64/example-1-a.conda", "0"*64), root)
            self.assertFalse((root/"example-1-a.conda").exists())


if __name__ == "__main__":
    unittest.main()
