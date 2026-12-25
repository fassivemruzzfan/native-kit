#!/usr/bin/env python3
"""Offline checks for the self-contained exact-host release folder, not runtime passes."""
from pathlib import Path
import tempfile
import unittest

from intel_acceptance import GateError
from qualify_sonoma_1482 import sha256, stage_sdk_sidecar, write_distribution_sums


class SonomaDistribution(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.work = Path(t.name)
        self.release = self.work/"release"; self.release.mkdir()
        self.sdk = self.work/"BloodNativeKit-macos-x86_64.zip"; self.sdk.write_bytes(b"SDK fixture")
        self.side = self.sdk.with_name(self.sdk.name+".sha256")
        self.line = f"{sha256(self.sdk)}  {self.sdk.name}\n"
        self.side.write_text(self.line, encoding="ascii")

    def test_published_entrypoint_manifest_from_qualified_bytes(self):
        compiler = self.release/"blood-0.0.22-macos-x86_64.tar.gz"; compiler.write_bytes(b"fixture")
        installer = self.release/"install-intel.py"; installer.write_bytes(b"fixture installer")
        expected = {p.name: sha256(p) for p in (compiler, installer)}
        write_distribution_sums(self.release, expected)
        arc = self.release/self.sdk.name; arc.write_bytes(self.sdk.read_bytes())
        key, digest = stage_sdk_sidecar(self.sdk, self.release, sha256(self.sdk))
        expected.update({key:digest, arc.name:sha256(self.sdk)})
        write_distribution_sums(self.release, expected)
        manifest = self.release/"SHA256SUMS.txt"; good = manifest.read_bytes()
        self.assertEqual(good.decode("ascii").splitlines(),
                         [f"{expected[name]}  {name}" for name in sorted(expected)])
        self.assertEqual((self.release/self.side.name).read_text(), self.line)
        for p in (installer, compiler, arc, self.release/self.side.name):
            with self.subTest(changed=p.name):
                old = p.read_bytes(); p.write_bytes(old + b"changed")
                with self.assertRaisesRegex(GateError, "changed release payload"):
                    write_distribution_sums(self.release, expected)
                self.assertEqual(good, manifest.read_bytes())
                p.write_bytes(old)
        installer.unlink()
        with self.assertRaisesRegex(GateError, "wrong files"):
            write_distribution_sums(self.release, expected)
        installer.symlink_to(compiler)
        with self.assertRaisesRegex(GateError, "changed release payload"):
            write_distribution_sums(self.release, expected)

    def test_sidecar_names_actual_zip_with_the_expected_hash(self):
        for bad in (self.line.replace(self.sdk.name, "another.zip"),
                    self.line.replace(sha256(self.sdk), "0"*64), self.line*2):
            with self.subTest(sidecar=bad):
                self.side.write_text(bad, encoding="ascii")
                with self.assertRaisesRegex(GateError, "SDK sidecar"):
                    stage_sdk_sidecar(self.sdk, self.release, sha256(self.sdk))
                self.assertFalse((self.release/self.side.name).exists())


if __name__ == "__main__":
    unittest.main()
