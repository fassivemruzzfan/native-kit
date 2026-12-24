#!/usr/bin/env python3
"""Run the patched Blood MH_EXECUTE publisher and typed receipt paths.

Default: physical Intel macOS 14+, clang builds a small C Program provider;
real dyld/strict codesign/APFS cold, overflow edit, and frozen replay are mandatory.
The K2 typed cache tests run separately against the full compiler source.
--linux-smoke: only PUBLISHED FORMAT/RECEIPT controls, NOT macOS execution.
The workspace is small, but the publisher, file publication, and receipt functions
are the actual pinned source. No preconstructed mach-o files or binary substitutions.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


def stage(source, root, include_cache=True):
    src = source / 'compiler'
    target = root / 'compiler' / 'fixture'
    binfmt = root / 'binfmt/src'
    target.mkdir(parents=True)
    binfmt.mkdir(parents=True)

    def get(name): return (src / name).read_text()
    def put(name, content): (target / name).write_text(content)
    def section(text, first, until):
        if text.count(first) != 1 or text.count(until) != 1:
            raise ValueError(f'upstream source changed: {first} -> {until}')
        return text[text.index(first):text.index(until, text.index(first))]
    def definition(text, opening):
        if text.count(opening)!=1: raise ValueError('upstream source changed: '+opening)
        i=text.index(opening)
        return text[i:text.index('\n}',i)+2]+'\n'
    def line(text,name):
        found = [s for s in text.splitlines() if re.search(r'\b'+re.escape(name)+r'\b\s*[:{]',s)]
        decl=[s for s in found if re.match(r'^(pub |priv )?(struct|const) ',s)]
        if len(decl)!=1:raise ValueError('upstream declaration changed: '+name)
        return decl[0]+'\n'

    (root/'workspace.blood').write_text('Workspace { members: ["compiler","binfmt"] }\n')
    (root/'compiler/package.blood').write_text('Package { name: "blood", trust: .Compiler, entry: "compiler.main", deps: [Dep { name: "binfmt" }], caps: [.Fs,.Process], batches: [Batch { name: "publisher", include: ["compiler/fixture/"] }] }\n')
    (root/'binfmt/package.blood').write_text('Package { name: "binfmt", src: "src", caps: [] }\n')
    shutil.copyfile(source/'pkg/binfmt/endian.blood', binfmt/'endian.blood')
    defs=(source/'pkg/binfmt/macho64.blood').read_text()
    (binfmt/'constants.blood').write_text('namespace binfmt;\n'+''.join(line(defs,k) for k in ['MH_MAGIC_64','MH_OBJECT','MH_EXECUTE','CPU_TYPE_X86_64','CPU_TYPE_ARM64']))
    for name in ['asm/obj_elf64','asm/arm64','asm/x64','asm/a64_extra','dev/fault','dev/worker',
                 'dev_arm64/image','dev_arm64/imports','dev_arm64/codesig','dev_arm64/macho','dev_arm64/emit',
                 'dev_arm64/publish','dev_arm64/incremental','dev_arm64/patch_io','dev_arm64/runtime',
                 'dev_arm64/intel_code','dev_arm64/intel_reloc','dev_arm64/intel_receipt',
                 'dev_arm64/intel_code_tests','dev_arm64/intel_image_tests','dev_arm64/intel_dyld_tests',
                 'dev_arm64/macho_tests','emit/dev/intel_index','emit/dev/intel_index_tests']:
        shutil.copyfile(src/(name+'.blood'), target/(name.replace('/','_')+'.blood'))
    if not include_cache:
        # K2's cache tests now depend on the full DevImage union, path resolver
        # and verified provider machinery. Run those exact tests in bootstrap.sh,
        # not against fabricated stand-in types in this smaller publisher gate.
        for name in ('dev_arm64_intel_receipt','emit_dev_intel_index','emit_dev_intel_index_tests'):
            (target/(name+'.blood')).unlink()
    # Project only dependencies unrelated to the code under test from their exact declarations.
    layout=get('codegen/layout.blood')
    put('layout.blood','namespace compiler;\n'+''.join(definition(layout,'pub fn '+f+'(') for f in ['align_up','checked_add','checked_mul']))
    put('label.blood','namespace compiler;\n@derive(Copy)\n'+line(get('asm/native/emit.blood'),'Label'))
    targets=get('codegen/target_profile.blood')
    t=targets.index('pub enum LlvmTarget {')
    a=targets.rindex('@derive(',0,t)
    put('target.blood','namespace compiler;\n'+targets[a:targets.index('\n}',t)+2]+'\n')
    put('fallback.blood','namespace blood.dev;\n'+line(get('dev/unit.blood'),'Fallback')+line(get('dev/wx.blood'),'MAC_SYSTEM_LIB')+definition(get('dev/packet.blood'),'pub fn deadline_after_ms(')+line(get('dev/packet.blood'),'REPLY_STREAM_MS'))
    prov=get('dev_arm64/provision.blood')
    put('provider-type.blood','namespace blood.dev_arm64;\n'+line(prov,'Provisioned')+line(prov,'DEV_DYLIB'))
    put('verify.blood',get('dev_arm64/verify_tests.blood').split('pub fn linked_suite')[0])
    put('hash.blood',get('ir/hash.blood').split('/// `d`')[0])
    packed=get('codec/packed.blood')
    put('codec.blood','namespace blood.codec;\n'+section(packed,'pub const DERIVED_FRAME_MAX:','/// The one value')+definition(packed,'pub fn unpack_bytes<T:'))
    idx=get('emit/dev/index.blood')
    put('index-shared.blood','namespace blood.emit;\n'+section(idx,'priv const DEV_INDEX_SCHEMA:','/// Planner-specific payload')+
        section(idx,'pub struct DevStream {','priv fn dev_tool_file')+section(idx,'priv fn dev_path_generation','/// Resolve a located')+
        section(idx,'pub fn dev_lock','priv fn dev_index_digest'))
    tool=get('emit/cc/toolcache.blood')
    put('generation.blood','namespace blood.emit;\n'+section(tool,'@derive(Copy, Eq, bind.Pack)\npriv struct ToolGeneration','/// Whether a memo keyed'))
    put('entry.blood','namespace compiler;\npub fn main() -> u8 { provide { std.sys.Host, std.os.Libc } { if std.os.macos() && std.os.host_arch() == .Some(.X86_64) { 0u8 } else { 57u8 } } }\n')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source',type=Path)
    ap.add_argument('blood',type=Path)
    ap.add_argument('--linux-smoke',action='store_true')
    a=ap.parse_args()
    host=platform.system(),platform.machine()
    if a.linux_smoke:
        if host!=('Linux','x86_64'): ap.error('Linux x86_64 control only')
    elif host!=('Darwin','x86_64') or int(platform.mac_ver()[0].split('.')[0])<14 or subprocess.run(
        ['/usr/sbin/sysctl','-in','sysctl.proc_translated'], stdout=subprocess.PIPE,stderr=subprocess.DEVNULL
    ).stdout.strip()==b'1':
        ap.error('requires physical Intel macOS 14+, not Rosetta')
    src=a.source.resolve(); blood=a.blood.resolve()
    with tempfile.TemporaryDirectory(prefix='native-kit-intel-pub-') as tmp:
        root=Path(tmp); work=root/'source'; home=root/'home'; home.mkdir(); stage(src,work,include_cache=False)
        env=dict(os.environ, HOME=str(home), BLOOD_CPU='generic',BLOOD_THREADS='1',BLOOD_JOBS='1',BLOOD_NO_VERDICT_CACHE='1')
        # Test the artifact/compiler independently from the optional direct K2
        # selector being developed. Do not report this as public --no-fallback.
        env['BLOOD_DEV_BACKEND']='llvm'
        subprocess.run([str(blood),'--db',str(root/'db'),'check'],cwd=work,env=env,check=True)
        if not a.linux_smoke:
            # Prove the exact native-only guard in the selected Blood test
            # is true for the build; a pass-by-early-return is not allowed.
            guard=root/'native-guard'
            subprocess.run([str(blood),'--db',str(root/'db'),'build','--dev','compiler.main','-o',str(guard)],cwd=work,env=env,check=True)
            subprocess.run([str(guard)],cwd=work,env=env,check=True)
        cmd=[str(blood),'--db',str(root/'db'),'--json','test','--engine','native']
        if a.linux_smoke: cmd+=['-k','Intel Mach-O']
        out=subprocess.run(cmd,cwd=work,env=env,stdout=subprocess.PIPE,text=True,check=False)
        try: r=json.loads(out.stdout)
        except ValueError: print(out.stdout); raise
        names=[i.get('name','') for i in r.get('choices',[])]
        required=['entry, import stub','truncated thunks','cold materialization','binder refuses','bind-to-rebase']
        if not a.linux_smoke: required+=['native Intel macOS dyld and APFS','bind chains restart on VM pages','code directory covers partial']
        if out.returncode or not r.get('ok') or r.get('cached',-1)!=0 or r.get('executed',0)!=r.get('passed',-1) or any(not any(k in n for n in names) for k in required):
            raise SystemExit('publisher tests did not run/pass as required: '+out.stdout)
        print(f'PASS: {r["passed"]} fresh tests; '+('Linux signed publisher format controls only; no macOS execution.' if a.linux_smoke else 'native x86_64 dyld, codesign, APFS cold/warm/frozen.'))
if __name__=='__main__':main()
