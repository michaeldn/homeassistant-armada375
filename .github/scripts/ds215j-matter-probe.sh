#!/bin/bash
# Experimental runtime candidate only. Never replace DSM's system libc.
set -euo pipefail
out="$(realpath -m "${1:-matter-candidate}")"
mkdir -p "$out/bin" "$out/matter"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
curl -fsSL --retry 3 https://nodejs.org/dist/index.json > "$scratch/index.json"
version="$(python3 -c 'import json,sys; print(next(v["version"] for v in json.load(open(sys.argv[1])) if v["version"].startswith("v22.") and v["lts"]))' "$scratch/index.json")"
archive="node-${version}-linux-armv6l.tar.xz"
base="https://unofficial-builds.nodejs.org/download/release/$version"
# ARMv6 hard-float is instruction-compatible with ARMv7 and is worth checking,
# but unofficial builds and this NAS are not supported Node platforms.
curl -fsSL --retry 3 "$base/SHASUMS256.txt" > "$scratch/SHASUMS256.txt"
curl -fsSL --retry 3 "$base/$archive" > "$scratch/$archive"
(cd "$scratch"; grep -E " [* ]?$archive$" SHASUMS256.txt | sha256sum -c -)
tar -xJf "$scratch/$archive" -C "$scratch"
install -m 755 "$scratch/node-$version-linux-armv6l/bin/node" "$out/bin/node"
readelf -h -l -V "$out/bin/node" > "$out/node-elf.txt"
python3 - "$out/bin/node" "$out/node-elf.txt" <<'PY'
import pathlib, re, struct, sys
header = pathlib.Path(sys.argv[1]).open("rb").read(52)
assert header[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<H", header, 18)[0] == 40
flags = struct.unpack_from("<I", header, 36)[0]
assert flags & 0x400 and not flags & 0x200, f"Unexpected ARM ABI {flags:#x}"
report = pathlib.Path(sys.argv[2]).read_text()
versions = {tuple(map(int, v.split("."))) for v in re.findall(r"\bGLIBC_([0-9]+(?:\.[0-9]+)+)\b", report)}
assert all(v <= (2, 26) for v in versions), f"Node requires newer glibc: {sorted(versions)}"
print("PASS static Node ELF check", sorted(versions))
PY
qemu-arm -cpu cortex-a9 -L /usr/arm-linux-gnueabihf "$out/bin/node" --version | tee "$out/node-version.txt"
(cd "$out/matter"; npm init --yes >/dev/null; version="$(npm view matter-server version)"; npm install --save-exact --omit=optional --ignore-scripts "matter-server@$version")
# This candidate is JavaScript-only: do not ship an x86 native npm module.
if find "$out/matter/node_modules" -type f -name '*.node' | grep -q .; then
    echo "Native npm addons require a separate ARM build" >&2
    exit 1
fi
entry="$out/matter/node_modules/matter-server/dist/esm/bin.js"
test -f "$entry"
qemu-arm -cpu cortex-a9 -L /usr/arm-linux-gnueabihf "$out/bin/node" --max-old-space-size=128 "$entry" --help
printf '%s\n' "$version" > "$out/node-release.txt"
printf '%s\n' "EXPERIMENTAL: requires DSM kernel, libstdc++, loader, IPv6, and on-device commissioning/RAM tests." > "$out/STATUS.txt"
