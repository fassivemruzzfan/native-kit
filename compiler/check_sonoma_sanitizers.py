#!/usr/bin/env python3
"""Exercise real sanitizer builds AND selected tests from the installed Intel compiler."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from intel_acceptance import GateError, read_host, require, require_int

HERE = Path(__file__).resolve().parent
MODES = ("asan", "tsan", "ubsan")
LIBS = {m: "libclang_rt." + m + "_osx_dynamic.dylib" for m in MODES}
HOOK = {"asan": re.compile(r"__asan_(?:report_)?load(?:1|N)(?:_noabort)?$"),
        "tsan": re.compile(r"__tsan_(?:(?:unaligned|volatile)_)?read1$"),
        "ubsan": re.compile(r"__ubsan_handle_add_overflow_abort$")}
PRODUCT = {"blood": re.compile(r"^_?blood\$sanprobe_sanprobe\.clean\$[0-9a-f]+$"),
           "c": re.compile(r"^_?nk_san_c$"), "objc": re.compile(r"^_?nk_san_objc$")}


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def run(argv, env, cwd, code=0):
    p = subprocess.run([str(x) for x in argv], cwd=cwd, env=env, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    require(p.returncode == code, f"{Path(argv[0]).name} {list(map(str, argv[1:]))}: "
            f"exit {p.returncode}, expected {code}\n{p.stdout[-2500:]}\n{p.stderr[-3500:]}")
    return p


def check_objects(directory, mode, nm, env, cwd):
    """No relabelled plain build or companion-only instrumentation may prove a Blood pass."""
    found = {}
    for obj in sorted(directory.glob("*.o")):
        symbols = run([nm, "-g", obj], env, cwd).stdout
        defs = re.findall(r"(?m)^\s*(?:[\da-fA-F]+\s+)?[Tt]\s+(\S+)\s*$", symbols)
        uses = re.findall(r"(?m)^\s*U\s+(\S+)\s*$", symbols)
        for kind, pattern in PRODUCT.items():
            if not any(pattern.fullmatch(name) for name in defs):
                continue
            require(kind not in found, f"duplicate {kind} product in fresh {mode} build")
            hits = sorted({s for s in uses if HOOK[mode].search(s)})
            if kind == "blood" and mode == "ubsan":
                require(not any("__ubsan_handle_" in s for s in uses), "UBSan must not claim Blood checks")
            else:
                require(hits, f"{mode}: {kind} object lacks a real memory-read/arithmetic handler")
            found[kind] = {"sha256": sha(obj), "hooks": hits}
    require(found.keys() == PRODUCT.keys(), f"{mode}: missing a real Blood/C/Objective-C object: {list(found)}")
    return found


def load_command(otool, mode):
    # A weak, ID, re-export or LC_RPATH record must not satisfy a required runtime load.
    matches = []
    for block in re.split(r"(?m)^Load command [0-9]+\s*$", otool):
        cmd = re.search(r"(?m)^\s*cmd (LC_\S+)\s*$", block)
        name = re.search(r"(?m)^\s*name (.+?) \(offset [0-9]+\)\s*$", block)
        if cmd and name and Path(name[1]).name in LIBS.values():
            matches.append((cmd[1], name[1]))
    require(len(matches) == 1 and matches[0][0] == "LC_LOAD_DYLIB" and
            Path(matches[0][1]).name == LIBS[mode], f"{mode}: wrong runtime load command: {matches}")
    return matches[0][1]


def live_runtime(stdout, expected):
    lines = stdout.splitlines()
    require(len(lines) == 1 and lines[0].startswith("NK_SAN_IMAGE\t"), "missing unambiguous in-process dyld image")
    p = Path(lines[0].split("\t", 1)[1])
    require(p.is_absolute() and p.is_file() and p.samefile(expected), "did not load the selected Clang runtime file")


def test_witness(doc, target, mode, profile):
    engine = "release" if profile == "release" else "native"
    require(doc.get("target") == target and doc.get("route") == "query-v2" and doc.get("ok") is True and
            doc.get("sanitizer") == mode and doc.get("requested_engine") == engine and doc.get("release") is (profile == "release") and
            doc.get("refusals") == [],
            f"{mode}: wrong target, sanitizer or engine")
    for k, v in dict(exit_code=0, picked=1, executed=1, passed=1, listed=0, cached=0,
                     failed=0, refused=0, skipped=0, omitted=0).items():
        require_int(doc.get(k), v, k)
    rows = doc.get("choices", [])
    require(len(rows) == 1 and rows[0].get("name") == f"sanprobe.{mode} clean" and
            rows[0].get("tier") == "HostEffectful" and rows[0].get("engine") == engine and
            rows[0].get("cached") is False and rows[0].get("refusal") == "", "missing uncached native choice")
    o = rows[0].get("observation") or {}
    require(o.get("engine") == engine and o.get("stop") == "Complete" and
            o.get("budget_reached") is False and o.get("cutover") == "", "missing completed native observation")
    require_int(rows[0].get("cases"), 1, "case count")
    require_int(o.get("ran"), 1, "actual invocations")


def check(blood, linux):
    if linux:
        require((os.uname().sysname, os.uname().machine) == ("Linux", "x86_64"), "Linux x86_64 control only")
        host = {"kernel": "Linux", "machine": "x86_64"}
    else:
        host = read_host()  # Refuses other OS builds, translation and reported VMs.
    require(blood.is_file() and os.access(blood, os.X_OK), "missing installed blood executable")
    with tempfile.TemporaryDirectory(prefix="native-kit-sanitizers-") as tmp:
        root = Path(tmp)
        env = {k: os.environ[k] for k in ("PATH", "DEVELOPER_DIR") if k in os.environ}
        for d in ("home", "tmp"):
            (root/d).mkdir()
        env.update(HOME=str(root/"home"), TMPDIR=str(root/"tmp"), LC_ALL="C", BLOOD_CPU="generic",
                   BLOOD_THREADS="1", BLOOD_JOBS="1", BLOOD_OBJ_CACHE="0", BLOOD_NO_VERDICT_CACHE="1",
                   BLOOD_TEST_CC="clang", BLOOD_RELEASE_CC="clang")
        app = root/"workspace"
        shutil.copytree(HERE/"tests/sonoma-sanitizers", app)
        env["PATH"] = env.get("PATH", os.defpath)
        cfg = {}
        if linux:
            # An unpacked Linux LLVM may need LD_LIBRARY_PATH. Never inherit injection or
            # sanitizer variables on the real Mac. Linux LSan cannot run under ptrace;
            # leak checking is not one of these three instrumentation contracts.
            if "LD_LIBRARY_PATH" in os.environ:
                env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
            cc, nm = os.environ.get("BLOOD_CC") or shutil.which("clang"), shutil.which("nm")
            require(cc and nm, "Linux control requires Clang/its compiler-rt and nm")
            env["ASAN_OPTIONS"] = "detect_leaks=0"
            target = "x86_64-unknown-linux-gnu"
        else:
            xcrun = "/usr/bin/xcrun"
            cc = run([xcrun, "--sdk", "macosx", "--find", "clang"], env, root).stdout.strip()
            nm = run([xcrun, "--find", "nm"], env, root).stdout.strip()
            env.update(SDKROOT=run([xcrun, "--sdk", "macosx", "--show-sdk-path"], env, root).stdout.strip(),
                       MACOSX_DEPLOYMENT_TARGET="14.0")
            resource = Path(run([cc, "-print-resource-dir"], env, root).stdout.strip())/"lib/darwin"
            sdk_version = run([xcrun, "--sdk", "macosx", "--show-sdk-version"], env, root).stdout.strip()
            cfg.update(sdk=sdk_version, deployment="14.0")
            # The selected standalone CLT can work without xcodebuild. Record Xcode when present;
            # never manufacture the reference version from the installed SDK or target floor.
            xcode = subprocess.run(["/usr/bin/xcodebuild", "-version"], env=env, cwd=root,
                                   text=True, capture_output=True, timeout=30)
            cfg["xcode"] = xcode.stdout.strip().splitlines() if xcode.returncode == 0 else None
            target = "x86_64-apple-darwin"
        env["BLOOD_CC"] = str(cc)
        cfg["clang"] = run([cc, "--version"], env, root).stdout.splitlines()[0]
        result = {"scope": "Linux control only" if linux else "native Intel macOS 14.8.2 sanitizer subset",
                  "host": host, "toolchain": cfg, "blood_sha256": sha(blood), "modes": {}, "refusals": {}}
        for mode in MODES:
            directory = root/mode
            directory.mkdir()
            db = directory/"db"
            cli = [blood, "--db", db, "--json"]
            result["modes"][mode] = {}
            for profile in ("dev", "release"):
                exe = directory/("program-"+profile)
                flags = ["--"+profile, "--"+mode]
                build = json.loads(run([*cli, "build", "sanprobe.main", *flags, "-o", exe], env, app).stdout)
                require(build.get("ok") is True and build.get("route") == "query-v2" and exe.is_file(),
                        f"{mode} {profile} build did not publish")
                # The unoptimized named Blood leaf is required. Release may inline/merge it,
                # so demand actual optimized execution instead of pinning optimization decisions.
                objects = check_objects(db/"k2-objects", mode, nm, env, app) if profile == "dev" else None
                runtime = None
                if not linux:
                    run(["/bin/bash", HERE/"verify-macho.sh", exe], env, app)
                    expected = resource/LIBS[mode]
                    require(expected.is_file() and "x86_64" in run(["/usr/bin/lipo", "-archs", expected], env, app).stdout.split(),
                            f"missing selected x86_64 compiler-rt: {expected}")
                    install_name = load_command(run(["/usr/bin/otool", "-l", exe], env, app).stdout, mode)
                    runtime = {"install_name": install_name, "dylib": expected.name, "sha256": sha(expected)}
                e = dict(env, NK_PRINT_SAN_IMAGE="1")
                if mode in ("asan", "tsan"):
                    e["BLOOD_RT_NOCACHE"] = "1"
                # The exit code differs per mode; plain or swapped C OR ObjC
                # instrumentation cannot pass any of the six actual program runs.
                rc = 38 + MODES.index(mode)
                out = run([exe], e, app, code=rc)
                if not linux:
                    live_runtime(out.stdout, expected)
                require(not re.search(r"ERROR: AddressSanitizer|WARNING: ThreadSanitizer|runtime error:", out.stderr),
                        f"{mode}: clean program diagnosed an error")
                selection = run([*cli, "test", "--engine", "native", *flags, "--exact", "-k",
                                 f"sanprobe.{mode} clean", "--timeout", "100"], env, app)
                test_witness(json.loads(selection.stdout), target, mode, profile)
                image_hash = sha(exe)
                result["modes"][mode][profile] = {
                    "objects": objects, "image_sha256": image_hash, "runtime": runtime, "program_exit": rc,
                    "native_test": f"sanprobe.{mode} clean", "cases_ran": 1,
                    "test_stdout_sha256": hashlib.sha256(selection.stdout.encode()).hexdigest()}
                if profile == "dev":
                    # Even a warm, valid LLVM sanitizer binary cannot satisfy strict direct mode.
                    # Enable the experimental Intel gate so disabling the backend isn't the witness.
                    strict = dict(env, BLOOD_EXPERIMENTAL_MACX64_DIRECT="1", BLOOD_DEV_BACKEND="x64")
                    refused = json.loads(run([*cli, "build", "sanprobe.main", *flags, "--no-fallback", "-o", exe],
                                             strict, app, code=1).stdout)
                    message = refused.get("message", "")
                    require(refused.get("ok") is False and refused.get("error") == "host_refused" and
                            "--no-fallback" in message and "LLVM" in message and sha(exe) == image_hash,
                            f"{mode}: strict direct request accepted, refused for the wrong reason, or replaced output")
                    result["refusals"]["strict-"+mode] = message
        cases = (("combined", ["build", "sanprobe.main", "--dev", "--asan", "--tsan"], "at most one sanitizer"),
                 ("bootstrap-ir", ["build", "sanprobe.main", "--emit-ir", "--asan"], "plain bootstrap IR and cannot combine with --asan"),
                 ("vm", ["test", "--engine", "vm", "--tsan"], "--tsan requires native execution"),
                 ("guard", ["test", "--guard", "--ubsan"], "--ubsan cannot combine with --guard"))
        for label, args, reason in cases:
            invalid = root/("rejected-"+label)
            cmd = args + (["-o", invalid] if args[0] == "build" else [])
            doc = json.loads(run([blood, "--db", root/"invalid-db", "--json", *cmd], env, app, code=2).stdout)
            require(doc.get("ok") is False and doc.get("error") == "bad_operand" and doc.get("verb") == args[0] and
                    reason in doc.get("message", "") and not invalid.exists(), f"{label}: wrong refusal: {doc}")
            result["refusals"][label] = doc["message"]
        return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blood", required=True, type=Path, help="newly installed compiler executable")
    ap.add_argument("--report", type=Path, help="new JSON report; written only on full subset success")
    ap.add_argument("--linux-smoke", action="store_true", help="control only; never qualifies Intel macOS")
    args = ap.parse_args()
    if args.report:
        require(not args.report.exists() and not args.report.is_symlink(), "report destination must be new")
    result = check(args.blood.resolve(), args.linux_smoke)
    body = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.report:
        with args.report.open("x") as stream:
            stream.write(body)
    print(body, end="")


if __name__ == "__main__":
    try:
        main()
    except (GateError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Sanitizer gate stopped: {exc}")
