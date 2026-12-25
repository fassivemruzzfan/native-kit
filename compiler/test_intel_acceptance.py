#!/usr/bin/env python3
"""Negative controls for the actual validators used by the 14.8.2 workflow (no host spoofing)."""
import copy
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from intel_acceptance import (BUILD, GateError, TARGET, choice, direct_rows, exact_host,
                             no_execution, no_rows, read_text, runner_rows)
from qualify_sonoma_1482 import compiler_suite_result


HERE = Path(__file__).resolve().parent
NAME = "demo.greets"


def native_report():
    # Shape calibrated against real pinned CLI output; no test fixture is a macOS execution receipt.
    return dict(target=TARGET, route="query-v2", exit_code=0, ok=True, listed=0, picked=1, executed=1,
                cached=0, passed=1, failed=0, refused=0, omitted=0, skipped=0, refusals=[],
                choices=[dict(name=NAME, engine="native", tier="Pure", cached=False, tape=False, cases=1,
                              refusal="", observation=dict(engine="native", stop="Complete", ran=1,
                                                           budget_reached=False, cutover=""))])


def row(lane="jit", who=NAME, argv="0", status="code(0)", stdout=b"()\n", stderr=b""):
    return "\t".join((lane, who.encode().hex(), argv, status, "false", "false", stdout.hex(), stderr.hex()))+"\n"


def metrics(lane="jit", n=1):
    return (f"runner={lane} pid={222 if lane == 'jit' else 0} cases={n} "
            f"jit_cases={n if lane == 'jit' else 0} standalone={0 if lane == 'jit' else n} "
            "run_ns=100 elapsed_ns=110 backend=dev-macos-x64\n")


