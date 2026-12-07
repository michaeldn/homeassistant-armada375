SPK_NAME = homeassistant-armada375
SPK_VERS = 2026.11.3
SPK_REV = 2
SPK_ICON = ../homeassistant/src/homeassistant.png

# Only the Armada375 target is declared by the experimental package.
REQUIRED_MIN_DSM = 7.1
SPK_PACKAGE_ARCHS = armada375
SPK_DEPENDS = python314
MAINTAINER = michaeldn
DISABLE_GITHUB_MAINTAINER = 1
MAINTAINER_URL = https://github.com/michaeldn
DESCRIPTION = Experimental native Home Assistant Core with Apple TV and Matter for Synology Armada375.
DISPLAY_NAME = Home Assistant Armada375
HOMEPAGE = https://github.com/michaeldn/homeassistant-armada375
LICENSE = Apache 2.0
CHANGELOG = DS215j-tested private Node runtime; Matter starts independently of Home Assistant. Commissioning and upgrade validation required.
STARTABLE = yes
SERVICE_USER = auto
SERVICE_SETUP = src/service-setup.sh
SERVICE_PORT = 8123
SERVICE_PORT_TITLE = Home Assistant HTTP
ADMIN_PORT = $(SERVICE_PORT)
# All payloads have already passed their own ABI checks. There are no spksrc
# cross dependencies or PLIST entries to copy/strip.
COPY_TARGET = stage_empty_target
STRIP_TARGET = stage_native_bundle

include ../../mk/spksrc.spk.mk

.PHONY: stage_empty_target stage_native_bundle
stage_empty_target:
	@install -d $(STAGING_DIR)


stage_native_bundle:
	@test -f /spksrc/candidate/install-lock.txt
	@test -x /spksrc/matter-candidate/bin/node
	@install -d $(STAGING_DIR)/share
	@cp -a /spksrc/candidate $(STAGING_DIR)/share/bundle
	@cp -a /spksrc/matter-candidate $(STAGING_DIR)/share/matter-runtime
	@install -m 644 src/run-services.py $(STAGING_DIR)/share/run-services.py
