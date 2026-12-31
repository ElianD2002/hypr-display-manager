"""Ventana principal del gestor de monitores (layout estilo GNOME).

Arriba el lienzo de disposición; abajo, los ajustes de la pantalla seleccionada
en una lista agrupada ("boxed list") como en los Ajustes de Pantallas de GNOME.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import APP_NAME, backend, config_sync, desks, layout, profiles  # noqa: E402
from .backend import COMMON_SCALES, Mode  # noqa: E402
from .canvas import ArrangementCanvas  # noqa: E402

CONFIRM_SECONDS = 25

ORIENTATION_LABELS = [
    "Horizontal",
    "Vertical (90°)",
    "Horizontal invertida (180°)",
    "Vertical (270°)",
    "Horizontal volteada",
    "Vertical volteada (90°)",
    "Horizontal invertida volteada",
    "Vertical volteada (270°)",
]


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application)
        self.set_title(APP_NAME)
        self.set_default_size(900, 760)

        self.monitors = []
        self.primary_name = None
        self.selected_index = 0
        self._last_applied = []
        self._suppress = False
        self._confirm_timer = None
        self._countdown = 0
        self._revert_state = None
        self._resolutions = []
        self._refreshes = []
        self._managed = set()
        self._panel = None
        self._sync_files = config_sync.lua_config_present()
        self._desk_blocks = []
        self._desk_spins = []

        self._build()
        self.reload()
        self._known_monitors = {m.name for m in self.monitors}
        GLib.timeout_add_seconds(2, self._poll_monitors)

    # ------------------------------------------------------------------ #
    # Interfaz
    # ------------------------------------------------------------------ #
    def _build(self):
        header = Gtk.HeaderBar()
        title = Gtk.Label(label=APP_NAME)
        title.add_css_class("title")
        header.set_title_widget(title)

        self.refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self.refresh_btn.set_tooltip_text("Volver a leer el estado real de las pantallas")
        self.refresh_btn.connect("clicked", lambda *_: self.reload())
        header.pack_start(self.refresh_btn)

        self.profiles_btn = Gtk.MenuButton(label="Perfiles")
        self.profiles_btn.set_popover(self._make_profiles_popover())
        header.pack_end(self.profiles_btn)

        self.desks_btn = None
        if desks.available():
            self.desks_btn = Gtk.MenuButton(label="Escritorios")
            self.desks_btn.set_popover(self._make_desks_popover())
            header.pack_end(self.desks_btn)
        self.apply_btn = Gtk.Button(label="Aplicar")
        self.apply_btn.add_css_class("suggested-action")
        self.apply_btn.set_sensitive(False)
        self.apply_btn.connect("clicked", lambda *_: self.apply())
        header.pack_end(self.apply_btn)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_vexpand(True)

        self.notice = Gtk.Label()
        self.notice.set_xalign(0)
        self.notice.set_margin_start(12)
        self.notice.set_margin_end(12)
        self.notice.set_margin_top(6)
        self.notice.set_margin_bottom(2)
        self.notice.set_visible(False)
        self.notice.set_wrap(True)
        root.append(self.notice)

        frame = Gtk.Frame()
        frame.set_margin_start(14)
        frame.set_margin_end(14)
        frame.set_margin_top(8)
        frame.set_hexpand(True)
        frame.add_css_class("canvas-frame")
        self.canvas = ArrangementCanvas(self.on_edited, self.on_selected)
        self.canvas.set_size_request(-1, 280)
        frame.set_child(self.canvas)
        root.append(frame)

        self.sel_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.sel_header.set_margin_start(20)
        self.sel_header.set_margin_end(20)
        self.sel_header.set_margin_top(12)
        self.sel_header.set_margin_bottom(4)
        self.sel_badge = Gtk.Label(label="1")
        self.sel_badge.add_css_class("badge")
        self.sel_badge.set_valign(Gtk.Align.CENTER)
        self.sel_header.append(self.sel_badge)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        names.set_hexpand(True)
        self.sel_title = Gtk.Label()
        self.sel_title.set_xalign(0)
        self.sel_title.set_ellipsize(3)
        self.sel_title.set_max_width_chars(38)
        self.sel_title.add_css_class("section-title")
        self.sel_sub = Gtk.Label()
        self.sel_sub.set_xalign(0)
        self.sel_sub.add_css_class("dim-label")
        names.append(self.sel_title)
        names.append(self.sel_sub)
        self.sel_header.append(names)
        root.append(self.sel_header)

        self.settings_scroll = Gtk.ScrolledWindow()
        self.settings_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.settings_scroll.set_vexpand(True)
        self.settings_scroll.set_margin_start(14)
        self.settings_scroll.set_margin_end(14)
        self.settings_scroll.set_margin_bottom(6)
        self.settings_list = Gtk.ListBox()
        self.settings_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.settings_list.add_css_class("boxed-list")
        self.settings_scroll.set_child(self.settings_list)
        root.append(self.settings_scroll)

        hint = Gtk.Label(
            label="Arrastra las pantallas en el lienzo y haz clic para "
            "configurar cada una. Pulsa «Aplicar» para confirmar."
        )
        hint.set_xalign(0)
        hint.set_margin_start(20)
        hint.set_margin_bottom(6)
        hint.add_css_class("dim-label")
        root.append(hint)

        self.confirm_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.confirm_box.set_margin_start(14)
        self.confirm_box.set_margin_end(14)
        self.confirm_box.set_margin_bottom(12)
        self.confirm_box.add_css_class("confirm-bar")
        self.confirm_label = Gtk.Label()
        self.confirm_label.set_hexpand(True)
        self.confirm_label.set_xalign(0)
        self.confirm_box.append(self.confirm_label)
        revert_btn = Gtk.Button(label="Revertir")
        revert_btn.connect("clicked", lambda *_: self._do_revert())
        keep_btn = Gtk.Button(label="Mantener cambios")
        keep_btn.add_css_class("suggested-action")
        keep_btn.connect("clicked", lambda *_: self._keep())
        self.confirm_box.append(revert_btn)
        self.confirm_box.append(keep_btn)
        self.confirm_revealer = Gtk.Revealer()
        self.confirm_revealer.set_child(self.confirm_box)
        self.confirm_revealer.set_reveal_child(False)
        root.append(self.confirm_revealer)

        self.set_child(root)

    def _row(self, title, subtitle, control):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(14)
        box.set_margin_end(14)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.set_hexpand(True)
        title_lbl = Gtk.Label(label=title)
        title_lbl.set_xalign(0)
        left.append(title_lbl)
        if subtitle:
            sub = Gtk.Label(label=subtitle)
            sub.set_xalign(0)
            sub.set_wrap(True)
            sub.set_max_width_chars(40)
            sub.add_css_class("dim-label")
            left.append(sub)
        box.append(left)
        control.set_valign(Gtk.Align.CENTER)
        box.append(control)
        row.set_child(box)
        return row

    # ------------------------------------------------------------------ #
    # Estado
    # ------------------------------------------------------------------ #
    def _current(self):
        if not self.monitors:
            return None
        return self.monitors[min(self.selected_index, len(self.monitors) - 1)]

    def _enabled_count(self):
        return sum(1 for m in self.monitors if m.enabled)

    def reload(self):
        prev_name = None
        if self.monitors and 0 <= self.selected_index < len(self.monitors):
            prev_name = self.monitors[self.selected_index].name
        try:
            monitors = backend.get_monitors()
        except backend.HyprError as exc:
            self._notice(f"No se pudo leer el estado de las pantallas: {exc}", error=True)
            return
        self.monitors = monitors
        self._resolve_mirrors()
        self._managed = config_sync.managed_outputs()
        self._panel = config_sync.panel_output()
        enabled = [m for m in monitors if m.enabled]
        origin = next((m for m in enabled if m.x == 0 and m.y == 0), None)
        self.primary_name = origin.name if origin else (
            min(enabled, key=lambda m: (m.y, m.x)).name if enabled else None
        )
        if prev_name and any(m.name == prev_name for m in monitors):
            self.selected_index = next(
                i for i, m in enumerate(monitors) if m.name == prev_name
            )
        else:
            self.selected_index = min(self.selected_index, max(len(monitors) - 1, 0))
        self._last_applied = [m.to_entry() for m in self.monitors]
        self.apply_btn.set_sensitive(False)
        self.canvas.set_monitors(self.monitors, selected=self.selected_index)
        self._build_settings()
        self._build_header()
        self._clear_notice()

    def _poll_monitors(self):
        """Detecta monitores conectados/desconectados y refresca la interfaz."""
        try:
            names = {m.name for m in backend.get_monitors()}
        except backend.HyprError:
            return True
        if names != self._known_monitors:
            self._known_monitors = names
            self.reload()
        return True

    def _resolve_mirrors(self):
        by_id = {m.mid: m.name for m in self.monitors}
        for m in self.monitors:
            m.mirror_name = ""
            if m.mirror_of and m.mirror_of != "none":
                m.mirror_name = by_id.get(int(m.mirror_of) if m.mirror_of.isdigit()
                                          else -1, "")

    def on_edited(self):
        self.canvas.queue_draw()
        self.apply_btn.set_sensitive(True)

    def on_selected(self, index):
        self.selected_index = index
        self._build_settings()
        self._build_header()

    def set_primary(self, monitor):
        if self._suppress or monitor is None:
            return
        dx, dy = -monitor.x, -monitor.y
        for m in self.monitors:
            m.x += dx
            m.y += dy
        self.primary_name = monitor.name
        self.canvas.queue_draw()
        GLib.idle_add(self._build_settings)
        self.on_edited()

    # ------------------------------------------------------------------ #
    # Ajustes de la pantalla seleccionada
    # ------------------------------------------------------------------ #
    def _build_header(self):
        m = self._current()
        if m is None:
            self.sel_badge.set_text("–")
            self.sel_title.set_text("Sin pantallas")
            self.sel_sub.set_text("Conecta un monitor para configurarlo.")
            return
        self.sel_badge.set_text(str(self.selected_index + 1))
        self.sel_title.set_text(m.title())
        state = "Apagada" if not m.enabled else (
            f"Espejo de {m.mirror_name}" if m.is_mirrored()
            else f"{m.width} × {m.height}  ·  {m.refresh:g} Hz  ·  {m.scale * 100:g} %"
        )
        self.sel_sub.set_text(state)

    def _unique_resolutions(self, m):
        seen, res = set(), []
        for mode in m.available_modes:
            k = (mode.width, mode.height)
            if k not in seen:
                seen.add(k)
                res.append(k)
        if not res and m.width:
            res = [(m.width, m.height)]
        res.sort(key=lambda k: -(k[0] * k[1]))
        return res

    def _modes_for(self, m):
        modes = [x for x in m.available_modes if x.width == m.width and x.height == m.height]
        if not modes:
            modes = [Mode(m.width, m.height, m.refresh or 60.0)]
        modes.sort(key=lambda x: -x.refresh)
        return modes

    def _build_settings(self):
        while (child := self.settings_list.get_first_child()) is not None:
            self.settings_list.remove(child)
        m = self._current()
        if m is None:
            self.settings_list.append(
                self._row("Sin pantallas", "No hay monitores conectados.", Gtk.Label())
            )
            return

        self._suppress = True
        mirrored = m.is_mirrored()

        enable_sw = Gtk.Switch()
        enable_sw.set_active(m.enabled)
        enable_sw.connect("notify::active", self._on_enable)
        self.settings_list.append(
            self._row("Usar esta pantalla", "Actívala o apágala sin desconectarla", enable_sw)
        )

        self._resolutions = self._unique_resolutions(m)
        res_dd = Gtk.DropDown.new_from_strings([f"{w} × {h}" for (w, h) in self._resolutions])
        if (m.width, m.height) in self._resolutions:
            res_dd.set_selected(self._resolutions.index((m.width, m.height)))
        res_dd.set_sensitive(m.enabled and not mirrored)
        res_dd.connect("notify::selected", self._on_resolution)
        self._res_dd = res_dd
        self.settings_list.append(self._row("Resolución", None, res_dd))

        self._refreshes = self._modes_for(m)
        ref_dd = Gtk.DropDown.new_from_strings([f"{x.refresh:g} Hz" for x in self._refreshes])
        best = min(range(len(self._refreshes)),
                   key=lambda i: abs(self._refreshes[i].refresh - m.refresh))
        ref_dd.set_selected(best)
        ref_dd.set_sensitive(m.enabled and not mirrored and len(self._refreshes) > 1)
        ref_dd.connect("notify::selected", self._on_refresh)
        self._ref_dd = ref_dd
        self.settings_list.append(self._row("Frecuencia de actualización", None, ref_dd))

        scales = sorted(set(COMMON_SCALES + [m.scale]))
        scale_dd = Gtk.DropDown.new_from_strings([f"{s * 100:g} %" for s in scales])
        scale_dd.set_selected(scales.index(m.scale))
        scale_dd.set_sensitive(m.enabled and not mirrored)
        scale_dd.connect("notify::selected", lambda d, _p: self._on_scale(d, scales))
        self.settings_list.append(self._row("Escala", None, scale_dd))

        orient_dd = Gtk.DropDown.new_from_strings(ORIENTATION_LABELS)
        orient_dd.set_selected(m.transform % 8)
        orient_dd.set_sensitive(m.enabled and not mirrored)
        orient_dd.connect("notify::selected", self._on_orientation)
        self.settings_list.append(self._row("Orientación", None, orient_dd))

        primary_sw = Gtk.Switch()
        primary_sw.set_active(m.name == self.primary_name)
        primary_sw.connect("notify::active", self._on_primary)
        self.settings_list.append(self._row(
            "Pantalla principal",
            "La barra superior y las ventanas nuevas se abrirán en esta pantalla",
            primary_sw,
        ))

        self._mirror_targets = ["Desactivado"] + [
            o.name for o in self.monitors if o.name != m.name and o.enabled
        ]
        mirror_dd = Gtk.DropDown.new_from_strings(self._mirror_targets)
        mirror_dd.set_selected(self._mirror_index(m))
        mirror_dd.set_sensitive(m.enabled)
        mirror_dd.connect("notify::selected", self._on_mirror)
        self.settings_list.append(self._row(
            "Espejar pantallas",
            "Mostrar la misma imagen que otra pantalla",
            mirror_dd,
        ))

        if desks.available():
            count = self._desk_count_for(m)
            self.settings_list.append(self._row(
                "Escritorios virtuales",
                f"{count} escritorio{'s' if count != 1 else ''}. Se configuran con "
                "el botón «Escritorios» de la barra superior.",
                Gtk.Label(label=str(count)),
            ))

        if self._sync_files and m.name == self._panel:
            self.settings_list.append(self._row(
                "Nota",
                "Este panel interno está fijado por user/lid.lua (se reaplica cada pocos "
                "segundos). Al pulsar «Aplicar», el gestor sincroniza ahí la posición y la "
                "escala (creando un respaldo .bak) para que el cambio se mantenga.",
                Gtk.Label(),
            ))
        elif self._sync_files and m.name in self._managed:
            self.settings_list.append(self._row(
                "Nota",
                "El gestor guarda la geometría de esta pantalla en user/outputs.lua "
                "al pulsar «Aplicar» y la reaplica al recargar Hyprland (reversible).",
                Gtk.Label(),
            ))

        self._suppress = False

    def _mirror_index(self, m):
        if m.mirror_name and m.mirror_name in self._mirror_targets:
            return self._mirror_targets.index(m.mirror_name)
        return 0

    # ------------------------------------------------------------------ #
    # Callbacks de ajustes
    # ------------------------------------------------------------------ #
    def _on_enable(self, switch, _param):
        if self._suppress:
            return
        m = self._current()
        if m is None:
            return
        if not switch.get_active() and self._enabled_count() <= 1:
            self._suppress = True
            switch.set_active(True)
            self._suppress = False
            self._notice("Debe quedar al menos una pantalla activa.", error=True)
            return
        m.enabled = switch.get_active()
        if not m.enabled:
            m.mirror_name = ""
        self.canvas.queue_draw()
        GLib.idle_add(self._rebuild_after_change)

    def _on_resolution(self, dd, _param):
        if self._suppress:
            return
        idx = dd.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or idx >= len(self._resolutions):
            return
        m = self._current()
        m.width, m.height = self._resolutions[idx]
        m.refresh = self._modes_for(m)[0].refresh
        GLib.idle_add(self._rebuild_after_change)

    def _on_refresh(self, dd, _param):
        if self._suppress:
            return
        idx = dd.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or idx >= len(self._refreshes):
            return
        self._current().refresh = self._refreshes[idx].refresh
        self._after_edit(self._current())

    def _on_scale(self, dd, scales):
        if self._suppress:
            return
        idx = dd.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or idx >= len(scales):
            return
        self._current().scale = scales[idx]
        self.canvas.queue_draw()
        self._after_edit(self._current())

    def _on_orientation(self, dd, _param):
        if self._suppress:
            return
        idx = dd.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION:
            return
        self._current().transform = idx
        self.canvas.queue_draw()
        self._after_edit(self._current())

    def _on_primary(self, switch, _param):
        if self._suppress or not switch.get_active():
            return
        self.set_primary(self._current())

    def _on_mirror(self, dd, _param):
        if self._suppress:
            return
        idx = dd.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or idx >= len(self._mirror_targets):
            return
        m = self._current()
        m.mirror_name = "" if idx == 0 else self._mirror_targets[idx]
        GLib.idle_add(self._rebuild_after_change)

    def _after_edit(self, anchor=None):
        self._reflow(anchor)
        self._build_header()
        self.canvas.queue_draw()
        self.apply_btn.set_sensitive(True)

    def _rebuild_after_change(self):
        self._reflow(self._current())
        self._build_settings()
        self._build_header()
        self.canvas.queue_draw()
        self.apply_btn.set_sensitive(True)
        return False

    # ------------------------------------------------------------------ #
    # Adyacencia (evitar huecos/solapes que impiden cruzar el puntero)
    # ------------------------------------------------------------------ #
    def _primary_monitor(self):
        for m in self.monitors:
            if m.name == self.primary_name and m.enabled and not m.is_mirrored():
                return m
        en = [m for m in self.monitors if m.enabled and not m.is_mirrored()]
        return en[0] if en else None

    def _reflow(self, anchor=None):
        if anchor is None or not anchor.enabled or anchor.is_mirrored():
            anchor = self._primary_monitor()
        layout.reflow(self.monitors, anchor)

    # ------------------------------------------------------------------ #
    # Aplicar / revertir
    # ------------------------------------------------------------------ #
    def apply(self):
        if not any(m.enabled for m in self.monitors):
            self._notice("Debe quedar al menos una pantalla activa.", error=True)
            return
        self._reflow(self._primary_monitor())
        previous = list(self._last_applied)

        # Persistimos la geometría en los archivos de la config del usuario
        # (con respaldo) para que no se revierta al recargar Hyprland: el panel
        # interno en user/lid.lua y los externos en user/outputs.lua.
        try:
            backups = config_sync.persist_layout(self.monitors, self._panel)
        except OSError as exc:
            self._notice(f"No se pudo guardar la disposición: {exc}", error=True)
            return

        try:
            if backups:
                backend.reload_config()
            backend.apply_monitors(self.monitors)
        except backend.HyprError as exc:
            self._notice(f"No se pudieron aplicar los cambios: {exc}", error=True)
            return

        self._last_applied = [m.to_entry() for m in self.monitors]
        self.apply_btn.set_sensitive(False)
        message = "Cambios aplicados correctamente."
        if backups:
            names = ", ".join(b.rsplit("/", 1)[-1] for b in backups)
            message += f" Guardado para que se mantenga al recargar (respaldos: {names})."
        self._notice(message)
        self._start_confirm(previous)
        GLib.timeout_add(2600, self._soft_refresh)

    def _soft_refresh(self):
        try:
            monitors = backend.get_monitors()
        except backend.HyprError:
            return False
        by_name = {m.name: m for m in monitors}
        for m in self.monitors:
            nm = by_name.get(m.name)
            if nm is None:
                continue
            m.enabled = nm.enabled
            m.x, m.y = nm.x, nm.y
            m.width, m.height, m.refresh = nm.width, nm.height, nm.refresh
            m.scale, m.transform = nm.scale, nm.transform
            m.mirror_of, m.mid = nm.mirror_of, nm.mid
            m.available_modes = nm.available_modes
        self._resolve_mirrors()
        self.canvas.queue_draw()
        self._build_header()
        self._build_settings()
        return False

    def _start_confirm(self, previous):
        self._revert_state = previous
        self._countdown = CONFIRM_SECONDS
        self._update_confirm()
        self.confirm_revealer.set_reveal_child(True)
        self._stop_timer()
        self._confirm_timer = GLib.timeout_add_seconds(1, self._tick)

    def _tick(self):
        self._countdown -= 1
        if self._countdown <= 0:
            self._confirm_timer = None
            self._do_revert()
            return False
        self._update_confirm()
        return True

    def _update_confirm(self):
        self.confirm_label.set_text(
            f"¿Mantener esta configuración? Se revertirá en {self._countdown} s."
        )

    def _stop_timer(self):
        if self._confirm_timer is not None:
            GLib.source_remove(self._confirm_timer)
            self._confirm_timer = None

    def _keep(self):
        self._stop_timer()
        self.confirm_revealer.set_reveal_child(False)
        self._revert_state = None

    def _do_revert(self):
        self._stop_timer()
        self.confirm_revealer.set_reveal_child(False)
        if self._revert_state:
            try:
                backend.apply_entries(self._revert_state)
            except backend.HyprError as exc:
                self._notice(f"No se pudo revertir: {exc}", error=True)
        self._revert_state = None
        self.reload()

    # ------------------------------------------------------------------ #
    # Escritorios virtuales (por pantalla)
    # ------------------------------------------------------------------ #
    def _desk_count_for(self, monitor):
        blocks = desks.read_blocks()
        if not blocks:
            return 1
        idx = desks.find_index(blocks, monitor)
        if idx is None:
            return 1
        return blocks[idx].get("count", 1)

    def _make_desks_popover(self):
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        box.set_size_request(360, -1)

        title = Gtk.Label(label="Escritorios por pantalla")
        title.add_css_class("section-title")
        title.set_xalign(0)
        box.append(title)

        hint = Gtk.Label(
            label="Cuántos escritorios virtuales tiene cada pantalla. Cambia con "
            "Super+N / Super+Shift+N sobre la pantalla donde esté el mouse."
        )
        hint.set_wrap(True)
        hint.set_xalign(0)
        hint.set_max_width_chars(48)
        hint.add_css_class("dim-label")
        box.append(hint)

        box.append(Gtk.Separator())
        self.desks_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(self.desks_list)
        box.append(Gtk.Separator())

        apply_btn = Gtk.Button(label="Aplicar escritorios")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", lambda *_: self._apply_desks())
        box.append(apply_btn)

        pop.set_child(box)
        pop.connect("show", lambda *_: self._refresh_desks_popover())
        return pop

    def _refresh_desks_popover(self):
        while (child := self.desks_list.get_first_child()) is not None:
            self.desks_list.remove(child)
        self._desk_blocks = []
        self._desk_spins = []
        try:
            monitors = backend.get_monitors()
        except backend.HyprError as exc:
            lbl = Gtk.Label(label=f"No se pudieron leer las pantallas: {exc}")
            lbl.set_xalign(0)
            lbl.add_css_class("dim-label")
            self.desks_list.append(lbl)
            return

        blocks, connected = desks.build_view(monitors)
        self._desk_blocks = blocks
        for i, b in enumerate(blocks):
            mon = connected.get(i)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            left.set_hexpand(True)
            name_lbl = Gtk.Label(label=desks.label_for(b, mon))
            name_lbl.set_xalign(0)
            name_lbl.set_ellipsize(3)
            name_lbl.set_max_width_chars(30)
            left.append(name_lbl)
            sub = b.get("output") or "?"
            if mon is None:
                sub += "  ·  desconectada"
            sub_lbl = Gtk.Label(label=sub)
            sub_lbl.set_xalign(0)
            sub_lbl.add_css_class("dim-label")
            left.append(sub_lbl)
            row.append(left)
            spin = Gtk.SpinButton.new_with_range(desks.MIN_DESKS, desks.MAX_DESKS, 1)
            spin.set_value(b.get("count", 1))
            spin.set_valign(Gtk.Align.CENTER)
            row.append(spin)
            self._desk_spins.append(spin)
            self.desks_list.append(row)

    def _apply_desks(self):
        if not self._desk_blocks:
            return
        blocks = [dict(b) for b in self._desk_blocks]
        for b, spin in zip(blocks, self._desk_spins):
            b["count"] = int(spin.get_value())
        try:
            changed, path = desks.write_blocks(blocks)
            if changed:
                backend.reload_config()
        except (OSError, backend.HyprError) as exc:
            self._notice(f"No se pudieron guardar los escritorios: {exc}", error=True)
            return
        if changed:
            self._notice("Escritorios actualizados.")
        else:
            self._notice("Sin cambios en los escritorios.")
        self.desks_btn.get_popover().popdown()

    # ------------------------------------------------------------------ #
    # Perfiles
    # ------------------------------------------------------------------ #
    def _make_profiles_popover(self):
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        box.set_size_request(300, -1)

        save_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.profile_entry = Gtk.Entry()
        self.profile_entry.set_placeholder_text("Nombre del perfil")
        self.profile_entry.set_hexpand(True)
        save_btn = Gtk.Button(label="Guardar")
        save_btn.connect("clicked", lambda *_: self._save_current_profile())
        save_row.append(self.profile_entry)
        save_row.append(save_btn)
        box.append(save_row)

        box.append(Gtk.Separator())
        self.profile_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(self.profile_list)
        box.append(Gtk.Separator())

        self.autostart_switch = Gtk.Switch()
        self.autostart_switch.set_valign(Gtk.Align.CENTER)
        if not profiles.autostart_supported():
            self.autostart_switch.set_sensitive(False)
            self.autostart_switch.set_tooltip_text(
                "No disponible dentro de Flatpak: añade «hypr-display-manager --restore» "
                "al arranque de tu compositor."
            )
        self.autostart_switch.connect("state-set", self._on_autostart)
        auto_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        auto_lbl = Gtk.Label(label="Aplicar al iniciar sesión")
        auto_lbl.set_hexpand(True)
        auto_lbl.set_xalign(0)
        auto_row.append(auto_lbl)
        auto_row.append(self.autostart_switch)
        box.append(auto_row)

        pop.set_child(box)
        pop.connect("show", lambda *_: self._refresh_profiles_popover())
        return pop

    def _refresh_profiles_popover(self):
        while (child := self.profile_list.get_first_child()) is not None:
            self.profile_list.remove(child)
        names = profiles.list_profiles()
        default = profiles.get_default_name()
        if not names:
            lbl = Gtk.Label(label="No hay perfiles guardados.")
            lbl.add_css_class("dim-label")
            lbl.set_xalign(0)
            self.profile_list.append(lbl)
        for name in names:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            label = Gtk.Label(label=name + ("  ·  predeterminado" if name == default else ""))
            label.set_xalign(0)
            label.set_hexpand(True)
            label.set_ellipsize(3)
            row.append(label)
            apply_btn = Gtk.Button(label="Aplicar")
            apply_btn.connect("clicked", lambda _b, n=name: self._apply_profile(n))
            del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            del_btn.set_tooltip_text("Eliminar perfil")
            del_btn.connect("clicked", lambda _b, n=name: self._delete_profile(n))
            row.append(apply_btn)
            row.append(del_btn)
            self.profile_list.append(row)
        self._suppress = True
        self.autostart_switch.set_active(profiles.autostart_enabled())
        self._suppress = False

    def _save_current_profile(self):
        name = self.profile_entry.get_text().strip()
        if not name:
            self._notice("Escribe un nombre para el perfil.", error=True)
            return
        try:
            profiles.save_profile(name, self.monitors)
        except OSError as exc:
            self._notice(f"No se pudo guardar el perfil: {exc}", error=True)
            return
        self.profile_entry.set_text("")
        self._refresh_profiles_popover()
        self._notice(f"Perfil «{name}» guardado.")

    def _apply_profile(self, name):
        entries = profiles.get_profile(name)
        if not entries:
            return
        try:
            backend.apply_entries(entries)
            backups = config_sync.persist_layout(backend.get_monitors(), self._panel)
            if backups:
                backend.reload_config()
        except (backend.HyprError, OSError) as exc:
            self._notice(f"No se pudo aplicar el perfil: {exc}", error=True)
            return
        profiles.set_default(name)
        self.profiles_btn.get_popover().popdown()
        self._notice(f"Perfil «{name}» aplicado y guardado.")
        self.reload()

    def _delete_profile(self, name):
        profiles.delete_profile(name)
        self._refresh_profiles_popover()

    def _on_autostart(self, switch, state):
        if self._suppress:
            return False
        if not profiles.autostart_supported():
            self._notice("El arranque automático no está disponible dentro de Flatpak.", error=True)
            return False
        if state:
            name = profiles.get_default_name()
            if not name:
                name = "Predeterminado"
                profiles.save_profile(name, self.monitors, make_default=True)
            launcher = self._launcher_path()
            if not launcher:
                self._notice("No se encontró el lanzador para el arranque.", error=True)
                return False
            profiles.enable_autostart(launcher, name)
            self._notice(f"Se restaurará «{name}» al iniciar sesión.")
        else:
            profiles.disable_autostart()
            self._notice("Restauración al iniciar sesión desactivada.")
        self._refresh_profiles_popover()
        return False

    def _launcher_path(self):
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "hypr-display-manager"
        return str(path) if path.exists() else None

    # ------------------------------------------------------------------ #
    # Avisos
    # ------------------------------------------------------------------ #
    def _notice(self, message, error=False):
        self.notice.set_text(message)
        self.notice.remove_css_class("notice-error")
        self.notice.remove_css_class("notice-info")
        self.notice.add_css_class("notice-error" if error else "notice-info")
        self.notice.set_visible(True)

    def _clear_notice(self):
        self.notice.set_visible(False)
