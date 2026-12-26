#!/usr/bin/env python3
"""Portable synthetic provenance-binding controls, not a native link witness."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from qualify_sonoma_1482 import validate_linked_seed_witness, sha256
from intel_acceptance import GateError

class LinkedSeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.seed = Path(self.temp.name)/'blood-x86_64.tar.gz'
        self.host = {'test_host':'synthetic'}
        self.source = (json.dumps({'patched_git_tree':'1'*40})+'\n').encode()
        self.create()
        self.sums=self.seed.parent/"SHA256SUMS.txt"
        self.sums.write_text(f"{sha256(self.seed)}  {self.seed.name}\n")
        payload={n:dict(sha256=hashlib.sha256(b).hexdigest(),bytes=len(b))
                 for n,b in [('blood',b'dummy'),('UPSTREAM_REV',b'upstream'),('COMPILER-SOURCE.json',self.source)]}
        probe_names=["original-seed-macho","original-seed-signature","sign-isolated-seed-copy",
                    "signed-seed-macho","signed-seed-signature","signed-seed-version"]
        self.witness = dict(format='native-kit-linked-seed-provenance-v1',qualification=False,
            host=self.host, seed_sha256=sha256(self.seed), producer_commit='2'*40,
            original_gate_commit='3'*40, qualification_gate_commit='5'*40, patched_git_tree='1'*40,
            seed_name=self.seed.name, seed_bytes=self.seed.stat().st_size, seed_members=payload,
            seed_member_sha256=payload['blood']['sha256'], seed_checksums_sha256=sha256(self.sums),
            source_receipt=json.loads(self.source), verifier_sha256='6'*64,
            original_link_stage=dict(stage='link-ir-on-sonoma',exit_code=0,result_sha256='7'*64),
            actual_native_probe=[dict(stage=n,exit_code=0) for n in probe_names],actual_seed_version=dict(ok=True),
            transfer_sha256='4'*64, source_receipt_sha256=hashlib.sha256(self.source).hexdigest())
    def tearDown(self): self.temp.cleanup()
    def create(self,extra=False):
        with tarfile.open(self.seed,'w:gz') as tf:
            rows=[('blood',b'dummy'),('UPSTREAM_REV',b'upstream'),('COMPILER-SOURCE.json',self.source)]
            if extra: rows.append(('extra',b'dummy'))
            for name,data in rows:
                m=tarfile.TarInfo(name);m.size=len(data);tf.addfile(m,io.BytesIO(data))
    def test_exact_seed_host_source(self):
        self.assertEqual(validate_linked_seed_witness(self.seed,self.witness,self.host),self.witness)
    def test_foreign_host_or_seed(self):
        for key,value in [('host',{}),('seed_sha256','0'*64),('qualification',True),('producer_commit','?'),('actual_native_probe',[]),('original_link_stage',{})]:
            with self.subTest(key=key),self.assertRaises(GateError):
                validate_linked_seed_witness(self.seed,dict(self.witness,**{key:value}),self.host)
    def test_mismatched_source_and_extra_archive_member(self):
        for key,value in [('patched_git_tree','0'*40),('source_receipt_sha256','0'*64)]:
            with self.subTest(key=key),self.assertRaises(GateError):
                validate_linked_seed_witness(self.seed,dict(self.witness,**{key:value}),self.host)
        self.create(extra=True)
        with self.assertRaises(GateError):
            validate_linked_seed_witness(self.seed,dict(self.witness,seed_sha256=sha256(self.seed),seed_bytes=self.seed.stat().st_size),self.host)
if __name__=='__main__': unittest.main()
