"""Vendor the crates locked in Cargo.lock using verified HTTPS downloads.

Creates vendor/<name>-<version>/ trees plus .cargo-checksum.json so cargo can
use a directory source without touching the network (schannel is unavailable
in this environment, but Python's OpenSSL works).
"""
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import urllib.request

ROOT = r"C:\Users\jh\Documents\deepseek-harness\default-workspace\quiet-battery"
LOCK = os.path.join(ROOT, "Cargo.lock")
VENDOR = os.path.join(ROOT, "vendor")


def parse_lock(path):
    text = open(path, encoding="utf-8").read()
    packages = []
    for block in text.split("[[package]]")[1:]:
        name = re.search(r'^name = "([^"]+)"', block, re.M)
        version = re.search(r'^version = "([^"]+)"', block, re.M)
        checksum = re.search(r'^checksum = "([0-9a-f]{64})"', block, re.M)
        source = re.search(r'^source = "([^"]+)"', block, re.M)
        if not (name and version):
            continue
        if not (source and "crates.io" in source.group(1)):
            continue
        packages.append((name.group(1), version.group(1), checksum.group(1) if checksum else None))
    return packages


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(name, version):
    url = f"https://static.crates.io/crates/{name}/{name}-{version}.crate"
    req = urllib.request.Request(url, headers={"User-Agent": "vendor-script"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def main():
    os.makedirs(VENDOR, exist_ok=True)
    for name, version, checksum in parse_lock(LOCK):
        target = os.path.join(VENDOR, f"{name}-{version}")
        if os.path.isdir(target) and os.path.isfile(os.path.join(target, ".cargo-checksum.json")):
            print("skip", name, version)
            continue
        data = fetch(name, version)
        digest = hashlib.sha256(data).hexdigest()
        if checksum and digest != checksum:
            raise SystemExit(f"checksum mismatch for {name}-{version}: {digest} != {checksum}")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = []
            for m in tar.getmembers():
                parts = m.name.split("/", 1)
                if len(parts) != 2 or parts[1] == "":
                    continue
                m.name = parts[1]
                members.append(m)
            tar.extractall(target, members=members)
        files = {}
        for base, _dirs, names in os.walk(target):
            for n in names:
                p = os.path.join(base, n)
                rel = os.path.relpath(p, target).replace(os.sep, "/")
                files[rel] = sha256_file(p)
        with open(os.path.join(target, ".cargo-checksum.json"), "w", encoding="utf-8") as fh:
            json.dump({"files": files, "package": digest}, fh)
        print("vendored", name, version, len(files), "files")


if __name__ == "__main__":
    main()
