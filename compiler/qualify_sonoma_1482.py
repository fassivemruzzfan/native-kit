#!/usr/bin/env python3
"""Qualify exactly one native-kit commit on Intel macOS 14.8.2, starting from a matching trusted transfer."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

from intel_acceptance import GateError, read_host, require
from sonoma_corpus import compiler_suite_result, corpus_plan, qualify_staged_then_full
from qualification_checkpoint import (run_stage, write_prefix, verify_prefix, write_load_checkpoint,
                                      write_suite_checkpoint, read_stage, atomic_json, atomic_bytes)


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def check_hot_reload_result(report, host, compiler_digest, version):
    """Bind actual paired plugin/host runs, not a Linux reference or a cdylib compile."""
    require(report.get("blood_sha256") == compiler_digest and report.get("version") == version and
            all(report.get("host", {}).get(k) == host[k] for k in ("machine", "version", "build", "vendor")) and
            report.get("host", {}).get("system") == "Darwin", "hot reload used a different host or compiler")
    modes = report.get("modes", {})
    require(set(modes) == {"dev", "release"}, "both dylib modes must actually run")
    for mode, m in modes.items():
        images = [m.get(k, "") for k in ("first", "second", "incompatible", "host_sha256")]
        require(all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{64}", x) for x in images) and
                len(set(images)) == 4 and m.get("shared_tid") is True and m.get("incompatible_not_loaded") is True and
                m.get("host_state_values") == [10, 11, 14], mode + ": missing distinct real reload evidence")
        abis = [m.get(k, {}) for k in ("same_state_abi", "changed_layout_abi")]
        require(all(a.get("schema") == "blood.hot_state_abi.v3" and 'hash' in a and
                    isinstance(a['hash'], str) and re.fullmatch(r"[0-9a-f]{32}", a['hash']) for a in abis) and
                abis[0]['hash'] != abis[1]['hash'], mode + ": missing state layout change witness")


def write_distribution_sums(release, expected):
    """Bind the files tested by the gate, not freshly computed hashes of whatever is present."""
    manifest = release/"SHA256SUMS.txt"
    require(not manifest.is_symlink(), "unexpected checksum manifest link")
    names = {f.name for f in release.iterdir()}
    require(names - {manifest.name} == set(expected), "wrong files in the release folder")
    for name, digest in expected.items():
        path = release/name
        require(not path.is_symlink() and path.is_file() and sha256(path) == digest,
                f"changed release payload: {name}")
    manifest.write_text("".join(f"{expected[name]}  {name}\n" for name in sorted(expected)),
                        encoding="ascii")


def stage_sdk_sidecar(sdk, release, digest):
    sidecar = sdk.with_name(sdk.name+".sha256")
    want = f"{digest}  {sdk.name}\n".encode("ascii")
    require(sidecar.read_bytes() == want, "SDK sidecar must name the exact shipped ZIP and digest")
    shutil.copyfile(sidecar, release/sidecar.name)
    return sidecar.name, hashlib.sha256(want).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def validate_linked_seed_witness(transfer, witness, host):
    """Bind separately verified native-link evidence, not a new link claim.

    The trusted local witness is produced from the prior actual guarded link
    stage and authentic receiver. This check independently binds it to the
    exact seed bytes, the real host and the compiler source receipt. Native
    bootstrap still re-applies every upstream patch and authenticates the
    receipt before executing/signing the seed.
    """
    require(transfer.name == "blood-x86_64.tar.gz" and
            witness.get("format") == "native-kit-linked-seed-provenance-v1" and
            witness.get("qualification") is False and witness.get("host") == host and
            witness.get("seed_sha256") == sha256(transfer) and witness.get("seed_name") == transfer.name and
            type(witness.get("seed_bytes")) is int and witness["seed_bytes"] == transfer.stat().st_size,
            "wrong linked-seed witness or host")
    for key in ("producer_commit", "original_gate_commit", "qualification_gate_commit", "patched_git_tree"):
        require(re.fullmatch(r"[0-9a-f]{40}", witness.get(key, "")), "invalid linked-seed " + key)
    for key in ("transfer_sha256", "source_receipt_sha256", "seed_member_sha256", "seed_checksums_sha256", "verifier_sha256"):
        require(re.fullmatch(r"[0-9a-f]{64}", witness.get(key, "")), "invalid linked-seed " + key)
    with tarfile.open(transfer, "r:gz") as tf:
        members = tf.getmembers()
        require(len(members) == 3 and {m.name for m in members} ==
                {"blood", "UPSTREAM_REV", "COMPILER-SOURCE.json"} and
                all(m.isfile() and 0 < m.size <= 2 * 1024**3 for m in members),
                "unexpected linked seed archive contents")
        m = tf.getmember("COMPILER-SOURCE.json")
        require(m.size <= 256 * 1024, "oversized seed source receipt")
        payload = {}
        for member in members:
            h = hashlib.sha256()
            with tf.extractfile(member) as f:
                for block in iter(lambda: f.read(1024 * 1024), b""): h.update(block)
            payload[member.name] = {"sha256":h.hexdigest(),"bytes":member.size}
        source_bytes = tf.extractfile(m).read()
    source_doc = json.loads(source_bytes)
    require(payload == witness.get("seed_members") and payload["blood"]["sha256"] == witness["seed_member_sha256"] and
            sha256(transfer.parent/"SHA256SUMS.txt") == witness["seed_checksums_sha256"] and
            hashlib.sha256(source_bytes).hexdigest() == witness["source_receipt_sha256"] and
            source_doc == witness.get("source_receipt") and source_doc.get("patched_git_tree") == witness["patched_git_tree"],
            "linked-seed witness does not identify archive source receipt")
    link = witness.get("original_link_stage", {})
    require(link.get("stage") == "link-ir-on-sonoma" and link.get("exit_code") == 0 and
            re.fullmatch(r"[0-9a-f]{64}",link.get("result_sha256","")), "missing actual native link witness")
    probes = witness.get("actual_native_probe", [])
    require(isinstance(probes,list) and [p.get("stage") for p in probes] ==
            ["original-seed-macho","original-seed-signature","sign-isolated-seed-copy",
             "signed-seed-macho","signed-seed-signature","signed-seed-version"] and
            all(type(p.get("exit_code")) is int and p["exit_code"] == 0
                for p in probes if p.get("stage") != "original-seed-signature") and
            witness.get("actual_seed_version",{}).get("ok") is True,
            "missing actual native seed checks")
    return witness


def qualify(transfer, out, host, linked_seed_provenance=None):
    repo = Path(__file__).resolve().parents[1]
    require(transfer.is_file() and transfer.name in ("blood-x86_64-ir.tar.gz", "blood-x86_64.tar.gz"),
            "expected a trusted matched bootstrap transfer with its original filename")
    require((transfer.parent/"SHA256SUMS.txt").is_file(), "transfer SHA256SUMS.txt missing")
    require(repo not in out.parents and repo != out, "use a new work directory outside the native-kit checkout")
    required_tools = ["bash", "git", "make", "clang", "jq", "node", "rustc", "swift", "ffmpeg", "ffprobe", "python3"]
    resolved = {cmd: shutil.which(cmd) for cmd in required_tools}
    require(all(resolved.values()), "prerequisites not on PATH: " + ", ".join(k for k, v in resolved.items() if not v))
    # Allow only tool locations and proxy settings, not inherited compiler/make/Python directives,
    # git credentials or developer caches. Rust's preinstalled toolchain can live under the
    # caller's home, so keep its discovery paths but give tests a fresh HOME and TMPDIR.
    inherited = ("PATH", "USER", "LOGNAME", "DEVELOPER_DIR", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                 "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy")
    env = {k: os.environ[k] for k in inherited if k in os.environ}
    if os.environ.get("NODE_INCLUDE"):
        env["NODE_INCLUDE"] = str(Path(os.environ["NODE_INCLUDE"]).expanduser().resolve())
    home = Path.home()
    env.update(HOME=str(out/"home"), TMPDIR=str(out/"tmp"), LC_ALL="C", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_TERMINAL_PROMPT="0", BLOOD_THREADS="1", BLOOD_JOBS="1", BLOOD_CPU="generic",
               BLOOD_NO_VERDICT_CACHE="1", COPYFILE_DISABLE="1", MACOSX_DEPLOYMENT_TARGET="14.0",
               RUSTC=resolved["rustc"], RUSTUP_HOME=os.getenv("RUSTUP_HOME", str(home/".rustup")),
               CARGO_HOME=os.getenv("CARGO_HOME", str(home/".cargo")))
    seed_witness = None; seed_witness_bytes = None
    if linked_seed_provenance is not None:
        require(linked_seed_provenance.is_file() and not linked_seed_provenance.is_symlink() and
                linked_seed_provenance.stat().st_size <= 1024 * 1024,
                "invalid linked seed provenance file")
        seed_witness_bytes = linked_seed_provenance.read_bytes()
        seed_witness = validate_linked_seed_witness(transfer, json.loads(seed_witness_bytes), host)
    out.mkdir(mode=0o700)   # No existing work/receipts may be reused, including on a retry.
    for p in (out/"logs", out/"home", out/"tmp"):
        p.mkdir(mode=0o700)
    logs = out/"logs"
    rev = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"], env=env, text=True).strip()
    require(re.fullmatch(r"[0-9a-f]{40}", rev), "invalid source commit")
    if seed_witness:
        require(seed_witness["qualification_gate_commit"] == rev, "linked seed witness names another qualification gate")
        for ancestor in (seed_witness["producer_commit"], seed_witness["original_gate_commit"]):
            require(subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, rev],
                    env=env).returncode == 0, "linked seed gate is not an ancestor")
        atomic_bytes(out/"linked-seed-provenance.json", seed_witness_bytes)
    kit = out/"kit"; start = now()
    ledger = []
    def stage(label, cmd, *, cwd=None, extra=None, json_out=False):
        directory = logs/label
        row = run_stage(logs, label, cmd, cwd or out, dict(env, **(extra or {})))
        require(row["exit_code"] == 0, f"{label} failed with exit {row['exit_code']}; {directory}; no qualification issued")
        ledger.append(row)
        if json_out:
            with (directory/"stdout").open() as f:
                return json.load(f)
    stage("clone-committed-source", ["git", "clone", "--no-hardlinks", "--no-checkout", repo, kit])
    stage("pin-fork-commit", ["git", "-C", kit, "checkout", "--detach", rev])
    here = kit/"compiler"
    # The orchestrator itself must be the committed one, not a modified wrapper claiming HEAD.
    for script in ("qualify_sonoma_1482.py", "qualify_selected_intel.py", "intel_acceptance.py", "sonoma_corpus.py", "sonoma-corpus.json", "qualification_checkpoint.py"):
        require((here/script).read_bytes() == (repo/"compiler"/script).read_bytes(), f"uncommitted gate: {script}")
    stage("preflight-xcode", ["/usr/bin/xcrun", "clang", "--version"])
    stage("preflight-sdk", ["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"])
    sdkroot = Path((logs/"preflight-sdk/stdout").read_text().strip())
    require(sdkroot.is_absolute() and (sdkroot/"usr/lib/libSystem.tbd").is_file(), "invalid selected macOS SDK")
    env["SDKROOT"] = str(sdkroot)
    for tool in ("node", "rustc", "swift", "ffmpeg", "ffprobe"):
        stage("preflight-" + tool, [resolved[tool], "-version" if tool.startswith("ff") or tool=="swift" else "--version"])
    stage("sdk-toolchain-functional-probes", [sys.executable, "-B", here/"check_sonoma_toolchain.py",
                                             "--report", out/"toolchain-probes.json"])
    require((out/"toolchain-probes.json").is_file(), "functional toolchain probe receipt missing")
    # Fail before the lengthy compiler bootstrap if there is no working logged-in
    # Quartz/WebKit session, or a named profile cannot survive process restart.
    stage("native-webkit-gui-profiles", [sys.executable, "-B", here/"check_webkit_runtime.py",
                                         "--report", out/"webkit-runtime.json"])
    seed = transfer
    if transfer.name == "blood-x86_64-ir.tar.gz":
        stage("link-ir-on-sonoma", ["bash", here/"bootstrap.sh", "link-ir", transfer, out/"linked"])
        seed = out/"linked/transfer/blood-x86_64.tar.gz"
    build = out/"self-host"
    # Keep upstream self-host semantics unchanged; bound only the supported
    # decoded query-cache budget, in the actual subprocess environment.
    stage("native-self-host-seal-and-regressions", ["bash", here/"bootstrap.sh", "native", seed, build],
          extra={"BLOOD_QUERY_CACHE_MB": "64"})
    built = build/"install"
    if seed_witness:
        # The native stage verified its own reconstructed source, not just
        # the archive. Bind the original seed witness to that actual result.
        actual_source = built/"share/native-kit/compiler-source.json"
        require(sha256(actual_source) == seed_witness["source_receipt_sha256"] and
                json.loads(actual_source.read_text()).get("patched_git_tree") == seed_witness["patched_git_tree"],
                "actual self-host source differs from linked-seed witness")
    version = stage("identify-compiler", [built/"blood", "--json", "--version"], json_out=True).get("version")
    require(isinstance(version, str) and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version), "invalid compiler version")
    release = out/"release"; release.mkdir()
    tar = release/f"blood-{version}-macos-x86_64.tar.gz"
    stage("archive-self-built-compiler", ["/usr/bin/tar", "--format=pax", "--uid", "0", "--gid", "0", "--uname", "root",
          "--gname", "wheel", "--numeric-owner", "--no-xattrs", "-C", built, "-czf", tar,
          "blood", "blood-dev", "std-store", "share", "LICENSE", "README.md", "UNICODE-LICENSE.txt",
          "THIRD-PARTY-NOTICES.md", "UPSTREAM_REV"])
    # The installer and later archive round-trip both require the checksum now,
    # not only after final qualification. This hashes the exact just-built tar.
    installer = release/"install-intel.py"
    shutil.copyfile(here/installer.name, installer)
    artifacts = {tar.name: sha256(tar), installer.name: sha256(here/installer.name)}
    write_distribution_sums(release, artifacts)
    installed = out/"installed"; blood = installed/"blood"
    stage("install-exact-compiler-archive", [sys.executable, "-I", "-B", installer, tar, installed])
    require(sha256(built/"blood") == sha256(blood) and sha256(built/"blood-dev") == sha256(installed/"blood-dev"),
            "installed compiler differs from the packaged native self-build")
    env.update(BLOOD=str(blood), BLOOD_STD_STORE=str(installed/"std-store"), PATH=str(installed)+os.pathsep+env["PATH"])
    sanitizers = out/"compiler-sanitizers.json"
    stage("installed-compiler-sanitizers", [sys.executable, "-B", here/"check_sonoma_sanitizers.py",
          "--blood", blood, "--report", sanitizers])
    san_report = json.loads(sanitizers.read_text())
    require(san_report.get("host") == host and san_report.get("blood_sha256") == sha256(blood) and
            set(san_report["modes"]) == {"asan", "tsan", "ubsan"} and
            all(set(profiles) == {"dev", "release"} and all(row.get("runtime") and row.get("cases_ran") == 1
                for row in profiles.values()) for profiles in san_report["modes"].values()),
            "sanitizer subset did not qualify all six mode/profile pairs with the installed compiler")
    stage("installed-native-compiler-abi", ["bash", here/"test-native-abi.sh"])
    hot_dir = out/"paired-hot-reload"
    stage("installed-upstream-paired-hot-reload", [sys.executable, "-B", here/"test-hot-reload.py", blood, hot_dir])
    hot_report = hot_dir/"hot-reload-results.json"
    check_hot_reload_result(json.loads(hot_report.read_text()), host, sha256(blood), version)
    clang = subprocess.check_output(["/usr/bin/xcrun", "--find", "clang"], env=env, text=True).strip()
    stage("relocate-and-execute-sdk-ir", [sys.executable, "-B", here/"test-portable-ir.py", "--blood", blood,
                                         "--clang", clang, "--kit", kit, "--native-execute"])
    stage("complete-native-sdk-make-verify", ["make", "verify", f"BLOOD={blood}", f"RUSTC={env['RUSTC']}"], cwd=kit)
    paths = ["build/bnk","build/libbnk.dylib","build/bnk.node","build/abi","build/embed","build/background",
             "dist/BloodNativeKit/CBloodNativeKit.xcframework/macos-x86_64/libCBloodNativeKit.a"]
    stage("sdk-mach-o-deployment", ["bash", here/"verify-macho.sh", *paths], cwd=kit)
    stage("compiler-and-sdk-final-import-inventory", [sys.executable, "-B", here/"audit_sonoma.py", "--inspect",
                                                     blood, installed/"blood-dev", *paths], cwd=kit)
    # On this exact kernel, require dyld to bind and materialize each strong two-level Apple
    # import from these final loadable products. The static archive remains covered separately.
    stage("live-sonoma-system-imports", [sys.executable, "-B", here/"check_sonoma_imports.py",
                                         blood, installed/"blood-dev", *[p for p in paths if not p.endswith(".a")]], cwd=kit)
    sdk = kit/"dist/BloodNativeKit-macos-x86_64.zip"
    stage("final-sdk-checksum", ["/usr/bin/shasum", "-a", "256", "-c", sdk.name+".sha256"], cwd=sdk.parent)
    shutil.copyfile(sdk, release/sdk.name)
    artifacts[sdk.name] = sha256(sdk)
    require(artifacts[sdk.name] == sha256(release/sdk.name), "published SDK archive bytes differ from tested archive")
    sidecar_name, sidecar_sha = stage_sdk_sidecar(sdk, release, artifacts[sdk.name])
    artifacts[sidecar_name] = sidecar_sha
    stage("extracted-sdk-clients", [sys.executable, "-B", kit/"tests/sdk.py", release/sdk.name])
    # This re-extracts the exact archive outside its checkout and exercises packaged std, TOML,
    # PGO, ThinLTO, LLVM refusal/cache isolation, direct cold/warm/patch/last-good, provider and worker gates.
    direct_imports = out/"direct-program-imports.json"
    stage("extracted-compiler-build-and-dev-modes", ["bash", here/"verify-compiler-package.sh", tar, build/"source"],
          extra={"BNK_EXACT_DIRECT_IMPORT_REPORT":str(direct_imports)})
    # Generated by the cold direct build before its transient app/provider are removed.
    direct_report = json.loads(direct_imports.read_text())
    require(direct_report.get("host") == host and
            {row["file"] for row in direct_report["inputs"]} == {"live", "libblood_rt_dev.dylib"},
            "missing real cold Program/provider live import evidence")
    stage("selected-role-provider-replacement", [sys.executable, "-B", here/"tests/dev-selected-intel-driver/test.py", build/"source", blood])
    stage("selected-test-parity", [sys.executable, "-B", here/"qualify_selected_intel.py",
                                   "--blood", blood, "--evidence", out/"selected-tests"])
    # Install/SDK clients above exercise the packaged std-store. For the compiler's *own*
    # core tests the test-bearing std source is required (ordinary sealed std omits leaf tests).
    # Load once, run frozen on that same head, and keep fresh verdicts for every invocation.
    src = build/"source"; db = out/"upstream-core-db"
    corpus = here/"sonoma-corpus.json"
    specs = corpus_plan(src, json.loads(corpus.read_text()))
    # Only after every original inline/native prefix check succeeds, seal the
    # actual previously executed stages and exact package/source evidence.
    prefix_checkpoint = write_prefix(out, rev, host, transfer, ledger, artifacts, version, src, corpus, paths)
    # A pinned upstream cache budget, not an engine, source or verdict override.
    # 64 MiB limits decoded block/object payloads (not total compiler RSS).
    source_env = {"BLOOD_STD_STORE": "0", "BLOOD_TEST_TIMEOUT_MS": "120000",
                  "BLOOD_NO_VERDICT_CACHE": "1", "BLOOD_QUERY_CACHE_MB": "64"}
    base = [blood, "--db", db, "--json"]
    require(not db.exists(), "corpus source database must be fresh")
    staged = stage("upstream-core-source-stage", [*base, "load", "--stage-only", "."],
                   cwd=src, extra=source_env, json_out=True)
    # Separate process on the exact same database: stage-only is not a check.
    loaded = stage("upstream-core-source-load", [*base, "load", "."], cwd=src, extra=source_env, json_out=True)
    fence = qualify_staged_then_full(staged, loaded)
    load_checkpoint = write_load_checkpoint(out, loaded, fence, ledger[-2:])
    suite_checkpoints = {}
    suites = {}; compiler_identity = None; direct_ids = set(); direct_names = set()
    for label, spec, flags in specs:
        doc = stage("upstream-"+label, [*base, "--frozen", "test", *flags, *spec["files"]],
                    cwd=src, extra=source_env, json_out=True)
        suites[label] = compiler_suite_result(doc, spec, fence, reaching="--all-reaching" in flags)
        for choice in doc["choices"]:
            if choice["depth"] == 0 and choice["reason"] == "Direct":
                require(choice["id"] not in direct_ids and choice["name"] not in direct_names,
                        "duplicate direct declaration across corpus selections")
                direct_ids.add(choice["id"]); direct_names.add(choice["name"])
        if compiler_identity is None: compiler_identity = suites[label]["compiler_hash"]
        require(suites[label]["compiler_hash"] == compiler_identity, "upstream compiler identity changed between suites")
        suite_checkpoints[label] = write_suite_checkpoint(out, label, spec, flags, suites[label], fence, ledger[-1])
    counts = {k: sum(s[k] for s in suites.values()) for k in ('direct','executed','executed_cases','transitive','skipped')}
    require(len(specs) == 15 and counts["direct"] == len(direct_ids) == len(direct_names) == 2544,
            "incomplete exact direct corpus")
    counts.update(suites=suites, source_head=fence[0], manifest_sha256=sha256(corpus),
                  source_load_policy="separate-staged-ingest-and-full-check", query_cache_mb=64)
    # Bind the final report to its exact host, fork+patch source, input, binaries, outputs and logs.
    # It is an execution log, not a signed third-party attestation; earlier stages never write it.
    require(read_host() == host, "host identity changed during qualification")
    source = installed/"share/native-kit/compiler-source.json"
    # Cover the per-invocation raw/runner rows, semantic JSON, statuses and stderr, not just
    # the parent process that read them. The private database and temporary compiler paths
    # aren't independent witnesses and don't belong in the portable report.
    evidence = out/"selected-tests"
    inner = {}
    for d in sorted(evidence.iterdir()):
        if not d.is_dir() or d.name in ("workspace", "home"):
            continue
        for f in sorted(d.iterdir()):
            if f.is_file() and not f.is_symlink():
                inner[f.relative_to(evidence).as_posix()] = sha256(f)
    require(inner and "resident-assertion-once/children.tsv" in inner and
            "real-resident-cohort/backend.runner" in inner and "tape-replay-fails/stdout" in inner,
            "selected-test evidence missing before final publication")
    require(sha256(out/prefix_checkpoint["path"]) == prefix_checkpoint["sha256"] and
            sha256(out/load_checkpoint["path"]) == load_checkpoint["sha256"] and
            all(sha256(out/ref["path"]) == ref["sha256"] for ref in suite_checkpoints.values()),
            "durable checkpoint evidence changed before qualification")
    for row in ledger: read_stage(out, row)
    verify_prefix(out, transfer, host)
    write_distribution_sums(release, artifacts)
    stage("verify-shippable-download", ["/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS.txt"], cwd=release)
    report = dict(format="native-kit-sonoma-14.8.2-qualification-v1", started=start, ended=now(), host=host,
                  fork_commit=rev, compiler_source=json.loads(source.read_text()), compiler_version=version,
                  upstream_core_counts=counts, input={"name": transfer.name, "sha256": sha256(transfer)},
                  artifacts=artifacts, stages=ledger,
                  checkpoints={"prefix":prefix_checkpoint,"source_load":load_checkpoint,
                               "suites":suite_checkpoints},
                  selected_witness_sha256=inner, toolchain_probe_sha256=sha256(out/"toolchain-probes.json"),
                  webkit_runtime_sha256=sha256(out/"webkit-runtime.json"),
                  direct_program_imports_sha256=sha256(direct_imports),
                  sanitizer_subset_sha256=sha256(sanitizers),
                  paired_hot_reload_sha256=sha256(hot_report),
                  direct_policy="BLOOD_EXPERIMENTAL_MACX64_DIRECT=1; explicit acceptance only")
    if seed_witness:
        report["input"]["linked_seed_provenance"] = {"path":"linked-seed-provenance.json",
            "sha256":sha256(out/"linked-seed-provenance.json")}
    # Incomplete/killed writes cannot leave a final success file.
    atomic_json(out/"qualification.json", report)
    print(f"Qualified {rev} on Intel macOS {host['version']} ({host['build']}); {out/'qualification.json'}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check-host", action="store_true", help="OS/CPU check only; never produces a qualification report")
    p.add_argument("--linked-seed-provenance", type=Path,
                   help="bind separately verified actual link witness when using a trusted native seed archive")
    p.add_argument("transfer", type=Path, nargs="?"); p.add_argument("work", type=Path, nargs="?")
    a = p.parse_args()
    if a.check_host:
        if a.transfer or a.work or a.linked_seed_provenance:
            p.error("--check-host takes no paths")
        print(json.dumps(read_host(), indent=2)); print("Host check only, no compiler or SDK tests run."); return
    if not a.transfer or not a.work:
        p.error("provide a trusted transfer archive and a new, outside-checkout work directory")
    # Refuse a wrong native OS before opening the archive, creating directories, or running builds.
    host = read_host()
    witness = a.linked_seed_provenance.absolute() if a.linked_seed_provenance is not None else None
    qualify(a.transfer.resolve(), a.work.resolve(), host, witness)


if __name__ == "__main__":
    try:
        main()
    except (GateError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Sonoma qualification stopped: {exc}")
