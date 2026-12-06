#!/bin/bash
# Private musl runtime only: never modify DSM's loader or libc.
set -euo pipefail
out="$(realpath -m "${1:-matter-candidate}")"
mkdir -p "$out/bin" "$out/lib" "$out/matter"
# Signed Alpine packages supply the ARMv7 runtime and its transitive libraries.
docker pull --platform linux/arm/v7 alpine:3.22
docker image inspect alpine:3.22 --format '{{json .RepoDigests}}' > "$out/alpine-image.txt"
docker run --rm --platform linux/arm/v7 -v "$out:/out" alpine:3.22 /bin/sh -ec '
    apk add --no-cache nodejs icu-data-full
    apk info -vv > /out/alpine-packages.txt
    cp /usr/bin/node /out/bin/node-real
    ldd /usr/bin/node > /out/node-ldd.txt
    cat /out/node-ldd.txt
    cp -L /lib/ld-musl-armhf.so.1 /out/lib/ld-musl-armhf.so.1
    awk '\''$2 == "=>" && $3 ~ /^\// {print $3}'\'' /out/node-ldd.txt |
      while read -r lib; do cp -L "$lib" "/out/lib/$(basename "$lib")"; done
    cp -L /usr/lib/libicudata.so.76 /out/lib/
    chmod 755 /out/bin/node-real /out/lib/ld-musl-armhf.so.1
'
# Docker writes as root. Return ownership to the CI user.
sudo chown -R "$(id -u):$(id -g)" "$out"
cat > "$out/bin/node" <<'SH'
#!/bin/sh
dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || exit 1
exec "$dir/../lib/ld-musl-armhf.so.1" --library-path "$dir/../lib" "$dir/node-real" "$@"
SH
chmod 755 "$out/bin/node"
readelf -h -l -V "$out/bin/node-real" > "$out/node-elf.txt"
python3 - "$out" <<'PY'
import pathlib, re, struct, subprocess, sys
root = pathlib.Path(sys.argv[1])
for path in [root / "bin/node-real", *(root / "lib").iterdir()]:
    with path.open("rb") as f:
        header = f.read(52)
    assert header[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<H", header, 18)[0] == 40, path
    flags = struct.unpack_from("<I", header, 36)[0]
    assert not flags & 0x200, f"Soft-float ABI: {path}"
    report = subprocess.check_output(["readelf", "-d", str(path)], text=True)
    # libgcc can define GLIBC_* compatibility symbol versions even on musl.
    # A DT_NEEDED dependency on glibc or its loader is what we must reject.
    assert not re.search(r"Shared library: \[(?:libc\.so\.6|ld-linux[^\]]*)\]", report), f"Unexpected glibc dependency: {path}"
print("PASS: isolated ARMv7 musl ELF audit")
PY
armnode() {
    qemu-arm -cpu cortex-a9 "$out/lib/ld-musl-armhf.so.1" --library-path "$out/lib" "$out/bin/node-real" "$@"
}
armnode --version | tee "$out/node-version.txt"
armnode -e 'const [major,minor]=process.versions.node.split(".").map(Number); if(major!==22 || minor<13)process.exit(1); console.log(process.arch,process.versions); if(process.arch!=="arm")process.exit(1);'
(cd "$out/matter"; npm init --yes >/dev/null; version="$(npm view matter-server version)"; npm install --save-exact --omit=optional --ignore-scripts "matter-server@$version"; platform_version="$(node -p "require('./node_modules/@matter/main/package.json').version")"; npm install --save-exact --omit=optional --ignore-scripts "@matter/nodejs@$platform_version")
if find "$out/matter/node_modules" -type f -name '*.node' | grep -q .; then
    echo "Native npm addons require a separate ARM build" >&2
    exit 1
fi
entry="$out/matter/node_modules/matter-server/dist/esm/bin.js"
test -f "$entry"
armnode --max-old-space-size=128 "$entry" --help
printf '%s\n' "EXPERIMENTAL: requires on-device kernel, IPv6, commissioning and RAM tests." > "$out/STATUS.txt"
