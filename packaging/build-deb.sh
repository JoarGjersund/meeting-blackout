#!/usr/bin/env bash
# Build dist/meeting-blackout_<version>_all.deb with plain dpkg-deb.
#   DEB_MAINTAINER="Name <email>"  (default: a GitHub noreply placeholder)
#   DEB_HOMEPAGE="https://github.com/<owner>/meeting-blackout"
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/dist}"
VERSION="$(python3 -c "import tomllib,sys;print(tomllib.load(open(sys.argv[1],'rb'))['project']['version'])" "$ROOT/pyproject.toml")"
MAINTAINER="${DEB_MAINTAINER:-Meeting Blackout maintainers <meeting-blackout@users.noreply.github.com>}"
HOMEPAGE="${DEB_HOMEPAGE:-https://github.com/meeting-blackout/meeting-blackout}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/meeting-blackout_${VERSION}_all"
DEB="$ROOT/packaging/debian"

install -d "$PKG/DEBIAN" "$PKG/usr/bin" "$PKG/usr/lib/python3/dist-packages" \
    "$PKG/etc/xdg/autostart" "$PKG/etc/meeting-blackout" \
    "$PKG/usr/share/applications" "$PKG/usr/share/doc/meeting-blackout"

# Python package (pure Python, works with any python3 >= 3.11).
(cd "$ROOT" && find meeting_blackout -name '*.py' -print0 | xargs -0 -I{} install -D -m644 {} "$PKG/usr/lib/python3/dist-packages/{}")

cat > "$PKG/usr/bin/meeting-blackout" <<'PY'
#!/usr/bin/python3
import sys

from meeting_blackout.__main__ import main

sys.exit(main())
PY
chmod 755 "$PKG/usr/bin/meeting-blackout"

sed "s|@EXEC@|/usr/bin/meeting-blackout|" "$ROOT/packaging/meeting-blackout.desktop.in" \
    | tee "$PKG/etc/xdg/autostart/meeting-blackout.desktop" > "$PKG/usr/share/applications/meeting-blackout.desktop"
chmod 644 "$PKG/etc/xdg/autostart/meeting-blackout.desktop" "$PKG/usr/share/applications/meeting-blackout.desktop"

install -m644 "$DEB/system-config.toml" "$PKG/etc/meeting-blackout/config.toml"
install -m644 "$DEB/copyright" "$PKG/usr/share/doc/meeting-blackout/copyright"
install -m644 "$ROOT/README.md" "$PKG/usr/share/doc/meeting-blackout/README.md"
printf 'meeting-blackout (%s) stable; urgency=medium\n\n  * Release %s.\n\n -- %s  %s\n' \
    "$VERSION" "$VERSION" "$MAINTAINER" "$(date -R)" | gzip -9n > "$PKG/usr/share/doc/meeting-blackout/changelog.gz"
chmod 644 "$PKG/usr/share/doc/meeting-blackout/changelog.gz"

install -m644 "$DEB/conffiles" "$PKG/DEBIAN/conffiles"
install -m755 "$DEB/postinst" "$DEB/prerm" "$PKG/DEBIAN/"
SIZE="$(du -sk --exclude=DEBIAN "$PKG" | cut -f1)"
sed -e "s|@VERSION@|$VERSION|" -e "s|@MAINTAINER@|$MAINTAINER|" -e "s|@HOMEPAGE@|$HOMEPAGE|" -e "s|@SIZE@|$SIZE|" \
    "$DEB/control.in" > "$PKG/DEBIAN/control"

mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zxz --build "$PKG" "$OUT/meeting-blackout_${VERSION}_all.deb" >/dev/null
echo "$OUT/meeting-blackout_${VERSION}_all.deb"
