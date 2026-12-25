#!/usr/bin/env python3
"""Install only the pinned Intel FFmpeg *test* tools in an ephemeral runner directory."""
import argparse
import concurrent.futures
import hashlib
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request

BASE = "https://conda.anaconda.org/conda-forge/"
LOCK = Path(__file__).with_name("osx-64.lock")
MAMBA = ("osx-64/micromamba-2.10.0-1.tar.bz2",
         "535116f6c9ef426f43ca9500615954951fc6f0664f98d43f0d20bc02d6ee8acf")
SHA = re.compile(r"[a-f0-9]{64}\Z")
NAME = re.compile(r"(osx-64|noarch)/[a-zA-Z0-9_.+!-]+\.(conda|tar\.bz2)\Z")


def read_lock(path):
    rows = [s.strip() for s in path.read_text().splitlines()
            if s.strip() and not s.lstrip().startswith("#")]
    if not rows or rows.pop(0) != "@EXPLICIT":
        raise ValueError("expected an explicit conda lock")
    result = []
    names = set()
    for row in rows:
        url, _, digest = row.partition("#")
        rel = url[len(BASE):] if url.startswith(BASE) else ""
        # Conda epochs such as x264 1!164 are encoded as %21 in the URL.
        clean = rel.replace("%21", "!")
        name = clean.rsplit("/", 1)[-1]
        if not NAME.fullmatch(clean) or not SHA.fullmatch(digest) or name in names:
            raise ValueError(f"invalid or duplicate locked artifact: {row!r}")
        names.add(name)
        result.append((rel, digest))
    if not result or sum(n.startswith("ffmpeg-") for n in names) != 1:
        raise ValueError("lock must contain exactly one FFmpeg package")
    return result


def fetch(record, directory):
    rel, want = record
    dest = directory / rel.rsplit("/", 1)[-1].replace("%21", "!")
    def valid(path):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest() == want
    if dest.exists():
        if valid(dest):
            return dest
        raise ValueError(f"invalid cached {dest.name}; refusing to use it")
    # Private new folder; rename only after checking all downloaded bytes.
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(BASE + rel, timeout=45) as res, tmp.open("wb") as out:
                if res.status != 200 or urllib.parse.urlsplit(res.geturl()).scheme != "https":
                    raise ValueError("invalid artifact response")
                shutil.copyfileobj(res, out, length=1024 * 1024)
            break
        except (OSError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    if not valid(tmp):
        raise ValueError(f"SHA-256 mismatch: {dest.name}")
    tmp.replace(dest)
    return dest


def download(records, area):
    area.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        files = list(pool.map(lambda r: fetch(r, area), records))
    print(f"Verified SHA-256 on {len(files)} conda-forge artifacts.", flush=True)
    return files


def install(area, packages, files):
    root = area / "mamba-root"
    prefix = area / "media-env"
    exe = area / "micromamba"
    with tarfile.open(files[0], "r:bz2") as archive:
        member = archive.getmember("bin/micromamba")
        if not member.isreg() or not (0 < member.size <= 100 * 1024 * 1024):
            raise ValueError("unexpected micromamba member")
        with archive.extractfile(member) as raw, exe.open("xb") as out:
            shutil.copyfileobj(raw, out)
    exe.chmod(0o755)
    local = area / "verified.lock"
    local.write_text("@EXPLICIT\n" + "".join(
        f"{path.resolve().as_uri()}#{digest}\n" for (_, digest), path in zip(packages, files[1:])))
    for sub in ("home", "tmp"):
        (area / sub).mkdir()
    env = {"PATH":"/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL":"C", "HOME":str(area / "home"),
           "TMPDIR":str(area / "tmp"), "MAMBA_ROOT_PREFIX":str(root),
           "MAMBA_SKIP_RUN_LINK_SCRIPTS":"true"}
    # File URLs only, offline install, no environment solver or network lookup.
    subprocess.run([str(exe), "--no-rc", "create", "--offline", "-y", "-p", str(prefix),
                    "--file", str(local)], env=env, check=True)
    # Do not put the entire conda environment on PATH (it must not supply the
    # compiler, shell, linker or Python being used to certify the SDK).
    tools = area / "test-bin"
    tools.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        wrapper = tools / name
        wrapper.write_text("#!/bin/sh\nexec " + shlex.quote(str(prefix / "bin" / name)) + ' "$@"\n')
        wrapper.chmod(0o755)
        v = subprocess.check_output([str(wrapper), "-version"], text=True).splitlines()[0]
        if not v.startswith(name + " version 9.1"):
            raise ValueError(f"unexpected {name} version: {v!r}")
        print(v)
    probe = area / "fixture.mp4"
    subprocess.run([str(tools / "ffmpeg"), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=64x64:rate=2", "-frames:v", "2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(probe)], check=True)
    codec = subprocess.check_output([str(tools / "ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name", "-of", "default=nw=1:nk=1", str(probe)], text=True).strip()
    if codec != "h264":
        raise ValueError(f"libx264 smoke returned {codec!r}")
    subprocess.run([str(tools / "ffmpeg"), "-v", "error", "-xerror", "-i", str(probe),
                    "-f", "null", "-"], check=True)
    return tools


def write_bin_dir(path, tools):
    # A local shell cannot receive PATH from this child process. Expose only the
    # verified tool wrappers, not the entire conda environment. Never overwrite.
    with path.open("x", encoding="utf-8") as out:
        out.write(str(tools.resolve()) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-downloads", metavar="DIR", type=Path,
                        help="verify the locked archives only; does not run Intel tools")
    mode.add_argument("--bin-dir-file", metavar="NEW_FILE", type=Path,
                      help="after a successful local install write the verified wrapper directory here")
    opts = parser.parse_args()
    if opts.bin_dir_file and (opts.bin_dir_file.exists() or opts.bin_dir_file.is_symlink()
                              or not opts.bin_dir_file.parent.is_dir()):
        parser.error("--bin-dir-file needs a new file in an existing directory")
    packages = read_lock(LOCK)
    records = [MAMBA] + packages
    if opts.verify_downloads is not None:
        download(records, opts.verify_downloads.resolve())
        print("Download-only verification (no native execution).")
        return
    if platform.system() != "Darwin" or platform.machine() != "x86_64":
        parser.error("installation requires native Intel macOS")
    trans = subprocess.run(["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    if trans.stdout.strip() == "1":
        parser.error("Rosetta is not native Intel")
    if int(platform.mac_ver()[0].split(".")[0]) < 14:
        parser.error("macOS 14 or newer is required")
    area = Path(tempfile.mkdtemp(prefix="native-kit-ffmpeg-", dir=os.getenv("RUNNER_TEMP"))).resolve()
    tools = install(area, packages, download(records, area / "archives"))
    if opts.bin_dir_file is not None:
        write_bin_dir(opts.bin_dir_file, tools)
    if os.getenv("GITHUB_PATH"):
        with open(os.environ["GITHUB_PATH"], "a") as out:
            out.write(str(tools) + "\n")
    print(f"Verified Intel test tools: {tools} (not part of the SDK or compiler package)")


if __name__ == "__main__":
    main()
