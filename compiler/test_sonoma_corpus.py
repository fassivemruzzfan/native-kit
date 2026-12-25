#!/usr/bin/env python3
"""Bounded source/receipt controls only. Never produces a host qualification receipt."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from intel_acceptance import GateError, TARGET
from sonoma_corpus import SCOPES, WIRING, compiler_suite_result, corpus_plan, names_hash, qualify_load

FENCE = ('b'*64, 9)
NAME = 'demo.focus'
SPEC = dict(tests=1, direct_sha256=names_hash([NAME]))


def row(name=NAME):
    return dict(id='7:1', name=name, reason='Direct', depth=0, cached=False, refusal='', engine='native',
                cases=1, tier='Pure', tape=False, fibers=False, process=False,
                observation=dict(engine='native', stop='Complete', ran=1, cutover='', budget_reached=False))


def report():
    return dict(target=TARGET, route='query-v2', head=FENCE[0], evaluated=FENCE[0],generation=9,
                compiler_hash='0'*64, requested_engine='auto', source='Default', listing=False,
                ok=True, exit_code=0, listed=0, omitted=0, picked=1, executed=1, cached=0,
                failed=0, passed=1, refused=0, skipped=0, choices=[row()], exclusions=[], refusals=[])


class CorpusTests(unittest.TestCase):
    def test_reject_counts_without_complete_named_children(self):
        good = report()
        self.assertEqual(compiler_suite_result(good,SPEC,FENCE)['direct'],1)
        for k,v in [('picked',True),('omitted',2),('skipped',9),('listed',1),('cached',1),('passed',0),
                    ('failed',2),('refused',1),('exit_code',False),('ok',False),('listing',True),('target','aarch64-apple-darwin'),
                    ('target','x86_64-unknown-linux-gnu'),('requested_engine','vm'),('compiler_hash','unknown'),
                    ('source','Replay'),('head','c'*64),('evaluated','c'*64),('generation',True),('choices',[]),
                    ('refusals',[{'name':'ignored','why':'forgotten'}])]:
            with self.subTest(k=k,v=v), self.assertRaises(GateError):
                compiler_suite_result(dict(good,**{k:v}),SPEC,FENCE)
        for k,v in [('name','demo.different'),('depth',1),('reason','ForcedAll'),('cases',0),('cached',True),
                    ('observation',None),('id',''),('refusal','skipped')]:
            bad = copy.deepcopy(good); bad['choices'][0][k]=v
            with self.subTest(k=k), self.assertRaises(GateError): compiler_suite_result(bad,SPEC,FENCE)
        for k,v in [('engine','vm'),('stop','Gap'),('ran',0),('ran',True),('budget_reached',True),('cutover','mismatched')]:
            bad=copy.deepcopy(good); bad['choices'][0]['observation'][k]=v
            with self.subTest(k=k), self.assertRaises(GateError): compiler_suite_result(bad,SPEC,FENCE)
        with self.assertRaises(GateError): compiler_suite_result(good,dict(SPEC,tests=2544),FENCE)

    def test_count_substitution_duplicated_ids_and_missing_direct_declarations(self):
        a=report(); spec=dict(tests=2,direct_sha256=names_hash([NAME,'demo.b']))
        a.update(passed=2,picked=2,executed=2); a['choices'].append(dict(row('demo.b'),id='7:2'))
        compiler_suite_result(a,spec,FENCE)
        for updates in (dict(id='7:1'),dict(name=NAME),dict(name='unexpected'),dict(reason='TransitiveDef',depth=1)):
            bad=copy.deepcopy(a); bad['choices'][1].update(updates)
            with self.subTest(updates=updates), self.assertRaises(GateError): compiler_suite_result(bad,spec,FENCE,reaching=True)

    def test_upstream_all_reaching_optional_foreign_platform_only(self):
        a=report(); a.update(passed=2,picked=2,executed=2); a['choices'].append(dict(row('demo.other'),id='7:3',reason='TransitiveDef',depth=1))
        a.update(exclusions=[dict(name='demo.linux test',why='target os mismatch (requires linux)')],skipped=1)
        self.assertEqual(compiler_suite_result(a,SPEC,FENCE,reaching=True)['transitive'],1)
        with self.assertRaises(GateError): compiler_suite_result(a,SPEC,FENCE)
        for why in ['known gap','target os mismatch (requires macos)','target os mismatch (requires windows, macos)', '']:
            a['exclusions'][0]['why']=why
            with self.subTest(why=why), self.assertRaises(GateError): compiler_suite_result(a,SPEC,FENCE,reaching=True)

    def test_legitimate_default_engine_cutover_not_a_jit_claim(self):
        a=report(); c=a['choices'][0]; c['engine']='vm'; c['observation']['cutover']='VM gap'; c['tier']='Sandboxed'
        self.assertEqual(compiler_suite_result(a,SPEC,FENCE)['engines'],{'native':1})
        for update in [dict(tier='HostEffectful'),dict(tape=True),dict(fibers=True),dict(process=True)]:
            b=copy.deepcopy(a); b['choices'][0].update(update)
            with self.subTest(update=update), self.assertRaises(GateError): compiler_suite_result(b,SPEC,FENCE)

    def test_test_bearing_frozen_source(self):
        good=dict(head=FENCE[0],evaluated=FENCE[0],generation=9,stage='check',ok=True,route='query-v2',packages=['blood','std'])
        self.assertEqual(qualify_load(good),FENCE)
        for k,v in [('generation',0),('generation',True),('evaluated','a'*64),('packages',['std']),('packages',['blood']),('stage','build'),('head','dead')]:
            with self.subTest(k=k), self.assertRaises(GateError): qualify_load(dict(good,**{k:v}))

    def test_shipped_inventory_and_upstream_selection_shape(self):
        path=Path(__file__).resolve().parent/'sonoma-corpus.json'; manifest=json.loads(path.read_text())
        self.assertEqual({k:sum(e['tests'] for e in v) for k,v in manifest['scopes'].items()},
                         dict(query=875,store=166,arm=82,x64=129,ownership=1188,drive=99,std=4,wiring=1))
        with TemporaryDirectory() as td:
            src=Path(td)
            for specs in manifest['scopes'].values():
                for spec in specs:
                    for f in spec['files']:
                        p=src/f; p.parent.mkdir(parents=True,exist_ok=True);p.touch()
            plan=corpus_plan(src,manifest)
            self.assertEqual(sum(i[1]['tests'] for i in plan),2544)
            self.assertTrue(all(i[1]['tests']<=160 for i in plan if not i[0].startswith('ownership')))
            self.assertEqual([i[0] for i in plan if '--all-reaching' in i[2]],['ownership-01'])
            self.assertEqual([i[2] for i in plan if i[0].startswith('wiring')],[['-k',WIRING,'--exact']])
            (src/SCOPES['ownership']/'strict_tests.blood').unlink()
            with self.assertRaises(GateError): corpus_plan(src,manifest)


if __name__ == '__main__': unittest.main()
