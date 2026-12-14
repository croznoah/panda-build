#!/usr/bin/env bash
# Installs a desktop entry so Linux shells (GNOME/KDE on Wayland) show the
# Panda logo for the app window and in the launcher.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
ICON_DIR="$DATA/icons/hicolor/512x512/apps"
mkdir -p "$ICON_DIR" "$DATA/applications"
cp "$ROOT/build/icon.png" "$ICON_DIR/panda-build.png"
cat > "$DATA/applications/panda-build.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Panda Build
Comment=Desktop CAD agent
Exec=sh -c 'cd "$ROOT" && npm start'
Icon=panda-build
StartupWMClass=panda-build
Terminal=false
Categories=Graphics;Engineering;
DESKTOP
gtk-update-icon-cache -q "$DATA/icons/hicolor" 2>/dev/null || true
update-desktop-database -q "$DATA/applications" 2>/dev/null || true
echo "Installed $DATA/applications/panda-build.desktop"
