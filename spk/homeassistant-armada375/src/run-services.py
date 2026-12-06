"""Supervise HA and Matter without altering the existing manual HA installation."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(os.environ["SYNOPKG_PKGDEST"])
VAR = Path(os.environ["SYNOPKG_PKGVAR"])
BUNDLE = ROOT / "share/bundle"
RUNTIME = ROOT / "share/matter-runtime"
BASE_ENV = os.environ.copy()
BASE_ENV["HOME"] = str(VAR)
BASE_ENV.pop("LD_LIBRARY_PATH", None)
HA_ENV = BASE_ENV.copy()
# Keep group libraries separated and avoid injecting compiler fallbacks by default.
groups = ["pillow", "transitive", "core", "crypto", "numpy", "fortran-runtime",
          "av", "turbojpeg", "bluetooth", "grpcio", "regex", "psutil", "vad", "speex", "miniaudio", "cached-ipaddress", "greenlet"]
HA_ENV["LD_LIBRARY_PATH"] = ":".join(str(BUNDLE / "libs" / group / "runtime-libs")
                                     for group in groups if (BUNDLE / "libs" / group / "runtime-libs").is_dir())
HA_ENV.update(UV_NO_BUILD="1", UV_NO_INDEX="1", UV_FIND_LINKS=str(BUNDLE / "wheelhouse"),
              PYTHONNOUSERSITE="1")
PYTHON = ROOT / "env/bin/python"
NODE = RUNTIME / "bin/node"
ENTRY = RUNTIME / "matter/node_modules/matter-server/dist/esm/bin.js"

def check():
    modules = ("numpy", "av", "miniaudio", "grpc", "regex", "cryptography",
               "micro_vad_cpp", "speex_noise_cpp", "greenlet", "pyatv", "matter_server.client",
               "chip.clusters", "homeassistant.components.apple_tv", "homeassistant.components.matter")
    code = "import importlib; " + "; ".join(f"importlib.import_module({m!r})" for m in modules)
    code += "; from turbojpeg import TurboJPEG; TurboJPEG(); print('ARMv7 module imports passed')"
    subprocess.run([PYTHON, "-c", code], env=HA_ENV, check=True)
    subprocess.run([NODE, "--max-old-space-size=128", ENTRY, "--help"], env=BASE_ENV, check=True)

def port_busy(port):
    with socket.socket() as s:
        s.settimeout(.25)
        return s.connect_ex(("127.0.0.1", port)) == 0

def main():
    if "--check" in sys.argv:
        check()
        return 0
    if port_busy(8123) or port_busy(5580):
        print("Port 8123 or 5580 already occupied; stop the old service explicitly before migration.", flush=True)
        return 1
    conf = VAR / "config"
    fabric = VAR / "matter"
    conf.mkdir(parents=True, exist_ok=True)
    fabric.mkdir(parents=True, exist_ok=True)
    os.chmod(fabric, 0o700)
    children = []
    stop = False
    def request_stop(*_):
        nonlocal stop
        stop = True
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, request_stop)
    try:
        matter = subprocess.Popen([NODE, "--max-old-space-size=128", ENTRY,
            "--storage-path", str(fabric), "--port", "5580", "--listen-address", "127.0.0.1",
            "--disable-dashboard", "--ble-proxy"], env=BASE_ENV)
        children.append(matter)
        deadline = time.monotonic() + 90
        while not stop and not port_busy(5580) and matter.poll() is None and time.monotonic() < deadline:
            time.sleep(1)
        if stop:
            return 0
        if matter.poll() is not None or not port_busy(5580):
            print("Matter server failed readiness check. Not starting combined service.", flush=True)
            return 1
        print("Matter listening on ws://127.0.0.1:5580/ws", flush=True)
        ha = subprocess.Popen([PYTHON, "-m", "homeassistant", "--config", str(conf)], env=HA_ENV)
        children.append(ha)
        while not stop:
            if ha.poll() is not None:
                return ha.returncode or 1
            if matter.poll() is not None:
                print("Matter stopped unexpectedly; stopping combined service.", flush=True)
                return 1
            time.sleep(1)
        return 0
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

if __name__ == "__main__":
    sys.exit(main())
