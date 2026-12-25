#!/usr/bin/env python3
"""Find a verified exact-source export; never treat a workflow-level pending queue as an active build."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

REPO = "fassivemruzzfan/native-kit"
RID = 1510255649
PIN = ".github/sonoma-1482-transfer.pin"
CONTROL = ".github/workflows/sonoma-1482-transfer.yml"
HERE = ".github/sonoma-transfer"
FULL = ".github/workflows/intel.yml"

def require(test, message):
    if not test:
        raise ValueError(message)

def pinned(data):
    match = re.fullmatch(rb"([0-9a-f]{40})\n", data)
    require(match, "pin must contain one lowercase full fork commit SHA and a newline")
    return match[1].decode("ascii")

def get(suffix):
    req = urllib.request.Request("https://api.github.com/repos/" + REPO + "/" + suffix,
        headers={"Authorization":"Bearer " + os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)

def same_run(r, path):
    return ((r.get("head_repository") or {}).get("id") == RID and r.get("head_branch") == "main" and
            r.get("path") == path and r.get("event") in ("push", "workflow_dispatch"))

def identity(a, name, run):
    wr = a.get("workflow_run") or {}
    return (a.get("name") == name and not a.get("expired",True) and isinstance(a.get("id"),int)
            and 0 < a.get("size_in_bytes",0) <= 2*1024**3 and
            re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or "") and
            wr.get("id") == run["id"] and wr.get("repository_id") == RID and wr.get("head_repository_id") == RID and wr.get("head_sha") == run["head_sha"])

def select(source, query, current_run):
    name = "sonoma-1482-linux-ir-" + source
    # The dedicated run's head is the pin commit, NOT the source commit; read that run's own pin.
    for a in query("actions/artifacts?per_page=100&name="+name)["artifacts"]:
        wr = a.get("workflow_run") or {}
        if wr.get("head_repository_id") != RID or a.get("expired"):
            continue
        r = query("actions/runs/"+str(int(wr["id"])))
        if not same_run(r, CONTROL) or not identity(a,name,r):
            continue
        if not (r["conclusion"] == "success" or r["id"] == current_run):
            continue
        meta = query("contents/"+PIN+"?ref="+r["head_sha"])
        if meta.get("encoding") != "base64" or pinned(base64.b64decode(meta["content"])) != source:
            continue
        return "dedicated",r["id"],a
    waiting = None
    failed = None
    runs = query("actions/workflows/intel.yml/runs?branch=main&head_sha="+source+"&per_page=100")["workflow_runs"]
    for r in runs:
        if r.get("head_sha") != source or not same_run(r,FULL):
            continue
        run = r["id"]
        jobs = query(f"actions/runs/{run}/jobs?filter=latest&per_page=100")["jobs"]
        linux = next((j for j in jobs if j.get("name") == "bootstrap-linux" and j.get("run_id") == run),None)
        if not linux:  # Especially: 'pending' behind an older FULL workflow, no Linux executor.
            continue
        if linux["conclusion"] == "success":
            candidates = query(f"actions/runs/{run}/artifacts?name=blood-intel-bootstrap&per_page=100")["artifacts"]
            for a in candidates:
                if identity(a,"blood-intel-bootstrap",r):
                    return "full",run,a
        elif linux["status"] in ("queued","in_progress","waiting","pending"):
            waiting=run
        elif linux["conclusion"] in ("failure","timed_out"):
            failed=run
    if waiting is not None:
        return "wait",waiting,None
    if failed is not None:
        return "failed",failed,None
    return "build",0,None

def main():
    require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"]=="refs/heads/main","trusted main only")
    source=pinned(Path(PIN).read_bytes())
    head=os.environ["GITHUB_SHA"]
    require(re.fullmatch(r"[0-9a-f]{40}",head),"invalid workflow source")
    subprocess.run(["git","merge-base","--is-ancestor",source,head],check=True)
    # A pin-only commit is distinct from the fork source it identifies. Refuse stale or mixed source.
    subprocess.run(["git","diff","--exit-code","--quiet",source,head,"--",".",":(exclude)"+PIN,
                    ":(exclude)"+CONTROL,":(exclude)"+HERE+"/**"],check=True)
    deadline=time.monotonic()+65*60; last=None
    while True:
        mode,run,a=select(source,get,int(os.environ["GITHUB_RUN_ID"]))
        if mode!="wait":
            break
        if run!=last:
            print("Following already-scheduled exact Linux exporter:",run,flush=True);last=run
        require(time.monotonic()<deadline,"matching Linux job is still active; no duplicate started")
        time.sleep(60)
    require(mode!="failed",f"exact Linux export already failed in run {run}; diagnose rather than retry unchanged code")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as out:
        for key,val in {"source":source,"mode":mode,"original_run":run,"artifact_id":a["id"] if a else 0,
                        "size":a["size_in_bytes"] if a else 0,"digest":a["digest"].split(":")[1] if a else ""}.items():
            print(f"{key}={val}",file=out)
    print(f"Exact fork source: {source}; mode: {mode}; eligible existing run: {run}.",flush=True)

if __name__ == "__main__":
    try: main()
    except (ValueError,OSError,KeyError,subprocess.CalledProcessError) as e: sys.exit(str(e))
