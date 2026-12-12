#!/bin/sh
# Đóng gói thành file .deb cho Ubuntu / Debian / Mint. Chạy: packaging/build-deb.sh
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$root/gsp6pro/__init__.py")
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
chmod 755 "$stage"
umask 022

lib="$stage/usr/lib/python3/dist-packages/gsp6pro"
mkdir -p "$lib" "$stage/DEBIAN"
for f in "$root"/gsp6pro/*.py "$root"/gsp6pro/index.html; do
    install -m 644 "$f" "$lib/"
done
install -Dm755 "$root/packaging/gsp6" "$stage/usr/bin/gsp6"
install -Dm644 "$root/packaging/gsp6pro.desktop" "$stage/usr/share/applications/gsp6pro.desktop"
install -Dm644 "$root/packaging/gsp6pro.svg" "$stage/usr/share/icons/hicolor/scalable/apps/gsp6pro.svg"
install -Dm644 "$root/60-gsp6pro.rules" "$stage/usr/lib/udev/rules.d/60-gsp6pro.rules"

cat > "$stage/DEBIAN/control" <<EOF
Package: gsp6pro
Version: $version
Architecture: all
Maintainer: gsp6pro <noreply@localhost>
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, python3-reportlab, fonts-dejavu-core
Section: utils
Priority: optional
Description: Unofficial Linux app for the Elitech GSP-6 Pro data logger
 Read device information, download temperature and humidity records,
 keep history, export PDF, Excel, CSV and TXT, and configure the logger over USB.
EOF
cat > "$stage/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v udevadm >/dev/null; then
    udevadm control --reload || true
    udevadm trigger --subsystem-match=hidraw || true
fi
EOF
cat > "$stage/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
find /usr/lib/python3/dist-packages/gsp6pro -name __pycache__ -type d -exec rm -rf {} +
EOF
chmod 755 "$stage/DEBIAN/postinst" "$stage/DEBIAN/prerm"

mkdir -p "$root/dist"
dpkg-deb --root-owner-group --build "$stage" "$root/dist/gsp6pro_${version}_all.deb"
