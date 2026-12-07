# Experimental DS215j single-SPK build

Target: DS215j / Armada375, DSM 7.1, ARMv7 hard-float, glibc 2.26, Python 3.14.10,
Home Assistant 2026.11.3. The builder reuses exactly the known artifact IDs
from the successful on-device wheel work. Those actions artifacts expire;
a later release will need reproducible fresh builds and durable release assets.

## Build gates

1. Resolve HA, standard/default integrations, IPP, Harmony, HomeKit, Apple TV,
   and Matter client dependencies to one offline ARMv7 wheelhouse. Verify
   artifact checksums and reject incompatible native binaries.
2. Reuse the exact Node 22.23.5 private glibc runtime from run 47721606710,
   which passed JavaScript, clock, crypto and Matter server startup on a physical
   DS215j. Reuse the original SPK's Matter.js 0.18.1 / matter-server 1.6.1 tree.
   Verify downloaded artifact digests and runtime checksums, then repeat the
   ARM QEMU smoke tests.
3. Assemble a single experimental SPK using spksrc.
   The SPK declares Python 3.14 as a DSM package dependency. The installer
   requires exactly the tested Python version; Python is not bundled.
4. Validate the build on a real DSM 7.1 device before a supported release.
   QEMU and static glibc checks cannot prove old-kernel, loader, C++ ABI,
   multicast/IPv6, radio proxy, or memory compatibility.

## Safety and operation

- No replacement of DSM's libc or system Node.
- No automatic migration of an existing manual installation.
- HA config and Matter fabric data are kept in the package's persistent var
  directory, not its versioned installation files.
- Matter's WebSocket endpoint is bound to loopback only:
  `ws://127.0.0.1:5580/ws`. Add Matter in HA using that URL after validation.
- Home Assistant starts independently; Matter starts when HA is listening and retries after a failure without stopping HA. Occupied port 8123 blocks HA; occupied port 5580 blocks only Matter. OTA updates are disabled to reduce resource use.
- Package installation does not knowingly download or build Python wheels.
  Additional integrations beyond those in the bundle may need new wheels.
- Do not install this candidate alongside a running Home Assistant instance.
- Do not reset existing Apple Home Matter devices: use multi-admin to share
  them only after the local controller has passed on-device commissioning.

Before release: test fresh install, HA UI, Apple TV pairing/audio controls, one
Matter device shared from Apple Home, local IPv6/Thread reachability, reboot,
stop/start, memory/swap usage during normal use, config retention during upgrade,
and rollback. Do not publish a release until these pass.
