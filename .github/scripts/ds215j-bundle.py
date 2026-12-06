#!/usr/bin/env python3
"""Assemble existing DS215j artifacts and resolve binary-only HA dependencies."""
import argparse
import base64
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

from packaging.requirements import Requirement
from packaging.tags import parse_tag
from packaging.utils import parse_wheel_filename

HA_VERSION = "2026.11.3"
GROUPS = {
    "core": 15948303338, "transitive": 15950884208, "pillow": 15951603042,
    "bluetooth": 15952135659, "crypto": 15953915117, "psutil": 15952659451,
    "grpcio": 15956097420, "regex": 15955627687, "numpy": 15962085625,
    "miniaudio": 15961207396, "av": 15969394754, "vad": 15968757265,
    "speex": 15969372215, "turbojpeg": 15968731342,
    "fortran-runtime": 15967664431, "cached-ipaddress": 15975383158, "greenlet": 15997135645,
}
INTEGRATIONS = ("default_config", "frontend", "homekit", "harmony", "ipp", "apple_tv", "matter")
PLATFORMS = ["linux_armv7l", "manylinux2014_armv7l"] + [
    f"manylinux_2_{minor}_armv7l" for minor in range(26, 16, -1)
]
LEGACY_PLATFORMS = {
    "linux_arm_unknown_linux_gnueabi", "linux_arm_unknown_linux_gnueabihf",
    "arm_unknown_linux_gnueabi", "arm_unknown_linux_gnueabihf",
}

def run(*args):
    subprocess.run(args, check=True)

def safe_name(name):
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or "\\" in name:
        raise ValueError(f"Unsafe archive path: {name}")
    return p

