#!/usr/bin/env python3
"""Receive the Devin branch's verified Actions IR ZIP, not the historical main transfer."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import Request, urlopen

from intel_acceptance import read_host, require

REPO = "fassivemruzzfan/native-kit"
REPO_ID = 1510255649
BRANCH = "devin/1798141856-intel-sonoma"
WORKFLOW = ".github/workflows/devin-sonoma-transfer.yml"
JOB = "Export and verify Devin Intel IR"
UPSTREAM = "932e591be5ac93db64bb9fdc52c7ca8322485431"
TAR = "blood-x86_64-ir.tar.gz"
REPO_URL = "https://github.com/" + REPO + ".git"
WEBKIT_CLEANUP_FIX = "2123c175fdfef64397f7f7fd4d124ca7fef1c9e9"
IR_INPUTS = (".gitattributes", ".gitmodules", WORKFLOW, ".github/sonoma-transfer/verify.py",
             "compiler/bootstrap.sh", "compiler/source-receipt.py", "compiler/patches",
             "compiler/host-projection")


def get_json(path):
    # All metadata is public; never read a token or a browser's credentials.
    req = Request("https://api.github.com/repos/" + REPO + "/" + path,
                  headers={"Accept": "application/vnd.github+json", "User-Agent": "native-kit-sonoma-receiver"})
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def metadata(source, run_id, artifact_id, get=get_json):
    require(re.fullmatch(r"[0-9a-f]{40}", source) and run_id > 0 and artifact_id > 0,
            "supply a full fork commit SHA and positive Actions run and artifact IDs")
    run = get("actions/runs/" + str(run_id))
    rr, hr = run.get("repository") or {}, run.get("head_repository") or {}
    require(run.get("id") == run_id and rr.get("id") == hr.get("id") == REPO_ID and
            rr.get("full_name") == hr.get("full_name") == REPO and
            run.get("head_branch") == BRANCH and run.get("head_sha") == source and
            run.get("path") == WORKFLOW and run.get("event") in ("push", "workflow_dispatch") and
            run.get("status") == "completed" and run.get("conclusion") == "success",
            "not a successful exact-source producer on the trusted fork and Devin branch")
    attempt = run.get("run_attempt")
    require(type(attempt) is int and attempt > 0, "missing producer attempt number")
    jobs = get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100").get("jobs", [])
    matches = [j for j in jobs if j.get("run_id") == run_id and j.get("name") == JOB and
               j.get("head_sha") == source and j.get("status") == "completed" and j.get("conclusion") == "success"]
    require(len(matches) == 1, "missing unique successful exact-source Linux export job")
    a = get("actions/artifacts/" + str(artifact_id))
    wr = a.get("workflow_run") or {}
    size = a.get("size_in_bytes")
    artifact_base = "sonoma-devin-linux-ir-" + source
    valid_name = a.get("name") == f"{artifact_base}-{attempt}" or (attempt == 1 and a.get("name") == artifact_base)
    require(a.get("id") == artifact_id and valid_name and
            a.get("expired") is False and wr.get("id") == run_id and wr.get("head_sha") == source and
            wr.get("repository_id") == wr.get("head_repository_id") == REPO_ID and
            type(size) is int and 0 < size <= 2 * 1024**3 and
            re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or ""),
            "expired, foreign, mismatched or unverifiable Actions artifact")
    return dict(repository=REPO, branch=BRANCH, source=source, run_id=run_id, run_attempt=attempt,
                job_id=matches[0]["id"], artifact_id=artifact_id, zip_bytes=size,
                zip_sha256=a["digest"][len("sha256:"):])


def run(args, env):
    subprocess.run([str(a) for a in args], check=True, env=env)


def git(root, args, env):
    run(["git", "-C", root, *args], env)


def git_env(home):
    keep = {"PATH", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "all_proxy", "no_proxy", "DEVELOPER_DIR"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(HOME=str(home), LC_ALL="C", PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


def checked_target(repo, source, target, branch_tip, env, *, native=False):
    # All three are immutable objects. branch_tip came from our fresh HTTPS
    # clone of the allowlisted repo+branch, never from the caller's origin.
    for sha in (source, target, branch_tip):
        require(re.fullmatch(r"[0-9a-f]{40}", sha), "target and producer must be full commit SHAs")
    def check(*args):
        return subprocess.run(["git", "-C", str(repo), *args], env=env, check=False).returncode == 0
    require(check("merge-base", "--is-ancestor", source, target), "qualification source must descend from the producer")
    require(check("merge-base", "--is-ancestor", target, branch_tip), "qualification source is not on the trusted Devin branch")
    require(check("diff", "--no-ext-diff", "--quiet", "--exit-code", source, target, "--", *IR_INPUTS),
            "qualification changes compiler/IR-producing inputs; obtain a new Actions transfer")
    if native:
        require(check("merge-base", "--is-ancestor", WEBKIT_CLEANUP_FIX, target),
                "qualification checkout predates the Sonoma WebKit cleanup fix; "
                "use --qualify-commit with a compatible fixed gate or obtain a new Actions transfer")


def prepare(archive, work, source, provenance, target=None, *, native=False):
    repo = Path(__file__).resolve().parents[1]
    require(work != repo and repo not in work.parents, "use a new work directory outside the checkout")
    require(archive.is_file() and not archive.is_symlink(), "supply the original, regular Actions ZIP")
    work.mkdir(mode=0o700)
    home = work/"home"; home.mkdir(mode=0o700)
    env = git_env(home)
    kit = work/"kit"; patched = work/"blood-source"; transfer = work/"transfer"; evidence = work/"receipts"
    # Pin lineage from the real public branch. Do not trust a local remote URL
    # or any local same-named branch to authorize a later gate commit.
    run(["git", "clone", "--quiet", "--single-branch", "--branch", BRANCH,
         "--no-checkout", REPO_URL, kit], env)
    tip = subprocess.check_output(["git", "-C", str(kit), "rev-parse", "refs/remotes/origin/" + BRANCH],
                                  env=env, text=True).strip()
    target = target or source
    checked_target(kit, source, target, tip, env, native=native)
    gate = kit
    if target != source:
        gate = work/"gate-kit"
        run(["git", "clone", "--quiet", "--no-local", "--no-checkout", kit, gate], env)
        git(gate, ["checkout", "--quiet", "--detach", target], env)
    git(kit, ["checkout", "--quiet", "--detach", source], env)
    verify = kit/".github/sonoma-transfer/verify.py"
    run([sys.executable, "-I", "-B", verify, "unzip", archive, transfer,
         provenance["zip_bytes"], provenance["zip_sha256"]], env)
    # Independently reconstruct the real patched upstream Git tree. A matching hash
    # printed by the tar itself would not establish that this is the Devin queue.
    run(["git", "init", "--quiet", patched], env)
    git(patched, ["fetch", "--quiet", "--depth=1", "--no-tags",
                  "https://github.com/anomalyco/blood.git", UPSTREAM], env)
    git(patched, ["checkout", "--quiet", "--detach", "FETCH_HEAD"], env)
    for p in sorted((kit/"compiler/patches").glob("*.patch")):
        git(patched, ["apply", "--index", "--check", p], env)
        git(patched, ["apply", "--index", p], env)
    # Checks tar safety, inner checksum, deployment, shard inventory, patch list
    # and true patched tree before the generated bootstrap script can run.
    run([sys.executable, "-I", "-B", verify, "inspect", transfer, kit, patched, evidence,
         source, provenance["run_id"]], env)
    summary = json.loads((evidence/"SONOMA-TRANSFER.json").read_text())
    (evidence/"ACTION-ARTIFACT.json").write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n")
    target_info = {"producer_commit":source, "qualification_commit":target, "trusted_branch_tip":tip,
                   "gate_checkout":gate.name, "checked_ir_inputs":list(IR_INPUTS),
                   "transfer_sha256":summary["transfer_sha256"], "target_runtime_tested":False}
    (evidence/"QUALIFICATION-INPUT.json").write_text(json.dumps(target_info, indent=2, sort_keys=True) + "\n")
    return gate, transfer/TAR, summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True, help="full head SHA of the trusted Devin producer")
    p.add_argument("--qualify-commit", help="optional later full Devin SHA with identical IR inputs; default: producer SHA")
    p.add_argument("--run", required=True, type=int, help="GitHub Actions producer run ID")
    p.add_argument("--artifact", required=True, type=int, help="immutable GitHub Actions IR artifact ID")
    p.add_argument("--verify-only", action="store_true", help="check transfer only; never execute IR or qualify a host")
    p.add_argument("zip", type=Path, help="original (unexpanded) GitHub Actions artifact ZIP")
    p.add_argument("work", type=Path, help="new work directory outside checkout")
    a = p.parse_args()
    # Require the actual native host before opening any transfer unless explicitly
    # performing the data-only check. The downstream qualifier checks again.
    if not a.verify_only:
        read_host()
    if a.qualify_commit:
        require(re.fullmatch(r"[0-9a-f]{40}", a.qualify_commit), "qualification commit must be a full SHA")
    provenance = metadata(a.source, a.run, a.artifact)
    work = a.work.expanduser().resolve()
    kit, tar, summary = prepare(a.zip.expanduser().absolute(), work, a.source, provenance,
                                a.qualify_commit, native=not a.verify_only)
    print(f"Verified Linux IR only: {summary['patch_count']} patches, {summary['shards']} shards; "
          f"tree {summary['patched_git_tree']}. No Sonoma runtime has qualified yet.", flush=True)
    if not a.verify_only:
        # Use precisely the validated gate checkout, never the launcher's working tree.
        subprocess.run([sys.executable, "-B", str(kit/"compiler/qualify_sonoma_1482.py"),
                        str(tar), str(work/"result")], check=True)
        final = json.loads((work/"result/qualification.json").read_text())
        require(final.get("fork_commit") == (a.qualify_commit or a.source) and
                final.get("input", {}).get("sha256") == summary["transfer_sha256"],
                "native result does not identify the exact requested gate and validated transfer")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit("Devin transfer stopped: " + str(exc))