class EvidenceTests(unittest.TestCase):
    def test_exact_host_identifies_release_not_deployment_target(self):
        good = dict(kernel="Darwin", machine="x86_64", vendor="GenuineIntel", version="14.8.2",
                    build=BUILD, kernel_build=BUILD, cpu_features="SSE SSE2 SSE3", translated="")
        exact_host(good); exact_host(dict(good, translated="0"))
        for key, wrong in [
            ("kernel", "Linux"), ("machine", "arm64"), ("vendor", "Apple"), ("version", "14.8.1"),
            ("version", "14.8.20"), ("version", "14.8.3"), ("version", "14.0"), ("version", "15.0"),
            ("version", "26.7.3"), ("build", "23J999"), ("kernel_build", "24A99"), ("translated", "1"),
            ("translated", "unknown"), ("cpu_features", "SSE2 VMM AVX"), ("cpu_features", "")]:
            with self.subTest(k=key, v=wrong), self.assertRaises(GateError):
                exact_host(dict(good, **{key: wrong, "MACOSX_DEPLOYMENT_TARGET": "14.8.2"}))

    def test_native_observation_checks_actual_test_not_generic_rc(self):
        good = native_report()
        choice(good, 0, NAME, "native", 1)
        for key, val in (("route", "legacy"), ("target", "x86_64-unknown-linux-gnu"),
                         ("target", "aarch64-apple-darwin"), ("executed", 0), ("executed", True),
                         ("cached", 1), ("picked", 0), ("ok", False), ("exit_code", 2)):
            with self.subTest(key=key, val=val), self.assertRaises(GateError):
                choice(dict(good, **{key: val}), 0, NAME, "native", 1)
        for key, val in (("ran", 0), ("engine", "vm"), ("stop", "Timeout"), ("budget_reached", True),
                         ("cutover", "fallback to another engine")):
            candidate = copy.deepcopy(good); candidate["choices"][0]["observation"][key] = val
            with self.subTest(key=key, val=val), self.assertRaises(GateError):
                choice(candidate, 0, NAME, "native", 1)
        with self.assertRaises(GateError):
            choice(good, 2, NAME, "native", 1, fail=True)

    def test_worker_and_raw_outputs_must_agree(self):
        wire = row(); w = metrics()
        direct_rows(wire, w, "jit", NAME)
        direct_rows(row("exec"), metrics("exec"), "exec", NAME)
        for raw, bad in [(wire, ""), ("", w), (row("exec"), w), (row("jit-shadow"), w),
                         (wire, metrics("exec")), (wire, w.replace("dev-macos-x64", "llvm")),
                         (wire, w.replace(" backend=dev-macos-x64", "")),
                         (wire, w.replace("pid=222", "pid=0")),
                         (wire, w.replace("standalone=0", "standalone=1")), (wire, w.replace("jit_cases=1", "jit_cases=0")),
                         (wire, w.replace("cases=1 ", "cases=1 cases=1 ", 1)),
                         (wire + row("exec"), w), (wire, w + metrics("exec")), (row(who="demo.other"), w),
                         (wire.replace("false", "true", 1), w), (wire.replace("28290a", "f"), w),
                         (row(status="signal(11)"), w), (row(status="code(99)"), w)]:
            with self.subTest(raw=raw, metrics=bad), self.assertRaises(GateError):
                direct_rows(raw, bad, "jit", NAME)

    def test_negative_assertion_actually_ran_once(self):
        badcase = row(status="code(1)", stdout=b"", stderr=b"blood failure: assert failed in demo")
        direct_rows(badcase, metrics(), "jit", NAME, fail=True)
        for raw in ("", row(), badcase + badcase, row(status="code(1)", stderr=b"link error"),
                    badcase.replace("code(1)", "signal(11)")):
            with self.subTest(raw=raw), self.assertRaises(GateError):
                direct_rows(raw, metrics(), "jit", NAME, fail=True)

    def test_signed_runner_cannot_be_llvm_or_a_resident_worker(self):
        ok, signed = row("exec"), metrics("exec")
        for bad in (signed.replace("pid=0", "pid=122"), signed.replace("standalone=1", "standalone=0"),
                    signed.replace("jit_cases=0", "jit_cases=1"), signed.replace("dev-macos-x64", "llvm")):
            with self.subTest(metrics=bad), self.assertRaises(GateError):
                direct_rows(ok, bad, "exec", NAME)

    def test_seed_words_not_just_aggregate_case_count(self):
        seeds = (7,8,9)
        def make(seq):
            return "".join(row(argv=f"0,{s}") for s in seq)
        direct_rows(make(seeds), metrics(n=3), "jit", NAME, seeds=seeds)
        direct_rows(make((8,9,7)), metrics(n=2)+metrics(n=1), "jit", NAME, seeds=seeds)
        for wire in (make((7,7,9)), make((7,8)), make((7,8,9,10)), make((1,2,3)), row()*3,
                     make(seeds).replace("0,9", "1,9")):
            with self.subTest(wire=wire), self.assertRaises(GateError):
                direct_rows(wire, metrics(n=3), "jit", NAME, seeds=seeds)

    def test_one_group_is_not_two_singleton_calls(self):
        runner_rows(metrics(n=2), "jit", 2, one_window=True)
        with self.assertRaises(GateError):
            runner_rows(metrics()+metrics(), "jit", 2, one_window=True)

    def test_refusal_not_a_crash_or_another_refusal_or_cached_test(self):
        why = "tape, search and trace require VM execution"
        r = native_report()
        r.update(ok=False, exit_code=2, passed=0, executed=0, refused=1,
                 refusals=[dict(name=NAME, why=why)])
        c = r["choices"][0]; c["observation"] = None; c["refusal"] = why
        no_execution(r, 2, NAME, lambda w: w == why)
        c["observation"] = dict(stop="Gap", ran=0, detail=why)
        no_execution(r, 2, NAME, lambda w: w == why)
        with self.assertRaises(GateError):
            no_execution(r, 1, NAME, lambda w: w == why)
        with self.assertRaises(GateError):
            no_execution(r, 2, NAME, lambda w: w == "missing toolchain")
        c["observation"]["ran"] = 1
        with self.assertRaises(GateError):
            no_execution(r, 2, NAME, lambda w: w == why)
        c["observation"] = None; c["cached"] = True
        with self.assertRaises(GateError):
            no_execution(r, 2, NAME, lambda w: w == why)

    def test_empty_selection_is_not_a_pass(self):
        empty = dict(native_report(), ok=False, exit_code=2, picked=0, passed=0, executed=0,
                     refused=1, choices=[], refusals=[{"name":"nonexistent", "why":"no matching tests"}])
        no_execution(empty, 2, "nonexistent", lambda w: w == "no matching tests", empty=True)
        with self.assertRaises(GateError):
            no_execution(dict(empty, choices=native_report()["choices"]), 2, "nonexistent",
                         lambda w: w == "no matching tests", empty=True)

    def test_vm_tape_and_jit_are_not_interchangeable(self):
        r = native_report(); c = r["choices"][0]; c.update(engine="vm", cases=8, tape=True)
        c["observation"].update(engine="vm", ran=8)
        choice(r, 0, NAME, "vm", 8, taped=True)
        with self.assertRaises(GateError):
            choice(r, 0, NAME, "native", 8, taped=True)
        with self.assertRaises(GateError):
            choice(r, 0, NAME, "vm", 1, taped=True)

    def test_stale_execution_after_refusal_is_rejected(self):
        with TemporaryDirectory() as td:
            base = Path(td); p = base/"children.tsv"
            no_rows(p); p.write_text(row())
            with self.assertRaises(GateError):
                no_rows(p)
            (base/"link").symlink_to(p)
            with self.assertRaises(GateError):
                read_text(base/"link")

    def test_real_posix_errexit_does_not_fix_negated_grep(self):
        # This is why the upstream-style proof must not use "! grep ...; echo passed".
        old = subprocess.run(["/bin/sh", "-ec", "! printf 'exec\\n' | grep -q '^exec'; printf reached"], capture_output=True)
        self.assertEqual((old.returncode, old.stdout), (0,b"reached"))
        with self.assertRaises(GateError):
            direct_rows(row() + row("exec"), metrics(), "jit", NAME)

    def test_final_upstream_corpus_requires_real_work(self):
        r = native_report()
        self.assertEqual(compiler_suite_result(r)["passed"], 1)
        for update in (dict(cached=1), dict(executed=0, passed=0, picked=0),
                       dict(refused=1), dict(failed=1), dict(target="aarch64-apple-darwin")):
            with self.subTest(update=update), self.assertRaises(GateError):
                compiler_suite_result(dict(r, **update))

    @unittest.skipIf(platform.system()=="Darwin", "Linux wrong-host control")
    def test_linux_cli_never_opens_inputs_or_issues_receipt(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            for cmd in ([HERE/"qualify_sonoma_1482.py", d/"nonexistent-transfer", d/"unused"],
                        [HERE/"qualify_selected_intel.py","--blood", d/"no-compiler", "--evidence", d/"unused"],
                        [HERE/"qualify_sonoma_1482.py","--check-host"]):
                p = subprocess.run([sys.executable, "-B", *cmd], capture_output=True, text=True)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("requires Intel macOS", p.stderr)
                self.assertFalse((d/"unused").exists())


if __name__ == "__main__":
    unittest.main()
