"""Omgivelser rundt 3D-modellen: studio (rutenett), verdensrom (planet, måne, sol, stjerner) og neon-rom.

Alle tegner bakgrunn og «gulv» i skjermkoordinater ut fra kameraet i scenen. Det som ikke avhenger av modellen
(gradienter, rom-geometri) caches per kamerastilling, så en tegning koster bare noen få Qt-kall.
"""
from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui

LIGHT_STUDIO = np.array([0.3, -0.4, 0.85]) / np.linalg.norm([0.3, -0.4, 0.85])
SUN_DIR = np.array([-0.55, -0.6, 0.58]) / np.linalg.norm([-0.55, -0.6, 0.58])


def _pt(x, y) -> QtCore.QPointF:
    return QtCore.QPointF(float(x), float(y))


def _poly(sx, sy) -> QtGui.QPolygonF:
    return QtGui.QPolygonF([_pt(a, b) for a, b in zip(sx, sy)])


class Environment:
    name = ""
    light = LIGHT_STUDIO
    shadow = True
    light_col = (1.0, 0.97, 0.92)       # GPU-belysning: lysfarge, himmel-/gulvtone for omgivelseslys og kantlys
    sky = (0.55, 0.62, 0.78)
    ground = (0.16, 0.18, 0.24)
    rim = (0.40, 0.60, 1.00)

    def __init__(self) -> None:
        self._bg_key = None
        self._bg = None

    def _gradient_bg(self, p, w: int, h: int, stops) -> None:
        if (w, h) != self._bg_key:
            pm = QtGui.QPixmap(w, h)
            q = QtGui.QPainter(pm)
            g = QtGui.QLinearGradient(0, 0, 0, h)
            for pos, col in stops:
                g.setColorAt(pos, QtGui.QColor(col))
            q.fillRect(0, 0, w, h, g)
            q.end()
            self._bg, self._bg_key = pm, (w, h)
        p.drawPixmap(0, 0, self._bg)

    def draw(self, scene, p, f, right, up, R) -> None:  # pragma: no cover - overstyres
        raise NotImplementedError


class Studio(Environment):
    name = "Studio"

    def __init__(self) -> None:
        super().__init__()
        self._cam_key = None
        self._lines: list = []

    def draw(self, scene, p, f, right, up, R) -> None:
        w, h = scene.width(), scene.height()
        self._gradient_bg(p, w, h, [(0.0, "#04060d"), (0.65, "#0b1222"), (1.0, "#13213b")])
        key = (scene.azimuth, scene.elevation, scene.zoom, w, h, scene.ground_z, scene.scale)
        if key != self._cam_key:
            s, z = scene.scale, scene.ground_z
            lines = []
            for i in range(-4, 5):
                for a, b in (((i * 15.0 * s, -60.0 * s, z), (i * 15.0 * s, 60.0 * s, z)),
                             ((-60.0 * s, i * 15.0 * s, z), (60.0 * s, i * 15.0 * s, z))):
                    (x0, y0), (x1, y1) = (scene._proj(np.array(q), right, up) for q in (a, b))
                    lines.append(QtCore.QLineF(float(x0), float(y0), float(x1), float(y1)))
            self._lines, self._cam_key = lines, key
        p.setPen(QtGui.QPen(QtGui.QColor(60, 110, 170, 70), 1))
        p.drawLines(self._lines)
        scene.draw_shadow(p, R, right, up)


