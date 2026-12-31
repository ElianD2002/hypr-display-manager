"""Perfiles de disposición y persistencia al iniciar sesión.

Los perfiles se guardan en ``~/.config/hypr-display-manager/profiles.json``.

La persistencia al iniciar sesión NO toca la configuración Lua del usuario:
se instala una unidad systemd de usuario ``hypr-display-manager-restore.service``
atada a ``hyprland-session.target`` que ejecuta ``hypr-display-manager --restore``.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

UNIT_NAME = "hypr-display-manager-restore.service"


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))


CONFIG_DIR = _config_home() / "hypr-display-manager"
PROFILES_FILE = CONFIG_DIR / "profiles.json"
SYSTEMD_USER_DIR = _config_home() / "systemd" / "user"
UNIT_FILE = SYSTEMD_USER_DIR / UNIT_NAME


# --------------------------------------------------------------------------- #
# Almacén de perfiles
# --------------------------------------------------------------------------- #
def _load() -> dict:
    try:
        data = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("profiles"), dict):
        data["profiles"] = {}
    data.setdefault("default", None)
    return data


def _save(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PROFILES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PROFILES_FILE)


def list_profiles() -> list:
    return sorted(_load()["profiles"].keys())


def get_profile(name: str):
    entries = _load()["profiles"].get(name)
    return list(entries) if entries is not None else None


def save_profile(name: str, states, make_default: bool = False) -> None:
    data = _load()
    data["profiles"][name] = [s.to_entry() for s in states]
    if make_default or not data.get("default"):
        data["default"] = name
    _save(data)


def delete_profile(name: str) -> None:
    data = _load()
    data["profiles"].pop(name, None)
    if data.get("default") == name:
        data["default"] = next(iter(data["profiles"]), None)
    _save(data)


def get_default_name():
    return _load().get("default")


def set_default(name: str) -> None:
    data = _load()
    if name in data["profiles"]:
        data["default"] = name
        _save(data)


# --------------------------------------------------------------------------- #
# Persistencia al iniciar sesión (systemd --user)
# --------------------------------------------------------------------------- #
def in_flatpak() -> bool:
    return Path("/.flatpak-info").exists()


def autostart_supported() -> bool:
    """El arranque vía ``systemd --user`` no funciona en el sandbox de Flatpak."""
    return not in_flatpak()


def autostart_enabled() -> bool:
    return UNIT_FILE.exists()


def _systemctl(*args) -> int:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True).returncode


def enable_autostart(launcher_path: str, profile_name: str) -> None:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    unit = f"""[Unit]
Description=Restaura la disposición de pantallas de Hyprland
After=hyprland-session.target
PartOf=hyprland-session.target

[Service]
Type=oneshot
ExecStart={launcher_path} --restore
RemainAfterExit=no

[Install]
WantedBy=hyprland-session.target
"""
    UNIT_FILE.write_text(unit, encoding="utf-8")
    _systemctl("daemon-reload")
    _systemctl("enable", UNIT_NAME)
    set_default(profile_name)


def disable_autostart() -> None:
    _systemctl("disable", UNIT_NAME)
    try:
        UNIT_FILE.unlink()
    except FileNotFoundError:
        pass
    _systemctl("daemon-reload")
