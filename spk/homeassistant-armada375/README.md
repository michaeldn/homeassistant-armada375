# Experimental DS215j single-SPK build

Target: DS215j / Armada375, DSM 7.1, ARMv7 hard-float, glibc 2.26, Python 3.14.10,
Home Assistant 2026.11.3. The builder reuses exactly the known artifact IDs
from the successful on-device wheel work. Those actions artifacts expire;
a later release will need reproducible fresh builds and durable release assets.

## Build gates

1. Resolve HA, standard/default integrations, IPP, Harmony, HomeKit, Apple TV,
   and Matter client dependencies to one offline ARMv7 wheelhouse. Verify
   artifact checksums and reject incompatible native binaries.
2. Probe Node 22 ARMv6 hard-float (instruction-compatible with ARMv7) from the
   Node unofficial-builds project, then test imports with ARM QEMU. This
   is an experimental candidate, not a supported Synology Node distribution.
3. Only if both jobs pass, assemble a single experimental SPK using spksrc.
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
- Package service startup refuses to start on occupied ports 8123 or 5580.
- Package installation does not knowingly download or build Python wheels.
  Additional integrations beyond those in the bundle may need new wheels.
- Do not install this candidate alongside a running Home Assistant instance.
- Do not reset existing Apple Home Matter devices: use multi-admin to share
  them only after the local controller has passed on-device commissioning.

Before release: test fresh install, HA UI, Apple TV pairing/audio controls, one
Matter device shared from Apple Home, local IPv6/Thread reachability, reboot,
stop/start, memory/swap usage during normal use, config retention during upgrade,
and rollback. Do not publish a release until these pass.
