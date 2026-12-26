#!/usr/bin/env python3
"""Offline installer unit tests: no platform changes, network or compiler execution."""
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("native_kit_install_intel", HERE / "install-intel.py")
inst = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inst)
ARCHIVE = "blood-0.2.1-macos-x86_64.tar.gz"


class LocalInstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)

    def test_manifest_length_name_digest_and_ambiguity(self):
        h = hashlib.sha256(b"test").hexdigest()
        p = self.work / "sums"
        p.write_text("{}  other.zip\n{} *{}\n".format("0" * 64, h, ARCHIVE))
        self.assertEqual(inst.expected_digest(ARCHIVE, None, p), h)
        self.assertEqual(inst.expected_digest(ARCHIVE, h.upper(), None), h)
        for value in ("12", "z" * 64):
            with self.assertRaises(inst.InstallError):
                inst.expected_digest(ARCHIVE, value, None)
        p.write_text(p.read_text() * 2)
        with self.assertRaises(inst.InstallError):
            inst.expected_digest(ARCHIVE, None, p)

    def test_digest_mismatch_and_existing_destination_leave_no_install(self):
        arc = self.work / ARCHIVE
        arc.write_bytes(b"fixture, not a release")
        target = self.work / "install"
        with self.assertRaisesRegex(inst.InstallError, "SHA-256 mismatch"):
            inst.install(arc, target, "0" * 64)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.work.glob(".blood-install-*")), [])
        target.mkdir()
        sentinel = target / "keep"
        sentinel.write_text("untouched")
        with self.assertRaisesRegex(inst.InstallError, "destination must not exist"):
            inst.install(arc, target, "0" * 64)
        self.assertEqual(sentinel.read_text(), "untouched")

    def test_seed_intel_rejects_corruption_before_fetch_and_never_reuses_work(self):
        try:
            inst.check_host()
        except inst.InstallError as exc:
            self.skipTest(str(exc))
        arc = self.work / ARCHIVE
        arc.write_bytes(b"corrupt package")
        (self.work / "SHA256SUMS.txt").write_text(f"{'0' * 64}  {ARCHIVE}\n")
        work = self.work / "seed work"
        cmd = ["bash", str(HERE / "bootstrap.sh"), "seed-intel", str(arc), str(work)]
        env = dict(os.environ, GIT_ALLOW_PROTOCOL="")
        result = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertEqual(list(work.iterdir()), [])
        sentinel = work / "keep"
        sentinel.write_text("untouched")
        result = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("work directory must be empty", result.stderr)
        self.assertEqual(sentinel.read_text(), "untouched")

    def test_noncanonical_archive_and_existing_symlink_refused(self):
        with self.assertRaisesRegex(inst.InstallError, "expected blood-X.Y.Z"):
            inst.install(self.work / "misc.tar.gz", self.work / "new", "0" * 64)
        dest = self.work / "existing-link"
        dest.symlink_to(self.work / "missing-target")
        with self.assertRaisesRegex(inst.InstallError, "destination must not exist"):
            inst.install(self.work / ARCHIVE, dest, "0" * 64)
        self.assertTrue(dest.is_symlink())

    def test_paths_and_member_kinds_are_confined(self):
        for name in ("/outside", "../other", "share/../other", "share//other",
                     "share/control\nname", "share/back\\slash", "other"):
            with self.subTest(name=name), self.assertRaises(inst.InstallError):
                inst.member_parts(tarfile.TarInfo(name))
        for kind in (tarfile.LNKTYPE, tarfile.SYMTYPE, tarfile.FIFOTYPE):
            e = tarfile.TarInfo("share/data")
            e.type = kind
            with self.assertRaises(inst.InstallError):
                inst.member_parts(e)

    def make_tar(self, names):
        p = self.work / ARCHIVE
        with tarfile.open(str(p), "w:gz", format=tarfile.PAX_FORMAT) as bundle:
            for name, data in names:
                e = tarfile.TarInfo(name)
                e.size, e.mode, e.mtime = len(data), 0o755 if name == "blood" else 0o644, 100
                if data == b"" and name not in ("blood", "blood-dev"):
                    e.type = tarfile.DIRTYPE
                e.pax_headers = {"mtime": "100.123456789"}
                bundle.addfile(e, io.BytesIO(data))
        return p

    def test_regular_files_modes_and_nanosecond_proof_timestamp(self):
        arc = self.make_tar([("blood", b"binary"), ("share", b""),
                             ("share/skill/SKILL.md", b"guide")])
        dest = self.work / "data"
        dest.mkdir()
        inst.extract(arc, dest)
        self.assertEqual((dest / "share/skill/SKILL.md").read_bytes(), b"guide")
        self.assertEqual((dest / "share/skill/SKILL.md").stat().st_mtime_ns, 100123456789)
        self.assertEqual((dest / "blood").stat().st_mode & 0o777, 0o755)

    def test_packaged_proof_requires_the_completed_probe_without_refusals(self):
        result = dict(ok=True, route="query-v2", stage="check", packages=["probe"])
        pref = "proofs prefix=92375 std_ns=100862719 replayed=0\n"
        query = "query files=1 records=18831 roots=1 completed=1 failed_roots=0 checks=1 refused=0 blocked=0\n"
        inst.verify_std_query(result, pref + query)
        for report in (pref, pref + query.replace("completed=1", "completed=0"),
                       pref + query.replace("completed=1", "not_completed=1"),
                       pref + query.replace("refused=0", "refused=1"),
                       pref + query.replace("blocked=0", "blocked=1"),
                       pref + "certify std=fixture\n" + query):
            with self.subTest(report=report), self.assertRaises(inst.InstallError):
                inst.verify_std_query(result, report)
        for key, value in (("packages", ["other"]), ("stage", "load")):
            with self.subTest(key=key), self.assertRaises(inst.InstallError):
                inst.verify_std_query(dict(result, **{key: value}), pref + query)

    def test_duplicate_entries_and_parent_case_aliases_refused(self):
        for i, names in enumerate([[("share/skill/A", b"one"), ("share/skill/A", b"two")],
                                   [("share/Skill/A", b"one"), ("share/skill/B", b"two")],
                                   [("share/child", b"file"), ("share/child/nested", b"new")]]):
            p = self.make_tar(names)
            target = self.work / str(i)
            target.mkdir()
            with self.assertRaises(inst.InstallError):
                inst.extract(p, target)


if __name__ == "__main__":
    unittest.main()
