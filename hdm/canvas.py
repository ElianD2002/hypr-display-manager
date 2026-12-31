"""Lienzo de disposición de pantallas (arrastrar y soltar, estilo GNOME).

Arrastrar mueve la pantalla siguiendo el puntero; al soltarla se "encaja" pegada
a la pantalla más cercana, de modo que nunca quedan huecos ni solapes (condición
para poder cruzar el puntero entre pantallas).
"""
from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from . import layout  # noqa: E402

BG = (0.11, 0.11, 0.13)
MON_FILL = (0.72, 0.72, 0.76)
MON_FILL_SEL = (0.86, 0.86, 0.90)
MON_BORDER = (0.52, 0.52, 0.56)
OFF_BORDER = (0.40, 0.40, 0.44)
ACCENT = (0.208, 0.518, 0.894)
BADGE_BG = (0.13, 0.13, 0.15)
BADGE_FG = (0.97, 0.97, 0.98)
MIRROR_FILL = (0.208, 0.518, 0.894, 0.28)
MIRROR_STROKE = (0.42, 0.66, 0.95)
SUBTEXT = (0.72, 0.74, 0.78)
DEFAULT_SIZE = (1280.0, 720.0)


def _rounded_rect(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class ArrangementCanvas(Gtk.DrawingArea):
    PAD = 30

    def __init__(self, on_changed, on_selected):
        super().__init__()
        self.monitors = []
        self.selected = 0
        self.on_changed = on_changed
        self.on_selected = on_selected

        self._z = 0.2
        self._ox = 0.0
        self._oy = 0.0
        self._virt = {}
        self._drag = None

        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_draw_func(self._draw)

        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)

        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect("pressed", self._clicked)
        self.add_controller(click)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", lambda *_: self.set_cursor_from_name("default"))
        self.add_controller(motion)

    # ------------------------------------------------------------------ #
    def set_monitors(self, monitors, selected=None):
        self.monitors = monitors
        if selected is not None:
            self.selected = selected
        self.queue_draw()

    def select(self, index):
        self.selected = index
        self.queue_draw()

    # ------------------------------------------------------------------ #
    # Geometría
    # ------------------------------------------------------------------ #
    def _logical(self, m):
        w, h = m.logical_size()
        if w <= 0 or h <= 0:
            w, h = DEFAULT_SIZE
        return w, h

    def _target_of(self, m):
        if not m.mirror_name:
            return None
        for other in self.monitors:
            if other.name == m.mirror_name:
                return other
        return None

    def _position(self, m):
        if not m.enabled:
            return self._virt.get(m.name, (float(m.x), float(m.y)))
        return float(m.x), float(m.y)

    def _rect(self, m):
        w, h = self._logical(m)
        px, py = self._position(m)
        return (px * self._z + self._ox, py * self._z + self._oy,
                w * self._z, h * self._z)

    def _fit(self, width, height):
        if not self.monitors:
            return
        enabled = [m for m in self.monitors if m.enabled and not m.is_mirrored()]
        base = enabled or [m for m in self.monitors if not m.is_mirrored()] or self.monitors
        minx = min(self._position(m)[0] for m in base)
        miny = min(self._position(m)[1] for m in base)
        maxx = max(self._position(m)[0] + self._logical(m)[0] for m in base)
        maxy = max(self._position(m)[1] + self._logical(m)[1] for m in base)

        self._virt = {}
        gap = max(40.0, (maxy - miny) * 0.1)
        cx = minx
        ry = maxy + gap
        for m in self.monitors:
            if m.enabled:
                continue
            w, h = self._logical(m)
            self._virt[m.name] = (cx, ry)
            cx += w + gap
            maxx = max(maxx, cx)
            maxy = max(maxy, ry + h)

        bw = max(maxx - minx, 1.0)
        bh = max(maxy - miny, 1.0)
        z = min((width - 2 * self.PAD) / bw, (height - 2 * self.PAD) / bh)
        z = max(min(z, 0.6), 0.015)
        self._z = z
        self._ox = (width - bw * z) / 2 - minx * z
        self._oy = (height - bh * z) / 2 - miny * z

    # ------------------------------------------------------------------ #
    # Hit testing
    # ------------------------------------------------------------------ #
    def _hit(self, px, py, draggable_only=False):
        if not draggable_only:
            for i in range(len(self.monitors) - 1, -1, -1):
                m = self.monitors[i]
                if not m.enabled or not m.is_mirrored():
                    continue
                if self._in_mirror_rect(m, px, py):
                    return i
        for i in range(len(self.monitors) - 1, -1, -1):
            m = self.monitors[i]
            if m.is_mirrored():
                continue
            if draggable_only and not m.enabled:
                continue
            vx, vy, vw, vh = self._rect(m)
            if vx <= px <= vx + vw and vy <= py <= vy + vh:
                return i
        return None

    def _in_mirror_rect(self, m, px, py):
        target = self._target_of(m)
        if target is None:
            return False
        vx, vy, vw, vh = self._rect(target)
        pad = self._pad_for(vw, vh)
        ix, iy, iw, ih = vx + pad, vy + pad, vw - 2 * pad, vh - 2 * pad
        return ix <= px <= ix + iw and iy <= py <= iy + ih

    @staticmethod
    def _pad_for(vw, vh):
        return max(7.0, min(vw, vh) * 0.08)

    # ------------------------------------------------------------------ #
    # Interacción
    # ------------------------------------------------------------------ #
    def _on_motion(self, _c, x, y):
        if self._drag:
            self.set_cursor_from_name("grabbing")
        elif self._hit(x, y, draggable_only=True) is not None:
            self.set_cursor_from_name("grab")
        else:
            self.set_cursor_from_name("default")

    def _drag_begin(self, gesture, sx, sy):
        idx = self._hit(sx, sy, draggable_only=True)
        if idx is None:
            self._drag = None
            return
        m = self.monitors[idx]
        self.selected = idx
        self.on_selected(idx)
        self.set_cursor_from_name("grabbing")
        self._drag = {"idx": idx, "sx": float(m.x), "sy": float(m.y)}

    def _drag_update(self, gesture, dx, dy):
        if not self._drag:
            return
        m = self.monitors[self._drag["idx"]]
        m.x = int(round(self._drag["sx"] + dx / self._z))
        m.y = int(round(self._drag["sy"] + dy / self._z))
        self.queue_draw()
        self.on_changed()

    def _drag_end(self, gesture, dx, dy):
        if not self._drag:
            return
        m = self.monitors[self._drag["idx"]]
        layout.attach_nearest(self.monitors, m)
        self._drag = None
        self.set_cursor_from_name("default")
        self.queue_draw()
        self.on_changed()

    def _clicked(self, gesture, n_press, x, y):
        idx = self._hit(x, y)
        if idx is not None:
            self.selected = idx
            self.on_selected(idx)
            self.queue_draw()

    # ------------------------------------------------------------------ #
    # Dibujo
    # ------------------------------------------------------------------ #
    def _draw(self, area, cr, width, height):
        cr.set_source_rgb(*BG)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        if not self.monitors:
            self._placeholder(cr, width, height, "No se detectaron pantallas")
            return

        self._fit(width, height)

        for i, m in enumerate(self.monitors):
            sel = i == self.selected
            if not m.enabled:
                self._draw_off(cr, i, m, sel)
            elif m.is_mirrored():
                self._draw_mirror(cr, i, m, sel)
            else:
                self._draw_normal(cr, i, m, sel)

    def _placeholder(self, cr, width, height, text):
        cr.set_source_rgb(*SUBTEXT)
        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(15)
        ext = cr.text_extents(text)
        cr.move_to((width - ext.width) / 2 - ext.x_bearing,
                   (height + ext.height) / 2)
        cr.show_text(text)

    def _draw_normal(self, cr, i, m, sel):
        vx, vy, vw, vh = self._rect(m)
        _rounded_rect(cr, vx, vy, vw, vh, 10)
        cr.set_source_rgb(*(MON_FILL_SEL if sel else MON_FILL))
        cr.fill_preserve()
        cr.set_source_rgb(*(ACCENT if sel else MON_BORDER))
        cr.set_line_width(3.0 if sel else 1.5)
        cr.stroke()
        self._badge(cr, i, vx + vw / 2, vy + vh / 2, vw, vh, sel)

    def _draw_off(self, cr, i, m, sel):
        vx, vy, vw, vh = self._rect(m)
        _rounded_rect(cr, vx, vy, vw, vh, 10)
        cr.set_source_rgba(1, 1, 1, 0.04)
        cr.fill_preserve()
        cr.set_dash([6, 5])
        cr.set_source_rgb(*(ACCENT if sel else OFF_BORDER))
        cr.set_line_width(2.0 if sel else 1.4)
        cr.stroke()
        cr.set_dash([])
        self._badge(cr, i, vx + vw / 2, vy + vh / 2, vw, vh, sel, dim=True)

    def _draw_mirror(self, cr, i, m, sel):
        target = self._target_of(m)
        if target is None:
            return
        vx, vy, vw, vh = self._rect(target)
        pad = self._pad_for(vw, vh)
        ix, iy, iw, ih = vx + pad, vy + pad, vw - 2 * pad, vh - 2 * pad
        _rounded_rect(cr, ix, iy, iw, ih, 8)
        cr.set_source_rgba(*MIRROR_FILL)
        cr.fill_preserve()
        cr.set_dash([7, 5])
        cr.set_source_rgb(*(ACCENT if sel else MIRROR_STROKE))
        cr.set_line_width(2.5 if sel else 1.6)
        cr.stroke()
        cr.set_dash([])
        self._badge(cr, i, ix + iw / 2, iy + ih / 2, iw, ih, sel)

    def _badge(self, cr, i, cx, cy, vw, vh, sel, dim=False):
        r = max(12.0, min(min(vw, vh) * 0.13, 24.0))
        _rounded_rect(cr, cx - r, cy - r, 2 * r, 2 * r, r * 0.5)
        if dim:
            cr.set_source_rgba(0.42, 0.42, 0.47, 0.7)
        else:
            cr.set_source_rgb(*BADGE_BG)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.16)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.set_source_rgb(*(BADGE_FG if not dim else (0.8, 0.8, 0.84)))
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(r * 1.05)
        label = str(i + 1)
        ext = cr.text_extents(label)
        cr.move_to(cx - ext.width / 2 - ext.x_bearing,
                   cy - ext.height / 2 - ext.y_bearing)
        cr.show_text(label)
