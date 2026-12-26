#!/usr/bin/env python3
"""Paired --export-rt host and --emit dylib hot-reload smoke; no automatic loader claims."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

PLUGIN_PACKAGE = 'Package { name: "app", ffi: .Some { value: Ffi { symbols: ["app_tick"] } } }\n'
PLUGIN = '''namespace app;
@repr(C)
struct State { n: u64@EXTRA@ }
@export("app_tick")
pub fn tick(mut s: State, host_tid: u64) -> u64 {
    assert host_tid != 0u64 && std.perf.thread_id() == host_tid
    let v: Vec<str> = Vec.new()
    let text = "hot reload allocates a real string well beyond inline size"
    v.push(text.clone())
    assert v[0].len() == text.len()
    let arena_len: u64 = provide { Arena } {
        let work: str = ""
        for _ in 0u64..96u64 { work.push("x") }
        work.len()
    }
    assert arena_len == 96u64
    @EXTRA_CODE@
    s.n = s.n + @STEP@u64
    s.n
}
'''
HOST = '''namespace host;
extern service Shim {
    fn run_pair(first: std.ffi.CStr, second: std.ffi.CStr, tid: u64) -> i64 = "run_pair";
}
pub fn main() needs { std.sys.Env, std.sys.Stdio } fails { std.Malformed } {
    let first = std.sys.Env.arg(0u64) ?? ""
    let second = std.sys.Env.arg(1u64) ?? ""
    let tid = std.perf.thread_id()
    let rc = provide { Shim, Arena } {
        Shim.run_pair(std.ffi.CStr.from_str(first)?, std.ffi.CStr.from_str(second)?, tid)
    }
    assert rc == 0i64
    let _ = try { std.sys.Stdio.write_out("HOT_RELOAD_OK\\n")?; true } catch { _ => false }
}
'''
SHIM = r'''#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
struct State { uint64_t n; };
typedef uint64_t (*Tick)(struct State *, uint64_t tid);

static int load_step(const char *path, struct State *s, uint64_t tid, uint64_t expected) {
    void *image = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!image) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
    Tick tick = (Tick)dlsym(image, "app_tick");
    if (!tick) { fprintf(stderr, "dlsym: %s\n", dlerror()); dlclose(image); return 2; }
    uint64_t result = tick(s, tid);
    if (dlclose(image) != 0) return 3;
    if (result != expected || s->n != expected) {
        fprintf(stderr, "state/result mismatch: %llu/%llu (wanted %llu)\n",
                (unsigned long long)s->n, (unsigned long long)result, (unsigned long long)expected);
        return 4;
    }
    return 0;
}
int64_t run_pair(const char *first, const char *second, uint64_t tid) {
    struct State s = {10};
    int rc = load_step(first, &s, tid, 11);
    if (rc) return rc;
    return load_step(second, &s, tid, 14);
}
'''


def need(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", type=Path, help="verified installed compiler")
    p.add_argument("work", type=Path, help="fresh directory for isolated toy build")
    p.add_argument("--linux-reference", action="store_true", help="Linux behavior reference only")
    p.add_argument("--clang", type=Path, help="explicit existing LLVM Clang")
    args = p.parse_args()
    linux = sys.platform == "linux"
    if linux:
        need(args.linux_reference and platform.machine() == "x86_64", "Linux requires explicit reference mode")
        host = dict(system="Linux",machine=platform.machine())
    else:
        need(not args.linux_reference and sys.platform == "darwin" and platform.machine() == "x86_64",
             "native Intel Sonoma 14.8.2 only")
        def read(*cmd):return subprocess.check_output(cmd,text=True).strip()
        host = dict(system="Darwin",machine=platform.machine(),
                    version=read("/usr/bin/sw_vers","-productVersion"),build=read("/usr/bin/sw_vers","-buildVersion"),
                    vendor=read("/usr/sbin/sysctl","-n","machdep.cpu.vendor"),
                    translated=read("/usr/sbin/sysctl","-in","sysctl.proc_translated"))
        need(host["version"]=="14.8.2" and host["build"]=="23J126" and host["vendor"]=="GenuineIntel" and
             host["translated"] in ("","0"),"wrong native target")
    blood = args.compiler.resolve()
    store=blood.parent/"std-store"
    need(blood.is_file() and os.access(blood,os.X_OK) and (store/"sysroot.k2").is_file(),"need installed compiler + std-store")
    area=args.work.resolve(); area.mkdir(mode=0o700)
    for folder in ("home","tmp","logs","ws"): (area/folder).mkdir()
    ws=area/"ws"
    for folder in ("host","app"): (ws/folder).mkdir()
    (ws/"workspace.blood").write_text('Workspace { members: ["app", "host"] }\n')
    (ws/"app/package.blood").write_text(PLUGIN_PACKAGE)
    plugin=ws/"app/main.blood"
    link_os="linux" if linux else "macos"
    (ws/"host/package.blood").write_text('Package { name: "host", entry: "host.main", caps: [.Env, .Stdio], ffi: .Some { value: Ffi { symbols: ["run_pair"], '+link_os+': Link { c_sources: ["shim.c"] } } } }\n')
    (ws/"host/main.blood").write_text(HOST)
    (ws/"host/shim.c").write_text(SHIM)
    env={k:v for k,v in os.environ.items() if k in ("PATH","USER","LOGNAME","DEVELOPER_DIR")}
    env.update(HOME=str(area/"home"),TMPDIR=str(area/"tmp"),LC_ALL="C",BLOOD_CPU="generic",
               BLOOD_STD_STORE=str(store),BLOOD_THREADS="1",BLOOD_JOBS="1",BLOOD_NO_VERDICT_CACHE="1",
               BLOOD_OFFLINE="1",BLOOD_TOOLCHAIN_AUTO="0")
    if not linux:
        env["MACOSX_DEPLOYMENT_TARGET"]="14.0"
        env["SDKROOT"]=read("/usr/bin/xcrun","--sdk","macosx","--show-sdk-path")
    if args.clang:
        env["BLOOD_CC"]=str(args.clang.resolve())
        env["BLOOD_RELEASE_CC"]=env["BLOOD_CC"]
    log=area/"logs"; stages=[]
    def run(label,*cmd):
        start=time.monotonic()
        result=subprocess.run([str(x) for x in cmd],cwd=ws,env=env,capture_output=True,text=True)
        (log/(label+".stdout")).write_text(result.stdout)
        (log/(label+".stderr")).write_text(result.stderr)
        (log/(label+".exit")).write_text(str(result.returncode)+"\n")
        need(result.returncode==0,f"{label} failed ({result.returncode}); see {log}")
        stages.append(dict(stage=label,seconds=round(time.monotonic()-start,2),
                           stdout=sha(log/(label+".stdout")),stderr=sha(log/(label+".stderr"))))
        return result.stdout
    version=json.loads(run("identify",blood,"--json","--version"))["version"]
    modes={}
    for mode in ("dev","release"):
        db=area/("db-"+mode); output=area/("out-"+mode); output.mkdir()
        suffix=".so" if linux else ".dylib"
        image=output/("tick"+suffix); sidecar=image.with_name(image.name+".state-abi.json")
        host_app=output/"host"
        prefix=[blood,"--db",db,"--json","build"]
        flag="--"+mode
        def build(step,extra,tag):
            plugin.write_text(PLUGIN.replace("@STEP@",str(step)).replace("@EXTRA@",extra)
                              .replace("@EXTRA_CODE@", "s.extra = s.extra + 1u64" if extra else ""))
            result=json.loads(run(mode+"-"+tag+"-build",*prefix,"app.tick",flag,"--emit","dylib",
                                  "--state-type","app.State","-o",image))
            need(result.get("ok") is True and result.get("route")=="query-v2","build did not perform query-v2")
            meta=json.loads(sidecar.read_text())
            need(meta.get("schema")=="blood.hot_state_abi.v3" and isinstance(meta.get("hash"),str) and
                 len(meta["hash"])==32 and all(c in "0123456789abcdef" for c in meta["hash"]),
                 "missing real state ABI metadata")
            dest=output/("tick-"+tag+suffix); shutil.copy2(image,dest)
            recorded=dest.with_name(dest.name+".state-abi.json"); shutil.copyfile(sidecar,recorded)
            return dest,json.loads(recorded.read_text())
        a,abi_a=build(1,"","v1")
        b,abi_b=build(3,"","v2")
        need(sha(a)!=sha(b),"behavior change did not replace emitted image")
        need(abi_a==abi_b,"same-state reload changed ABI")
        c,abi_c=build(3,", extra: u64","incompatible")
        need(sha(c)!=sha(b) and abi_c["hash"]!=abi_b["hash"],"changed layout did not change image and state ABI")
        result=json.loads(run(mode+"-host-build",*prefix,"host.main",flag,"--export-rt","-o",host_app))
        need(result.get("ok") is True and result.get("route")=="query-v2","host build did not perform query-v2")
        if not linux:
            for tag,art in (("host",host_app),("v1",a),("v2",b),("incompatible",c)):
                need(run(mode+"-"+tag+"-arch","/usr/bin/lipo","-archs",art).strip()=="x86_64","wrong image architecture")
                run(mode+"-"+tag+"-codesign","/usr/bin/codesign","--verify","--strict",art)
            imports=run(mode+"-host-tls-imports","/usr/bin/nm","-u",a)
            for symbol in ("___blood_tls_addr_tls_tid","___blood_tls_addr_rt_tls","___blood_tls_addr_arena_base"):
                need(symbol in imports,"Darwin plugin didn't import expected host TLS accessor: "+symbol)
            for symbol in ("___blood_arena_base","___blood_rt_tls","___blood_tls_tid"):
                need(not any(line.strip().endswith(symbol) for line in imports.splitlines()),
                     "Darwin plugin imported obsolete direct TLS symbol: "+symbol)
        out=run(mode+"-paired-live-reload",host_app,a,b)
        need(out.splitlines()==["HOT_RELOAD_OK"],"paired state did not survive actual execution")
        modes[mode]=dict(first=sha(a),second=sha(b),incompatible=sha(c),host_sha256=sha(host_app),
                         same_state_abi=abi_a,changed_layout_abi=abi_c,
                         shared_tid=True,host_state_values=[10,11,14],incompatible_not_loaded=True)
    report=dict(scope="Linux reference" if linux else "Intel Sonoma dylib/host smoke only; not full qualification",
                host=host,blood_sha256=sha(blood),version=version,modes=modes,stages=stages)
    (area/"hot-reload-results.json").write_text(json.dumps(report,indent=2)+"\n")
    print("PASS: both host/plugin build profiles, real shared-runtime reload, retained state, changed-layout ABI detected (incompatible image intentionally not loaded)")


if __name__=="__main__":
    try:main()
    except (RuntimeError,OSError,ValueError,KeyError) as exc:sys.exit(str(exc))
