"""The native receipt must cover a live, two-generation host in both build profiles."""
import copy
import unittest
from intel_acceptance import GateError
from qualify_sonoma_1482 import check_hot_reload_result


class HotReloadReceipt(unittest.TestCase):
    def setUp(self):
        self.host = dict(machine='x86_64',version='14.8.2',build='23J126',vendor='GenuineIntel')
        abi=lambda h: dict(schema='blood.hot_state_abi.v3',hash=h*32)
        m=dict(first='1'*64,second='2'*64,incompatible='3'*64,host_sha256='4'*64,
               shared_tid=True,incompatible_not_loaded=True,host_state_values=[10,11,14],
               same_state_abi=abi('5'),changed_layout_abi=abi('6'))
        self.doc=dict(host=dict(system='Darwin',**self.host),version='0.0.22',blood_sha256='7'*64,
                      modes=dict(dev=m,release=copy.deepcopy(m)))

    def check(self,doc):
        check_hot_reload_result(doc,self.host,'7'*64,'0.0.22')

    def test_paired_native_receipt(self): self.check(self.doc)

    def test_foreign_host_wrong_compiler_and_incomplete_mode(self):
        for path,value in [(('host','system'),'Linux'),(('host','build'),'other'),(('blood_sha256',),'8'*64),
                           (('version',),'other'),(('modes',),{'dev':self.doc['modes']['dev']})]:
            d=copy.deepcopy(self.doc); row=d
            for key in path[:-1]: row=row[key]
            row[path[-1]]=value
            with self.subTest(path=path), self.assertRaises(GateError): self.check(d)

    def test_replays_unsafe_state_and_no_runtime(self):
        for field,value in [('second','1'*64),('incompatible','2'*64),('shared_tid',False),
                            ('incompatible_not_loaded',False),('host_state_values',[10,11,11]),
                            ('changed_layout_abi',self.doc['modes']['dev']['same_state_abi'])]:
            d=copy.deepcopy(self.doc);d['modes']['release'][field]=value
            with self.subTest(field=field), self.assertRaises(GateError): self.check(d)

if __name__=='__main__': unittest.main()
