#!/usr/bin/env python3
"""Use the packaged Blood CLI to check selected tests in a constructor-bearing package."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from intel_acceptance import (GateError, choice, direct_rows, no_execution, no_rows,
                              read_host, read_text, require)


def marker_header(path):
    # C strings support octal escapes for every pathname byte, including spaces or non-ASCII.
    return '#define BNK_CONTROL_PATH "' + ''.join('\\%03o' % x for x in os.fsencode(path)) + '"\n'


def run(blood, store, work, linux):
    require(blood.is_file() and os.access(blood, os.X_OK) and (store/'sysroot.k2').is_file(),
            'need the executable and its matching sealed std-store')
    if linux:
        require((os.uname().sysname, os.uname().machine) == ('Linux', 'x86_64'),
                '--linux-control requires x86_64 Linux; it is not an Intel macOS test')
    else:
        read_host(smoke=True)  # Also used by the package gate on newer Intel macOS.
    work.mkdir(mode=0o700)
    ws = work/'workspace'; ws.mkdir(); home = work/'home'; home.mkdir()
    shutil.copytree(HERE/'probe', ws/'probe'); shutil.copyfile(HERE/'workspace.blood', ws/'workspace.blood')
    marker = work/'real-library-loads'
    (ws/'probe/src/control_path.h').write_text(marker_header(marker), encoding='ascii')
    env = {k:v for k,v in os.environ.items() if not k.startswith(('BLOOD_', 'B2_', 'DYLD_'))}
    env.update(LC_ALL='C', HOME=str(home), BLOOD_STD_STORE=str(store), BLOOD_NO_VERDICT_CACHE='1',
               BLOOD_JOBS='1', BLOOD_THREADS='1', BLOOD_CPU='generic', BLOOD_OBJ_CACHE='0')
    if linux:
        env['BLOOD_DEV_BACKEND'] = 'llvm'
    else:
        env.update(BLOOD_DEV_BACKEND='x64', BLOOD_DEV_STRICT='1', BLOOD_EXPERIMENTAL_MACX64_DIRECT='1',
                   MACOSX_DEPLOYMENT_TARGET='14.0')
    def invoke(label, args, jit=None):
        d = work/label; d.mkdir()
        local = env.copy()
        if jit is not None:
            local.update(BLOOD_DEV_JIT=jit, BLOOD_DEV_STATS=str(d/'stats'), BLOOD_DEV_CAPTURE=str(d/'raw'))
        c = subprocess.run(['/bin/sh','-c','export BLOOD_DEV_CAPTURE_PID=$$; exec "$@"','_',
                            str(blood),'--db',str(work/'db'),'--json',*args], cwd=ws, env=local,
                           capture_output=True, timeout=300)
        (d/'stdout').write_bytes(c.stdout); (d/'stderr').write_bytes(c.stderr)
        (d/'status').write_text(str(c.returncode)+'\n')
        return d, json.loads(c.stdout), c.returncode
    _, record, rc = invoke('check', ['check'])
    require(rc == 0 and record.get('ok') is True and record.get('route') == 'query-v2', 'fixture did not check')
    require(not marker.exists(), 'checking source ran a package initializer')
    expected = b''
    for short,tier in [('ordinary_case','Pure'), ('constructor_visible','HostEffectful')]:
        name = 'probe.' + short; args = ['test','--engine','native','--exact','-k',name]
        if not linux:
            d,r,rc = invoke('strict-'+short, args, '1')
            no_execution(r,rc,name,lambda why: 'jit' in why.lower() and 'ffi' in why.lower())
            require(r['choices'][0].get('tier') == tier, 'case tier changed')
            no_rows(d/'raw',d/'stats.runner')
            require((marker.read_bytes() if marker.exists() else b'') == expected,
                    'refused resident request unexpectedly ran a package initializer')
        d,r,rc = invoke('ordinary-'+short if linux else 'signed-'+short, args, None if linux else '0')
        if linux:
            # Ordinary x86 Linux execution tests the fixture, not a Darwin loader, route or back end.
            require(rc == 0 and r.get('route') == 'query-v2' and r.get('target') == 'x86_64-unknown-linux-gnu'
                    and r.get('ok') is True and r.get('picked') == r.get('executed') == r.get('passed') == 1
                    and r.get('cached') == r.get('refused') == r.get('failed') == 0, 'ordinary Linux test did not execute')
            [case] = r['choices']; obs = case['observation']
            require(case.get('name') == name and case.get('tier') == tier and case.get('engine') == 'native'
                    and obs.get('ran') == 1 and obs.get('stop') == 'Complete', 'wrong Linux case or tier')
        else:
            choice(r,rc,name,'native',1,tier=tier)
            direct_rows(read_text(d/'raw'), read_text(d/'stats.runner'), 'exec', name)
        expected += b'init\n'
        require(marker.is_file() and marker.read_bytes() == expected,
                'signed child did not run exactly one library initializer' if not linux else 'fixture did not run exactly one initializer')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--blood', required=True, type=Path); p.add_argument('--store', required=True, type=Path)
    p.add_argument('--work', required=True, type=Path, help='new private directory to retain the real compiler evidence')
    p.add_argument('--linux-control', action='store_true')
    a = p.parse_args(); run(a.blood.resolve(), a.store.resolve(), a.work.resolve(), a.linux_control)
    print('Two ordinary Linux package-constructor controls passed; not Darwin evidence.' if a.linux_control else
          'Intel signed execution ran each C initializer once; strict JIT refused both constructor-bearing cases without loading it.')


if __name__ == '__main__':
    try: main()
    except (GateError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f'constructor case gate stopped: {exc}')
