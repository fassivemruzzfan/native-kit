"""Strict witnesses for the native Intel acceptance gates; no replay/fixture mode in the CLI."""
import os
from pathlib import Path
import re
import subprocess


class GateError(ValueError):
    pass


def require(ok, why):
    if not ok:
        raise GateError(why)


TARGET = "x86_64-apple-darwin"
PRODUCT = "14.8.2"
BUILD = "23J126"


def exact_host(data):
    """Version fields come from OS tools, *not* environment or compiler target."""
    for key, wanted in (("kernel", "Darwin"), ("machine", "x86_64"), ("vendor", "GenuineIntel"),
                        ("version", PRODUCT), ("build", BUILD), ("kernel_build", BUILD)):
        require(data.get(key) == wanted, f"{key}: need {wanted!r}, found {data.get(key)!r}")
    require(data.get("translated") in ("", "0"), "Rosetta or unrecognized translation result")
    features = data.get("cpu_features", "").split()
    require("SSE2" in features and "VMM" not in features,
            "expected physical Intel CPU features, not a reported hypervisor")


def read_host(*, smoke=False):
    u = os.uname()
    require((u.sysname, u.machine) == ("Darwin", "x86_64"),
            f"requires Intel macOS {PRODUCT} ({BUILD}); got {u.sysname} {u.machine}")
    def command(*args):
        # Absolute platform binaries; do not inherit SYSTEM_VERSION_COMPAT or DYLD_*.
        return subprocess.check_output(args, env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                                       "LC_ALL": "C", "SYSTEM_VERSION_COMPAT": "0"},
                                       text=True).strip()
    sc = "/usr/sbin/sysctl"
    sw = "/usr/bin/sw_vers"
    # -i ignores an unknown OID: absence is normal on genuine Intel systems.
    data = dict(kernel=u.sysname, machine=u.machine, kernel_release=u.release,
                vendor=command(sc, "-n", "machdep.cpu.vendor"),
                translated=command(sc, "-in", "sysctl.proc_translated"),
                cpu_features=command(sc, "-n", "machdep.cpu.features"),
                version=command(sw, "-productVersion"), build=command(sw, "-buildVersion"),
                kernel_build=command(sc, "-n", "kern.osversion"))
    if smoke:
        require(data["vendor"] == "GenuineIntel" and data["translated"] in ("", "0")
                and re.fullmatch(r"[0-9]+(?:[.][0-9]+){1,2}", data["version"])
                and int(data["version"].split(".")[0]) >= 14, "smoke still requires native Intel macOS 14+")
    else:
        exact_host(data)
    return data


def require_int(value, expected, label):
    require(type(value) is int and value == expected, f"{label}: expected {expected}, got {value!r}")


def headline(rec, code, *, picked, executed, passed, failed, refused):
    require(rec.get("target") == TARGET and rec.get("route") == "query-v2",
            "wrong target or query route (Linux, ARM, VM test replay and LLVM are not direct Intel witnesses)")
    require(rec.get("ok") is (code == 0), "ok flag disagrees with expected status")
    for key, val in dict(exit_code=code, listed=0, picked=picked, executed=executed, cached=0,
                         passed=passed, failed=failed, refused=refused, skipped=0, omitted=0).items():
        require_int(rec.get(key), val, key)


def choice(rec, rc, name, engine, count, *, fail=False, taped=False, tier="Pure"):
    expected = int(fail)
    require_int(rc, expected, "process exit")
    headline(rec, expected, picked=1, executed=1, passed=int(not fail), failed=expected, refused=0)
    require(rec.get("refusals") == [] and len(rec.get("choices", [])) == 1, "not exactly one real choice")
    c = rec["choices"][0]
    require(c.get("name") == name and c.get("engine") == engine and c.get("tier") == tier
            and c.get("cached") is False and c.get("tape") is taped and not c.get("refusal"),
            f"wrong/cached/declined choice; wanted {name} on {engine} ({tier})")
    require_int(c.get("cases"), count, "planned cases")
    o = c.get("observation")
    require(isinstance(o, dict) and o.get("engine") == engine
            and o.get("stop") == ("Failed" if fail else "Complete")
            and o.get("budget_reached") is False and o.get("cutover") == "",
            "missing or wrong observation, cutover, timeout or incomplete test")
    require_int(o.get("ran"), count, "actual case executions")
    return o


