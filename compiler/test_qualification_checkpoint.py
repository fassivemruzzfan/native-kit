#!/usr/bin/env python3
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import qualification_checkpoint as q
from intel_acceptance import GateError

class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.out=Path(self.temp.name).resolve()
        self.logs=self.out/"logs"; self.logs.mkdir()
    def tearDown(self): self.temp.cleanup()
    def stage(self,label="probe",status=0):
        return q.run_stage(self.logs,label,[sys.executable,"-c",
            f"import sys; print('stdout'); print('stderr',file=sys.stderr); sys.exit({status})"],self.out,
            {"PATH":"/usr/bin:/bin","BLOOD_THREADS":"1","HTTPS_PROXY":"secret"})
    def test_exclusive_atomic_receipt(self):
        p=self.out/"receipt"; q.atomic_json(p,{"x":1})
        with self.assertRaises((GateError,FileExistsError)): q.atomic_json(p,{"x":2})
        self.assertEqual(json.loads(p.read_text()),{"x":1})
    def test_actual_stage_and_env(self):
        row=self.stage()
        self.assertEqual(q.read_stage(self.out,row)["exit_code"],0)
        inv=json.loads((self.logs/"probe"/"invocation.json").read_text())
        self.assertEqual(inv["argv"][0],sys.executable)
        self.assertEqual(inv["environment"]["recorded"]["BLOOD_THREADS"],"1")
        self.assertNotIn("secret",json.dumps(inv))
        self.assertEqual((self.logs/"probe"/"stdout").read_text(),"stdout\n")
    def test_failed_stage_not_passed(self):
        row=self.stage(status=7)
        self.assertEqual(q.read_stage(self.out,row,success=False)["exit_code"],7)
        with self.assertRaises(GateError): q.read_stage(self.out,row)
    def test_changed_stdout_rejected(self):
        row=self.stage()
        (self.logs/"probe"/"stdout").write_text("altered")
        with self.assertRaises(GateError): q.read_stage(self.out,row)
    def test_changed_invocation_rejected(self):
        row=self.stage()
        (self.logs/"probe"/"invocation.json").write_text("{}")
        with self.assertRaises((GateError,KeyError)): q.read_stage(self.out,row)
    def test_incomplete_stage_no_result(self):
        d=self.logs/"probe"; d.mkdir()
        q.atomic_json(d/"invocation.json",{"stage":"probe"})
        with self.assertRaises(GateError): q.read_stage(self.out,{"stage":"probe"})
    def test_stable_db_fence_changed(self):
        for n in q.DB_FENCE:
            p=self.out/"upstream-core-db"/n; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(n)
        a=q.checked_db_files(self.out)
        (self.out/"upstream-core-db"/q.DB_FENCE[0]).write_text("different")
        self.assertNotEqual(a,q.checked_db_files(self.out))
    def test_suite_outside_raw_logs(self):
        for n in q.DB_FENCE:
            p=self.out/"upstream-core-db"/n; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(n)
        q.atomic_json(self.out/"prefix-checkpoint.json",{"qualification":False})
        q.atomic_json(self.out/"source-load-checkpoint.json",{"fence":["x",1],"db_fence_sha256":q.checked_db_files(self.out),
                       "prefix_sha256":q.sha256(self.out/"prefix-checkpoint.json")})
        row=self.stage("upstream-query-01")
        result=q.write_suite_checkpoint(self.out,"query-01",{"tests":1,"direct_sha256":"a"},[],
                                        {"direct":1,"direct_sha256":"a"},("x",1),row)
        self.assertEqual(result["path"],"suite-checkpoints/query-01.json")
        self.assertEqual(q.read_stage(self.out,row)["exit_code"],0)
if __name__=="__main__": unittest.main(verbosity=2)
