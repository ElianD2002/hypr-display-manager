#!/usr/bin/env bash
# Instala el gestor de monitores en el perfil del usuario.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

chmod +x "$here/hypr-display-manager" "$here/main.py"

bindir="${HOME}/.local/bin"
appdir="${HOME}/.local/share/applications"
mkdir -p "$bindir" "$appdir"

ln -sf "$here/hypr-display-manager" "$bindir/hypr-display-manager"
sed "s|^Exec=.*|Exec=${here}/hypr-display-manager|" \
    "$here/hypr-display-manager.desktop" > "$appdir/hypr-display-manager.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$appdir" 2>/dev/null || true
fi

echo "Listo. Se instaló:"
echo "  Entrada de menú: $appdir/hypr-display-manager.desktop"
echo "  Comando:         $bindir/hypr-display-manager"
echo
echo "Si '~/.local/bin' no está en tu PATH, ejecuta directamente:"
echo "  $here/hypr-display-manager"
