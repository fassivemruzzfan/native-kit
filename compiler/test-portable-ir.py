#!/usr/bin/env python3
"""Exercise the portable public Blood CLI, relocated ObjC bundle, and ordered link argv.

python3 compiler/test-portable-ir.py --blood /path/to/blood --clang clang --kit .
Add --native-execute on native Intel macOS to build and execute both transferred bundles.
No network or third-party SDKs. Non-Darwin tests never claim to have linked Apple frameworks.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

TARGET = "x86_64-apple-darwin"
FLOOR = "--target=x86_64-apple-macosx14.0"
FIXTURE = {
    "workspace.blood": 'Workspace { members: ["bridge"] }\n',
    "bridge/package.blood": '''Package {
    name: "bridge"
    entry: "bridge.main"
    caps: []
    ffi: Ffi {
        symbols: ["bundle_probe"]
        macos: Link {
            c_sources: ["objc/bridge.m"]
            include_dirs: ["api"]
            c_flags: ["-fobjc-arc", "-Wall", "-Wextra", "-Werror"]
            libs: ["z"]
            frameworks: ["Foundation", "AppKit"]
        }
    }
}
''',
    "bridge/main.blood": '''namespace bridge
extern service NativeProbe { fn status() -> i32 = "bundle_probe"; }
pub fn main() -> u8 { provide { NativeProbe } { if NativeProbe.status() == 42 { 0 } else { 1 } } }
''',
    "bridge/objc/bridge.m": '''#import "private/host.h"
#import <KitFixture/KitFixture.h>
// Deliberately use real public link symbols without requiring an SDK to compile this tiny object.
extern const char *zlibVersion(void);
extern const double NSFoundationVersionNumber;
extern const double NSAppKitVersionNumber;
int bundle_probe(void) {
    return zlibVersion()[0] && NSFoundationVersionNumber > 0 && NSAppKitVersionNumber > 0
        ? PRIVATE_DETAIL + PUBLIC_DETAIL : 0;
}
''',
    "bridge/objc/private/host.h": '#pragma once\n# import "detail.h"\n',
    "bridge/objc/private/detail.h": '#define PRIVATE_DETAIL 17\n',
    "bridge/api/KitFixture/KitFixture.h": '#pragma once\n#include "detail.h"\n',
    "bridge/api/KitFixture/detail.h": '#define PUBLIC_DETAIL 25\n',
    "bridge/objc/private/not-read.h": '#error not in the import graph\n',
    "bridge/objc/notes.txt": 'not a native build input\n',
}
FIX_SRC = [p for p in FIXTURE if p.endswith((".h", ".m")) and not p.endswith("not-read.h")]
NATIVE = re.compile(r"^native-src: ([^ ]+) ([0-9]+) ([0-9a-f]{64})$")
SHARD = re.compile(r"^([0-9]{4}-[^ ]+\.ll) ([0-9]+) ([0-9a-f]{64})$")

def demand(ok, message):
    if not ok:
        raise ValueError(message)

def run(args, cwd=None, env=None, timeout=240):
    proc = subprocess.run([str(a) for a in args], cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    if proc.returncode:
        raise ValueError(f"{Path(args[0]).name} returned {proc.returncode}: {proc.stdout[-2400:]}")
    return proc.stdout

def put(where, files):
    for rel, contents in files.items():
        dst = where/rel
        dst.parent.mkdir(exist_ok=True, parents=True)
        dst.write_text(contents, encoding="utf-8")

def field(man, key):
    # This reads the deliberately fixed Native Kit manifest, not arbitrary Blood syntax.
    found = re.findall(r"^\s*"+key+r"\s*:\s*(\[[^\]]*\])", man, re.M)
    demand(len(found) == 1, "expected exactly one runtime Link field: "+key)
    return json.loads(found[0])

def expected(src, fixture):
    if fixture:
        return ([src/p for p in FIX_SRC], ["z"], ["Foundation", "AppKit"])
    runtime = src/"runtime"
    manifest = (runtime/"package.blood").read_text()
    c = field(manifest, "c_sources")
    libs, frameworks = field(manifest, "libs"), field(manifest, "frameworks")
    demand(len(c) == 12 and "z" in libs and len(frameworks) == 11,
           "native-kit fixture changed; review declared native libraries and private headers")
    return ([runtime/s for s in c+["native/host.h","native/tab.h"]], libs, frameworks)

def audit_bundle(where, source_files, libs, frameworks, fixture=False, floor=True):
    text = (where/"MANIFEST.txt").read_text(encoding="utf-8")
    lines = text.splitlines()
    args = [s[len("native-link-arg: "):] for s in lines if s.startswith("native-link-arg: ")]
    wanted = ["-l"+lib for lib in libs] + [s for framework in frameworks for s in ("-framework",framework)]
    problems = []
    if args != wanted: problems.append("link args: wanted "+repr(wanted)+", got "+repr(args))
    demand(f"target: {TARGET}" in lines, "bundle target is not Intel Darwin")
    if floor and not any(s.startswith("cflags: ") and FLOOR in s.split() for s in lines):
        problems.append("missing Intel deployment floor: "+FLOOR)
    native_dir = where/"native"
    actual = [p for p in native_dir.rglob("*") if p.is_file()]
    def census(files):
        # Include bytes as well as names: there are different same-name headers in the fixture.
        return collections.Counter((p.name, p.read_bytes()) for p in files)
    want, got = census(source_files), census(actual)
    if want != got:
        summarize = lambda c: sorted(n for (n,_),v in c.items() for _ in range(v))
        problems.append("native transfer differs: missing "+repr(summarize(want-got))+
                        ", unexpected/changed "+repr(summarize(got-want)))
    demand(not any(p.is_symlink() for p in where.rglob("*")), "bundle unexpectedly contains symlinks")
    native, ir = [], []
    for line in lines:
        m, s = NATIVE.fullmatch(line), SHARD.fullmatch(line)
        if m or s:
            rel = (m or s).group(1)
            demand(not Path(rel).is_absolute() and ".." not in Path(rel).parts,
                   "manifest contains a nonrelative entry")
            demand((where/rel).is_file() and (where/rel).stat().st_size == int((m or s).group(2)),
                   "manifest entry does not match exported bytes: "+rel)
            (native if m else ir).append(rel)
    demand(ir and len(set(ir)) == len(ir), "IR shard list is empty or ambiguous")
    named = [str(p.relative_to(where)) for p in actual if p.suffix == ".m"]
    demand(len(native) == len(set(native)) and set(native) == set(named), "manifest must compile each staged ObjC source exactly once")
    if not fixture and native:
        # The twelve .m files and both shared headers must remain siblings. A bag
        # of correctly named/byte-identical files cannot prove the archive builds.
        by_rel = {Path(n).parent for n in native}
        demand(len(by_rel)==1, "native-kit source directory layout changed")
        parent = by_rel.pop()
        for original in source_files:
            staged = where/parent/original.name
            if not staged.is_file() or staged.read_bytes()!=original.read_bytes():
                problems.append("missing or moved source-relative file: "+str(parent/original.name))
    demand(not problems, "; ".join(problems))
    return wanted, native, ir

PROBE = """#!/usr/bin/env python3
import json,os,sys
import subprocess
from pathlib import Path
a=sys.argv[1:]
with open(os.environ['PROBE_LOG'],'a',encoding='utf-8') as f: f.write(json.dumps(a)+'\\n')
out=Path(a[a.index('-o')+1])
if '-c' in a and os.environ['REAL_OBJC']=='1' and any(s.endswith('.m') for s in a):
    sys.exit(subprocess.run([os.environ['REAL_CC'],*a]).returncode)
