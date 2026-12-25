#!/usr/bin/env python3
"""Normal and negative receipt controls; never pretend to have a Darwin runtime."""
import importlib.util,json,os,tempfile,unittest
from pathlib import Path
p=Path(__file__).resolve().with_name('verify_rows.py');s=importlib.util.spec_from_file_location('verify_rows',p)
vr=importlib.util.module_from_spec(s);s.loader.exec_module(vr)

class Rows(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory(); self.old=Path.cwd(); os.chdir(self.tmp.name)
    self.result={'route':'query-v2','ok':True,'picked':1,'executed':1,'passed':1,'failed':0,'refused':0}
    self.raw='jit\t64656d6f2e677265657473\t0\tcode(0)\tfalse\tfalse\t\t\n'
    self.stats='runner=jit pid=51 cases=1 jit_cases=1 standalone=0 run_ns=122 elapsed_ns=211 backend=dev-macos-x64\n'
 def tearDown(self):
    os.chdir(self.old); self.tmp.cleanup()
 def emit(self,raw=None,stats=None):
    Path('x.json').write_text(json.dumps(self.result));Path('x.tsv').write_text(self.raw if raw is None else raw)
    Path('x.stats.runner').write_text(self.stats if stats is None else stats)
 def test_valid(self):
    self.emit();vr.verify('x','jit','pass',1)
 def test_mixed_wrong_stale(self):
    for raw,stats in [(self.raw.replace('jit','exec'),self.stats),(2*self.raw,self.stats),(self.raw,''),
                      (self.raw,self.stats.replace('backend=dev-macos-x64','backend=llvm')),
                      (self.raw,self.stats.replace('pid=51','pid=0')),(self.raw,self.stats.replace('cases=1 jit','cases=2 jit')),
                      (self.raw.replace('code(0)','code(1)'),self.stats),(self.raw.replace('false','true',1),self.stats)]:
        with self.subTest(raw=raw,stats=stats):
            self.emit(raw,stats)
            with self.assertRaises(AssertionError):vr.verify('x','jit','pass',1)
 def test_no_case_may_have_evidence(self):
    self.emit(); self.result.update(ok=False,passed=0);Path('x.json').write_text(json.dumps(self.result))
    with self.assertRaises(AssertionError):vr.verify('x','none','refuse',0)
if __name__=='__main__':unittest.main()
