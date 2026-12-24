#!/usr/bin/env python3
"""Record the pinned Blood checkout and ordered portability patches for a transfer.

A receipt records declared build inputs; it is not a signature or proof that an
untrusted compiler was built from them. Do not execute untrusted bootstrap data.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


def sha1(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("expected a 40-character Git object ID")
    return value


def record(directory, upstream, tree):
    if not directory.is_dir():
        raise ValueError("missing compiler patch directory")
    patches = sorted(directory.glob("*.patch"), key=lambda p: p.name)
    if not patches:
        raise ValueError("missing compiler patches")
    result = []
    for path in patches:
        if not re.fullmatch(r"[0-9]{4}-[a-z0-9-]+\.patch", path.name) or not path.is_file() or path.is_symlink():
            raise ValueError("invalid compiler patch: " + path.name)
        result.append({"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return {"format": "native-kit-compiler-source-v1", "upstream": sha1(upstream),
            "patched_git_tree": sha1(tree), "patches": result}


def contents(receipt):
    return (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode("ascii")


def verify(path, patches, upstream, tree=None):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 256 * 1024:
        raise ValueError("missing or invalid compiler source receipt; regenerate the transfer using this checkout")
    raw = path.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("patched_git_tree"), str):
        raise ValueError("malformed compiler source receipt")
    # When linking previously emitted IR there is no local Blood checkout.
    # The native self-build and release verifier compare the actual staged Git tree too.
    if raw != contents(record(patches, upstream, tree if tree is not None else data["patched_git_tree"])):
        raise ValueError("compiler source receipt does not match this checkout; regenerate the transfer")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("write", "verify"))
    parser.add_argument("--patches", required=True, type=Path)
    parser.add_argument("--upstream", required=True, type=sha1)
    parser.add_argument("--tree", type=sha1, help="Git tree after applying all patches; required when writing")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "write":
            if args.tree is None:
                parser.error("write requires --tree")
            args.file.write_bytes(contents(record(args.patches, args.upstream, args.tree)))
        else:
            verify(args.file, args.patches, args.upstream, args.tree)
    except (OSError, ValueError) as exc:
        parser.exit(1, "compiler source provenance: {}\n".format(exc))


if __name__ == "__main__":
    main()
