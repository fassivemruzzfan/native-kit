#!/usr/bin/env python3
"""Synthetic source-load acceptance controls; never a native receipt."""
import copy
import unittest

from intel_acceptance import GateError, TARGET
from sonoma_corpus import qualify_staged_then_full

HEAD = 'b' * 64
ZERO = '0' * 64
PACKAGES = ['blood', 'std'] + [f'test-package-{i}' for i in range(150)]


def reports():
    # Load reports do not currently emit the target. The enclosing host gate
    # and subsequent test reports independently establish the native target.
    staged = dict(route='query-v2', stage='load', ok=True, packages=list(PACKAGES),
                  head=HEAD, evaluated=HEAD, generation=1, roots=ZERO,
                  bindings=ZERO, causes=ZERO, answers=ZERO, diagnostics=[],
                  defs=206106, records=206106, rechecked=0, producers=0,
                  pages=0, rebuilds=0, seal_hit=False, cold=False)
    checked = dict(staged, packages=list(PACKAGES), stage='check', roots='c'*64,
                   bindings='d'*64, causes='e'*64, answers='f'*64,
                   rechecked=206106, producers=618318, pages=1024,
                   rebuilds=1, records=0)
    return staged, checked


class StagedLoadTests(unittest.TestCase):
    def test_staging_then_real_complete_check_same_source_fence(self):
        staged, checked = reports()
        self.assertEqual(qualify_staged_then_full(staged, checked), (HEAD, 1))
        checked['packages'].reverse()
        self.assertEqual(qualify_staged_then_full(staged, checked), (HEAD, 1))

    def test_staged_only_and_sealed_or_unchecked_check_cannot_pass(self):
        staged, checked = reports()
        with self.assertRaises(GateError):
            qualify_staged_then_full(staged, staged)
        for edits in (dict(roots=ZERO), dict(roots='dead'), dict(rechecked=0),
                      dict(rechecked=True), dict(seal_hit=True), dict(ok=False),
                      dict(stage='load'), dict(route='legacy'), dict(roots=ZERO,
                           rechecked=0, producers=0, pages=0, rebuilds=0)):
            with self.subTest(edits=edits), self.assertRaises(GateError):
                qualify_staged_then_full(staged, dict(checked, **edits))

    def test_stage_must_be_ingest_only_and_uncached(self):
        for edits in (dict(stage='check'), dict(route='legacy'), dict(ok=False),
                      dict(roots='c'*64), dict(roots='dead'), dict(rechecked=1),
                      dict(seal_hit=True), dict(generation=2), dict(generation=True),
                      dict(head='dead'), dict(evaluated='a'*64)):
            staged, checked = reports()
            with self.subTest(edits=edits), self.assertRaises(GateError):
                qualify_staged_then_full(dict(staged, **edits), checked)

    def test_complete_package_set_required_both_stages(self):
        for packages in (PACKAGES[2:], PACKAGES[1:], [PACKAGES[0]] + PACKAGES[2:],
                         PACKAGES[:-1], PACKAGES[:-1] + ['blood'],
                         PACKAGES[:-1] + ['unexpected-package']):
            staged, checked = reports()
            with self.subTest(packages=len(packages)), self.assertRaises(GateError):
                qualify_staged_then_full(dict(staged, packages=packages), checked)
            with self.subTest(packages=len(packages)), self.assertRaises(GateError):
                qualify_staged_then_full(staged, dict(checked, packages=packages))
        staged, checked = reports()
        for missing in ('blood', 'std'):
            bad = [x for x in PACKAGES if x != missing] + ['replacement']
            with self.subTest(missing=missing), self.assertRaises(GateError):
                qualify_staged_then_full(dict(staged, packages=bad),
                                         dict(checked, packages=bad))
        for short in (PACKAGES[:-1], PACKAGES[:-1] + ['blood']):
            with self.subTest(short=len(short)), self.assertRaises(GateError):
                qualify_staged_then_full(dict(staged, packages=short),
                                         dict(checked, packages=short))

    def test_edited_source_stale_evaluation_and_generation_rejected(self):
        staged, checked = reports()
        for edits in (dict(head='a'*64, evaluated='a'*64),
                      dict(head='a'*64), dict(evaluated='a'*64),
                      dict(generation=2), dict(generation=True), dict(generation=0)):
            with self.subTest(edits=edits), self.assertRaises(GateError):
                qualify_staged_then_full(staged, dict(checked, **edits))
        with self.assertRaises(GateError):
            qualify_staged_then_full(dict(staged, generation=2),
                                     dict(checked, generation=2))

    def test_explicit_wrong_target_cannot_be_accepted(self):
        staged, checked = reports()
        for target in ('aarch64-apple-darwin', 'x86_64-unknown-linux-gnu'):
            with self.subTest(target=target), self.assertRaises(GateError):
                qualify_staged_then_full(dict(staged, target=target), checked)
            with self.subTest(target=target), self.assertRaises(GateError):
                qualify_staged_then_full(staged, dict(checked, target=target))
        self.assertEqual(qualify_staged_then_full(dict(staged, target=TARGET),
                                                 dict(checked, target=TARGET)), (HEAD, 1))


if __name__ == '__main__':
    unittest.main()
