#!/bin/bash
set -euo pipefail
umask 022
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
app="$root/usr/share/sticky-notes"
mkdir -p "$app/stickynotes" "$app/data" "$root/DEBIAN" "$root/usr/bin" "$root/usr/share/applications"
chmod 755 "$root"
cp run.py "$app/"
cp stickynotes/*.py "$app/stickynotes/"
cp data/sticky-notes.svg "$app/data/"
install -Dm644 data/sticky-notes.svg "$root/usr/share/icons/hicolor/scalable/apps/sticky-notes.svg"
sed -n '/^\[Desktop Entry\]/,/^EOF$/p' install.sh | sed -e '/^EOF$/d' -e 's|[$]BIN/|/usr/bin/|g' > "$root/usr/share/applications/sticky-notes.desktop"
grep -q '^Exec=/usr/bin/sticky-notes$' "$root/usr/share/applications/sticky-notes.desktop"
printf '%s\n' '#!/bin/sh' 'exec /usr/bin/python3 /usr/share/sticky-notes/run.py "$@"' > "$root/usr/bin/sticky-notes"
chmod 755 "$root/usr/bin/sticky-notes"
cat > "$root/DEBIAN/control" <<'EOF'
Package: sticky-notes
Version: 1.0.0
Section: utils
Priority: optional
Architecture: all
Maintainer: AzumaSeren1209 <139726514+AzumaSeren1209@users.noreply.github.com>
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, librsvg2-common
Description: Desktop sticky notes with autosave and a note manager
EOF
dpkg-deb --root-owner-group --build "$root" sticky-notes_1.0.0_all.deb
