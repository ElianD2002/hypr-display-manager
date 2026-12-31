"""Utilidades de disposición: adyacencia, imán y recolocación.

Garantiza que las pantallas queden **pegadas** (sin huecos ni solapes), que es
la condición para poder cruzar el puntero de una a otra.
"""
from __future__ import annotations

EPS = 2.0


def _glyph(m):
    w, h = m.logical_size()
    if w <= 0 or h <= 0:
        return 1280.0, 720.0
    return float(w), float(h)


def rect(m):
    w, h = _glyph(m)
    return (float(m.x), float(m.y), w, h)


def center(m):
    x, y, w, h = rect(m)
    return (x + w / 2.0, y + h / 2.0)


def overlaps(a, b):
    ax, ay, aw, ah = rect(a)
    bx, by, bw, bh = rect(b)
    return ax < bx + bw - EPS and ax + aw > bx + EPS and ay < by + bh - EPS and ay + ah > by + EPS


def touching(a, b):
    ax, ay, aw, ah = rect(a)
    bx, by, bw, bh = rect(b)
    v_overlap = min(ay + ah, by + bh) - max(ay, by)
    h_overlap = min(ax + aw, bx + bw) - max(ax, bx)
    side = (abs(ax - (bx + bw)) <= EPS or abs(bx - (ax + aw)) <= EPS) and v_overlap > EPS
    above = (abs(ay - (by + bh)) <= EPS or abs(by - (ay + ah)) <= EPS) and h_overlap > EPS
    return side or above


def molecules(monitors):
    return [m for m in monitors if m.enabled and not m.is_mirrored()]


def _align(coord, size, o_coord, o_size):
    ov = min(size, o_size) * 0.5
    lo = o_coord - size + ov
    hi = o_coord + o_size - ov
    if lo > hi:
        return o_coord + (o_size - size) / 2.0
    return max(lo, min(float(coord), hi))


def place_adjacent(m, p):
    """Coloca m pegado a p por el lado donde está su centro (sin hueco ni solape)."""
    mw, mh = _glyph(m)
    pw, ph = _glyph(p)
    mcx, mcy = center(m)
    pcx, pcy = center(p)
    if abs(mcx - pcx) >= abs(mcy - pcy):
        if mcx < pcx:
            m.x = int(round(p.x - mw))
        else:
            m.x = int(round(p.x + pw))
        m.y = int(round(_align(m.y, mh, p.y, ph)))
    else:
        if mcy < pcy:
            m.y = int(round(p.y - mh))
        else:
            m.y = int(round(p.y + ph))
        m.x = int(round(_align(m.x, mw, p.x, pw)))


def attach_nearest(monitors, m):
    """Pega m a la pantalla más cercana (m se mueve)."""
    others = [o for o in molecules(monitors) if o is not m]
    if not others:
        return
    mcx, mcy = center(m)
    nearest = min(others, key=lambda o: (center(o)[0] - mcx) ** 2 + (center(o)[1] - mcy) ** 2)
    place_adjacent(m, nearest)


def reflow(monitors, anchor):
    """Recoloca el resto de pantallas pegadas a ``anchor`` (anchor no se mueve)."""
    parts = molecules(monitors)
    if not parts:
        return
    if anchor is None or anchor not in parts:
        anchor = parts[0]
    placed = [anchor]
    remaining = [m for m in parts if m is not anchor]
    while remaining:
        best = None
        for m in remaining:
            for p in placed:
                mx, my = center(m)
                px, py = center(p)
                d = (mx - px) ** 2 + (my - py) ** 2
                if best is None or d < best[0]:
                    best = (d, m, p)
        _, m, p = best
        place_adjacent(m, p)
        placed.append(m)
        remaining.remove(m)
