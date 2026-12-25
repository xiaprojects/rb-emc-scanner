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

# ota/build_ota.sh DEB [OUTDIR]: make the OTA package from the DEB. Prints its path.
# From rb-platform docs/packaging.md. RB-01 unpacks it over / and runs nothing.
set -euo pipefail
COMPONENT="rbemcscanner"

HERE=$(cd "$(dirname "$0")" && pwd)
DEB=$(realpath "$1")
OUTDIR=$(realpath -m "${2:-dist}")
VERSION=$(tr -d '[:space:]' < "$HERE/$COMPONENT.version")
[[ "$VERSION" =~ ^[0-9]+$ ]] || { echo "$COMPONENT.version is not a whole number: $VERSION" >&2; exit 1; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/root"
dpkg-deb -x "$DEB" "$STAGE"

INSTALLED=$(tr -d '[:space:]' < "$STAGE/opt/stratux/$COMPONENT.version") || {
  echo "the DEB has no /opt/stratux/$COMPONENT.version" >&2; exit 1; }
[ "$INSTALLED" = "$VERSION" ] || { echo "the DEB has number $INSTALLED, ota/ has $VERSION" >&2; exit 1; }
# The builder's settings are there. An update must never replace them.
[ ! -e "$STAGE/boot" ] || { echo "the DEB has files in /boot" >&2; exit 1; }

# Files and links only, never folders: a folder entry can replace a link such as /lib on the unit.
(cd "$STAGE" && find . \( -type f -o -type l \) -printf '%P\0' | sort -z) > "$WORK/files"
mkdir -p "$OUTDIR"
OUT="$OUTDIR/$COMPONENT-$VERSION-$(date -u +%Y%m%d).tgz"
tar -C "$STAGE" --null --no-recursion -T "$WORK/files" \
    --owner=0 --group=0 --numeric-owner -czf "$OUT"
echo "$OUT"
