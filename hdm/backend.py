"""Capa de acceso a Hyprland.

La lectura del estado es portable:

- Leer: ``hyprctl monitors all -j``

Para aplicar cambios en caliente hay dos variantes de Hyprland y la app detecta
la que corresponda:

- **Config clásica** (``hyprland.conf``): ``hyprctl keyword monitor "NAME,MODE,POS,SCALE[,...]"``.
- **Config Lua** (build con ``hyprctl eval``): ``hyprctl eval 'hl.monitor({...})'``.

La detección se hace una vez y se puede forzar con ``HDM_HYPR_CONFIG``
(``classic`` o ``lua``) para pruebas.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

TRANSFORMS = {
    0: "Normal",
    1: "90°",
    2: "180°",
    3: "270°",
    4: "Volteada",
    5: "Volteada 90°",
    6: "Volteada 180°",
    7: "Volteada 270°",
}

# Rotaciones base que expone la interfaz (el "volteo" se combina aparte).
ROTATIONS = [0, 1, 2, 3]

# Escalas habituales (se añade la actual si no está en la lista).
COMMON_SCALES = [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 0.75, 0.5]

_MODE_RE = re.compile(r"^\s*(\d+)x(\d+)@([\d.]+)Hz\s*$")

# Resoluciones de respaldo cuando el monitor no reporta modos (p. ej. apagado).
_FALLBACK_MODES = [
    (3840, 2160), (2560, 1440), (1920, 1200), (1920, 1080),
    (1680, 1050), (1600, 900), (1280, 1024), (1280, 720), (1024, 768),
]


class HyprError(RuntimeError):
    """Error de comunicación o de aplicación con hyprctl."""


def hyprctl_available() -> bool:
    return shutil.which("hyprctl") is not None


# --------------------------------------------------------------------------- #
# Tipo de configuración de Hyprland (clásica vs Lua)
# --------------------------------------------------------------------------- #
_config_kind = None


def _hypr_dir() -> Path:
    # Respeta XDG_CONFIG_HOME, pero cae a ~/.config si ahí es donde está Hyprland
    # (dentro de Flatpak, XDG_CONFIG_HOME apunta al sandbox pero el config del
    # host vive en ~/.config/hypr).
    candidates = []
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        candidates.append(Path(xdg) / "hypr")
    candidates.append(Path.home() / ".config" / "hypr")
    for path in candidates:
        if path.exists():
            return path
    return candidates[-1]


def _probe_lua() -> bool:
    """True si ``hyprctl`` soporta ``eval`` (build con config Lua)."""
    try:
        proc = _run(["eval", "return 1"])
    except HyprError:
        return False
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
    return proc.returncode == 0 and "unknown" not in text and "error" not in text


def config_kind() -> str:
    """Devuelve ``"lua"`` o ``"classic"`` según la configuración de Hyprland."""
    global _config_kind
    if _config_kind is None:
        forced = (os.environ.get("HDM_HYPR_CONFIG") or "").strip().lower()
        if forced in ("lua", "classic"):
            _config_kind = forced
        elif _probe_lua() or (_hypr_dir() / "hyprland.lua").exists():
            _config_kind = "lua"
        else:
            _config_kind = "classic"
    return _config_kind


def reset_config_kind() -> None:
    """Olvida la detección (útil en pruebas)."""
    global _config_kind
    _config_kind = None



def _run(args, timeout=8.0):
    try:
        return subprocess.run(
            ["hyprctl", *args], capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError as exc:
        raise HyprError("no se encontró «hyprctl» en PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise HyprError("hyprctl no respondió (tiempo agotado)") from exc


def _run_json(*args):
    proc = _run([*args, "-j"])
    body = (proc.stdout or "").strip()
    if proc.returncode != 0 or not body:
        err = (proc.stderr or proc.stdout or "").strip()
        raise HyprError(err or "hyprctl devolvió una respuesta vacía")
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise HyprError("hyprctl devolvió JSON inválido") from exc


# --------------------------------------------------------------------------- #
# Modos
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Mode:
    width: int
    height: int
    refresh: float

    @property
    def label(self) -> str:
        return f"{self.width} × {self.height}  ·  {self.refresh:g} Hz"

    @property
    def resolution_label(self) -> str:
        return f"{self.width} × {self.height}"

    def key(self):
        return (self.width, self.height, round(self.refresh, 2))


def parse_mode(text):
    m = _MODE_RE.match(text or "")
    if not m:
        return None
    return Mode(int(m.group(1)), int(m.group(2)), float(m.group(3)))


def format_mode(mode: Mode) -> str:
    return f"{mode.width}x{mode.height}@{mode.refresh:g}"


def _dedup_modes(modes):
    seen = {}
    for m in modes:
        seen.setdefault(m.key(), m)
    return sorted(seen.values(), key=lambda m: (-(m.width * m.height), -m.refresh))


# --------------------------------------------------------------------------- #
# Estado de un monitor
# --------------------------------------------------------------------------- #
@dataclass
class MonitorState:
    name: str
    description: str = ""
    make: str = ""
    model: str = ""
    serial: str = ""
    enabled: bool = True
    width: int = 0
    height: int = 0
    refresh: float = 60.0
    x: int = 0
    y: int = 0
    scale: float = 1.0
    transform: int = 0
    focused: bool = False
    vrr: bool = False
    mirror_of: str = "none"
    mirror_name: str = ""
    mid: int = -1
    physical_width: float = 0.0
    physical_height: float = 0.0
    available_modes: list = field(default_factory=list)

    # ---- geometría ----
    def mode(self) -> Mode:
        return Mode(self.width, self.height, self.refresh or 60.0)

    def mode_str(self) -> str:
        if not self.width or not self.height:
            return "preferred"
        return format_mode(self.mode())

    def position_str(self) -> str:
        return f"{int(round(self.x))}x{int(round(self.y))}"

    def is_rotated(self) -> bool:
        return self.transform in (1, 3, 5, 7)

    def is_mirrored(self) -> bool:
        return bool(self.mirror_name)

    def logical_size(self):
        w, h = float(self.width), float(self.height)
        if self.is_rotated():
            w, h = h, w
        s = self.scale or 1.0
        return (w / s, h / s)

    def rotation(self) -> int:
        return self.transform % 4

    def flipped(self) -> bool:
        return self.transform >= 4

    def set_rotation_flip(self, rotation: int, flipped: bool):
        self.transform = (rotation % 4) + (4 if flipped else 0)

    def title(self) -> str:
        return self.description or self.name

    def set_modes(self, modes):
        modes = _dedup_modes([m for m in modes if m])
        if not modes and self.width and self.height:
            modes = [Mode(self.width, self.height, self.refresh or 60.0)]
        if not modes:
            modes = [Mode(w, h, 60.0) for (w, h) in _FALLBACK_MODES]
        self.available_modes = modes

    # ---- serialización ----
    def to_entry(self) -> dict:
        return {
            "name": self.name,
            "enabled": bool(self.enabled),
            "mode": self.mode_str(),
            "position": self.position_str(),
            "scale": float(self.scale),
            "transform": int(self.transform),
            "mirror": self.mirror_name or "none",
        }

    @classmethod
    def from_entry(cls, entry: dict) -> "MonitorState":
        mode = parse_mode(entry.get("mode", "")) or Mode(1920, 1080, 60.0)
        pos = entry.get("position", "0x0")
        try:
            x, y = (int(v) for v in pos.split("x"))
        except (ValueError, AttributeError):
            x, y = 0, 0
        mirror = entry.get("mirror") or "none"
        return cls(
            name=entry["name"],
            enabled=bool(entry.get("enabled", True)),
            width=mode.width,
            height=mode.height,
            refresh=mode.refresh,
            x=x,
            y=y,
            scale=float(entry.get("scale", 1.0)),
            transform=int(entry.get("transform", 0)),
            mirror_name="" if mirror == "none" else mirror,
        )


def get_monitors():
    raw = _run_json("monitors", "all")
    monitors = []
    for item in raw:
        modes = [parse_mode(s) for s in (item.get("availableModes") or [])]
        state = MonitorState(
            name=item.get("name", "?"),
            description=item.get("description", "") or "",
            make=item.get("make", "") or "",
            model=item.get("model", "") or "",
            serial=item.get("serial", "") or "",
            enabled=not bool(item.get("disabled", False)),
            width=int(item.get("width") or 0),
            height=int(item.get("height") or 0),
            refresh=float(item.get("refreshRate") or 60.0),
            x=int(item.get("x") or 0),
            y=int(item.get("y") or 0),
            scale=float(item.get("scale") or 1.0),
            transform=int(item.get("transform") or 0),
            focused=bool(item.get("focused", False)),
            vrr=bool(item.get("vrr", False)),
            mirror_of=item.get("mirrorOf", "none") or "none",
            mid=int(item.get("id") or -1),
            physical_width=float(item.get("physicalWidth") or 0.0),
            physical_height=float(item.get("physicalHeight") or 0.0),
        )
        state.set_modes(modes)
        monitors.append(state)

    monitors.sort(key=lambda m: (not m.enabled, m.y, m.x, m.name))
    return monitors


# --------------------------------------------------------------------------- #
# Aplicar
# --------------------------------------------------------------------------- #
def _lua_str(value) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _lua_num(value) -> str:
    return f"{value:g}"


def _apply_monitor_lua(state: MonitorState) -> str:
    fields = [f"output = {_lua_str(state.name)}"]
    if not state.enabled:
        fields.append("disabled = true")
    elif state.mirror_name:
        fields.append("disabled = false")
        fields.append(f"mirror = {_lua_str(state.mirror_name)}")
    else:
        fields.append("disabled = false")
        fields.append(f"mode = {_lua_str(state.mode_str())}")
        fields.append(f"position = {_lua_str(state.position_str())}")
        fields.append(f"scale = {_lua_num(state.scale)}")
        fields.append(f"transform = {int(state.transform)}")
        fields.append('mirror = "none"')
    lua = "hl.monitor({ " + ", ".join(fields) + " })"
    proc = _run(["eval", lua])
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    low = combined.lower()
    if proc.returncode != 0 or "error" in low:
        raise HyprError(combined or "hl.monitor falló")
    return combined


def keyword_value(state: MonitorState) -> str:
    """Valor de ``hyprctl keyword monitor`` (config clásica).

    Formato: ``NAME,MODE,POS,SCALE`` y, opcionalmente, ``,transform,N`` o
    ``,mirror,TARGET``. Para apagar: ``NAME,disable``.
    """
    if not state.enabled:
        return f"{state.name},disable"
    parts = [state.name, state.mode_str(), state.position_str(), f"{state.scale:g}"]
    if state.mirror_name:
        parts += ["mirror", state.mirror_name]
    elif int(state.transform):
        parts += ["transform", str(int(state.transform))]
    return ",".join(parts)


def _apply_monitor_keyword(state: MonitorState) -> str:
    value = keyword_value(state)
    proc = _run(["keyword", "monitor", value])
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    low = combined.lower()
    if proc.returncode != 0 or "unknown request" in low or "error" in low:
        raise HyprError(combined or f"keyword monitor falló ({value})")
    return combined or "ok"


def apply_monitor(state: MonitorState) -> str:
    if config_kind() == "lua":
        return _apply_monitor_lua(state)
    return _apply_monitor_keyword(state)


def apply_monitors(states) -> None:
    errors = []
    for state in states:
        try:
            apply_monitor(state)
        except HyprError as exc:
            errors.append(f"{state.name}: {exc}")
    if errors:
        raise HyprError(" · ".join(errors))


def apply_entries(entries) -> None:
    apply_monitors([MonitorState.from_entry(e) for e in entries])


def reload_config() -> str:
    """Recarga la configuración de Hyprland (necesario tras editar user/*.lua)."""
    proc = _run(["reload"])
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0 or "error" in combined.lower():
        raise HyprError(combined or "hyprctl reload falló")
    return combined


def wait_for_hyprctl(timeout=20.0, interval=0.4) -> bool:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            _run_json("monitors", "all")
            return True
        except HyprError as exc:
            last = exc
            time.sleep(interval)
    raise HyprError(f"Hyprland no respondió a tiempo ({last})")
