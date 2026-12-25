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

# packaging/build_deb.sh [OUTDIR]: make the DEB. Prints its path.
#
# The release is __version__, so that dpkg and `rbemc --version` always agree. A commit with a
# release tag must have the same number. There is no service and no settings file, so the package
# has no install scripts and no conffiles.
set -euo pipefail
umask 022
PACKAGE="rb-emc-scanner"
COMPONENT="rbemcscanner"

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUTDIR=$(realpath -m "${1:-$ROOT/dist}")
VERSION=$(sed -n 's/^__version__ = "\([0-9][0-9.]*\)"$/\1/p' "$ROOT/rbemc/__init__.py")
[ -n "$VERSION" ] || { echo "no release number in rbemc/__init__.py" >&2; exit 1; }
TAGS=$(git -C "$ROOT" tag --points-at HEAD 'v*' 2>/dev/null || true)
if [ -n "$TAGS" ] && ! grep -qxF "v$VERSION" <<< "$TAGS"; then
  echo "this commit is tagged $TAGS, but rbemc/__init__.py says $VERSION" >&2; exit 1
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/root"
install -d "$STAGE/DEBIAN"
(cd "$ROOT" && find rbemc -type f \( -name '*.py' -o -name '*.json' -o -path 'rbemc/web/*' \) -print0) |
  while IFS= read -r -d '' f; do
    install -D -m 0644 "$ROOT/$f" "$STAGE/opt/addons/$PACKAGE/$f"
  done
install -D -m 0755 "$ROOT/packaging/rbemc" "$STAGE/usr/bin/rbemc"
install -D -m 0644 "$ROOT/ota/$COMPONENT.version" "$STAGE/opt/stratux/$COMPONENT.version"
install -D -m 0644 "$ROOT/packaging/copyright" "$STAGE/usr/share/doc/$PACKAGE/copyright"

SIZE=$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)
sed -e "s|@VERSION@|$VERSION|" -e "s|@SIZE@|$SIZE|" "$ROOT/packaging/control" \
  > "$STAGE/DEBIAN/control"
(cd "$STAGE" && find . -path ./DEBIAN -prune -o -type f -printf '%P\0' | sort -z |
  xargs -0 md5sum > DEBIAN/md5sums)

mkdir -p "$OUTDIR"
OUT="$OUTDIR/$PACKAGE-$VERSION-all.deb"
dpkg-deb --root-owner-group -Zxz -b "$STAGE" "$OUT" >&2
echo "$OUT"
