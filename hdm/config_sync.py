"""Sincronización con la configuración Lua de Hyprland del usuario.

En este equipo algunos monitores están *fijados* por archivos del usuario:

- ``~/.config/hypr/user/lid.lua`` define ``PANEL_SPEC`` (posición/escala del
  panel interno eDP-1) y lo reaplica cada pocos segundos.
- ``~/.config/hypr/user/outputs.lua`` fija algunos externos.

Por eso cambiar la escala/posición de un monitor gestionado por esos archivos
desde el ejecutable en caliente se revierte. Para que un cambio se mantenga,
``update_panel_spec`` reescribe los valores del ``PANEL_SPEC`` (previa copia de
seguridad) y luego la app recarga Hyprland.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

_OUTPUT_RE = re.compile(r"^(?:eDP|DP|HDMI-A|DVI-I|DVI-D|VGA|LVDS)-\d+$")


def _user_dir() -> Path:
    return Path.home() / ".config" / "hypr" / "user"


def _lid_path() -> Path:
    return _user_dir() / "lid.lua"


def _outputs_path() -> Path:
    return _user_dir() / "outputs.lua"


def lua_config_present() -> bool:
    """True si el equipo usa la configuración Lua de Hyprland (setup DMS).

    Fuera de ese caso (config clásica ``hyprland.conf``) la app no escribe
    archivos Lua: la persistencia se hace con el servicio systemd ``--restore``.
    """
    hypr = Path.home() / ".config" / "hypr"
    if (hypr / "hyprland.lua").exists():
        return True
    user = _user_dir()
    return any(
        (user / name).exists()
        for name in ("lid.lua", "outputs.lua", "desks.lua", "desks_data.lua")
    )


def panel_output():
    """Nombre del monitor fijado por lid.lua (PANEL), o None."""
    try:
        text = _lid_path().read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'local\s+PANEL\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None


def managed_outputs() -> set:
    """Salidas fijadas por los archivos del usuario."""
    names = set()
    po = panel_output()
    if po:
        names.add(po)
    for path in (_lid_path(), _outputs_path()):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for match in re.finditer(r'\[\s*"([^"]+)"\s*\]', text):
            if _OUTPUT_RE.match(match.group(1)):
                names.add(match.group(1))
        for match in re.finditer(r'output\s*=\s*"([^"]+)"', text):
            if _OUTPUT_RE.match(match.group(1)):
                names.add(match.group(1))
    return names


def update_panel_spec(mode: str, position: str, scale: str):
    """Actualiza mode/position/scale del PANEL_SPEC en lid.lua.

    Devuelve la ruta de la copia de seguridad si hubo cambios, o None si el
    archivo ya estaba con esos valores (o no se pudo localizar el bloque).
    """
    path = _lid_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None

    def fix_block(match) -> str:
        block = match.group(0)
        block = re.sub(r'(mode\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{mode}"', block)
        block = re.sub(r'(position\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{position}"', block)
        block = re.sub(r'(scale\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{scale}"', block)
        return block

    new_text, count = re.subn(
        r"local\s+PANEL_SPEC\s*=\s*\{.*?\n\}",
        fix_block,
        text,
        count=1,
        flags=re.DOTALL,
    )
    if count == 0 or new_text == text:
        return None

    backup = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, backup)
    path.write_text(new_text, encoding="utf-8")
    return str(backup)


def _backup(path: Path) -> Path:
    backup = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, backup)
    return backup


def _lua_quote(value) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _external_block(state) -> str:
    """Bloque ``hl.monitor({...})`` que fija un monitor externo."""
    lines = [f"\toutput = {_lua_quote(state.name)},"]
    if not state.enabled:
        lines.append("\tdisabled = true,")
    elif getattr(state, "mirror_name", ""):
        lines.append("\tdisabled = false,")
        lines.append(f"\tmirror = {_lua_quote(state.mirror_name)},")
    else:
        lines.append("\tdisabled = false,")
        lines.append(f"\tmode = {_lua_quote(state.mode_str())},")
        lines.append(f"\tposition = {_lua_quote(state.position_str())},")
        lines.append(f"\tscale = {float(state.scale):g},")
        lines.append(f"\ttransform = {int(state.transform)},")
        lines.append('\tmirror = "none",')
    return "hl.monitor({\n" + "\n".join(lines) + "\n})"


_EXTERNALS_HEADER = """-- Per-output overrides (user file, loaded after dms/*.lua so it wins).
--
-- Este archivo lo mantiene «Disposición de pantallas» (hypr-display-manager).
-- Guarda la geometría de los monitores externos al pulsar «Aplicar» para que
-- se conserve al recargar la configuración de Hyprland (por ejemplo, al
-- cambiar el tema de DMS). El panel interno se fija en user/lid.lua
-- (PANEL_SPEC), no aquí. Reversible: restaura el respaldo .bak-<fecha>."""


def update_external_specs(states, panel_name=None):
    """Guarda la geometría de los monitores externos en ``user/outputs.lua``.

    ``states`` es una lista de ``MonitorState`` (o equivalentes con ``name``,
    ``enabled``, ``mirror_name``, ``mode_str()``, ``position_str()``, ``scale``
    y ``transform``). Se excluye ``panel_name`` (lo gestiona lid.lua).

    Devuelve la ruta del respaldo si el archivo cambió, la ruta del archivo si
    se creó de cero, o None si ya estaba con esos valores.
    """
    path = _outputs_path()
    externals = [s for s in states if getattr(s, "name", None) and s.name != panel_name]
    body = "\n\n".join(_external_block(s) for s in externals)
    new_text = _EXTERNALS_HEADER + "\n\n" + body + ("\n" if body else "")

    try:
        old_text = path.read_text(encoding="utf-8")
    except OSError:
        old_text = None
    if old_text == new_text:
        return None

    path.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup(path) if old_text is not None else None
    path.write_text(new_text, encoding="utf-8")
    return str(backup) if backup is not None else str(path)


def persist_layout(monitors, panel_name=None) -> list:
    """Vuelca la disposición a los archivos Lua del usuario, con respaldo.

    - Panel interno: sincroniza mode/position/scale en ``user/lid.lua``.
    - Externos: escribe sus reglas en ``user/outputs.lua``.

    Devuelve la lista de respaldos/archivos creados (vacía si nada cambió)."""
    if not lua_config_present():
        return []
    backups = []
    panel = next(
        (m for m in monitors if getattr(m, "name", None) == panel_name), None
    ) if panel_name else None
    if panel is not None and panel.enabled:
        b = update_panel_spec(panel.mode_str(), panel.position_str(), f"{panel.scale:g}")
        if b:
            backups.append(b)
    b = update_external_specs(monitors, panel_name)
    if b:
        backups.append(b)
    return backups


def disable_external_pinning():
    """Deja de fijar la geometría de los externos en la configuración del usuario.

    Comenta (con ``--``) las llamadas a ``pin_externals(...)`` de ``lid.lua`` y los
    bloques ``hl.monitor({...})`` de ``user/outputs.lua``. Crea copias
    ``.bak-<fecha>``. Devuelve la lista de rutas modificadas.
    """
    changed = []
    lid = _lid_path()
    try:
        text = lid.read_text(encoding="utf-8")
        new = re.sub(
            r'(?m)^([ \t]*)(pin_externals\([^\n]*\))[ \t]*$',
            r'\1-- \2  -- desactivado por el gestor de pantallas',
            text,
        )
        if new != text:
            _backup(lid)
            lid.write_text(new, encoding="utf-8")
            changed.append(str(lid))
    except OSError:
        pass

    outs = _outputs_path()
    try:
        text = outs.read_text(encoding="utf-8")

        def comment(match):
            return "\n".join("-- " + line for line in match.group(0).splitlines())

        new, count = re.subn(r"hl\.monitor\(\{.*?\n\}\)", comment, text, flags=re.DOTALL)
        if count and new != text:
            _backup(outs)
            outs.write_text(new, encoding="utf-8")
            changed.append(str(outs))
    except OSError:
        pass
    return changed
