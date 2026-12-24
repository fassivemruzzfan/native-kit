"""Run the native fallback driver, then independently decode every software output."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile


def run(*args, timeout=90):
    return subprocess.check_output(args, timeout=timeout)


def fixture(path):
    # Video-only, changing frames; the full integration test also exercises AAC.
    run('ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x96:rate=8',
        '-frames:v', '8', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path))


def pixels(path):
    return run('ffmpeg', '-v', 'error', '-xerror', '-i', str(path), '-map', '0:v:0',
               '-vf', 'scale=32:24', '-fps_mode', 'passthrough', '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1')


def verify(path, codec, original):
    streams = json.loads(run('ffprobe', '-v', 'error', '-count_frames', '-show_streams',
                             '-of', 'json', str(path)))['streams']
    expected = (codec, 160, 96, 8)
    if len(streams) != 1:
        raise ValueError(f'{path.name}: expected only a video track, got {len(streams)} tracks')
    s = streams[0]
    actual = (s['codec_name'], s['width'], s['height'], int(s['nb_read_frames']))
    if actual != expected:
        raise ValueError(f'{path.name}: expected {expected}, got {actual}')
    result = pixels(path)
    frame_size = 32 * 24
    if len(result) != 8 * frame_size or len(original) != len(result):
        raise ValueError(f'{path.name}: incomplete decode')
    for pos in range(0, len(result), frame_size):
        a, b = original[pos:pos+frame_size], result[pos:pos+frame_size]
        mae = sum(abs(x-y) for x, y in zip(a, b)) / frame_size
        if mae > 10:
            raise ValueError(f'{path.name}: wrong frame content at {pos//frame_size}: MAE={mae:.2f}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('driver', type=Path)
    p.add_argument('--require-native-intel', action='store_true')
    opts = p.parse_args()
    if os.uname().sysname != 'Darwin':
        p.error('this test needs AVFoundation on macOS')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        out = root / 'outputs'
        out.mkdir()
        clip = root / 'source.mp4'
        fixture(clip)
        flag = ['--require-native-intel'] if opts.require_native_intel else []
        # The driver checks sysctl.proc_translated inside the encoder process.
        arch = run(str(opts.driver.resolve()), str(clip), str(out), *flag, timeout=180).decode().strip()
        if arch == 'x86_64' or (arch == 'x86_64-rosetta' and not opts.require_native_intel):
            if {p.name for p in out.iterdir()} != {'h264.mp4', 'hevc.mp4'}:
                raise ValueError('missing software output or leaked intermediate files')
            original = pixels(clip)
            for codec in ('h264', 'hevc'):
                verify(out / (codec+'.mp4'), codec, original)
            print(f'Native retry tests and forced software H.264/HEVC decode passed ({arch}, macOS {platform.mac_ver()[0]})')
        elif arch == 'policy-only' and not opts.require_native_intel:
            print('Native retry tests passed; real software encodes run only in the x86_64 build')
        else:
            raise ValueError(f'unexpected driver result: {arch!r}')


if __name__ == '__main__':
    main()
