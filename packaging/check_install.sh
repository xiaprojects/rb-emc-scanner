#!/bin/bash
# This file is part of RB.
#
# Copyright (C) 2026 XIAPROJECTS SRL
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

# packaging/check_install.sh DIST: install the DEB in a clean Debian Trixie container, the release
# the RB-01 image uses, run the program there, unpack the OTA package over it, then remove it.
# Needs docker. It is not a test on a unit.
set -euo pipefail
DIST=$(realpath "$1")
docker run --rm -i --network host -v "$DIST:/dist:ro" debian:trixie bash -eu <<'IN'
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends /dist/*.deb > /dev/null 2>&1 ||
  { apt-get install -y --no-install-recommends /dist/*.deb; exit 1; }
check() {
  cd /tmp
  rbemc --version
  rbemc compare 2>&1 | grep -q "two scans with everything off"      # reads the configuration
  rbemc devices 2>&1 | grep -q "no RTL-SDR receiver found"          # loads librtlsdr
  command -v rtl_power > /dev/null
}
check
grep -qxE '[0-9]+' /opt/stratux/rbemcscanner.version
links=$(readlink /lib /bin)
tar -xzf /dist/*.tgz -C /
[ "$links" = "$(readlink /lib /bin)" ]
dpkg --verify rb-emc-scanner                 # the OTA package holds the same files as the DEB
check
apt-get purge -y -qq rb-emc-scanner > /dev/null
[ ! -e /opt/addons/rb-emc-scanner ] && [ ! -e /usr/bin/rbemc ]
echo "installed, updated and removed on $(. /etc/os-release; echo "$PRETTY_NAME")"
IN