out.touch()
"""
def exercise(where, source_files, libs, frameworks, cc, fixture, real_mac):
    wanted, native, ir = audit_bundle(where, source_files, libs, frameworks, fixture=fixture)
    sh = where/"bootstrap.sh"
    run(["/bin/sh", "-n", sh])
    harness = where.parent
    probe, log = harness/"argv-clang", harness/"argv.jsonl"
    probe.write_text(PROBE); probe.chmod(0o755)
    env = dict(os.environ, CC=str(probe), JOBS="1", REAL_CC=cc,
               REAL_OBJC="1" if fixture else "0", PROBE_LOG=str(log))
    env.pop("MACOSX_DEPLOYMENT_TARGET", None)
    run(["/bin/sh", sh], cwd=harness, env=env)
    seen = [json.loads(x) for x in log.read_text().splitlines()]
    demand(len(seen) == len(ir)+len(native)+1, "bootstrap compiled/linked an unexpected number of entries")
    cc_cmds, final = seen[:-1], seen[-1]
    for path in ir+native:
        command = [x for x in cc_cmds if path in x]
        demand(len(command) == 1 and "-c" in command[0] and FLOOR in command[0], "wrong compile argv: "+path)
        if path in native:
            expected_flags = ["-fobjc-arc","-Wall","-Wextra","-Werror"]
            if not fixture: expected_flags.insert(1, "-fobjc-arc-exceptions")
            native_flags = [arg for arg in command[0] if arg in expected_flags or arg=="-fno-objc-arc"]
            demand(native_flags==expected_flags, "native manifest flags were lost or changed: "+path)
        if fixture and path in native:
            data = (where/command[0][command[0].index("-o")+1]).read_bytes()
            demand(len(data)>=32 and struct.unpack_from("<2I",data)==(0xfeedfacf,0x01000007) and
                   (struct.unpack_from("<I",data,8)[0]&0xffffff)==3 and struct.unpack_from("<I",data,12)[0]==1,
                   "relocated real ObjC compilation did not produce an x86_64 Mach-O object")
    demand(final[:3] == [FLOOR, "-o", "blood0"] and final[-len(wanted)-1:] == wanted+["-lm"],
           "bootstrap link args not individual/ordered or deployment pin missing: "+repr(final))
    objs=final[3:len(final)-len(wanted)-1]
    expected_obj = [a[a.index("-o")+1] for a in cc_cmds]
    demand(len(objs) == len(expected_obj) and set(objs) == set(expected_obj),
           "link did not include exactly the compiled objects before the libraries")
    if real_mac:
        env["CC"]=cc
        run(["/bin/sh", sh], cwd=harness, env=env, timeout=900)
        binary=where/"blood0"
        arch=struct.unpack("<4I",binary.read_bytes()[:16])
        demand(arch[:2]==(0xfeedfacf,0x01000007) and (arch[2]&0xffffff)==3 and arch[3]==2, "not a thin native Intel Mach-O executable")
        output=run([binary] if fixture else [binary,"list"],cwd=harness,env=env)
        if not fixture:
            demand(len(json.loads(output))>0, "native-kit list did not return a nonempty catalog")
    return {"native_files":len(source_files),"objc_units":len(native),"ir_shards":len(ir),
            "link_args":wanted,"real_intel_objc_objects":(len(native) if (fixture or real_mac) else 0),
            "native_executed":real_mac}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, help="patched Blood executable (not needed for --inspect-kit)")
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--kit", type=Path, help="also build the actual native-kit checkout")
    parser.add_argument("--inspect-kit", type=Path, help="read-only inspection of an existing actual kit export")
    parser.add_argument("--native-execute", action="store_true")
    parser.add_argument("--work-dir",type=Path,help="retain fixture and transfers in this new empty directory")
    opts = parser.parse_args()
    if opts.inspect_kit:
        demand(opts.kit, "--inspect-kit requires --kit for byte-for-byte comparisons")
        files,libs,frameworks=expected(opts.kit,False)
        print(json.dumps(dict(zip(("link_args","native","shards"),audit_bundle(opts.inspect_kit,files,libs,frameworks)))))
        return
    demand(opts.blood and opts.blood.is_file(), "provide --blood PATH")
    blood=opts.blood.resolve()
    cc=shutil.which(opts.clang)
    demand(cc,"provide a working --clang")
    if opts.native_execute:
        os.environ["SDKROOT"] = run(["xcrun", "--sdk", "macosx", "--show-sdk-path"]).strip()
    cc=str(Path(cc).absolute())
    if opts.native_execute:
        demand(platform.system()=="Darwin" and platform.machine()=="x86_64","native execution requires an Intel Mac")
        xlate=subprocess.run(["sysctl","-in","sysctl.proc_translated"],text=True,capture_output=True)
        demand(xlate.stdout.strip()!="1","Rosetta is not a native Intel Mac")
    with tempfile.TemporaryDirectory(prefix="blood-ir-transfer-") as tmp:
        base=opts.work_dir.resolve() if opts.work_dir else Path(tmp)
        if opts.work_dir:
            base.mkdir(exist_ok=True,parents=True); demand(not any(base.iterdir()),"work directory must be empty")
        for name,fixture in [("fixture",True)]+([("kit",False)] if opts.kit else []):
            phase=base/name
            src=phase/"producer"; consumer=phase/"consumer directory"; where=consumer/"transferred bundle"
            src.mkdir(parents=True); consumer.mkdir()
            if fixture:
                put(src,FIXTURE)
            else:
                for folder in ("contract","web","media","registry","runtime","cli","cabi"):
                    shutil.copytree(opts.kit/folder,src/folder)
                shutil.copyfile(opts.kit/"workspace.blood",src/"workspace.blood")
            files,libs,frameworks=expected(src,fixture)
            rels=[p.relative_to(src) for p in files]
            env=dict(os.environ,BLOOD_THREADS="1",BLOOD_JOBS="1",BLOOD_CPU="generic",BLOOD_LTO="off",
                     MACOSX_DEPLOYMENT_TARGET="14.0",BLOOD_CC=cc)
            run([blood,"--db",phase/"db","build","--emit-ir","--target","macos-x64",
                 "bridge.main" if fixture else "cli.main","-o",phase/"export"],cwd=src,env=env,timeout=900)
            # A package's absolute original source root and original bundle path both disappear.
            src.rename(phase/"expected-bytes")
            shutil.move(str(phase/"export"),str(where))
            # Remove common environment fallbacks to the producer or local include directories.
            for key in ("CPATH","C_INCLUDE_PATH","CPLUS_INCLUDE_PATH","OBJC_INCLUDE_PATH","LIBRARY_PATH"):
                os.environ.pop(key,None)
            stats=exercise(where,[phase/"expected-bytes"/p for p in rels],libs,frameworks,cc,fixture,opts.native_execute)
            print(json.dumps({name:stats},indent=2))

if __name__=="__main__":
    try: main()
    except (OSError,ValueError,subprocess.TimeoutExpired) as error: sys.exit(f"portable IR test failed: {error}")
