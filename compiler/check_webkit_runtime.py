#!/usr/bin/env python3
"""A bounded Intel WebKit host check, independent of Blood. Never a full compiler/SDK qualification."""
import argparse
from contextlib import contextmanager
import http.server
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import uuid

from check_sonoma_toolchain import ROOT, host_sdk, runtime_manifest
from intel_acceptance import read_host, require

# No remote assets, logins, third-party pages, screen capture, or global input.
# Await durable IDB transaction completion, not a sleep or an in-memory JS value.
PAGE = b"""<!doctype html><meta charset=utf-8><title>Local fixture</title>
<style>*{margin:0}body{background:red}#right{position:fixed;inset:0 0 0 50%;background:blue}</style>
<div id=right></div><script>
window.fixture=(write,token)=>new Promise((ok,fail)=>{
 const op=indexedDB.open('bnk-qualifier',1);
 op.onerror=()=>fail(op.error); op.onblocked=()=>fail(Error('blocked'));
 op.onupgradeneeded=()=>op.result.createObjectStore('markers');
 op.onsuccess=()=>{
  const db=op.result, tx=db.transaction('markers',write?'readwrite':'readonly',{durability:'strict'});
  let old=null; const store=tx.objectStore('markers'), get=store.get('marker');
  get.onsuccess=()=>{old=get.result??null;if(write)store.put(token,'marker')};
  tx.oncomplete=()=>{db.close();ok(old)};
  tx.onabort=()=>{db.close();fail(tx.error||Error('aborted'))};
 };
});
</script>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/fixture':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(PAGE)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *_):
        pass


@contextmanager
def local_page():
    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield 'http://127.0.0.1:%d/fixture' % server.server_port
        finally:
            server.shutdown()
            t.join()


def child(args, env, timeout=60):
    p = subprocess.run([str(x) for x in args], env=env, capture_output=True, timeout=timeout)
    require(p.returncode == 0, f"{Path(args[0]).name} failed ({p.returncode}): {p.stderr[-2048:].decode(errors='replace')}")
    return p.stdout


def pixels(png, env):
    with png.open('rb') as f:
        header = f.read(24)
    require(len(header) == 24 and header[:8] == b'\x89PNG\r\n\x1a\n' and header[12:16] == b'IHDR',
            'not a captured PNG')
    w, h = struct.unpack('>II', header[16:24])
    require(192 <= w <= 768 and 128 <= h <= 512 and w * 128 == h * 192, 'wrong snapshot size/aspect')
    rgb = child(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', png, '-frames:v', '1', '-pix_fmt',
                 'rgb24', '-f', 'rawvideo', 'pipe:1'], env, 20)
    require(len(rgb) == 3 * w * h, 'incomplete independently decoded screenshot')
    for x, y, red in ((w//4,h//4,True), (3*w//4,h//4,False), (w//4,3*h//4,True), (3*w//4,3*h//4,False)):
        r, g, b = rgb[(y*w+x)*3:(y*w+x)*3+3]
        require(g <= 40 and (r >= 215 and b <= 40 if red else b >= 215 and r <= 40),
                'blank, stale, or wrong-color fixture screenshot')
    return dict(width=w, height=h, independently_checked_pixels=4)


def phase(exe, env, mode, *args):
    doc = json.loads(child([exe, mode, *args], env))
    require(doc.get('ok') is True and doc.get('phase') == mode and isinstance(doc.get('webkit'),str)
            and bool(doc['webkit']), f'{mode}: invalid native WebKit receipt')
    return doc


def exercise(exe, env, work, steps):
    steps['quartz'] = phase(exe, env, 'session')
    a, b, token = (str(uuid.uuid4()) for _ in range(3))
    used = []
    try:
        with local_page() as url:
            shot = work/'offscreen.png'
            for key, mode, profile in (('writer','write',a),('fresh-reader','read',a),
                                       ('other-profile','other',b),('ephemeral','ephemeral','-')):
                if profile != '-' and profile not in used:
                    used.append(profile)
                # Each invocation runs a new native executable and waits for its process to exit.
                steps[key] = phase(exe, env, mode, url, profile, token, shot)
                if mode == 'write':
                    steps['offscreen-pixels'] = pixels(shot,env)
            # A successful callback alone is not a storage witness. Reopen only
            # our own writer UUID in a new process on the identical origin;
            # it must no longer see the marker verified by fresh-reader. This
            # re-creates a disposable store, so the final cleanup removes it too.
            steps['remove-writer'] = phase(exe, env, 'remove', a)
            steps['reopened-without-marker'] = phase(exe, env, 'after-remove', url, a, token, shot)
    finally:
        # Never enumerate existing profiles or call remove on a caller-supplied UUID.
        # Try both disposable stores on failure without hiding the primary diagnostic.
        failed = sys.exc_info()[0] is not None
        issues = []
        for index, profile in enumerate(used):
            try:
                steps['cleanup-'+str(index+1)] = phase(exe, env, 'remove', profile)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                issues.append(str(exc))
        if issues:
            steps['cleanup-errors'] = issues
            if not failed:
                raise ValueError('Failed to clean up one or more test-created WebKit stores')


def check(report, other):
    report.update(format='native-kit-webkit-runtime-v1', status='failed',
                  scope='Production Objective-C web host only; not full Blood, CLI, SwiftUI, or SDK acceptance.',
                  steps={})
    report['host'] = read_host(smoke=other)
    with tempfile.TemporaryDirectory(prefix='bnk-webkit-') as d:
        work = Path(d)
        ctx = dict(env=dict(os.environ), work=work)
        report['sdk'] = host_sdk(ctx)
        files, flags, links = runtime_manifest(ROOT)
        exe = work/'bnk-webkit-runtime'
        child([ctx['cc'], *ctx['flags'], *flags, '-Werror=unguarded-availability',
               *(ROOT/'runtime'/f for f in files), ROOT/'tests/webkit_runtime.m', *links, '-lm', '-o', exe],
              ctx['env'], 240)
        exercise(exe, ctx['env'], work, report['steps'])
    report['status'] = 'passed'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--other-intel-smoke', action='store_true', help='allow a different genuine Intel 14+ runtime; diagnostic only')
    p.add_argument('--report', required=True, type=Path, help='a new JSON file, including on failure')
    a = p.parse_args()
    report = {}
    try:
        with a.report.open('x') as out:
            try:
                check(report, a.other_intel_smoke)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                report.update(status='failed', error=str(exc))
            out.write(json.dumps(report, sort_keys=True, indent=2)+'\n')
    except OSError as exc:
        p.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
