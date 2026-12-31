"""Escritorios virtuales (desks) por monitor.

Cada monitor tiene un bloque en ``~/.config/hypr/user/desks_data.lua`` que
identifica el monitor físico (``serial``/``desc``/``output``), su ``base`` (ID
del primer escritorio) y cuántos escritorios tiene (``count``). ``user/desks.lua``
lee ese archivo y crea los espacios de trabajo persistentes + los atajos.

Este módulo es el lado Python: lee/escribe el archivo, empareja monitores y
recalcula las ``base`` por acumulación (para que los rangos no se solapen).
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

# Las teclas numéricas llegan hasta 9; los escritorios extra se alcanzan con
# Page Up/Down (paso cíclico).
MAX_DESKS = 9
MIN_DESKS = 1

# Diseño de fábrica (se usa si el archivo de datos todavía no existe).
DEFAULT_BLOCKS = [
    {"serial": "H31DT18N0JCL", "desc": "Dell Inc. DELL P1911 H31DT18N0JCL",
     "output": "HDMI-A-1", "count": 5},
    {"serial": "230R8HA000972", "desc": "AOC 22B2HM2B 230R8HA000972",
     "output": "DP-1", "count": 5},
    {"serial": "", "desc": "LG Display 0x068D", "output": "eDP-1", "count": 5},
]

_BLOCK_RE = re.compile(
    r'serial\s*=\s*"((?:[^"\\]|\\.)*)"\s*,\s*'
    r'desc\s*=\s*"((?:[^"\\]|\\.)*)"\s*,\s*'
    r'output\s*=\s*"((?:[^"\\]|\\.)*)"\s*,\s*'
    r'base\s*=\s*(-?\d+)\s*,\s*'
    r'count\s*=\s*(\d+)'
)

_HEADER = """-- Escritorios virtuales por monitor (datos).
--
-- Lo mantiene «Disposición de pantallas» (hypr-display-manager). Al pulsar
-- «Aplicar escritorios» el gestor reescribe este archivo (creando un respaldo
-- .bak-<fecha>). Puedes editarlo a mano, pero el gestor lo reescribe.
--
-- Cada bloque identifica un monitor físico y define:
--   serial / desc / output : cómo reconocer el monitor (serial y desc para
--                            externos; output para el panel interno, que no
--                            expone serial). Las reglas existen aunque el
--                            monitor esté desconectado.
--   base  : ID del primer escritorio (base+1 es el escritorio «1»).
--   count : cuántos escritorios numerados tiene esa pantalla.
--
-- Los «base» los recalcula el gestor por acumulación, en el orden de la lista.
-- El atajo Super+N / Super+Shift+N actúa sobre el monitor enfocado, que con
-- follow_mouse=1 es el que tiene el mouse."""


def _user_dir() -> Path:
    return Path.home() / ".config" / "hypr" / "user"


def data_path() -> Path:
    return _user_dir() / "desks_data.lua"


def available() -> bool:
    """True si la integración de escritorios está instalada (``user/desks.lua``).

    Los escritorios por pantalla dependen de módulos Lua concretos
    (``user/desks.lua``); si no están, la función se oculta en la interfaz.
    """
    return (_user_dir() / "desks.lua").exists()


def _unescape(text: str) -> str:
    out = []
    it = iter(text)
    for ch in it:
        if ch == "\\":
            out.append(next(it, ""))
        else:
            out.append(ch)
    return "".join(out)


def _lua_quote(value) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def read_blocks():
    """Lee los bloques del archivo de datos, o None si no existe/no hay ninguno."""
    try:
        text = data_path().read_text(encoding="utf-8")
    except OSError:
        return None
    blocks = []
    for m in _BLOCK_RE.finditer(text):
        blocks.append({
            "serial": _unescape(m.group(1)),
            "desc": _unescape(m.group(2)),
            "output": _unescape(m.group(3)),
            "base": int(m.group(4)),
            "count": max(MIN_DESKS, int(m.group(5))),
        })
    return blocks or None


def _monitor_matches(mon, block) -> bool:
    serial = getattr(mon, "serial", "") or ""
    if block.get("serial") and serial == block["serial"]:
        return True
    name = getattr(mon, "name", "") or ""
    if block.get("output") and name == block["output"]:
        return True
    desc = getattr(mon, "description", "") or ""
    if block.get("desc") and desc == block["desc"]:
        return True
    return False


def find_index(blocks, mon):
    for i, b in enumerate(blocks):
        if _monitor_matches(mon, b):
            return i
    return None


def matching_monitor(monitors, block):
    for mon in monitors:
        if _monitor_matches(mon, block):
            return mon
    return None


def ensure_monitor(blocks, mon, count=1):
    """Garantiza un bloque para ``mon``; lo añade si falta. Devuelve su índice."""
    idx = find_index(blocks, mon)
    if idx is not None:
        return idx
    blocks.append({
        "serial": getattr(mon, "serial", "") or "",
        "desc": getattr(mon, "description", "") or "",
        "output": getattr(mon, "name", "") or "",
        "count": count,
    })
    return len(blocks) - 1


def allocate(blocks):
    """Asigna las ``base`` por acumulación, en el orden de la lista (in-place)."""
    base = 0
    for b in blocks:
        b["count"] = max(MIN_DESKS, min(MAX_DESKS, int(b.get("count", 1))))
        b["base"] = base
        base += b["count"]
    return blocks


def _block_line(b) -> str:
    return (
        f'\t{{ serial = {_lua_quote(b.get("serial", ""))}, '
        f'desc = {_lua_quote(b.get("desc", ""))}, '
        f'output = {_lua_quote(b.get("output", ""))}, '
        f'base = {int(b.get("base", 0))}, count = {int(b.get("count", 1))} }},'
    )


def write_blocks(blocks):
    """Escribe los bloques (con respaldo). Devuelve ``(cambió, ruta)``.

    ``ruta`` es el respaldo ``.bak-<fecha>`` si el archivo ya existía y cambió,
    o la ruta del archivo si se creó de cero; ``None`` si no hubo cambios.
    """
    blocks = allocate(blocks)
    body = "\n".join(_block_line(b) for b in blocks)
    new_text = _HEADER + "\nreturn {\n" + body + "\n}\n"

    path = data_path()
    try:
        old_text = path.read_text(encoding="utf-8")
    except OSError:
        old_text = None
    if old_text == new_text:
        return False, None

    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if old_text is not None:
        backup = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(path, backup)
    path.write_text(new_text, encoding="utf-8")
    return True, (str(backup) if backup is not None else str(path))


def build_view(monitors):
    """Bloques a mostrar/editar: los configurados + los monitores conectados.

    Devuelve ``(blocks, connected_map)`` donde ``connected_map`` es
    ``{índice: MonitorState}`` para saber qué bloques tienen monitor presente.
    """
    blocks = read_blocks()
    if blocks is None:
        blocks = [dict(b) for b in DEFAULT_BLOCKS]
    for mon in monitors:
        ensure_monitor(blocks, mon, count=1)
    connected = {}
    for i, b in enumerate(blocks):
        mon = matching_monitor(monitors, b)
        if mon is not None:
            connected[i] = mon
    return blocks, connected


def label_for(block, mon=None) -> str:
    if mon is not None and getattr(mon, "title", None):
        return mon.title()
    return block.get("desc") or block.get("output") or "?"
