#!/usr/bin/env python3
"""Transfer provenance tests; no compiler, macOS host, network, or external packages required."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("source_receipt", Path(__file__).with_name("source-receipt.py"))
receipt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipt)


class ProvenanceTest(unittest.TestCase):
    base, tree = "a" * 40, "b" * 40

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.patches, self.file = root / "folder with spaces", root / "TRANSFER-SOURCE.json"
        self.patches.mkdir()
        # Deliberately opposite to apply order.
        (self.patches / "0002-second.patch").write_bytes(b"second\n")
        (self.patches / "0001-first.patch").write_bytes(b"first\n")
        self.data = receipt.contents(receipt.record(self.patches, self.base, self.tree))
        self.file.write_bytes(self.data)

    def check(self, **opts):
        receipt.verify(self.file, self.patches, opts.get("base", self.base), opts.get("tree"))

    def test_deterministic_relocatable_sorted_manifest(self):
        listed = json.loads(self.data)["patches"]
        self.assertEqual([p["name"] for p in listed], ["0001-first.patch", "0002-second.patch"])
        self.patches = self.patches.rename(self.patches.with_name("second location"))
        self.check()
        self.check(tree=self.tree)
        self.assertEqual(self.data, receipt.contents(receipt.record(self.patches, self.base, self.tree)))

    def test_stale_same_base_and_reordered_or_edited_patches(self):
        last = self.patches / "0002-second.patch"
        last.unlink()
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.check()
        last.write_bytes(b"different\n")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.check()
        last.write_bytes(b"second\n")
        last.rename(self.patches / "0000-before.patch")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.check()

    def test_different_upstream_or_actual_patched_tree(self):
        for key in ("base", "tree"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "does not match"):
                self.check(**{key: "c" * 40})

    def test_missing_legacy_or_malformed_receipt(self):
        self.file.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.check()
        for invalid in (b"{}", b"not-json", b'{"patched_git_tree":"bad"}'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.file.write_bytes(invalid)
                self.check()


if __name__ == "__main__":
    unittest.main()
