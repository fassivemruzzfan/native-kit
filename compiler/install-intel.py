#!/usr/bin/env python3
"""Install one verified local Blood compiler archive on an Intel Mac; never downloads."""
import argparse
import ctypes
from decimal import Decimal, InvalidOperation
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

GIB = 1024 ** 3
MAX_ARCHIVE, MAX_TOTAL, MAX_FILE, MAX_MEMBERS = 2 * GIB, 4 * GIB, 2 * GIB, 50000
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
ARCHIVE = re.compile(r"blood-(" + VERSION + r")-macos-x86_64\.tar\.gz")
DIGEST = re.compile(r"[0-9a-fA-F]{64}")
ROOT_FILES = {"blood", "blood-dev", "LICENSE", "README.md", "UPSTREAM_REV",
              "UNICODE-LICENSE.txt", "THIRD-PARTY-NOTICES.md"}
TREE = {"std-store", "share"}


class InstallError(ValueError):
    pass


def command(args, env=None, cwd=None, profile=False):
    res = subprocess.run([str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=env, cwd=cwd)
    if res.returncode:
        raise InstallError("{}: {}".format(Path(args[0]).name, res.stderr.strip() or
                                           "exit {}".format(res.returncode)))
    return (res.stdout.strip(), res.stderr) if profile else res.stdout.strip()


def check_host():
    if platform.system() != "Darwin" or platform.machine() != "x86_64":
        raise InstallError("requires an Intel Mac with macOS 14 or newer")
    # Apple documents ENOENT as a native Intel host with no translation OID;
    # other errors leave the check uncertain and must not be treated as Intel.
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.sysctlbyname.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                 ctypes.c_void_p, ctypes.c_size_t)
    lib.sysctlbyname.restype = ctypes.c_int
    translated = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(translated))
    if lib.sysctlbyname(b"sysctl.proc_translated", ctypes.byref(translated), ctypes.byref(size), None, 0):
        err = ctypes.get_errno()
        if err != errno.ENOENT:
            raise OSError(err, "cannot verify native Intel execution")
    elif translated.value:
        raise InstallError("requires a native Intel Mac, not Rosetta")
    ver = command(["/usr/bin/sw_vers", "-productVersion"])
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", ver) or int(ver.split(".")[0]) < 14:
        raise InstallError("requires macOS 14 or newer (found {})".format(ver))


def expected_digest(name, explicit, manifest):
    if explicit is not None:
        if not DIGEST.fullmatch(explicit):
            raise InstallError("--sha256 must contain exactly 64 hexadecimal digits")
        return explicit.lower()
    manifest = Path(manifest)
    if not manifest.is_file() or manifest.stat().st_size > 8 * 1024 * 1024:
        raise InstallError("missing or oversized checksums file; supply a trusted --sha256 or --checksums")
    hits = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
        if m and m[2] == name:
            hits.append(m[1].lower())
    if len(hits) != 1:
        raise InstallError("expected exactly one SHA-256 for " + name)
    return hits[0]


def verified_copy(src, dst, expected):
    # Read/copy/hash the same descriptor. Extract only from our private copy.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    h, length = hashlib.sha256(), 0
    with os.fdopen(os.open(str(src), flags), "rb") as source, dst.open("xb") as out:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise InstallError("archive must be a regular file")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            length += len(chunk)
            if length > MAX_ARCHIVE:
                raise InstallError("archive exceeds size limit")
            h.update(chunk)
            out.write(chunk)
    if h.hexdigest() != expected:
        raise InstallError("archive SHA-256 mismatch; nothing installed")


def member_parts(entry):
    if entry.type not in (tarfile.DIRTYPE, tarfile.REGTYPE, tarfile.AREGTYPE):
        raise InstallError("only regular files and directories are accepted")
    if any(k.startswith(("GNU.sparse", "SCHILY.realsize")) for k in entry.pax_headers):
        raise InstallError("unexpected sparse tar entry")
    s = entry.name
    if entry.isdir():
        s = s.rstrip("/")
    if s.startswith("./"):
        s = s[2:]
    if s in (".", "") and entry.isdir() and entry.name in (".", "./"):
        return ()
    parts = tuple(s.split("/"))
    if (len(s) > 1024 or not s.isascii() or any(not " " <= c < "\x7f" for c in s)
            or "\\" in s or ":" in s or any(p in (".", "..", "") for p in parts)):
        raise InstallError("unsafe or invalid archive path")
    if parts[0] not in TREE and not (len(parts) == 1 and parts[0] in ROOT_FILES and entry.isreg()):
        raise InstallError("unexpected archive root member: " + parts[0])
    if len(parts) == 1 and parts[0] in TREE and not entry.isdir():
        raise InstallError("invalid package directory")
    if entry.mode & 0o7000:
        raise InstallError("unexpected special permission bits")
    return parts


