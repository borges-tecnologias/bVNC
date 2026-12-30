#!/usr/bin/env bash
# Gera os instaladores em dist/:
#   dist/bvnc-<versão>.apk        app Android (assinado com chave de debug)
#   dist/bvnc_<versão>_all.deb    janela + agente + servidor para Ubuntu
# Uso: scripts/build-dist.sh   (JAVA_HOME precisa apontar para um JDK 17+)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(sed -n 's/^VERSION = "\(.*\)".*/\1/p' "$ROOT/agent/agent.py")"
DIST="$ROOT/dist"
APK_VERSION="$(sed -n 's/.*versionName = "\(.*\)".*/\1/p' "$ROOT/android/app/build.gradle.kts")"
[ "$APK_VERSION" = "$VERSION" ] || { echo "Versões diferentes: agent.py=$VERSION, Android versionName=$APK_VERSION" >&2; exit 1; }
mkdir -p "$DIST"

# ---------------------------------------------------------------- Android
( cd "$ROOT/android" && ./gradlew assembleDebug -q --console=plain )
cp "$ROOT/android/app/build/outputs/apk/debug/app-debug.apk" "$DIST/bvnc-$VERSION.apk"

# ---------------------------------------------------------------- Ubuntu .deb
PKG="$(mktemp -d)"; chmod 755 "$PKG"
trap 'rm -rf "$PKG"' EXIT
install -Dm644 -t "$PKG/usr/lib/bvnc" "$ROOT"/agent/{agent,events,portal,gui,prefs,qr,update}.py "$ROOT/server/server.py"
install -Dm644 "$ROOT/agent/bvnc.desktop" "$PKG/usr/share/applications/bvnc.desktop"
install -Dm644 "$ROOT/agent/systemd/bvnc-agent.service" "$PKG/usr/share/doc/bvnc/bvnc-agent.service.example"
for cmd in "bvnc:gui" "bvnc-agent:agent" "bvnc-server:server"; do
    name="${cmd%%:*}"; script="${cmd##*:}"
    install -d "$PKG/usr/bin"
    printf '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/bvnc/%s.py "$@"\n' "$script" > "$PKG/usr/bin/$name"
    chmod 755 "$PKG/usr/bin/$name"
done
install -d "$PKG/DEBIAN"
cat > "$PKG/DEBIAN/control" <<EOF
Package: bvnc
Version: $VERSION
Architecture: all
Provides: vncponte
Conflicts: vncponte
Replaces: vncponte
Maintainer: bVNC <noreply@localhost>
Section: net
Priority: optional
Depends: python3 (>= 3.10), python3-gi, python3-dbus, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5),
 gir1.2-gstreamer-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base,
 gstreamer1.0-plugins-good, pkexec, xdg-desktop-portal, xdg-desktop-portal-gnome | xdg-desktop-portal-backend
Description: Acesso remoto ao Ubuntu (Wayland) por ID ou IP
 Compartilha a tela do GNOME pelo xdg-desktop-portal e aceita controle
 de mouse e teclado do app Android bVNC. Inclui a janela (bvnc),
 o agente de linha de comando (bvnc-agent) e o servidor de ID e
 repetidor (bvnc-server).
EOF
dpkg-deb --build --root-owner-group "$PKG" "$DIST/bvnc_${VERSION}_all.deb" >/dev/null

( cd "$DIST" && sha256sum bvnc*"$VERSION"* > SHA256SUMS )
ls -lh "$DIST"
