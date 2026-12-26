"""Durable, non-certifying native gate checkpoints.

Each receipt is emitted prospectively by the actual qualifier. No reconstruction
of a lost ledger is supported. A prefix is not a qualification, and recovery
must revalidate raw stages, source and artifacts and run remaining tests.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from intel_acceptance import read_host, require

PREFIX_STAGES=("clone-committed-source","pin-fork-commit","preflight-xcode","preflight-sdk",
 "preflight-node","preflight-rustc","preflight-swift","preflight-ffmpeg","preflight-ffprobe",
 "sdk-toolchain-functional-probes","native-webkit-gui-profiles","link-ir-on-sonoma",
 "native-self-host-seal-and-regressions","identify-compiler","archive-self-built-compiler",
 "install-exact-compiler-archive","installed-compiler-sanitizers","installed-native-compiler-abi",
 "installed-upstream-paired-hot-reload","relocate-and-execute-sdk-ir","complete-native-sdk-make-verify",
 "sdk-mach-o-deployment","compiler-and-sdk-final-import-inventory","live-sonoma-system-imports",
 "final-sdk-checksum","extracted-sdk-clients","extracted-compiler-build-and-dev-modes",
 "selected-role-provider-replacement","selected-test-parity")

def now():
    return datetime.now(timezone.utc).isoformat()

def regular(path):
    require(path.is_file() and not path.is_symlink() and path.resolve()==path,
            "missing, linked or noncanonical checkpoint file: "+str(path))
    return path

def sha256(path):
    h=hashlib.sha256()
    with regular(path).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)

def atomic_bytes(path,data):
    """Publish only complete bytes, exclusively; never replace prior evidence."""
    path=Path(path)
    require(path.parent.is_dir() and not path.parent.is_symlink() and not path.exists()
            and not path.is_symlink(),"checkpoint destination is missing or already exists")
    fd,name=tempfile.mkstemp(prefix=".checkpoint-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        # Link is an exclusive, atomic publication of an already fsynced file.
        # Unlike replace/rename, an existing receipt cannot be overwritten.
        os.link(name,path)
        fsync_dir(path.parent)
    finally:
        os.unlink(name)
        fsync_dir(path.parent)

def atomic_json(path,data):
    atomic_bytes(path,(json.dumps(data,sort_keys=True,indent=2)+"\n").encode("utf-8"))

def env_record(env):
    keys={"HOME","TMPDIR","LC_ALL","PATH","SDKROOT","DEVELOPER_DIR","NODE_INCLUDE","MACOSX_DEPLOYMENT_TARGET",
          "COPYFILE_DISABLE","RUSTC","RUSTUP_HOME","CARGO_HOME","PYTHONDONTWRITEBYTECODE","PYTHONNOUSERSITE",
          "GIT_CONFIG_NOSYSTEM","GIT_CONFIG_GLOBAL","GIT_TERMINAL_PROMPT"}
    keys|={k for k in env if k.startswith(("BLOOD_","BNK_"))}
    # Proxy URLs/credentials or identity variables are neither copied nor hashed.
    return {"recorded":{k:env[k] for k in sorted(keys&env.keys())},
            "unrecorded_keys":sorted(env.keys()-keys)}

def run_stage(logs,label,cmd,cwd,env):
    require(re.fullmatch(r"[a-z0-9-]+",label),"invalid stage label")
    directory=logs/label
    directory.mkdir(mode=0o700)
    fsync_dir(logs)
    argv=[str(x) for x in cmd]
    invocation=dict(format="native-kit-stage-invocation-v1",stage=label,argv=argv,
                    cwd=str(cwd),environment=env_record(env),started_at=now())
    atomic_json(directory/"invocation.json",invocation)
    print(f"[{invocation['started_at']}] {label}; log: {directory}",flush=True)
    with (directory/"stdout").open("xb") as stdout,(directory/"stderr").open("xb") as stderr:
        # If launch raises or a supervisor kills this process, no completion
        # record can be invented; the real invocation and any raw bytes remain.
        rc=subprocess.run(argv,cwd=cwd,env=env,stdout=stdout,stderr=stderr).returncode
        ended=now()
        for f in (stdout,stderr): f.flush(); os.fsync(f.fileno())
    atomic_bytes(directory/"exit-code",f"{rc}\n".encode())
    result=dict(format="native-kit-stage-result-v1",stage=label,started_at=invocation["started_at"],
                ended_at=ended,exit_code=rc,invocation_sha256=sha256(directory/"invocation.json"),
                stdout=sha256(directory/"stdout"),stderr=sha256(directory/"stderr"),
                exit_code_sha256=sha256(directory/"exit-code"))
    atomic_json(directory/"result.json",result)
    return dict(result,result_sha256=sha256(directory/"result.json"))

def read_stage(out,row,*,success=True):
    d=out/"logs"/row["stage"]
    require(set(p.name for p in d.iterdir())=={"invocation.json","result.json","stdout","stderr","exit-code"},
            "incomplete/extra stage files: "+row["stage"])
    result=json.loads(regular(d/"result.json").read_text())
    inv=json.loads(regular(d/"invocation.json").read_text())
    require(result.get("format")=="native-kit-stage-result-v1" and inv.get("format")=="native-kit-stage-invocation-v1" and
            row==dict(result,result_sha256=sha256(d/"result.json")) and
            result["invocation_sha256"]==sha256(d/"invocation.json") and
            result["stdout"]==sha256(d/"stdout") and result["stderr"]==sha256(d/"stderr") and
            result["exit_code_sha256"]==sha256(d/"exit-code") and
            (d/"exit-code").read_text()==f"{result['exit_code']}\n" and
            type(result["exit_code"]) is int and (not success or result["exit_code"]==0) and
            inv["stage"]==result["stage"]==row["stage"] and inv["started_at"]==result["started_at"] and
            isinstance(inv["argv"],list) and inv["argv"] and all(isinstance(a,str) for a in inv["argv"]) and
            datetime.fromisoformat(result["started_at"])<=datetime.fromisoformat(result["ended_at"]),
            "stage evidence changed: "+row["stage"])
    return result

def tracked_tree(root,head,tree,allow_untracked=False):
    def git(*args):
        return subprocess.check_output(["/usr/bin/git","-C",str(root),*args],
          env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
               "GIT_CONFIG_GLOBAL":os.devnull,"GIT_OPTIONAL_LOCKS":"0"},
          stderr=subprocess.DEVNULL)
    require(git("rev-parse","HEAD").decode().strip()==head,"checkpoint checkout changed: "+str(root))
    records=git("ls-tree","-r","-z",tree).split(b"\0")[:-1]
    indexed=git("ls-files","--stage","-z").split(b"\0")[:-1]
    expected=[]; result={}
    for item in records:
        info,name=item.split(b"\t",1); mode,kind,blob=info.split()
        rel=Path(os.fsdecode(name))
        require(not rel.is_absolute() and ".." not in rel.parts and kind==b"blob" and
                mode in (b"100644",b"100755"),"unexpected tracked object")
        p=regular(root/rel); data=p.read_bytes()
        require(hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest().encode()==blob and
                bool(p.stat().st_mode&0o111)==(mode==b"100755"),"tracked byte/mode changed: "+str(rel))
        expected.append(mode+b" "+blob+b" 0\t"+name)
        result[rel.as_posix()]={"sha256":hashlib.sha256(data).hexdigest(),"mode":mode.decode()}
    require(records and sorted(indexed)==sorted(expected),"tracked index changed")
    require(allow_untracked or git("ls-files","--others","-z")==b"","untracked compiler source content")
    return result

def tree_files(root):
    result={}
    require(root.is_dir() and root.resolve()==root,"invalid evidence root")
    for r,dirs,files in os.walk(root,followlinks=False):
        p=Path(r)
        require(all(not (p/d).is_symlink() for d in dirs),"linked evidence dir")
        for name in files:
            f=regular(p/name)
            result[f.relative_to(root).as_posix()]={"sha256":sha256(f),"mode":stat.S_IMODE(f.stat().st_mode)}
    return result

def expected_prefix(transfer):
    return [s for s in PREFIX_STAGES if s!="link-ir-on-sonoma" or transfer.name=="blood-x86_64-ir.tar.gz"]

def write_prefix(out,rev,host,transfer,ledger,artifacts,version,src,corpus,paths):
    """Record only the successfully completed actual prefix after all original inline gates."""
    expected=expected_prefix(transfer)
    require([row["stage"] for row in ledger]==expected and
            set(p.name for p in (out/"logs").iterdir())==set(expected),"incomplete pre-corpus stage roster")
    for row in ledger: read_stage(out,row)
    require(all(a["ended_at"]<=b["started_at"] for a,b in zip(ledger,ledger[1:])),
            "native checkpoint stage chronology regressed")
    require(read_host()==host,"host changed before checkpoint")
    checksum=regular(transfer.parent/"SHA256SUMS.txt")
    digest=sha256(transfer)
    require(checksum.read_bytes()==f"{digest}  {transfer.name}\n".encode(),"checkpoint transfer checksum mismatch")
    source_path=out/"installed/share/native-kit/compiler-source.json"
    source=json.loads(regular(source_path).read_text())
    require(source.get("format")=="native-kit-compiler-source-v1" and re.fullmatch(r"[0-9a-f]{40}",source["upstream"]) and
            re.fullmatch(r"[0-9a-f]{40}",source["patched_git_tree"]),"compiler source receipt malformed")
    require(regular(out/"self-host/COMPILER-SOURCE.json").read_bytes()==source_path.read_bytes() and
            regular(out/"self-host/install/share/native-kit/compiler-source.json").read_bytes()==source_path.read_bytes(),
            "installed source receipt differs from native source")
    require(source["patches"]==[dict(name=p.name,sha256=sha256(p)) for p in sorted((out/"kit/compiler/patches").glob("*.patch"))],
            "compiler source receipt patch list changed")
    compiled=tracked_tree(src,source["upstream"],source["patched_git_tree"])
    kit_tree=tracked_tree(out/"kit",rev,rev,allow_untracked=True)
    built=tree_files(out/"self-host/install"); installed=tree_files(out/"installed")
    # The install script may normalize permission bits, but package content must
    # exactly match the native self-build and both binary execution bits persist.
    require({n:r["sha256"] for n,r in built.items()}=={n:r["sha256"] for n,r in installed.items()} and
            all(os.access(out/"installed"/n,os.X_OK) for n in ("blood","blood-dev")),
            "installed compiler payload does not match actual self-build")
    release=out/"release"
    require(set(p.name for p in release.iterdir())==set(artifacts)|{"SHA256SUMS.txt"} and
            all(sha256(release/n)==h for n,h in artifacts.items()),"release payload changed before checkpoint")
    sdk="BloodNativeKit-macos-x86_64.zip"
    for n in (sdk,sdk+".sha256"):
        require(sha256(out/"kit/dist"/n)==artifacts[n],"SDK package changed before checkpoint")
    evidence={}
    def add(p): evidence[p.relative_to(out).as_posix()]=sha256(p)
    def add_tree(root):
        for rel,rec in tree_files(root).items(): evidence[(root/rel).relative_to(out).as_posix()]=rec["sha256"]
    for n in ("toolchain-probes.json","webkit-runtime.json","compiler-sanitizers.json","direct-program-imports.json",
              "paired-hot-reload/hot-reload-results.json","self-host/COMPILER-SOURCE.json","self-host/self-build.json",
              "selected-tests/host.json"):
        add(out/n)
    for n in ("paired-hot-reload/logs","paired-hot-reload/out-dev","paired-hot-reload/out-release","release","logs"):
        add_tree(out/n)
    selected=out/"selected-tests"
    for d in sorted(selected.iterdir()):
        if d.is_dir() and d.name not in ("workspace","home"): add_tree(d)
    for n in paths: add(out/"kit"/n)
    for n in (sdk,sdk+".sha256"): add(out/"kit/dist"/n)
    add(corpus)
    linked_seed_witness=out/"linked-seed-provenance.json"
    if linked_seed_witness.exists(): add(linked_seed_witness)
    for root,files in ((src,compiled),(out/"kit",kit_tree),(out/"self-host/install",built),(out/"installed",installed)):
        for n,rec in files.items(): evidence[(root/n).relative_to(out).as_posix()]=rec["sha256"]
    report=dict(format="native-kit-sonoma-prefix-checkpoint-v1",qualification=False,gate_commit=rev,
                checkpointed_at=now(),host=host,version=version,compiler_source=source,source_file_count=len(compiled),
                source_receipt_sha256=sha256(source_path),compiler_source_files=compiled,kit_tracked_files=kit_tree,
                transfer={"name":transfer.name,"sha256":digest,"checksums_sha256":sha256(checksum)},
                compiler_sha256=installed["blood"]["sha256"],blood_dev_sha256=installed["blood-dev"]["sha256"],
                installed_files=installed,built_files=built,release_artifacts=artifacts,stages=list(ledger),
                manifest_sha256=sha256(corpus),evidence_sha256=evidence)
    path=out/"prefix-checkpoint.json"
    atomic_json(path,report)
    return dict(path=path.name,sha256=sha256(path))

def verify_prefix(out,transfer,host):
    """Read-only integrity check for future continuation; never grants qualification."""
    r=json.loads(regular(out/"prefix-checkpoint.json").read_text())
    require(r["format"]=="native-kit-sonoma-prefix-checkpoint-v1" and r["qualification"] is False and
            r["host"]==host==read_host() and [x["stage"] for x in r["stages"]]==expected_prefix(transfer) and
            r["transfer"]["name"]==transfer.name and r["transfer"]["sha256"]==sha256(transfer) and
            r["transfer"]["checksums_sha256"]==sha256(transfer.parent/"SHA256SUMS.txt"),"prefix identity changed")
    for row in r["stages"]: read_stage(out,row)
    for rel,digest in r["evidence_sha256"].items():
        p=Path(rel)
        require(not p.is_absolute() and ".." not in p.parts and sha256(out/p)==digest,"prefix evidence changed: "+rel)
    source=r["compiler_source"]
    require(tracked_tree(out/"self-host/source",source["upstream"],source["patched_git_tree"])==r["compiler_source_files"] and
            tracked_tree(out/"kit",r["gate_commit"],r["gate_commit"],allow_untracked=True)==r["kit_tracked_files"] and
            tree_files(out/"installed")==r["installed_files"] and
            tree_files(out/"self-host/install")==r["built_files"],"prefix source or compiler payload changed")
    require(set(p.name for p in (out/"release").iterdir())==set(r["release_artifacts"])|{"SHA256SUMS.txt"},
            "release payload roster changed")
    return r

DB_FENCE=("k2/HEAD","k2-cache/HEAD","k2-cache/accepted-catalog")

def checked_db_files(out):
    db=out/"upstream-core-db"
    return {name:sha256(db/name) for name in DB_FENCE}

def write_load_checkpoint(out,loaded,fence,rows):
    require(loaded.get("head")==loaded.get("evaluated")==fence[0] and loaded.get("generation")==fence[1],
            "load checkpoint missing evaluated source fence")
    require(rows and rows[-1]["stage"]=="upstream-core-source-load","missing actual ordinary full load")
    for row in rows: read_stage(out,row)
    require(json.loads((out/"logs"/rows[-1]["stage"]/"stdout").read_text())==loaded,"load report differs from raw output")
    path=out/"source-load-checkpoint.json"
    atomic_json(path,dict(format="native-kit-sonoma-source-load-checkpoint-v1",qualification=False,
                checkpointed_at=now(),prefix_sha256=sha256(out/"prefix-checkpoint.json"),
                fence=list(fence),db_fence_sha256=checked_db_files(out),stages=rows))
    return dict(path=path.name,sha256=sha256(path))

def write_suite_checkpoint(out,label,spec,flags,summary,fence,row):
    require(row["stage"]=="upstream-"+label and summary["direct"]==spec["tests"] and
            summary["direct_sha256"]==spec["direct_sha256"],"wrong native corpus checkpoint")
    read_stage(out,row)
    load=json.loads((out/"source-load-checkpoint.json").read_text())
    require(load["fence"]==list(fence) and load["db_fence_sha256"]==checked_db_files(out) and
            load["prefix_sha256"]==sha256(out/"prefix-checkpoint.json"),"corpus source fence differs")
    receipts=out/"suite-checkpoints"
    if not receipts.exists():
        receipts.mkdir(mode=0o700); fsync_dir(out)
    require(receipts.is_dir() and receipts.resolve()==receipts,"invalid suite checkpoint directory")
    path=receipts/(label+".json")
    atomic_json(path,dict(format="native-kit-sonoma-suite-checkpoint-v1",qualification=False,
                checkpointed_at=now(),source_load_sha256=sha256(out/"source-load-checkpoint.json"),
                spec=spec,flags=flags,fence=list(fence),summary=summary,stage=row))
    return dict(path=path.relative_to(out).as_posix(),sha256=sha256(path))