class LimitedInfo(tarfile.TarInfo):
    @classmethod
    def frombuf(cls, buf, encoding, errors):
        entry = super().frombuf(buf, encoding, errors)
        if entry.size < 0 or entry.size > MAX_FILE:
            raise InstallError("unreasonable tar member size")
        if entry.type in (tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME,
                          tarfile.GNUTYPE_LONGLINK) and entry.size > 65536:
            raise InstallError("oversized extended tar header")
        return entry


def extract(archive, target):
    total, seen, registry, dirtimes = 0, set(), {}, []
    with tarfile.open(str(archive), "r|gz", tarinfo=LimitedInfo) as bundle:
        for idx, entry in enumerate(bundle, start=1):
            if idx > MAX_MEMBERS or entry.size < 0 or entry.size > MAX_FILE:
                raise InstallError("archive exceeds member limits")
            total += entry.size
            if total > MAX_TOTAL:
                raise InstallError("archive exceeds unpacked size limit")
            parts = member_parts(entry)
            if parts in seen:
                raise InstallError("duplicate archive member")
            seen.add(parts)
            if not parts:
                continue
            # Refuse aliases on a case-insensitive Mac volume, including parent
            # aliases, and do not traverse a file that was declared a directory.
            for i in range(1, len(parts) + 1):
                key = "/".join(parts[:i])
                kind = "dir" if i < len(parts) or entry.isdir() else "file"
                prev = registry.setdefault(key.lower(), (key, kind))
                if prev != (key, kind):
                    raise InstallError("conflicting archive member: " + key)
            out = target.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            raw_time = Decimal(str(entry.pax_headers.get("mtime", entry.mtime)))
            if not raw_time.is_finite() or not Decimal(0) <= raw_time <= Decimal(9000000000):
                raise InstallError("invalid member timestamp")
            ns = int(raw_time * 1000000000)
            if entry.isdir():
                out.mkdir(mode=0o755, exist_ok=True)
                dirtimes.append((out, ns))
                continue
            with bundle.extractfile(entry) as inp, out.open("xb") as fh:
                shutil.copyfileobj(inp, fh, 1024 * 1024)
                if fh.tell() != entry.size:
                    raise InstallError("truncated archive member")
            if parts[0] in ("blood", "blood-dev") and not entry.mode & 0o111:
                raise InstallError("compiler binary is not executable")
            out.chmod(0o755 if entry.mode & 0o111 else 0o644)
            os.utime(str(out), ns=(ns, ns))
    for d, ns in sorted(dirtimes, key=lambda item: len(item[0].parts), reverse=True):
        d.chmod(0o755)
        os.utime(str(d), ns=(ns, ns))


def verify_payload(st, version, probe):
    for rel in sorted(ROOT_FILES | {"std-store/sysroot.k2", "share/skill/.version",
                    "share/skill/SKILL.md", "share/skill/std.sig", "share/skill/pkg.sig",
                    "share/migrations/UPGRADE.md", "share/migrations/api-diff.txt"}):
        f = st / rel
        if not f.is_file() or f.stat().st_size == 0:
            raise InstallError("required package member missing: " + rel)
    if (st / "share/skill/.version").read_text().strip() != version:
        raise InstallError("packaged version metadata does not match archive name")
    if not re.fullmatch(r"[0-9a-f]{40}", (st / "UPSTREAM_REV").read_text().strip()):
        raise InstallError("invalid upstream source revision")
    for name in ("blood", "blood-dev"):
        binary = st / name
        if command(["/usr/bin/lipo", "-archs", binary]) != "x86_64":
            raise InstallError(name + ": expected a single x86_64 architecture")
        command(["/usr/bin/codesign", "--verify", "--strict", binary])
    home, tmp, app = probe / "home", probe / "tmp", probe / "app"
    for d in (home, tmp, app):
        d.mkdir()
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "TMPDIR": str(tmp),
           "XDG_CACHE_HOME": str(home / ".cache"), "LC_ALL": "C", "BLOOD_THREADS": "1", "BLOOD_JOBS": "1"}
    env.update(BLOOD_OFFLINE="1", BLOOD_TOOLCHAIN_AUTO="0")
    blood = st / "blood"
    if json.loads(command([blood, "--json", "--version"], env, app)).get("version") != version:
        raise InstallError("compiler reports a different release version")
    command([st / "blood-dev", "--version"], env, app)
    (app / "package.blood").write_text('Package { name: "probe" }\n')
    (app / "main.blood").write_text('namespace probe;\nfn size(text: str) -> u64 { text.len() }\n')
    env["BLOOD_QUERY_PROFILE"] = "1"
    text, profile = command([blood, "--db", str(probe / "db"), "--json", "check"], env, app, True)
    verify_std_query(json.loads(text), profile)


