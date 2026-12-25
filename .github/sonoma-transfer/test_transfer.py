#!/usr/bin/env python3
import base64
import copy
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile
import plan
import verify

SHA="c"*40; PIN_SHA="d"*40; RID=plan.RID
def workflow(rid=2,head=SHA,path=plan.FULL):
    return {"id":rid,"head_sha":head,"head_branch":"main","path":path,"event":"push",
            "head_repository":{"id":RID},"conclusion":"success"}
def artifact(run,name):
    return {"id":8,"name":name,"expired":False,"size_in_bytes":2048,"digest":"sha256:"+"e"*64,
            "workflow_run":{"id":run["id"],"head_sha":run["head_sha"],"repository_id":RID,"head_repository_id":RID}}

class Planner(unittest.TestCase):
    def setUp(self):
        self.r=workflow()
        self.j={"name":"bootstrap-linux","run_id":2,"status":"completed","conclusion":"success"}
        self.a=artifact(self.r,"blood-intel-bootstrap")
        self.d=workflow(3,PIN_SHA,plan.CONTROL);self.da=artifact(self.d,"sonoma-1482-linux-ir-"+SHA)
        self.repo_artifacts=[];self.runs=[self.r];self.jobs=[self.j];self.artifacts=[self.a];self.pin=SHA
    def get(self,url):
        if url.startswith("actions/artifacts?"):return {"artifacts":self.repo_artifacts}
        if url.startswith("actions/workflows/intel.yml/runs?"):return {"workflow_runs":self.runs}
        if url=="actions/runs/3":return self.d
        if url.startswith("actions/runs/2/jobs?"):return {"jobs":self.jobs}
        if url.startswith("actions/runs/2/artifacts?"):return {"artifacts":self.artifacts}
        if url.startswith("contents/"+plan.PIN+"?ref="):return {"encoding":"base64","content":base64.b64encode((self.pin+"\n").encode()).decode()}
        raise AssertionError("unexpected request: "+url)
    def pick(self):return plan.select(SHA,self.get,99)
    def test_pin_format(self):
        self.assertEqual(plan.pinned((SHA+"\n").encode()),SHA)
        for bad in [SHA.encode(),(SHA.upper()+"\n").encode(),b"main\n",(SHA+"\n"+SHA+"\n").encode()]:
            with self.assertRaises(ValueError):plan.pinned(bad)
    def test_existing_full(self):self.assertEqual(self.pick(),("full",2,self.a))
    def test_workflow_queue_without_linux_job(self):self.jobs=[];self.assertEqual(self.pick()[0],"build")
    def test_active_actual_linux_job(self):
        self.j.update(status="in_progress",conclusion=None);self.assertEqual(self.pick(),("wait",2,None))
    def test_dead_linux_build_not_retried(self):
        self.j["conclusion"]="failure";self.assertEqual(self.pick(),("failed",2,None))
    def test_older_or_foreign_run_not_selected(self):
        self.r["head_sha"]="f"*40;self.assertEqual(self.pick()[0],"build")
        self.r.update(head_sha=SHA,head_repository={"id":77});self.assertEqual(self.pick()[0],"build")
    def test_bad_archive_metadata(self):
        for k,val in [("expired",True),("digest","sha256:wrong"),("size_in_bytes",0),("name","untrusted")]:
            self.artifacts=[dict(self.a,**{k:val})];self.assertEqual(self.pick()[0],"build")
    def test_reuse_dedicated_only_with_current_original_pin(self):
        self.repo_artifacts=[self.da];self.assertEqual(self.pick(),("dedicated",3,self.da))
        self.pin="f"*40;self.assertEqual(self.pick()[0],"full")
    def test_dedicated_other_workflow(self):
        self.repo_artifacts=[self.da];self.d["path"]="another.yml";self.assertEqual(self.pick()[0],"full")

class Archives(unittest.TestCase):
    def setUp(self):
        self.s=tempfile.TemporaryDirectory();self.p=Path(self.s.name)
        self.shard="0000-main.ll"
        self.files={"ir/COMPILER-SOURCE.json":b"{}","ir/UPSTREAM_REV":(verify.UPSTREAM+"\n").encode(),
                    "ir/MANIFEST.txt":("target: x86_64-apple-darwin\ncflags: --target=x86_64-apple-macosx14.0\n"+
                                       self.shard+" 12 deadbeef\n").encode(),
                    "ir/bootstrap.sh":b"#!/bin/sh\n", "ir/"+self.shard:b"; tiny test IR\n"}
    def tearDown(self):self.s.cleanup()
    def bundle(self,extra=None):
        arc=self.p/verify.AR
        with tarfile.open(arc,"w:gz") as t:
            for name,content in self.files.items():
                i=tarfile.TarInfo(name);i.size=len(content);t.addfile(i,io.BytesIO(content))
            if extra is not None:t.addfile(extra,io.BytesIO(b""))
        return arc
    def test_good(self):self.assertEqual(verify.contents(self.bundle()),(b"{}",1))
    def test_wrong_target(self):
        self.files["ir/MANIFEST.txt"]=self.files["ir/MANIFEST.txt"].replace(b"apple-darwin",b"linux-gnu")
        with self.assertRaises(ValueError):verify.contents(self.bundle())
    def test_missing_member_or_shard(self):
        del self.files["ir/"+self.shard]
        with self.assertRaises(ValueError):verify.contents(self.bundle())
    def test_bad_upstream(self):
        self.files["ir/UPSTREAM_REV"]=b"stale\n"
        with self.assertRaises(ValueError):verify.contents(self.bundle())
    def test_traversal_duplicate_and_symlink(self):
        for name,typ in [("ir/../outside",tarfile.REGTYPE),("ir/bootstrap.sh",tarfile.REGTYPE),("ir/link",tarfile.SYMTYPE)]:
            item=tarfile.TarInfo(name);item.type=typ
            with self.assertRaises(ValueError):verify.contents(self.bundle(item))
    def zip(self,extra=False):
        z=self.p/"original.zip"
        with zipfile.ZipFile(z,"w") as w:
            w.writestr(verify.AR,b"fixture");w.writestr("SHA256SUMS.txt","sum")
            if extra:w.writestr("../outside","unsafe")
        return z
    def test_outer_digest_and_members(self):
        z=self.zip()
        with self.assertRaises(ValueError):verify.unzip(z,self.p/"wrong",z.stat().st_size,"0"*64)
        verify.unzip(z,self.p/"ok",z.stat().st_size,verify.digest(z))
        self.assertEqual((self.p/"ok"/verify.AR).read_bytes(),b"fixture")
        z=self.zip(True)
        with self.assertRaises(ValueError):verify.unzip(z,self.p/"bad",z.stat().st_size,verify.digest(z))
        self.assertFalse((self.p/"outside").exists())

if __name__=="__main__":unittest.main()
