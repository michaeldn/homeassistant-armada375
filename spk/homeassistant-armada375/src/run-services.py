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

def stop_child(child):
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main():
    if "--check" in sys.argv:
        check()
        return 0
    if port_busy(8123):
        print("Port 8123 already occupied; stop the old HA service explicitly.", flush=True)
        return 1
    conf = VAR / "config"
    fabric = VAR / "matter"
    conf.mkdir(parents=True, exist_ok=True)
    fabric.mkdir(parents=True, exist_ok=True)
    os.chmod(fabric, 0o700)
    ha = matter = None
    stop = False
    def request_stop(*_):
        nonlocal stop
        stop = True
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, request_stop)
    try:
        # Start HA independently of Matter; a Matter failure must not take HA down.
        ha = subprocess.Popen([PYTHON, "-m", "homeassistant", "--config", str(conf)], env=HA_ENV)
        next_attempt = time.monotonic()
        deadline = None
        ready = False
        while not stop:
            if ha.poll() is not None:
                return ha.returncode or 1
            now = time.monotonic()
            if matter is not None:
                if matter.poll() is not None or (not ready and now >= deadline):
                    print("Matter exited or failed readiness; HA remains running; retry in 120s.", flush=True)
                    stop_child(matter)
                    matter = None
                    next_attempt = now + 120
                elif not ready and port_busy(5580):
                    ready = True
                    print("Matter listening on ws://127.0.0.1:5580/ws", flush=True)
            elif now >= next_attempt and port_busy(8123):
                if port_busy(5580):
                    print("Port 5580 is occupied; HA remains running; retry in 120s.", flush=True)
                    next_attempt = now + 120
                else:
                    try:
                        matter = subprocess.Popen([NODE, "--max-old-space-size=128", ENTRY,
                            "--storage-path", str(fabric), "--port", "5580", "--listen-address", "127.0.0.1",
                            "--disable-dashboard", "--disable-ota", "--ble-proxy"], env=BASE_ENV)
                        ready = False
                        deadline = now + 900
                    except OSError as exc:
                        print(f"Matter launch failed: {exc}; HA remains running.", flush=True)
                        next_attempt = now + 120
            time.sleep(1)
        return 0
    finally:
        stop_child(matter)
        stop_child(ha)


if __name__ == "__main__":
    sys.exit(main())
