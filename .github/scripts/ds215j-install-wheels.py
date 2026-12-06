#!/usr/bin/env python3
"""Install the verified DS215j wheel artifacts, repairing platform metadata."""
import base64
import csv
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import zipfile

from pip._vendor.packaging.tags import parse_tag, sys_tags
from pip._vendor.packaging.utils import parse_wheel_filename

home = Path.home()
base = home / "ha-wheels"
if sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 14) or os.uname().machine != "armv7l":
    raise SystemExit("Run in Python 3.14 ha-test on the ARMv7 NAS.")
supported = set(sys_tags())
fixed = base / "corrected"
fixed.mkdir(parents=True, exist_ok=True)
known_groups = ("core", "transitive", "pillow", "bluetooth", "crypto", "psutil", "grpcio", "regex", "numpy", "vad", "speex", "miniaudio", "av")
groups = tuple(sys.argv[1:]) or known_groups
if any(group not in known_groups for group in groups):
    raise SystemExit(f"Groups must be selected from {known_groups}")
wheels = []
for group in groups:
    archive = home / f"ds215j-python314-{group}.zip"
    if not archive.is_file():
        print(f"Not downloaded yet: {group}", flush=True)
        continue
    dest = base / group
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        wheel_names = [n for n in z.namelist() if n.startswith("wheels/") and n.endswith(".whl") and len(Path(n).parts) == 2]
        if not wheel_names:
            raise SystemExit(f"No wheel files in {archive.name}")
        z.extractall(dest)
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=dest, check=True)
    for path in sorted(dest / name for name in wheel_names):
        _, _, _, filename_tags = parse_wheel_filename(path.name)
        if not filename_tags & supported:
            raise SystemExit(f"Unsupported wheel filename: {path.name}")
        with zipfile.ZipFile(path) as src:
            if not any(n.endswith(".so") for n in src.namelist()):
                raise SystemExit(f"Native extension missing in {path.name}")
            meta = next(n for n in src.namelist() if n.endswith(".dist-info/WHEEL"))
            rec = meta.rsplit("/", 1)[0] + "/RECORD"
            old = src.read(meta).decode("utf-8")
            lines = old.splitlines(keepends=True)
            actual = set()
            changed = False
            for i, line in enumerate(lines):
                if not line.startswith("Tag: "):
                    continue
                tag = line[5:].strip()
                parts = tag.rsplit("-", 1)
                if parts[1] in ("linux_arm_unknown_linux_gnueabi", "linux_arm_unknown_linux_gnueabihf", "arm_unknown_linux_gnueabi", "arm_unknown_linux_gnueabihf"):
                    tag = parts[0] + "-linux_armv7l"
                    lines[i] = "Tag: " + tag + "\n"
                    changed = True
                actual.update(parse_tag(tag))
            if actual != filename_tags:
                raise SystemExit(f"Unexpected metadata in {path.name}: {old}")
            target = fixed / path.name
            new = "".join(lines).encode()
            if any(n.endswith((".dist-info/RECORD.jws", ".dist-info/RECORD.p7s")) for n in src.namelist()):
                raise SystemExit(f"Signed wheel requires separate handling: {path.name}")
            rows = list(csv.reader(io.StringIO(src.read(rec).decode())))
            count = 0
            for row in rows:
                if row[0] == meta:
                    row[1] = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(new).digest()).decode().rstrip("=")
                    row[2] = str(len(new))
                    count += 1
            if count != 1:
                raise SystemExit(f"Invalid RECORD in {path.name}")
            buf = io.StringIO(newline="")
            csv.writer(buf).writerows(rows)
            with zipfile.ZipFile(target, "w") as out:
                for item in src.infolist():
                    content = new if item.filename == meta else buf.getvalue().encode() if item.filename == rec else src.read(item)
                    out.writestr(item, content)
            print(("Repaired" if changed else "Verified"), target.name, flush=True)
            wheels.append(str(target))
if not wheels:
    raise SystemExit("No downloaded wheel artifacts found in home directory.")
subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", "--force-reinstall", *wheels], check=True)
print("All downloaded wheels installed. Next: pip check and on-device imports.")
