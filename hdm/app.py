"""Aplicación GTK y línea de comandos."""
from __future__ import annotations

import argparse
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from . import (  # noqa: E402
    APP_ID,
    APP_NAME,
    __version__,
    backend,
    config_sync,
    desks,
    profiles,
)
from .window import MainWindow  # noqa: E402

CSS = """
.badge {
    background: rgba(53, 132, 228, 0.92);
    color: #ffffff;
    border-radius: 999px;
    min-width: 22px;
    min-height: 22px;
    font-weight: 700;
    padding: 0 6px;
}
.monitor-section {
    padding: 6px 8px;
    border-bottom: 1px solid rgba(0, 0, 0, 0.08);
}
.selected-section {
    background: rgba(53, 132, 228, 0.10);
    border-radius: 12px;
}
.section-title { font-weight: 600; }
.canvas-frame {
    border-radius: 12px;
    border: 1px solid rgba(0, 0, 0, 0.22);
}
.notice-info {
    background: rgba(53, 132, 228, 0.16);
    border-radius: 8px;
}
.notice-error {
    background: rgba(224, 27, 36, 0.18);
    border-radius: 8px;
}
.confirm-bar {
    background: rgba(53, 132, 228, 0.16);
    border-radius: 10px;
    padding: 8px 12px;
}
"""


class DisplayManagerApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=0)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def do_activate(self):
        if self.window is None:
            self.window = MainWindow(self)
        self.window.present()


def run_gui() -> int:
    app = DisplayManagerApp()
    return app.run([])


def _print_monitors():
    for m in backend.get_monitors():
        state = "activa" if m.enabled else "desactivada"
        print(
            f"{m.name:12s} {m.width}x{m.height}@{m.refresh:g} "
            f"pos {m.x},{m.y} escala {m.scale:g} transform {m.transform} ({state})"
        )


def _print_desks() -> int:
    try:
        monitors = backend.get_monitors()
    except backend.HyprError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    blocks, connected = desks.build_view(monitors)
    for i, b in enumerate(blocks):
        tag = "" if connected.get(i) else "  (desconectada)"
        print(f"{b.get('output') or '?':12s} {b.get('count', 1)} escritorio(s){tag}")
    return 0


def _set_desks(spec: str) -> int:
    try:
        monitors = backend.get_monitors()
    except backend.HyprError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    blocks, _ = desks.build_view(monitors)
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            print(f"error: formato inválido «{part}» (usa SALIDA=N)", file=sys.stderr)
            return 1
        out, _, value = part.partition("=")
        out = out.strip()
        try:
            count = int(value.strip())
        except ValueError:
            print(f"error: «{value.strip()}» no es un número", file=sys.stderr)
            return 1
        idx = next((i for i, b in enumerate(blocks) if b.get("output") == out), None)
        if idx is None:
            print(f"error: no hay pantalla «{out}»", file=sys.stderr)
            return 1
        blocks[idx]["count"] = count
    try:
        changed, _path = desks.write_blocks(blocks)
        if changed:
            backend.reload_config()
    except (OSError, backend.HyprError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("Escritorios actualizados." if changed else "Sin cambios.")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="hypr-display-manager",
        description="Gestor gráfico de monitores para Hyprland.",
    )
    parser.add_argument("--restore", action="store_true",
                        help="espera a Hyprland y reaplica el perfil predeterminado")
    parser.add_argument("--apply", metavar="PERFIL",
                        help="aplica un perfil guardado y sale")
    parser.add_argument("--list", action="store_true",
                        help="lista monitores y perfiles y sale")
    parser.add_argument("--desks", action="store_true",
                        help="lista los escritorios virtuales por pantalla y sale")
    parser.add_argument("--set-desks", metavar="SALIDA=N",
                        help="fija los escritorios de una o más pantallas "
                             "(p. ej. «DP-2=5») y sale")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    if not backend.hyprctl_available():
        print("error: no se encontró «hyprctl» (¿estás en una sesión Hyprland?)",
              file=sys.stderr)
        return 2

    if args.desks:
        if not desks.available():
            print("error: los escritorios por pantalla no están disponibles "
                  "(falta ~/.config/hypr/user/desks.lua)", file=sys.stderr)
            return 2
        return _print_desks()

    if args.set_desks:
        if not desks.available():
            print("error: los escritorios por pantalla no están disponibles "
                  "(falta ~/.config/hypr/user/desks.lua)", file=sys.stderr)
            return 2
        return _set_desks(args.set_desks)

    if args.list:
        try:
            _print_monitors()
        except backend.HyprError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        perfiles = profiles.list_profiles()
        print("Perfiles:", ", ".join(perfiles) if perfiles else "(ninguno)")
        print("Predeterminado:", profiles.get_default_name() or "(ninguno)")
        return 0

    if args.apply:
        entries = profiles.get_profile(args.apply)
        if entries is None:
            print(f"error: no existe el perfil «{args.apply}»", file=sys.stderr)
            return 1
        try:
            backend.apply_entries(entries)
            backups = config_sync.persist_layout(
                backend.get_monitors(), config_sync.panel_output()
            )
            if backups:
                backend.reload_config()
        except (backend.HyprError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Perfil «{args.apply}» aplicado.")
        return 0

    if args.restore:
        name = profiles.get_default_name()
        entries = profiles.get_profile(name) if name else None
        if not entries:
            return 0
        try:
            backend.wait_for_hyprctl()
            backend.apply_entries(entries)
            backups = config_sync.persist_layout(
                backend.get_monitors(), config_sync.panel_output()
            )
            if backups:
                backend.reload_config()
        except (backend.HyprError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        return 0

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
