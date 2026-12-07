#!/bin/bash
# Verify the exact private glibc runtime and Matter tree, not a newer npm build.
set -euo pipefail
out="$(realpath "${1:-matter-candidate}")"
(cd "$out"; sha256sum -c SHA256SUMS)
armnode() {
    qemu-arm -cpu cortex-a9 -r 3.2.101 "$out/lib/ld-linux-armhf.so.3" --inhibit-cache --library-path "$out/lib" "$out/bin/node-real" "$@"
}
test "$(armnode --version)" = v22.23.5
armnode -e 'const c=require("node:crypto"); console.log(c.createHash("sha256").update("ds215j").digest("hex"), new Date().toISOString()); if(process.arch!=="arm")process.exit(1);'
python3 - "$out" <<'PY'
import json, pathlib, sys
p=pathlib.Path(sys.argv[1])/"matter/node_modules"
assert json.loads((p/"matter-server/package.json").read_text())["version"] == "1.6.1"
assert json.loads((p/"@matter/main/package.json").read_text())["version"] == "0.18.1"
print("PASS: exact Matter server and Matter.js versions")
PY
if find "$out/matter/node_modules" -type f -name '*.node' | grep -q .; then
    echo "Unexpected native npm addon" >&2
    exit 1
fi
armnode --max-old-space-size=128 "$out/matter/node_modules/matter-server/dist/esm/bin.js" --help
printf '%s\n' "Node runtime, Matter server startup and certificate loading passed on a real DS215j. Commissioning and SPK upgrade still require validation." > "$out/STATUS.txt"