class Space(Environment):
    name = "Verdensrom"
    light = SUN_DIR
    shadow = False
    light_col = (1.15, 1.05, 0.9)
    sky = (0.12, 0.16, 0.30)
    ground = (0.10, 0.30, 0.70)         # lys fra planeten under
    rim = (0.45, 0.75, 1.00)

    PLANET_DIR = np.array([-0.25, 0.35, -0.9]) / np.linalg.norm([-0.25, 0.35, -0.9])
    MOON_DIR = np.array([0.55, 0.75, 0.35]) / np.linalg.norm([0.55, 0.75, 0.35])

    def __init__(self) -> None:
        super().__init__()
        rng = np.random.default_rng(11)
        v = rng.normal(size=(900, 3))
        self.stars = v / np.linalg.norm(v, axis=1)[:, None]
        self.bright = rng.random(900)

    @staticmethod
    def _map(d, f, right, up, k, cx, cy):
        """Retning -> skjerm (asimutal likeavstandsavbildning rundt blikkretningen). Returnerer (x, y, vinkel fra f)."""
        c = np.clip(d @ f, -1.0, 1.0)
        th = np.arccos(c)
        s = np.sqrt(np.maximum(1e-12, 1 - c * c))
        scale = k * th / s
        return cx + scale * (d @ right), cy - scale * (d @ up), th

    def draw(self, scene, p, f, right, up, R) -> None:
        w, h = scene.width(), scene.height()
        self._gradient_bg(p, w, h, [(0.0, "#010207"), (0.7, "#050a18"), (1.0, "#0a1630")])
        cx, cy, k = w / 2, h / 2, 0.75 * max(w, h)
        # Stjerner: faste retninger, så de glir forbi når kameraet roteres
        x, y, th = self._map(self.stars, f, right, up, k, cx, cy)
        ok = th < 1.45
        for lo, hi, a, wd in ((0.0, 0.7, 90, 1.0), (0.7, 0.93, 170, 1.4), (0.93, 1.01, 255, 2.2)):
            sel = ok & (self.bright >= lo) & (self.bright < hi)
            if sel.any():
                p.setPen(QtGui.QPen(QtGui.QColor(200, 220, 255, a), wd, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.drawPoints(_poly(x[sel], y[sel]))

        sx, sy, sth = (float(v[0]) for v in self._map(SUN_DIR[None], f, right, up, k, cx, cy))
        # Planet med atmosfære, lysere mot solen
        px, py, pth = (float(v[0]) for v in self._map(self.PLANET_DIR[None], f, right, up, k, cx, cy))
        ang = 0.85
        r = k * ang
        if pth - ang < 1.5:
            to_sun = np.array([sx - px, sy - py])
            n = np.linalg.norm(to_sun)
            u = to_sun / n if n > 1 else np.array([0.0, -1.0])
            focal = QtCore.QPointF(px + u[0] * 0.5 * r, py + u[1] * 0.5 * r)
            atm = QtGui.QRadialGradient(_pt(px, py), r * 1.07)
            atm.setColorAt(0.0, QtGui.QColor(0, 0, 0, 0))
            atm.setColorAt(0.90, QtGui.QColor(0, 0, 0, 0))
            atm.setColorAt(0.965, QtGui.QColor(110, 190, 255, 150))
            atm.setColorAt(1.0, QtGui.QColor(110, 190, 255, 0))
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(atm)
            p.drawEllipse(_pt(px, py), r * 1.07, r * 1.07)
            g = QtGui.QRadialGradient(_pt(px, py), r, focal)
            g.setColorAt(0.0, QtGui.QColor("#7fc4ff"))
            g.setColorAt(0.35, QtGui.QColor("#2f74d6"))
            g.setColorAt(0.8, QtGui.QColor("#0a2a6e"))
            g.setColorAt(1.0, QtGui.QColor("#020a22"))
            p.setBrush(g)
            p.drawEllipse(_pt(px, py), r, r)
        # Måne
        mx, my, mth = (float(v[0]) for v in self._map(self.MOON_DIR[None], f, right, up, k, cx, cy))
        if mth < 1.5:
            mr = k * 0.075
            g = QtGui.QRadialGradient(_pt(mx, my), mr, _pt(mx + (sx - mx) * 0.02, my + (sy - my) * 0.02))
            g.setColorAt(0.0, QtGui.QColor("#e8e8ec"))
            g.setColorAt(1.0, QtGui.QColor("#4b4d57"))
            p.setBrush(g)
            p.drawEllipse(_pt(mx, my), mr, mr)
        # Sol med glød
        if sth < 1.5:
            for rad, col in ((260, QtGui.QColor(255, 210, 130, 70)), (90, QtGui.QColor(255, 240, 200, 140))):
                g = QtGui.QRadialGradient(_pt(sx, sy), rad)
                g.setColorAt(0.0, col)
                g.setColorAt(1.0, QtGui.QColor(255, 220, 150, 0))
                p.setBrush(g)
                p.drawEllipse(_pt(sx, sy), rad, rad)
            p.setBrush(QtGui.QColor(255, 255, 245))
            p.drawEllipse(_pt(sx, sy), 9, 9)


class NeonRoom(Environment):
    name = "Neon-rom"
    light_col = (0.85, 0.95, 1.0)
    sky = (0.20, 0.35, 0.60)
    ground = (0.40, 0.12, 0.45)
    rim = (0.95, 0.30, 0.95)

    def __init__(self) -> None:
        super().__init__()
        self._cam_key = None
        self._cmds: list = []

    def _build(self, scene, f, right, up) -> list:
        s, zf = scene.scale, scene.ground_z
        H, zc = 105.0 * s, scene.ground_z + 150.0 * s
        proj = lambda pts: scene._proj(np.asarray(pts, float), right, up)
        cmds: list = []

        def quad_fill(pts, top_col, bot_col):
            sx, sy = proj(pts)
            g = QtGui.QLinearGradient(_pt(sx.mean(), sy.max()), _pt(sx.mean(), sy.min()))
            g.setColorAt(0, QtGui.QColor(bot_col))
            g.setColorAt(1, QtGui.QColor(top_col))
            cmds.append(("poly", _poly(sx, sy), QtGui.QBrush(g)))

        def lines(segs, color, width, glow=True):
            ls = []
            for a, b in segs:
                (x0, x1), (y0, y1) = proj([a, b])
                ls.append(QtCore.QLineF(float(x0), float(y0), float(x1), float(y1)))
            c = QtGui.QColor(color)
            if glow:
                g = QtGui.QColor(c)
                g.setAlpha(55)
                cmds.append(("lines", ls, QtGui.QPen(g, width * 4)))
            cmds.append(("lines", ls, QtGui.QPen(c, width)))

        walls = [((1, 0, 0), lambda u, z: (H, u, z)), ((-1, 0, 0), lambda u, z: (-H, u, z)),
                 ((0, 1, 0), lambda u, z: (u, H, z)), ((0, -1, 0), lambda u, z: (u, -H, z))]
        step = 21.0 * s
        us = np.arange(-H, H + 1e-6, step)
        for n, at in walls:
            if np.dot(n, f) <= 0:
                continue                                   # nærmeste vegger skjules (vi står inne i rommet)
            quad_fill([at(-H, zf), at(H, zf), at(H, zc), at(-H, zc)], "#0a1226", "#101c3a")
            lines([(at(u, zf), at(u, zc)) for u in us], "#1f6fb8", 1.0, glow=False)
            lines([(at(-H, z), at(H, z)) for z in np.arange(zf, zc + 1e-6, step)], "#1f6fb8", 1.0, glow=False)
            lines([(at(-H, zf + 14 * s), at(H, zf + 14 * s))], "#00e5ff", 2.0)
            lines([(at(-H, zf + 118 * s), at(H, zf + 118 * s))], "#ff3df2", 2.0)
            for u0 in (-80 * s, -20 * s, 40 * s):          # lyspaneler
                pts = [at(u0, zf + 40 * s), at(u0 + 38 * s, zf + 40 * s), at(u0 + 38 * s, zf + 100 * s), at(u0, zf + 100 * s)]
                sx, sy = proj(pts)
                cmds.append(("poly", _poly(sx, sy), QtGui.QBrush(QtGui.QColor(0, 229, 255, 34))))
                lines([(pts[i], pts[(i + 1) % 4]) for i in range(4)], "#00e5ff", 1.2)
        if f[2] < 0:                                         # gulv
            quad_fill([(-H, -H, zf), (H, -H, zf), (H, H, zf), (-H, H, zf)], "#101b36", "#080e1e")
            segs = [((u, -H, zf), (u, H, zf)) for u in us] + [((-H, u, zf), (H, u, zf)) for u in us]
            lines(segs, "#00b8d9", 1.0, glow=False)
            ring = [(44 * s * math.cos(t), 48 * s * math.sin(t), zf) for t in np.linspace(0, 2 * math.pi, 49)]
            lines([(ring[i], ring[i + 1]) for i in range(48)], "#ff3df2", 2.4)
        else:                                                # tak med lyspaneler
            quad_fill([(-H, -H, zc), (H, -H, zc), (H, H, zc), (-H, H, zc)], "#0c1530", "#0c1530")
            for a in (-60 * s, 0.0, 60 * s):
                for b in (-60 * s, 0.0, 60 * s):
                    sx, sy = proj([(a - 18 * s, b - 18 * s, zc), (a + 18 * s, b - 18 * s, zc), (a + 18 * s, b + 18 * s, zc),
                                   (a - 18 * s, b + 18 * s, zc)])
                    cmds.append(("poly", _poly(sx, sy), QtGui.QBrush(QtGui.QColor(220, 240, 255, 170))))
        return cmds

    def draw(self, scene, p, f, right, up, R) -> None:
        w, h = scene.width(), scene.height()
        self._gradient_bg(p, w, h, [(0.0, "#03050c"), (1.0, "#070d1d")])
        key = (scene.azimuth, scene.elevation, scene.zoom, w, h, scene.ground_z, scene.scale)
        if key != self._cam_key:
            self._cmds, self._cam_key = self._build(scene, f, right, up), key
        for kind, geom, style in self._cmds:
            if kind == "poly":
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(style)
                p.drawPolygon(geom)
            else:
                p.setPen(style)
                p.drawLines(geom)
        scene.draw_shadow(p, R, right, up)


ENVIRONMENTS = {e.name: e for e in (Studio(), Space(), NeonRoom())}
