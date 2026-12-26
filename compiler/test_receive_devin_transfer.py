#!/usr/bin/env python3
"""Receiver selection, source pinning, and native/transfer mode boundary."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import receive_devin_transfer as receiver

SHA = "a" * 40
JOB = {"id": 6, "run_id": 4, "name": receiver.JOB, "head_sha": SHA, "status": "completed", "conclusion": "success"}
FORK = {"id": receiver.REPO_ID, "full_name": receiver.REPO}
RUN = {"id": 4, "head_branch": receiver.BRANCH, "head_sha": SHA, "path": receiver.WORKFLOW,
       "event": "push", "status": "completed", "conclusion": "success", "run_attempt": 2,
       "head_repository": FORK.copy(), "repository": FORK.copy()}
ART = {"id": 5, "name": "sonoma-devin-linux-ir-" + SHA + "-2", "expired": False, "size_in_bytes": 314159,
       "digest": "sha256:" + "b"*64, "workflow_run": {"id": 4, "head_sha": SHA,
       "repository_id": receiver.REPO_ID, "head_repository_id": receiver.REPO_ID}}


class Provenance(unittest.TestCase):
    def setUp(self):
        self.data = copy.deepcopy({"actions/runs/4": RUN, "actions/runs/4/attempts/2/jobs?per_page=100": {"jobs": [JOB]},
                                   "actions/artifacts/5": ART})
        self.r = self.data["actions/runs/4"]
        self.jobs = self.data["actions/runs/4/attempts/2/jobs?per_page=100"]["jobs"]
        self.a = self.data["actions/artifacts/5"]

    def selected(self):
        return receiver.metadata(SHA, 4, 5, self.data.__getitem__)

    def test_success_exact_run_and_zip(self):
        p = self.selected()
        self.assertEqual((p["source"], p["run_attempt"], p["job_id"], p["zip_sha256"]),
                         (SHA, 2, 6, "b"*64))

    def test_artifact_must_match_the_successful_attempt(self):
        base = "sonoma-devin-linux-ir-" + SHA
        for name in (base, base + "-1"):
            with self.subTest(name=name), patch.dict(self.a, name=name), self.assertRaises(ValueError):
                self.selected()

    def test_legacy_artifact_is_accepted_for_first_attempt(self):
        self.r["run_attempt"] = 1
        self.data["actions/runs/4/attempts/1/jobs?per_page=100"] = {"jobs": self.jobs}
        self.a["name"] = "sonoma-devin-linux-ir-" + SHA
        self.assertEqual(self.selected()["run_attempt"], 1)

    def test_wrong_branch_source_event_workflow_or_state(self):
        for key, value in (("head_branch","main"), ("head_sha","e"*40), ("event","pull_request"),
                           ("path",".github/workflows/intel.yml"), ("status","in_progress"),
                           ("conclusion","failure")):
            with self.subTest(key=key), patch.dict(self.r, {key: value}), self.assertRaises(ValueError):
                self.selected()

    def test_renamed_or_foreign_repository(self):
        with patch.dict(self.r["repository"], full_name="other/native-kit"), self.assertRaises(ValueError):
            self.selected()
        with patch.dict(self.r["head_repository"], id=42), self.assertRaises(ValueError):
            self.selected()

    def test_unrelated_or_failed_jobs(self):
        for key, value in (("name","transfer-on-main"), ("conclusion","failure"), ("head_sha","f"*40),
                           ("run_id",99), ("status","in_progress")):
            with self.subTest(key=key), patch.dict(self.jobs[0], {key: value}), self.assertRaises(ValueError):
                self.selected()
        self.jobs.append(self.jobs[0].copy())
        with self.assertRaises(ValueError): self.selected()

    def test_wrong_stale_or_unverifiable_artifact(self):
        for key, value in (("expired",True),("id",13),("name","blood-intel-bootstrap"),("size_in_bytes",0),
                           ("size_in_bytes",3*1024**3),("digest","sha256:short")):
            with self.subTest(key=key), patch.dict(self.a, {key: value}), self.assertRaises(ValueError):
                self.selected()
        for key, value in (("repository_id",21), ("head_repository_id",21), ("head_sha","d"*40), ("id",17)):
            with self.subTest(key=key), patch.dict(self.a["workflow_run"], {key: value}), self.assertRaises(ValueError):
                self.selected()

    def test_full_sha_and_numeric_identity_required(self):
        for src, run, art in (("main",4,5), ("A"*40,4,5), (SHA,0,5), (SHA,4,-1)):
            with self.subTest(args=(src,run,art)), self.assertRaises(ValueError):
                receiver.metadata(src,run,art,lambda _: self.fail("unexpected network call"))


class GateLineage(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.root = Path(self.d.name); self.repo = self.root/"kit"
        subprocess.run(["git", "init", "--quiet", self.repo], check=True)
        self.env = receiver.git_env(self.root)
        self.env.update(GIT_AUTHOR_NAME="test",GIT_AUTHOR_EMAIL="test@invalid",GIT_COMMITTER_NAME="test",
                        GIT_COMMITTER_EMAIL="test@invalid")
        self.base = self.commit("README", "baseline")
        self.source = self.commit("compiler/patches/0001-fixture.patch", "producer")
        self.sdk = self.commit("sdk/package.blood", "new-sdk")
        self.gate = self.commit("compiler/qualify_sonoma_1482.py", "new-tests")
        self.manifest = self.commit("compiler/sonoma-corpus.json", "test-manifest")

    def cmd(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args],env=self.env,text=True).strip()

    def commit(self, name, data):
        p = self.repo/name; p.parent.mkdir(parents=True,exist_ok=True);p.write_text(data)
        self.cmd("add","--",name);self.cmd("commit","--quiet","-m",data)
        return self.cmd("rev-parse","HEAD")

    def test_same_producer_and_later_sdk_or_gate(self):
        for target in (self.source,self.sdk,self.gate,self.manifest):
            receiver.checked_target(self.repo,self.source,target,self.manifest,self.env)

    def test_native_gate_requires_webkit_cleanup_fix(self):
        with patch.object(receiver, "WEBKIT_CLEANUP_FIX", self.gate):
            receiver.checked_target(self.repo, self.source, self.source, self.manifest, self.env)
            with self.assertRaisesRegex(ValueError, "predates the Sonoma WebKit cleanup fix"):
                receiver.checked_target(self.repo, self.source, self.source, self.manifest, self.env, native=True)
            receiver.checked_target(self.repo, self.source, self.manifest, self.manifest, self.env, native=True)

    def test_not_a_target_on_the_official_tip_or_before_producer(self):
        with self.assertRaisesRegex(ValueError,"descend"):
            receiver.checked_target(self.repo,self.source,self.base,self.manifest,self.env)
        self.cmd("checkout","--quiet","--detach",self.base)
        wrong = self.commit("other","other-branch")
        with self.assertRaisesRegex(ValueError,"descend"):
            receiver.checked_target(self.repo,self.source,wrong,self.manifest,self.env)
        self.cmd("checkout","--quiet","--detach",self.sdk)
        unmerged = self.commit("uncertified","unmerged")
        with self.assertRaisesRegex(ValueError,"trusted Devin"):
            receiver.checked_target(self.repo,self.source,unmerged,self.manifest,self.env)

    def test_every_ir_input_blocks_reuse(self):
        for path in receiver.IR_INPUTS:
            with self.subTest(path=path):
                self.cmd("checkout","--quiet","--detach",self.manifest)
                fname = path + "/changed" if path in ("compiler/patches","compiler/host-projection") else path
                tip = self.commit(fname, "changed")
                with self.assertRaisesRegex(ValueError,"IR-producing"):
                    receiver.checked_target(self.repo,self.source,tip,tip,self.env)


class Modes(unittest.TestCase):
    def test_nonqualifying_machine_never_contacts_github_or_opens_zip(self):
        cmd = ["receiver", "--source", SHA, "--run", "4", "--artifact", "5", "file.zip", "fresh"]
        with patch.object(sys, "argv", cmd), patch.object(receiver, "read_host", side_effect=ValueError("wrong host")), \
             patch.object(receiver, "metadata") as m, patch.object(receiver, "prepare") as p:
            with self.assertRaisesRegex(ValueError, "wrong host"): receiver.main()
            m.assert_not_called(); p.assert_not_called()

    def test_verify_only_never_executes_qualification(self):
        cmd = ["receiver", "--verify-only", "--source", SHA, "--run", "4", "--artifact", "5", "foo.zip", "fresh"]
        report = {"patch_count":38, "shards":11, "patched_git_tree":"f"*40}
        with patch.object(sys, "argv", cmd), patch.object(receiver, "read_host") as h, \
             patch.object(receiver, "metadata"), patch.object(receiver, "prepare", return_value=(Path("kit"),Path("ir"),report)), \
             patch.object(subprocess, "run") as execute:
            receiver.main(); h.assert_not_called(); execute.assert_not_called()

    def test_refuses_existing_work_without_changing_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); archive = root/"one.zip"; archive.write_bytes(b"zip")
            work = root/"work"; work.mkdir(); marker = work/"keep"; marker.write_text("kept")
            with self.assertRaises(FileExistsError):
                receiver.prepare(archive,work,SHA,{})
            self.assertEqual(marker.read_text(),"kept")
            self.assertEqual(list(work.iterdir()),[marker])


if __name__ == "__main__":
    unittest.main()