def verify_artifact(archive, destination):
    with zipfile.ZipFile(archive) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate files in {archive}")
        for name in names:
            safe_name(name)
        checks = {}
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split(maxsplit=1)
            name = name.lstrip("*")
            safe_name(name)
            if name in checks or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"Invalid checksum for {name}")
            checks[name] = digest
        expected = {n for n in names if PurePosixPath(n).parts[0] in
                    {"wheels", "runtime-libs", "fallback-libs"}}
        if set(checks) != expected or not expected:
            raise ValueError(f"Artifact checksum coverage mismatch: {archive}")
        for name, digest in checks.items():
            data = z.read(name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Checksum mismatch: {name}")
            path = destination / safe_name(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

def normalize_wheel(source, dest):
    _, _, _, filename_tags = parse_wheel_filename(source.name)
    with zipfile.ZipFile(source) as src:
        files = src.namelist()
        if len(files) != len(set(files)):
            raise ValueError(f"Duplicate wheel members: {source.name}")
        for name in files:
            safe_name(name)
        meta, = [n for n in files if n.endswith(".dist-info/WHEEL")]
        rec = meta.rsplit("/", 1)[0] + "/RECORD"
        old = src.read(meta)
        lines = old.decode().splitlines(keepends=True)
        actual = set()
        for i, line in enumerate(lines):
            if line.startswith("Tag: "):
                tag = line[5:].strip()
                abi, platform = tag.rsplit("-", 1)
                if platform in LEGACY_PLATFORMS:
                    tag = abi + "-linux_armv7l"
                    lines[i] = f"Tag: {tag}\n"
                actual.update(parse_tag(tag))
        if actual != filename_tags:
            raise ValueError(f"Wheel tags mismatch: {source.name}")
        new = "".join(lines).encode()
        if new == old:
            shutil.copyfile(source, dest)
            return
        if any(n.endswith((".dist-info/RECORD.jws", ".dist-info/RECORD.p7s")) for n in files):
            raise ValueError(f"Cannot retag signed wheel {source.name}")
        rows = list(csv.reader(io.StringIO(src.read(rec).decode())))
        targets = [r for r in rows if r[0] == meta]
        if len(targets) != 1:
            raise ValueError(f"Invalid RECORD: {source.name}")
        targets[0][1:] = [
            "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(new).digest()).decode().rstrip("="),
            str(len(new)),
        ]
        buf = io.StringIO(newline="")
        csv.writer(buf).writerows(rows)
        with zipfile.ZipFile(dest, "w") as out:
            for info in src.infolist():
                content = new if info.filename == meta else buf.getvalue().encode() if info.filename == rec else src.read(info)
                out.writestr(info, content)

def check_elf(path, description):
    with path.open("rb") as f:
        header = f.read(52)
    if len(header) < 52 or header[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<H", header, 18)[0] != 40:
        raise ValueError(f"Not little-endian ARM32 ELF: {description}")
    flags = struct.unpack_from("<I", header, 36)[0]
    if flags & 0x200:
        raise ValueError(f"Soft-float ABI: {description}")
    versions = subprocess.check_output(["readelf", "--version-info", str(path)], text=True)
    required = {tuple(map(int, v.split("."))) for v in re.findall(r"\bGLIBC_([0-9]+(?:\.[0-9]+)+)\b", versions)}
    if any(v > (2, 26) for v in required):
        raise ValueError(f"Requires newer glibc: {description}: {sorted(required)}")

def audit(root):
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp) / "binary"
        for wheel in sorted((root / "wheelhouse").glob("*.whl")):
            try:
                with zipfile.ZipFile(wheel) as z:
                    for name in z.namelist():
                        if re.search(r"\.so(?:\.[0-9]+)*$", name):
                            tmp.write_bytes(z.read(name))
                            check_elf(tmp, f"{wheel.name}:{name}")
            except Exception as e:
                errors.append(str(e))
        for lib in sorted((root / "libs").rglob("*.so*")):
            try:
                check_elf(lib, str(lib.relative_to(root)))
            except Exception as e:
                errors.append(str(e))
    if errors:
        raise SystemExit("ABI audit failed:\n" + "\n".join(errors))
    print("PASS: all wheel extensions and bundled shared libraries passed static ARM/glibc audit")

def pip_compat_args():
    cmd = ["--disable-pip-version-check",
           "--only-binary=:all:", "--python-version", "3.14.10", "--implementation", "cp",
           "--abi", "cp314", "--extra-index-url", "https://www.piwheels.org/simple"]
    for platform in PLATFORMS:
        cmd += ["--platform", platform]
    return cmd

def pip_download(out, *args):
    run(sys.executable, "-m", "pip", "download", *pip_compat_args(), "--dest", str(out), *args)

def diagnose(root):
    """Report all direct integration resolver blockers rather than stopping at the first one."""
    reqs = (root / "requirements.txt").read_text().splitlines() + (root / "ha-direct.txt").read_text().splitlines()
    reqs = sorted({str(r) for raw in reqs if (r := Requirement(raw)).name != "homeassistant" and (not r.marker or r.marker.evaluate({"extra": "", "platform_machine": "armv7l"}))})
    def probe(req):
        cmd = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", *pip_compat_args(), "--find-links", str(root / "wheelhouse"), "--constraint", str(root / "constraints.txt"), req]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
            errors = [line for line in p.stdout.splitlines() + p.stderr.splitlines() if "ERROR:" in line or "no matching distributions" in line or "depends on" in line or "constraint" in line]
            return req, p.returncode, "\n".join(errors[-15:])
        except subprocess.TimeoutExpired:
            return req, 1, "Timed out"
    with ThreadPoolExecutor(max_workers=8) as pool:
        for req, rc, errors in pool.map(probe, reqs):
            print(f"DIAGNOSTIC {'FAIL' if rc else 'PASS'} {req} {errors if rc else ''}", flush=True)

def requirements(ha_wheel, out):
    with zipfile.ZipFile(ha_wheel) as z:
        names = set(z.namelist())
        seen, req = set(), set()
        pending = list(INTEGRATIONS)
        while pending:
            domain = pending.pop()
            if domain in seen:
                continue
            seen.add(domain)
            path = f"homeassistant/components/{domain}/manifest.json"
            if path not in names:
                raise ValueError(f"No manifest: {domain}")
            manifest = json.loads(z.read(path))
            req.update(manifest.get("requirements", []))
            pending.extend(manifest.get("dependencies", []))
        from email.parser import BytesParser
        metadata, = [n for n in names if n.endswith(".dist-info/METADATA")]
        direct = BytesParser().parsebytes(z.read(metadata)).get_all("Requires-Dist", [])
        (out / "ha-direct.txt").write_text("\n".join(direct) + "\n")
        (out / "constraints.txt").write_bytes(z.read("homeassistant/package_constraints.txt"))
    (out / "requirements.txt").write_text(f"homeassistant=={HA_VERSION}\n" + "\n".join(sorted(req)) + "\n")
    (out / "integrations.json").write_text(json.dumps(sorted(seen), indent=2) + "\n")


def build_pure_slixmpp(temp, wheelhouse):
    """Build upstream's optional pure-Python JID implementation from the pinned sdist."""
    import tarfile
    import urllib.request
    version = "1.17.0"
    with urllib.request.urlopen(f"https://pypi.org/pypi/slixmpp/{version}/json", timeout=60) as response:
        release = json.load(response)
    sdist, = [item for item in release["urls"] if item["packagetype"] == "sdist"]
    with urllib.request.urlopen(sdist["url"], timeout=60) as response:
        data = response.read()
    assert hashlib.sha256(data).hexdigest() == sdist["digests"]["sha256"]
    stage = temp / "slixmpp-source"
    stage.mkdir()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        archive.extractall(stage, filter="data")
    src, = stage.iterdir()
    pyproject = src / "pyproject.toml"
    original = pyproject.read_text()
    marker = "[[tool.setuptools-rust.ext-modules]]"
    assert marker in original, "Expected optional Rust extension declaration not found"
    # The Rust JID accelerator is optional; use upstream slixmpp/jid.py instead.
    updated = original.replace(marker, "[tool.slixmpp-rust-disabled]")
    updated = re.sub(r'"setuptools-rust[^"]*"\s*,?', "", updated)
    pyproject.write_text(updated)
    run(sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(wheelhouse), str(src))
    wheel, = wheelhouse.glob("slixmpp-*.whl")
    name, actual, _, tags = parse_wheel_filename(wheel.name)
    assert name == "slixmpp" and str(actual) == version
    assert all(t.abi == "none" and t.platform == "any" for t in tags), wheel
    with zipfile.ZipFile(wheel) as z:
        assert "slixmpp/jid.py" in z.namelist()
        assert not any(n.endswith((".so", ".pyd")) for n in z.namelist())
    print(f"PASS: {wheel.name}, optional Rust extension disabled")

def assemble(source, out):
    out.mkdir(parents=True, exist_ok=False)
    wheelhouse = out / "wheelhouse"
    wheelhouse.mkdir()
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        for group in GROUPS:
            stage = temp / group
            verify_artifact(source / f"{group}.zip", stage)
            for wheel in sorted((stage / "wheels").glob("*.whl")):
                dest = wheelhouse / wheel.name
                if dest.exists():
                    raise ValueError(f"Duplicate wheel: {wheel.name}")
                normalize_wheel(wheel, dest)
            for kind in ("runtime-libs", "fallback-libs"):
                if (stage / kind).exists():
                    shutil.copytree(stage / kind, out / "libs" / group / kind)
        # This exact native regex wheel was broken in an earlier build.
        regex, = wheelhouse.glob("regex-*.whl")
        with zipfile.ZipFile(regex) as z:
            if not any(re.match(r"regex/_regex\..*\.so$", n) for n in z.namelist()):
                raise ValueError("regex C extension missing")
        pip_download(temp, "--no-deps", f"homeassistant=={HA_VERSION}")
        ha, = temp.glob("homeassistant-*.whl")
        requirements(ha, out)
        build_pure_slixmpp(temp, wheelhouse)
    native = sorted(wheelhouse.glob("*.whl"))
    try:
        pip_download(wheelhouse, "--find-links", str(wheelhouse), "--requirement",
                     str(out / "requirements.txt"), "--constraint", str(out / "constraints.txt"),
                     *map(str, native))
    except subprocess.CalledProcessError:
        diagnose(out)
        raise
    audit(out)
    (out / "artifact-sources.json").write_text(json.dumps(GROUPS, indent=2) + "\n")
    # Freeze the complete offline wheelhouse, including all explicitly staged wheels.
    pinned = {}
    for wheel in sorted(wheelhouse.glob("*.whl")):
        name, version, _, _ = parse_wheel_filename(wheel.name)
        if name in pinned and pinned[name] != str(version):
            raise ValueError(f"Multiple versions for {name}")
        pinned[name] = str(version)
    (out / "install-lock.txt").write_text("".join(f"{k}=={v}\n" for k, v in sorted(pinned.items())))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-ids", action="store_true")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.artifact_ids:
        print("\n".join(f"{group} {id}" for group, id in GROUPS.items()))
    else:
        assemble(args.source, args.out)
