#!/usr/bin/env python3
"""Execute the actual packaged driver; validate fresh per-invocation K2, child and worker evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from intel_acceptance import (GateError, choice, direct_rows, headline, no_execution,
                             no_rows, read_host, read_text, require, runner_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, required=True, help="installed native compiler with sibling std-store")
    parser.add_argument("--evidence", type=Path, required=True, help="a directory which does not already exist")
    parser.add_argument("--other-intel-smoke", action="store_true",
                        help="non-certifying selected-test development run, allowed on other native Intel releases")
    args = parser.parse_args()
    host = read_host(smoke=args.other_intel_smoke)
    run(args.blood.resolve(), args.evidence.resolve(), host)
    scope = "development smoke only" if args.other_intel_smoke else "selected tests only"
    print(f"Verified Intel selected tests ({scope}): macOS {host['version']} {host['build']}. "
          "Not a full compiler/SDK qualification.")


def run(blood, area, host):
    store = blood.parent / "std-store"
    require(blood.is_file() and os.access(blood, os.X_OK) and (store / "sysroot.k2").is_file(),
            "expected an installed executable and its matching sibling std-store")
    # Every invocation below gets an exclusive directory. There is no way to use old reports.
    area.mkdir(mode=0o700)
    ws = area / "workspace"; ws.mkdir()
    db = ws / "db"; db.mkdir()
    (db / "pack.wal").write_bytes(b"closed\n")
    home = area / "home"; home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLOOD_", "B2_", "DYLD_"))}
    env.update(HOME=str(home), LC_ALL="C", BLOOD_JOBS="1", BLOOD_THREADS="1", BLOOD_CPU="generic",
               BLOOD_NO_VERDICT_CACHE="1", BLOOD_EXPERIMENTAL_MACX64_DIRECT="1",
               BLOOD_DEV_BACKEND="x64", BLOOD_DEV_STRICT="1", BLOOD_STD_STORE=str(store),
               MACOSX_DEPLOYMENT_TARGET="14.0")
    (area / "host.json").write_text(json.dumps(host, indent=2) + "\n")
    # The producer admits only the invoking compiler's PID, not nested compiler processes.
    def command(where, argv, overrides, expected, capture=True):
        where.mkdir(mode=0o700)
        local = dict(env, **overrides, BLOOD_DEV_STATS=str(where / "backend"))
        if capture:
            local["BLOOD_DEV_CAPTURE"] = str(where / "children.tsv")
        with (where/"stdout").open("xb") as out, (where/"stderr").open("xb") as err:
            p = subprocess.run(["/bin/sh", "-c", 'export BLOOD_DEV_CAPTURE_PID=$$; exec "$@"',
                                "_", str(blood)] + list(map(str, argv)),
                               cwd=ws, env=local, stdout=out, stderr=err)
        (where/"exit-code").write_text(str(p.returncode) + "\n")
        require(p.returncode == expected,
                f"{where.name}: expected process exit {expected}, got {p.returncode}; see {where}")
        return p.returncode
    command(area/"new", ["new", "demo"], {}, 0)
    (ws/"workspace.blood").write_text('Workspace { members: ["demo"] }\n')
    salt = uuid.uuid4().hex
    suite = ws/"demo/control_tests.blood"
    good_cases = f'''namespace demo;
test "host" {{
    provide {{ std.sys.SystemEnv }} {{
        assert std.sys.Env.var("FUSION_HOST") == .Some("{salt}")
    }}
}}
test "cohort_plain_a" {{ assert 17u64 + 2u64 == 19u64 }}
test "cohort_plain_b" {{ assert 3u64 * 7u64 == 21u64 }}
test "seeded_native" (seed: u64) {{
    assert seed >= 7u64 && seed < 10u64
}}
test "seeded_tape" (seed: u64, mut t: std.Tape) {{
    let _ = seed
    assert t.pick(2u64) < 2u64
}}
'''
    suite.write_text(good_cases)
    command(area/"check", ["--db", db, "--json", "check"], {}, 0)
    checked = json.loads(read_text(area/"check/stdout"))
    require(checked.get("ok") is True and checked.get("route") == "query-v2", "missing initial K2 check")
    heads = {p: p.read_bytes() for p in (db/"k2/HEAD", db/"k2-cache/HEAD")}
    def sealed():
        require(all(p.read_bytes() == content for p, content in heads.items())
                and not (db/"k2-cache/image/HEAD").exists() and (db/"pack.wal").read_bytes() == b"closed\n",
                "test/refusal changed an accepted K2 HEAD, cache head, or the poisoned legacy store")
    def test(label, selector, flags, overrides, code=0, *, capture=True):
        dest = area/label
        argv = ["--db", db, "--json", "test"] + ([] if selector is None else ["-k", selector]) + flags
        rc = command(dest, argv, overrides, code, capture=capture)
        rec = json.loads(read_text(dest/"stdout"))
        return dest, rec, rc
    def native(label, selector, lane, overrides, *, seeds=None, fail=False, tier="Pure"):
        flags = ["--engine", "native"]
        if seeds is not None:
            flags += ["--seeds", f"{seeds[0]}:{len(seeds)}"]
        d, r, rc = test(label, selector, flags, overrides, int(fail))
        name = "demo." + selector
        n = 1 if seeds is None else len(seeds)
        o = choice(r, rc, name, "native", n, fail=fail, tier=tier)
        require(r.get("requested_engine") == "native", "unexpected engine policy")
        if fail:
            require("assert failed" in o.get("detail", "").lower(), "not a native assertion verdict")
        if seeds is not None:
            require(r.get("source") == "Seeds" and r["choices"][0].get("first") == seeds[0], "wrong seed range")
        direct_rows(read_text(d/"children.tsv"), read_text(d/"backend.runner"), lane, name, seeds=seeds, fail=fail)
        sealed()
    jit = {"BLOOD_DEV_JIT": "1"}
    native("resident-pass", "greets", "jit", jit)
    # This is the first Test in a brand-new DB: it must produce exactly one indexed
    # Darwin Test stream. The capture already proves that the actual case ran on the
    # JIT, not exec/VM. Independently prove the case body and its helper are local,
    # mutable direct machine bodies rather than LLVM code hiding behind that receipt.
    streams = db/"k2-objects/dev-macos-x64/streams"
    products = list(streams.glob("*.bin"))
    require(len(products) == 1, "expected the original Test's sole indexed Intel stream")
    selected = products[0]
    for suffix in (".intel.index", ".intel.receipt"):
        require(selected.with_suffix(suffix).is_file(), "unsealed original Test stream")
    proof = subprocess.run([sys.executable, "-B", str(Path(__file__).parent/"tests/starter-direct/verify_slots.py"),
                            str(selected), "--role", "test", "--controls"], check=True,
                           capture_output=True, text=True)
    result = json.loads(proof.stdout)
    require(set(result["app"]) == {"greet", "greets"} and len(result["rejected"]) == 8,
            "missing selected case/helper or mutation controls")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(selected)], check=True)
    result["selected_sha256"] = hashlib.sha256(selected.read_bytes()).hexdigest()
    result["source_sha256"] = hashlib.sha256((ws/"demo/main.blood").read_bytes()).hexdigest()
    require(result["source_sha256"] == "cbf3b7295cf266a14e7222fd0c73a0d9cfa772e636ddde970025e0735325c175",
            "first resident pass did not use the unmodified pinned upstream starter source")
    (area/"resident-pass/source-bodies.json").write_text(json.dumps(result, indent=2)+"\n")
    for i in (1, 2):
        native(f"resident-no-cohort-{i}", "greets", "jit", dict(jit, BLOOD_TEST_COHORT="0"))
    starter = ws/"demo/main.blood"; good = starter.read_text()
    needle = '== "hello from demo'
    require(good.count(needle) == 1, "upstream starter assertion changed")
    starter.write_text(good.replace(needle, '== "deliberate mismatched result'))
    native("resident-assertion-once", "greets", "jit", jit, fail=True)
    starter.write_text(good)
    # Capturing raw subprocess rows disables upstream's queue grouping. Exercise a separate
    # leg without capture; two passes in a single observed Intel worker window, not two serial runs.
    d, r, rc = test("real-resident-cohort", "cohort_plain", ["--engine", "native"],
                    dict(jit, BLOOD_TEST_COHORT="1"), capture=False)
    headline(r, 0, picked=2, executed=2, passed=2, failed=0, refused=0)
    cs = r.get("choices", [])
    require(len(cs) == 2 and {c.get("name") for c in cs} == {"demo.cohort_plain_a", "demo.cohort_plain_b"},
            "wrong cohort selected")
    for c in cs:
        o = c.get("observation") or {}
        require(c.get("engine") == "native" and c.get("cached") is False and c.get("cases") == 1
                and o.get("engine") == "native" and o.get("stop") == "Complete" and o.get("ran") == 1
                and o.get("cutover") == "", "cohort contained a cached or wrong-engine member")
    runner_rows(read_text(d/"backend.runner"), "jit", 2, one_window=True); sealed()
    native("forced-signed-exec", "greets", "exec", {"BLOOD_DEV_JIT": "0"})
    native("signed-host-visible", "host", "exec", {"FUSION_HOST": salt}, tier="HostEffectful")
    d, r, rc = test("resident-host-refused", "host", ["--engine", "native"],
                    dict(jit, FUSION_HOST=salt), 2)
    no_execution(r, rc, "demo.host", lambda why: "host" in why.lower() and "jit" in why.lower())
    no_rows(d/"children.tsv", d/"backend.runner"); sealed()
    native("resident-three-seeds", "seeded_native", "jit", jit, seeds=(7, 8, 9))

    # Upstream's ordinary (non-prop) std.Tape is VM-only by design. Forcing native here
    # and reporting a JIT pass would be a compatibility *regression*.
    d, r, rc = test("canonical-tape", "seeded_tape", [], {}, 0)
    c = r["choices"][0]; n = c["cases"]
    require(type(n) is int and n > 0, "empty default Tape span")
    obs = choice(r, rc, "demo.seeded_tape", "vm", n, taped=True)
    require(obs.get("steps", 0) > 0, "no VM execution for canonical Tape")
    no_rows(d/"children.tsv", d/"backend.runner")
    d, r, rc = test("native-tape-refused", "seeded_tape", ["--engine", "native"], {}, 2)
    no_execution(r, rc, "demo.seeded_tape", lambda why: why == "tape, search and trace require VM execution")
    no_rows(d/"children.tsv", d/"backend.runner"); sealed()

    # A false assertion must be a real VM failure with a replay token; reduction may change
    # draws, but replay must re-execute the same named test and seed and fail again.
    suite.write_text(good_cases.replace("t.pick(2u64) < 2u64", "t.pick(2u64) >= 2u64"))
    d, r, rc = test("tape-fails", "seeded_tape", ["--engine", "vm", "--seeds", "7:1"], {}, 1)
    o = choice(r, rc, "demo.seeded_tape", "vm", 1, taped=True, fail=True)
    require(o.get("seed") == 7 and "assertion_failed" in o.get("detail", ""), "not the expected Tape failure")
    token = o.get("reduced") or o.get("original")
    require(isinstance(token, str) and token.startswith("bt1_"), "no replayable Tape token")
    no_rows(d/"children.tsv", d/"backend.runner")
    d, r, rc = test("tape-replay-fails", None, ["--engine", "vm", "--replay", token], {}, 1)
    o = choice(r, rc, "demo.seeded_tape", "vm", 1, taped=True, fail=True)
    require(r.get("source") == "Replay" and r.get("replay") == token and o.get("seed") == 7
            and "assertion_failed" in o.get("detail", ""), "replay did not reproduce the failure")
    no_rows(d/"children.tsv", d/"backend.runner")
    suite.write_text(good_cases)
    d, r, rc = test("empty-selection", "nonexistent", [], {}, 2)
    no_execution(r, rc, "nonexistent", lambda why: why == "no matching tests", empty=True)
    no_rows(d/"children.tsv", d/"backend.runner"); sealed()


if __name__ == "__main__":
    try:
        main()
    except (GateError, OSError, ValueError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Intel selected-test gate stopped: {exc}")