def no_execution(rec, rc, name, why, *, empty=False):
    require_int(rc, 2, "refusal process exit")
    headline(rec, 2, picked=0 if empty else 1, executed=0, passed=0, failed=0, refused=1)
    notices = rec.get("refusals")
    require(isinstance(notices, list) and len(notices) == 1 and notices[0].get("name") == name
            and why(notices[0].get("why", "")), f"wrong refusal for {name}: {notices!r}")
    cs = rec.get("choices")
    if empty:
        require(cs == [], "empty selection unexpectedly contained choices")
    else:
        require(isinstance(cs, list) and len(cs) == 1 and cs[0].get("name") == name
                and cs[0].get("cached") is False, "wrong or cached choice for refusal")
        # Preflight may return no observation, or a typed zero-work gap. Neither is an execution.
        o = cs[0].get("observation")
        require(o is None or (isinstance(o, dict) and o.get("stop") == "Gap" and
                type(o.get("ran")) is int and o["ran"] == 0 and why(o.get("detail", ""))),
                "refusal contained a completed/failed/unknown invocation")


def direct_rows(capture, runners, lane, name, *, seeds=None, fail=False):
    """Check every raw invocation, not any matching line; cross-count all runner windows."""
    require(lane in ("jit", "exec"), "unrecognized required lane")
    n = len(seeds) if seeds is not None else 1
    rows = capture.splitlines()
    require(len(rows) == n, f"{name}: expected {n} raw dispatches, got {len(rows)}")
    dispatch = None
    seen_seeds = []
    for row in rows:
        cols = row.split("\t")
        require(len(cols) == 8, "incomplete raw capture")
        mode, who, argv, status, timeout, truncated, stdout, stderr = cols
        require(mode == lane and who == name.encode().hex(), f"{name}: wrong lane or callee: {mode}/{who}")
        require(re.fullmatch(r"[0-9]+(?:,[0-9]+)*", argv) is not None, "invalid dispatch argv")
        words = [int(w) for w in argv.split(",")]
        if dispatch is None:
            dispatch = words[0]
        require(words[0] == dispatch and len(words) == (1 if seeds is None else 2),
                "wrong case or unexpected/missing seed words")
        if seeds is not None:
            seen_seeds.append(words[1])
        require(status == ("code(1)" if fail else "code(0)") and timeout == truncated == "false",
                f"wrong case result or timeout/truncation: {status}/{timeout}/{truncated}")
        require(all(re.fullmatch(r"(?:[0-9a-f]{2})*", h) for h in (stdout, stderr)), "malformed raw output")
        if fail:
            require(b"assert failed" in bytes.fromhex(stderr).lower(), "failed process was not an assertion")
    if seeds is not None:
        require(sorted(seen_seeds) == sorted(seeds), "missing, extra or repeated seed dispatch")

    runner_rows(runners, lane, n)


def runner_rows(runners, lane, n, *, one_window=False):
    lines = runners.splitlines()
    if one_window:
        require(len(lines) == 1, "expected a single grouped worker window")
    seen = 0
    for line in lines:
        kv = {}
        for token in line.split():
            key, sep, value = token.partition("=")
            require(sep and key and value and key not in kv, "malformed or duplicated runner metric")
            kv[key] = value
        require(kv.get("runner") == lane and kv.get("backend") == "dev-macos-x64",
                "wrong or missing runner/backend: an ordinary executable is not an Intel JIT")
        def num(k):
            require(re.fullmatch(r"(?:0|[1-9][0-9]*)", kv.get(k, "")), f"missing/invalid runner metric {k}")
            return int(kv[k])
        pid, cases, jit, ex = (num(k) for k in ("pid", "cases", "jit_cases", "standalone"))
        num("elapsed_ns"); num("run_ns")
        require(cases > 0 and ((pid > 0 and jit == cases and ex == 0) if lane == "jit"
                                else (pid == 0 and jit == 0 and ex == cases)),
                "mixed worker/standalone counts or wrong process identity")
        seen += cases
    require(seen == n, f"wrong worker dispatch count: saw {seen}, expected {n}")


def read_text(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 16 * 1024 * 1024,
            f"missing/invalid invocation evidence {path.name}")
    return path.read_text(encoding="utf-8")


def no_rows(*paths):
    require(all(not p.exists() or read_text(p) == "" for p in paths), "unexpected native execution evidence")