def verify_std_query(result, profile):
    # A prefix hit alone is not a completed check of the freshly created app.
    # Use the proof and clean-query witnesses from upstream check-packaged-std.sh.
    if (not isinstance(result, dict) or result.get("ok") is not True or result.get("route") != "query-v2"
            or result.get("stage") != "check" or result.get("packages") != ["probe"]
            or not re.search(r"^proofs prefix=[1-9][0-9]* ", profile, re.M)
            or re.search(r"^certify std=", profile, re.M)
            or not re.search(r"^query files=[1-9][0-9]* (?:[^ \r\n]+ )*completed=[1-9][0-9]* "
                             r"(?:[^ \r\n]+ )*refused=0 blocked=0$", profile, re.M)):
        raise InstallError("compiler did not complete the probe using the packaged standard-library proof")


def publish_exclusive(src, dest):
    # POSIX rename() can replace an empty destination directory after a race.
    # Darwin's single RENAME_EXCL operation must succeed without replacing it.
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    fn = lib.renamex_np
    fn.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    fn.restype = ctypes.c_int
    if fn(os.fsencode(src), os.fsencode(dest), 4):  # Darwin RENAME_EXCL
        code = ctypes.get_errno()
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise InstallError("destination already exists; nothing replaced")
        raise OSError(code, os.strerror(code), str(dest))


def install(archive, dest, expected):
    m = ARCHIVE.fullmatch(archive.name)
    if not m:
        raise InstallError("expected blood-X.Y.Z-macos-x86_64.tar.gz")
    parent = dest.parent.resolve(strict=True)
    dest = parent / dest.name
    if not parent.is_dir() or not dest.name or os.path.lexists(str(dest)):
        raise InstallError("destination must not exist; choose a new directory under an existing parent")
    with tempfile.TemporaryDirectory(prefix=".blood-install-", dir=str(parent)) as t:
        staging = Path(t)
        private_archive, payload = staging / "source.tar.gz", staging / "payload"
        payload.mkdir(mode=0o755)
        verified_copy(archive, private_archive, expected)
        extract(private_archive, payload)
        # The probe must be outside a project that might contain a version pin.
        with tempfile.TemporaryDirectory(prefix="blood-install-probe-") as p:
            verify_payload(payload, m[1], Path(p))
        publish_exclusive(payload, dest)
    return dest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    cli.add_argument("destination", type=Path, help="new directory; its parent must already exist")
    checks = cli.add_mutually_exclusive_group()
    checks.add_argument("--sha256", help="trusted expected archive digest")
    checks.add_argument("--checksums", type=Path, help="default: SHA256SUMS.txt next to the archive")
    args = cli.parse_args()
    try:
        check_host()
        arc = args.archive.expanduser().absolute()
        dest = args.destination.expanduser().absolute()
        digest = expected_digest(arc.name, args.sha256, args.checksums or arc.parent / "SHA256SUMS.txt")
        dest = install(arc, dest, digest)
        print("Installed Blood at {}. No PATH or shell configuration was changed.".format(dest))
    except (InstallError, OSError, RuntimeError, tarfile.TarError, InvalidOperation,
            UnicodeError, json.JSONDecodeError, EOFError) as exc:
        cli.exit(1, "install-intel: {}\n".format(exc))


if __name__ == "__main__":
    main()
