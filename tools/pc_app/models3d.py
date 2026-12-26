"""3D-modeller som kan byttes mellom i visningen. Alle er bygget av fire-kantede flater (trekanter = firkant med et
gjentatt hjørne), slik at hele modellen kan roteres, sorteres og skygges i ett numpy-kall per bilde (CPU-tegning),
eller sendes rett til GPU-en (OpenGL, med glatte normaler, teksturer og blankhet).

To detaljnivåer: hi=False (få segmenter, få småting; for CPU-tegning) og hi=True (for GPU).

Kroppsakser: +X = «fremover» (nese), +Y = venstre, +Z = opp, samme som sensorens akser (se AXIS_MAP i scene3d).
Mål er i mm og er bare ment å se bra ut.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from PySide6 import QtCore, QtGui

from . import textures

BOARD_SIZE_MM = (50.0, 30.0, 1.6)    # lengde (X), bredde (Y), tykkelse (Z)
# (navn, senter [mm] relativt kortets midte, størrelse [mm], farge). Grov skisse: juster til ekte kort ved behov.
BOARD_PARTS = [
    ("USB-C", (-22.5, 0.0, 2.4), (9.0, 8.5, 3.2), "#b8c0cc"),
    ("microSD", (17.0, 0.0, 1.6), (14.0, 12.0, 1.6), "#5a606a"),
    ("IMU", (3.0, 6.0, 1.0), (3.0, 2.5, 0.8), "#1b1b1f"),
    ("MCU", (-4.0, -3.0, 1.0), (7.0, 7.0, 1.0), "#1b1b1f"),
    ("INA236 VBUS", (-14.0, 8.0, 1.0), (2.0, 2.0, 0.8), "#1b1b1f"),
    ("INA236 trimmer", (-14.0, -8.0, 1.0), (2.0, 2.0, 0.8), "#1b1b1f"),
    ("krystall", (-10.0, -9.5, 1.0), (3.2, 1.6, 0.8), "#c0c4cc"),
    ("bryter 1", (-9.0, 11.5, 1.6), (4.0, 3.0, 1.6), "#2b2d33"),
    ("bryter 2", (-2.0, 11.5, 1.6), (4.0, 3.0, 1.6), "#2b2d33"),
    ("bryter 3", (5.0, 11.5, 1.6), (4.0, 3.0, 1.6), "#2b2d33"),
    ("LED1", (8.0, -11.0, 1.0), (1.6, 0.9, 0.5), "#8a3b3b"),
    ("LED2", (10.5, -11.0, 1.0), (1.6, 0.9, 0.5), "#3b8a4a"),
    ("LED3", (13.0, -11.0, 1.0), (1.6, 0.9, 0.5), "#3b5a8a"),
] + [(f"pad{k}", (-14.0 + 2.2 * k, 14.0, 0.85), (1.2, 1.4, 0.1), "#d9b44a") for k in range(12)]
LED2_POS = (10.5, -11.0, 1.4)
TOP_Z = BOARD_SIZE_MM[2] / 2
TRACES, HOLES = textures.TRACES, textures.HOLES      # brukes av CPU-tegningens dekor


@dataclass
class Model:
    name: str
    corners: np.ndarray          # (F,4,3)
    normals: np.ndarray          # (F,3)   flate-normaler
    colors: np.ndarray           # (F,3) 0..255
    radius: float = 30.0         # største avstand fra origo (mm)
    top_face: int | None = None  # flate som får dekor i CPU-tegningen (bare kortet)
    flame: tuple | None = None   # (dyseposisjon, retning, lengde mm, radius mm) – rakettflamme
    hull_pts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    vnormals: np.ndarray | None = None   # (F,4,3) glattede hjørnenormaler (GPU)
    uv: np.ndarray | None = None         # (F,4,2) teksturkoordinater (GPU)
    spec: np.ndarray | None = None       # (F,) blankhet 0..1 (GPU)
    atlas: QtGui.QImage | None = None    # teksturatlas (GPU)
    emis: np.ndarray | None = None       # (F,) selvlysing (GPU, gir bloom)

    @property
    def zoom_hint(self) -> float:
        return 190.0 / self.radius


def _smooth_normals(corners: np.ndarray, normals: np.ndarray, cos_thr: float = 0.80) -> np.ndarray:
    """Glatte hjørnenormaler: flater som møtes i samme punkt med liten vinkel mellom seg deler normal (som «auto smooth»)."""
    F = len(corners)
    _, inv = np.unique(np.round(corners.reshape(-1, 3), 3), axis=0, return_inverse=True)
    inv = inv.reshape(F, 4)
    area = np.zeros(F)
    for i in range(4):
        area += np.linalg.norm(np.cross(corners[:, i], corners[:, (i + 1) % 4]), axis=1)
    area = np.maximum(area, 1e-6)
    by_vertex = defaultdict(list)
    for fi in range(F):
        for vid in set(inv[fi].tolist()):
            by_vertex[vid].append(fi)
    out = np.zeros((F, 4, 3))
    for fi in range(F):
        for c in range(4):
            acc = np.zeros(3)
            for gi in by_vertex[int(inv[fi, c])]:
                if normals[gi] @ normals[fi] > cos_thr:
                    acc += normals[gi] * area[gi]
            n = np.linalg.norm(acc)
            out[fi, c] = acc / n if n > 1e-9 else normals[fi]
    return out


class _Builder:
    def __init__(self, hi: bool) -> None:
        self.hi = hi
        self.seg = 40 if hi else 16
        self.quads: list[np.ndarray] = []
        self.norms: list[np.ndarray] = []
        self.cols: list[tuple] = []
        self.specs: list[float] = []
        self.texes: list[str | None] = []
        self.emiss: list[float] = []
        self.cur_emis = 0.0
        self.textures: dict[str, QtGui.QImage] = {}

    def _add(self, quad, n, color, spec=0.25, tex=None) -> None:
        self.quads.append(np.asarray(quad, float))
        self.norms.append(np.asarray(n, float))
        c = QtGui.QColor(color)
        self.cols.append((c.red(), c.green(), c.blue()))
        self.specs.append(spec)
        self.texes.append(tex)
        self.emiss.append(self.cur_emis)

    # --- primitiver ---
    def box(self, center, size, color, rot_z_deg: float = 0.0, spec: float = 0.25, top_tex: str | None = None,
            bevel: float | None = None) -> None:
        c = np.asarray(center, float)
        half = np.asarray(size, float) / 2
        a = math.radians(rot_z_deg)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        e = 0.0
        if self.hi and top_tex is None:
            e = min(0.10 * float(min(size)), 0.55) if bevel is None else bevel
            e = min(e, 0.45 * float(min(size)))
        if e < 0.03:
            for axis in range(3):
                for sign in (-1, 1):
                    n = np.zeros(3)
                    n[axis] = sign
                    u, v = [k for k in range(3) if k != axis]
                    quad = []
                    for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                        q = np.zeros(3)
                        q[axis], q[u], q[v] = sign * half[axis], su * half[u], sv * half[v]
                        quad.append(c + Rz @ q)
                    self._add(quad, Rz @ n, color, spec, top_tex if (axis == 2 and sign == 1) else None)
            return
        # fasede kanter: 6 flater, 12 kantstriper, 8 hjørnetrekanter (fanger lys som maskinerte kanter)
        def P(x, y, z):
            return c + Rz @ np.array([x, y, z])
        h = half
        for axis in range(3):
            u, v = [k for k in range(3) if k != axis]
            for sign in (-1, 1):
                quad = []
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    q = np.zeros(3)
                    q[axis], q[u], q[v] = sign * h[axis], su * (h[u] - e), sv * (h[v] - e)
                    quad.append(c + Rz @ q)
                self._oriented(quad, c, color, spec)
        for cax in range(3):
            a_, b_ = [k for k in range(3) if k != cax]
            for sa in (-1, 1):
                for sb in (-1, 1):
                    pts = []
                    for sc in (-1, 1):
                        A = np.zeros(3); B = np.zeros(3)
                        A[a_], A[b_], A[cax] = sa * h[a_], sb * (h[b_] - e), sc * (h[cax] - e)
                        B[a_], B[b_], B[cax] = sa * (h[a_] - e), sb * h[b_], sc * (h[cax] - e)
                        pts.append((A, B))
                    quad = [c + Rz @ pts[0][0], c + Rz @ pts[0][1], c + Rz @ pts[1][1], c + Rz @ pts[1][0]]
                    self._oriented(quad, c, color, spec)
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    tri = [P(sx * h[0], sy * (h[1] - e), sz * (h[2] - e)), P(sx * (h[0] - e), sy * h[1], sz * (h[2] - e)),
                           P(sx * (h[0] - e), sy * (h[1] - e), sz * h[2])]
                    self._oriented([tri[0], tri[1], tri[2], tri[2]], c, color, spec)

    def _oriented(self, quad, ref, color, spec) -> None:
        quad = np.asarray(quad, float)
        n = np.zeros(3)                                   # Newells metode (tåler gjentatt hjørne)
        for i in range(4):
            n += np.cross(quad[i], quad[(i + 1) % 4])
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            return                                        # degenerert flate
        n /= ln
        if n @ (quad.mean(axis=0) - ref) < 0:
            n = -n
            quad = quad[::-1]
        self._add(quad, n, color, spec)

    def cylinder(self, center, axis: int, r1: float, r2: float, length: float, color, n: int | None = None, caps=(True, True),
                 spec: float = 0.25) -> None:
        self.lathe(center, axis, [(-length / 2, r1), (length / 2, r2)], color, n, spec, caps)

    def lathe(self, center, axis: int, profile, color, n: int | None = None, spec: float = 0.25, caps=(True, True)) -> None:
        """Dreieflate rundt en akse: profile = [(posisjon langs aksen, radius), …] relativt til center."""
        n = n or self.seg
        c = np.asarray(center, float)
        u, v = [k for k in range(3) if k != axis]

        def ring(t, r):
            pts = []
            for i in range(n):
                th = 2 * math.pi * i / n
                p = np.zeros(3)
                p[axis], p[u], p[v] = t, r * math.cos(th), r * math.sin(th)
                pts.append(c + p)
            return pts
        rings = [ring(t, r) for t, r in profile]
        for k in range(len(profile) - 1):
            mid = c.copy()
            mid[axis] += 0.5 * (profile[k][0] + profile[k + 1][0])
            for i in range(n):
                j = (i + 1) % n
                self._oriented([rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]], mid, color, spec)
        for idx, on, out in ((0, caps[0], -1), (len(profile) - 1, caps[1], 1)):
            if not on or profile[idx][1] <= 1e-6:
                continue
            cc = c.copy()
            cc[axis] += profile[idx][0]
            ref = cc.copy()
            ref[axis] -= out * 1.0
            for i in range(n):
                j = (i + 1) % n
                self._oriented([cc, rings[idx][i], rings[idx][j], rings[idx][j]], ref, color, spec)

    def sphere(self, center, r, color, nlat: int | None = None, nlon: int | None = None, spec: float = 0.4) -> None:
        nlat = nlat or (12 if self.hi else 6)
        nlon = nlon or (24 if self.hi else 10)
        rx, ry, rz = (r, r, r) if np.isscalar(r) else r
        c = np.asarray(center, float)

        def pt(la, lo):
            return c + np.array([rx * math.cos(la) * math.cos(lo), ry * math.cos(la) * math.sin(lo), rz * math.sin(la)])
        for i in range(nlat):
            la0, la1 = -math.pi / 2 + math.pi * i / nlat, -math.pi / 2 + math.pi * (i + 1) / nlat
            for j in range(nlon):
                lo0, lo1 = 2 * math.pi * j / nlon, 2 * math.pi * (j + 1) / nlon
                self._oriented([pt(la0, lo0), pt(la0, lo1), pt(la1, lo1), pt(la1, lo0)], c, color, spec)

    def prism(self, poly, axis: int, offset: float, thickness: float, color, spec: float = 0.3, origin=(0, 0, 0)) -> None:
        """Konveks polygon (i planet vinkelrett på aksen) trukket ut langs aksen. poly = [(u, v), …]."""
        u, v = [k for k in range(3) if k != axis]
        o = np.asarray(origin, float)

        def at(pu, pv, z):
            p = o.copy()
            p[axis], p[u], p[v] = o[axis] + z, o[u] + pu, o[v] + pv
            return p
        h = thickness / 2
        top = [at(pu, pv, offset + h) for pu, pv in poly]
        bot = [at(pu, pv, offset - h) for pu, pv in poly]
        cen_u, cen_v = np.mean([q[0] for q in poly]), np.mean([q[1] for q in poly])
        mid = at(cen_u, cen_v, offset)
        for i in range(len(poly)):
            j = (i + 1) % len(poly)
            self._oriented([bot[i], bot[j], top[j], top[i]], mid, color, spec)
        for pts, z, sgn in ((top, offset + h, 1), (bot, offset - h, -1)):
            cc = at(cen_u, cen_v, z)
            ref = at(cen_u, cen_v, offset)
            for i in range(len(poly)):
                j = (i + 1) % len(poly)
                self._oriented([cc, pts[i], pts[j], pts[j]], ref, color, spec)

    def finish(self, name: str, **kw) -> Model:
        corners = np.array(self.quads)
        normals = np.array(self.norms)
        pts = corners.reshape(-1, 3)
        radius = float(np.linalg.norm(pts, axis=1).max())
        # ekstrempunkter langs faste retninger: grunnlag for skyggen (konveks innhylling av få punkter)
        rng = np.random.default_rng(3)
        dirs = rng.normal(size=(48, 3))
        dirs /= np.linalg.norm(dirs, axis=1)[:, None]
        hull = np.unique(pts[np.argmax(pts @ dirs.T, axis=0)], axis=0)
        model = Model(name, corners, normals, np.array(self.cols, float), radius, hull_pts=hull, **kw)
        if self.hi:
            model.vnormals = _smooth_normals(corners, normals)
            model.spec = np.array(self.specs)
            model.emis = np.array(self.emiss)
            model.uv, model.atlas = self._build_atlas()
        return model

    def _build_atlas(self):
        """Teksturatlas: hvit stripe øverst (for ikke-teksturerte flater), så hver tekstur stablet under."""
        white = 8
        names = list(self.textures)
        width = 1024
        scaled = {n: self.textures[n].scaled(width, int(self.textures[n].height() * width / self.textures[n].width()),
                                             QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation) for n in names}
        total = white + sum(im.height() for im in scaled.values())
        atlas = QtGui.QImage(width, total, QtGui.QImage.Format_RGB32)
        atlas.fill(QtGui.QColor("white"))
        p = QtGui.QPainter(atlas)
        y = white
        rects = {}
        for n in names:
            p.drawImage(0, y, scaled[n])
            rects[n] = (y, y + scaled[n].height())
            y += scaled[n].height()
        p.end()
        uv = np.zeros((len(self.quads), 4, 2))
        uv[:] = (0.5 / width * 4, (white * 0.5) / total)                  # midt i den hvite stripen
        for fi, tex in enumerate(self.texes):
            if tex is None:
                continue
            y0, y1 = rects[tex]
            # bilde-rad 0 = øverst i atlaset; v regnes fra toppen (vi laster opp uten vertikal speiling)
            vt, vb = y0 / total, y1 / total
            # hjørner (-1,-1),(1,-1),(1,1),(-1,1) i (u,v) = (x,y): v øker mot +y, som er OPP i bildet
            uv[fi] = [(0, vb), (1, vb), (1, vt), (0, vt)]
        return uv, atlas


# ---------------------------------------------------------------------------------------------------------------------
def build_board(hi: bool = False) -> Model:
    b = _Builder(hi)
    if hi:
        b.textures["pcb"] = textures.pcb_top_texture()
    b.box((0, 0, 0), BOARD_SIZE_MM, "#1f7a3a", spec=0.38, top_tex="pcb" if hi else None, bevel=0.0)   # første boks => oversiden er flate nr. 5
    for name, c, s, col in BOARD_PARTS:
        spec = 0.9 if col in ("#b8c0cc", "#c0c4cc", "#d9b44a") else (0.5 if col == "#5a606a" else 0.35)
        b.box(c, s, col, spec=spec)
    if hi:
        b.box((-26.95, 0, 2.4), (0.15, 6.8, 1.4), "#0b0b0d", spec=0.1)               # USB-C-åpning
        b.box((23.95, 0, 1.6), (0.15, 10.5, 1.0), "#0b0b0d", spec=0.1)               # microSD-spor
        b.box((17.0, 0, 2.5), (12.5, 10.5, 0.25), "#9aa1ac", spec=0.9)                # SD-skjold
        for x in (-9.0, -2.0, 5.0):                                                   # trykknapper
            b.cylinder((x, 11.5, 2.9), 2, 1.0, 1.0, 1.0, "#8d939e", 16, spec=0.6)
        rng = random.Random(4)                                                        # 0402-komponenter
        keep = [(c, s) for _n, c, s, _col in BOARD_PARTS[:10]]
        placed = 0
        while placed < 46:
            x, y = rng.uniform(-22, 9.5), rng.uniform(-13, 10)
            if any(abs(x - c[0]) < s[0] / 2 + 1.2 and abs(y - c[1]) < s[1] / 2 + 1.2 for c, s in keep):
                continue
            rot = rng.choice((0, 90))
            col = rng.choice(("#2b2420", "#8b7355", "#2b2420", "#c9c2b0"))
            b.box((x, y, 0.95), (1.0, 0.5, 0.3), col, rot_z_deg=rot, spec=0.3)
            placed += 1
        b.cylinder((-17.0, -3.0, 1.9), 2, 1.5, 1.5, 2.2, "#25282f", 20, spec=0.5)        # elektrolytt
        b.cylinder((-17.0, -3.0, 3.0), 2, 1.5, 1.5, 0.1, "#c9ccd2", 20, spec=0.8)
    return b.finish("Kretskort", top_face=5)


def build_rocket(hi: bool = False) -> Model:
    b = _Builder(hi)
    R = 8.0
    body = [(-30, R), (28, R)]
    ogive = []                                                                    # tangent-ogive nese
    L, steps = 30.0, (14 if hi else 6)
    rho = (R * R + L * L) / (2 * R)
    for i in range(steps + 1):
        x = L * i / steps
        ogive.append((28 + x, max(0.0, math.sqrt(rho * rho - (L - x) ** 2) + R - rho)))
    b.lathe((0, 0, 0), 0, body, "#eef1f6", spec=0.55, caps=(False, False))
    b.lathe((0, 0, 0), 0, ogive, "#b5453a", spec=0.6)
    for x0, x1, col in ((-12, -9, "#b5453a"), (3, 7, "#2c3646"), (14, 15.5, "#2c3646")):   # bånd
        b.lathe((0, 0, 0), 0, [(x0, R + 0.2), (x1, R + 0.2)], col, spec=0.6, caps=(False, False))
    b.lathe((0, 0, 0), 0, [(-30, 5.2), (-33, 5.0), (-37, 5.8), (-42, 7.2)], "#3d4350", spec=0.8, caps=(False, False))   # dysekjegle
    b.lathe((0, 0, 0), 0, [(-42, 7.2), (-41.5, 6.8), (-34, 4.6)], "#15171c", spec=0.3, caps=(False, False))              # innside
    b.cylinder((-30.5, 0, 0), 0, 8.4, 8.4, 2.0, "#2c3646", caps=(True, True), spec=0.5)
    fin = [(-4, 0), (6, 0), (6, 3), (3, 12), (-4, 14), (-6, 12), (-6, 3)] if hi else [(-6, 0), (6, 0), (0, 14)]
    for sgn in (-1, 1):
        # finne i XY-planet (±Y) og i XZ-planet (±Z)
        b.prism([(x - 22, sgn * (y + 7.6)) for x, y in fin], 2, 0, 0.9, "#2c3646", 0.5)
        pts = [(x - 22, sgn * (y + 7.6)) for x, y in fin]
        b.prism(pts, 1, 0, 0.9, "#2c3646", 0.5)          # u=x, v=z-retning
    b.sphere((18, 0, 7.4), (2.4, 2.4, 1.0), "#1b2a44", spec=0.9)                    # vindu
    if hi:
        for k, x in enumerate((-26, -20, -14, -2, 10, 21)):                          # kraftige skjøter/ringer
            b.lathe((0, 0, 0), 0, [(x - 0.5, R + 0.45), (x + 0.5, R + 0.45)], "#8d939e", 40, 0.7, caps=(False, False))
        for k in range(18):                                                          # sjakkbrett-bånd (svart/hvitt)
            if k % 2 == 0:
                a0 = 2 * math.pi * k / 18
                a1 = 2 * math.pi * (k + 1) / 18
                for x0 in (-24.5, -22.5):
                    q = [(x0, (R + 0.12) * math.cos(a), (R + 0.12) * math.sin(a)) for a in (a0, a1)]
                    quad = [q[0], q[1], (x0 + 2.0, q[1][1], q[1][2]), (x0 + 2.0, q[0][1], q[0][2])]
                    b._oriented(quad, np.zeros(3), "#15171c", 0.3)
        b.cylinder((32, 0, 0), 0, 0.45, 0.45, 20, "#aeb4be", 10, spec=0.8)           # rømningstårn
        b.lathe((42.5, 0, 0), 0, [(0.0, 0.55), (3.5, 0.0)], "#b5453a", 14, 0.6)
        b.lathe((28, 0, 0), 0, [(0.0, 1.6), (2.0, 1.6)], "#aeb4be", 14, 0.7, caps=(False, False))
        for k in range(4):                                                           # vernier-dyser
            a = math.radians(45 + 90 * k)
            b.lathe((-36.5, 8.2 * math.cos(a), 8.2 * math.sin(a)), 0, [(0, 1.2), (-2.2, 1.6), (-3.4, 2.2)], "#3d4350", 12, 0.8, caps=(False, False))
        b.cur_emis = 1.0
        b.lathe((0, 0, 0), 0, [(-39.5, 5.4), (-40.5, 5.0)], "#ff8a3c", 24, 0.2, caps=(True, False))   # glødende dyse
        b.cur_emis = 0.0
        for x in (-8, 14):                                                         # rail buttons
            b.cylinder((x, 0, 9.0), 2, 1.0, 1.0, 1.6, "#9aa1ac", 12, spec=0.8)
        b.cylinder((22, 0, 8.4), 2, 0.9, 0.9, 1.0, "#15171c", 12)
    return b.finish("Rakett", flame=((-42.0, 0.0, 0.0), (-1.0, 0.0, 0.0), 46.0, 6.0))


def build_satellite(hi: bool = False) -> Model:
    b = _Builder(hi)
    if hi:
        b.textures["solar"] = textures.solar_texture()
    b.box((0, 0, 0), (30, 10, 10), "#c9a84c", spec=0.75)                              # 3U-kropp med gullfolie
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.box((0, sx * 5.0, sy * 5.0), (30.4, 0.9, 0.9), "#aeb4be", spec=0.9)       # aluminiumsskinner
    b.box((-15.2, 0, 0), (0.6, 10.2, 10.2), "#8d939e", spec=0.8)
    b.box((15.2, 0, 0), (0.6, 10.2, 10.2), "#8d939e", spec=0.8)
    b.box((0, 0, 5.15), (27, 8.2, 0.3), "#1c2230", spec=0.6)                           # topp-panel
    for sgn in (-1, 1):                                                               # solcellevinger
        b.cylinder((0, sgn * 5.6, 0), 0, 0.9, 0.9, 20, "#8e939c", spec=0.9)
        for k in range(3):
            b.box((0, sgn * (11.5 + 13.2 * k), 0), (24, 12.8, 0.7), "#ffffff" if hi else "#1d3f7d", spec=0.6, top_tex="solar" if hi else None, bevel=0.0)
            if not hi and k % 2:
                pass
    b.cylinder((0, 0, 11), 2, 0.9, 0.9, 12, "#e0e3ea", spec=0.8)                       # antenne
    b.lathe((0, 0, 17.5), 2, [(-0.6, 0.0), (-0.3, 2.5), (0.5, 5.0), (1.5, 6.5)], "#f2f4f8", spec=0.8, caps=(False, False))
    b.lathe((0, 0, 17.5), 2, [(1.5, 6.5), (1.0, 6.2), (0.2, 4.8), (-0.4, 2.4), (-0.6, 0.0)], "#c7cbd3", spec=0.5, caps=(False, False))
    b.lathe((-17.5, 0, 0), 0, [(0.0, 2.0), (1.6, 3.4), (3.4, 4.2)], "#555b66", spec=0.8)                        # thruster
    b.sphere((16, 0, 0), 2.2, "#101521", spec=0.9)                                    # kamera
    if hi:
        b.cylinder((15.7, 0, 0), 0, 2.8, 2.8, 0.8, "#2a2d36", 24, spec=0.7)
        for k in range(2):
            b.cylinder((-6 + 12 * k, 3.5, 5.7), 2, 0.5, 0.5, 8, "#c7cbd3", 8, spec=0.8)      # pisk-antenner
        b.box((8, -2, 5.4), (3, 2, 0.4), "#20242f", spec=0.8)                          # solsensor
    return b.finish("Satellitt")


def build_plane(hi: bool = False) -> Model:
    b = _Builder(hi)
    prof = [(-34, 0.8), (-30, 1.8), (-20, 3.6), (-8, 4.5), (14, 4.5), (24, 3.9), (31, 2.4), (35.5, 0.0)]
    b.lathe((0, 0, 0), 0, prof, "#eef1f6", spec=0.65, caps=(False, False))
    b.lathe((0, 0, 0), 0, [(24, 3.92), (31, 2.42), (35.5, 0.0)], "#b5453a", spec=0.65, caps=(False, False))
    for x0, x1 in ((-2, 1),):
        b.lathe((0, 0, 0), 0, [(x0, 4.55), (x1, 4.55)], "#2c3646", spec=0.6, caps=(False, False))
    wing = [(-5, 0), (9, 0), (5, 37), (1.5, 37)]
    for s in (-1, 1):
        b.prism([(x, s * y) for x, y in wing], 2, -0.5, 1.0, "#cfd6e2", 0.7)
        b.prism([(x - 31, s * y * 0.36) for x, y in [(-3, 0), (8, 0), (4, 13), (0.5, 13)]], 2, 0.4, 0.8, "#cfd6e2", 0.7)
        b.prism([(3 + dx, 37.0 * s + s * dy) for dx, dy in [(0, 0), (4, 0), (1, 1.0), (0, 1.0)]], 2, 0, 0.6, "#b5453a", 0.6)
        b.lathe((6, s * 14, -3.6), 0, [(-6, 1.2), (-4, 2.4), (3, 2.4), (5, 1.7)], "#8a909c", n=(24 if hi else 12), spec=0.8)
        b.lathe((6, s * 14, -3.6), 0, [(5, 1.7), (5.3, 1.1)], "#15171c", n=(24 if hi else 12), spec=0.3, caps=(False, True))
    b.prism([(-34 + x, z) for x, z in [(0, 0), (9, 0), (5, 13), (1, 13)]], 1, 0, 1.0, "#b5453a", 0.6, origin=(0, 0, 3.0))
    b.sphere((19, 0, 3.4), (5.0, 2.4, 2.0), "#1b2a44", spec=0.95)                      # cockpit
    if hi:
        for x in (-12, 4, 22):
            b.cylinder((x, 0, -4.4), 2, 0.55, 0.55, 2.0, "#8a909c", 10, spec=0.8)
        b.sphere((30, 0, 0.6), 0.9, "#ffe9a8", spec=0.9)
    return b.finish("Fly")


def build_drone(hi: bool = False) -> Model:
    b = _Builder(hi)
    b.box((0, 0, 0), (16, 16, 4.5), "#2a2e38", spec=0.5)
    b.sphere((0, 0, 2.2), (7.5, 7.5, 3.0), "#c7ccd6", spec=0.8)
    for ang in (45, -45):
        b.box((0, 0, 0), (56, 3.2, 1.6), "#454b57", rot_z_deg=ang, spec=0.5)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = sx * 19.8, sy * 19.8
            b.cylinder((x, y, 1.8), 2, 2.6, 2.6, 3.8, "#1b1d24", 20, spec=0.7)
            b.cylinder((x, y, 4.0), 2, 0.7, 0.7, 1.2, "#9aa1ac", 12, spec=0.9)
            col = "#b5453a" if sx > 0 else "#e9edf3"
            for rot in (0, 90):                                                    # to-blads propell
                a = math.radians(rot + 25)
                R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
                blade = [R @ np.array(pt) for pt in ((0, -1.0), (11.5, -1.6), (11.5, 1.3), (0, 1.0), (-11.5, 1.6), (-11.5, -1.3))]
                b.prism([(float(q[0]), float(q[1])) for q in blade], 2, 4.7, 0.35, col, 0.4, origin=(x, y, 0))
    b.sphere((9, 0, -1.5), 2.6, "#10131a", spec=0.9)                                # kamera
    if hi:
        for sx in (-1, 1):
            b.box((sx * 5, 6.5, -2.8), (1.0, 1.0, 2.2), "#1b1d24", spec=0.3)
            b.box((sx * 5, -6.5, -2.8), (1.0, 1.0, 2.2), "#1b1d24", spec=0.3)
        b.sphere((19.8, 19.8, -0.2), 0.8, "#4cff7d", spec=0.9)
        b.sphere((19.8, -19.8, -0.2), 0.8, "#ff4c4c", spec=0.9)
        b.cylinder((9.8, 0, -1.5), 0, 2.0, 2.0, 0.6, "#2a2d36", 20, spec=0.8)
    return b.finish("Drone")


MODEL_BUILDERS = {"Kretskort": build_board, "Rakett": build_rocket, "Satellitt": build_satellite,
                  "Fly": build_plane, "Drone": build_drone}
_CACHE: dict[tuple, Model] = {}


def get_model(name: str, hi: bool = False) -> Model:
    key = (name, hi)
    if key not in _CACHE:
        _CACHE[key] = MODEL_BUILDERS[name](hi)
    return _CACHE[key]


def _tower(b: _Builder, x: float, y: float, h: float, w: float, col="#c8452e") -> None:
    """Gitter-tårn: fire ben, tverrbånd i hver etasje og servicebrygger."""
    t = 0.035 * w
    levels = int(h / (0.9 * w)) + 1
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.box((x + sx * w / 2, y + sy * w / 2, h / 2), (t, t, h), col, spec=0.35)
    for i in range(levels + 1):
        z = i * h / levels
        for sx in (-1, 1):
            b.box((x + sx * w / 2, y, z), (t * 0.7, w, t * 0.7), col, spec=0.35)
            b.box((x, y + sx * w / 2, z), (w, t * 0.7, t * 0.7), col, spec=0.35)
        if i < levels:                                                   # kryss (to korte skråstag per side, approks.)
            zc = z + h / levels / 2
            for sx in (-1, 1):
                b.box((x + sx * w / 2, y, zc), (t * 0.5, w * 0.98, t * 0.5), col, spec=0.35)
                b.box((x, y + sx * w / 2, zc), (w * 0.98, t * 0.5, t * 0.5), col, spec=0.35)
    for z in (0.35 * h, 0.7 * h, h):                                      # brygger
        b.box((x, y, z), (w * 1.35, w * 1.35, t * 1.2), "#4b5058", spec=0.4)
    b.box((x, y - w * 0.7, 0.7 * h + 0.06 * w), (w * 0.9, t * 0.6, 0.12 * w), "#e8ecf2", spec=0.3)


def _lamp_pole(b: _Builder, x: float, y: float, h: float) -> None:
    b.cylinder((x, y, h / 2), 2, 0.012, 0.016, h, "#7a8089", 8, spec=0.6)
    b.box((x, y, h), (0.12, 0.05, 0.03), "#30343a", spec=0.4)
    b.cur_emis = 1.0
    b.box((x, y, h - 0.02), (0.10, 0.04, 0.012), "#fff1c8", spec=0.2)
    b.cur_emis = 0.0


def build_scenery(kind: int) -> Model | None:
    """Kulisser i enheter av modellradius (skaleres ved opptegning). kind 0 = oppskytingsrampe, 2 = måne."""
    b = _Builder(True)
    if kind == 0:
        b.box((0, 0, 0.012), (6.6, 6.6, 0.024), "#6b6f75", spec=0.15)                     # betongplate
        b.cylinder((0, 0, 0.05), 2, 1.3, 1.3, 0.1, "#3b3e44", 48, spec=0.25)                 # sentralt feste
        b.box((0, 0, 0.14), (0.5, 3.0, 0.06), "#50555c", spec=0.4)
        _tower(b, -2.6, 1.2, 3.2, 0.5)
        for (x, y) in ((2.9, 2.9), (-2.9, -2.4), (3.1, -2.8), (-0.5, 3.4)):
            _lamp_pole(b, x, y, 1.9)
        for i, (x, y) in enumerate(((4.4, 0.8), (4.4, -0.2), (4.4, -1.2))):                  # tanker
            b.cylinder((x, y, 0.38), 2, 0.34, 0.34, 0.76, "#d9dce2", 28, spec=0.7)
            b.lathe((x, y, 0.76), 2, [(0.0, 0.34), (0.12, 0.28), (0.2, 0.15), (0.24, 0.0)], "#d9dce2", 28, spec=0.7, caps=(False, False))
            b.cylinder((x, y, 0.05), 2, 0.30, 0.30, 0.10, "#50555c", 20, spec=0.4)
        b.box((-0.2, -4.6, 0.3), (2.4, 1.0, 0.6), "#bcc2cb", spec=0.35)                     # bygg
        b.box((-0.2, -4.6, 0.62), (2.5, 1.1, 0.06), "#5a606a", spec=0.3)
        b.cur_emis = 0.9
        for k in range(4):
            b.box((-1.1 + 0.6 * k, -4.07, 0.35), (0.3, 0.02, 0.2), "#ffe9a8", spec=0.1)
        b.cur_emis = 0.0
        b.cylinder((3.6, -3.7, 0.9), 2, 0.025, 0.025, 1.8, "#9aa1ac", 8, spec=0.8)          # radiomast
        b.cur_emis = 1.5
        b.sphere((3.6, -3.7, 1.82), 0.03, "#ff3030", 6, 8)
        b.cur_emis = 0.0
    elif kind == 2:
        b.sphere((-3.0, 2.0, 0.0), (0.9, 0.9, 0.9), "#d8dce4", 20, 32, spec=0.2)               # habitat-kuppel
        b.cylinder((-3.0, 2.0, 0.2), 2, 0.95, 0.95, 0.06, "#6a7078", 32, spec=0.4)
        b.box((-2.1, 2.0, 0.22), (0.8, 0.25, 0.4), "#9aa1ac", spec=0.5)
        b.cur_emis = 0.9
        b.box((-3.0, 1.1, 0.35), (0.25, 0.02, 0.2), "#bfe3ff", spec=0.1)
        b.cur_emis = 0.0
        b.cylinder((2.6, -2.0, 0.3), 2, 0.02, 0.02, 0.6, "#c7cbd3", 8, spec=0.8)
        b.lathe((2.6, -2.0, 0.62), 2, [(0.0, 0.0), (0.04, 0.25), (0.1, 0.45)], "#f2f4f8", 24, spec=0.7, caps=(False, False))
        for k in range(3):
            b.box((-1.0 + 0.9 * k, 3.3, 0.18), (0.7, 0.4, 0.015), "#1d3f7d", spec=0.9)
            b.cylinder((-1.0 + 0.9 * k, 3.3, 0.08), 2, 0.012, 0.012, 0.16, "#9aa1ac", 6, spec=0.8)
        rng = random.Random(9)
        for _ in range(26):
            ang, rr = rng.uniform(0, 6.28), rng.uniform(1.5, 6.0)
            s = rng.uniform(0.05, 0.22)
            b.sphere((rr * math.cos(ang), rr * math.sin(ang), s * 0.2), (s, s * rng.uniform(0.7, 1.1), s * 0.55), "#5f5d5a", 6, 10, spec=0.1)
    else:
        return None
    return b.finish("kulisser")


_SC_CACHE: dict[int, Model | None] = {}


def get_scenery(kind: int):
    if kind not in _SC_CACHE:
        _SC_CACHE[kind] = build_scenery(kind)
    return _SC_CACHE[kind]
