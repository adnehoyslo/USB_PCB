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

from . import board_layout as bl

BOARD_SIZE_MM = (bl.BOARD_MM, bl.BOARD_MM, bl.BOARD_T)
LED2_POS = bl.LED2_POS
TOP_Z = bl.BOARD_T / 2
TRACES, HOLES = [], bl.HOLES                       # CPU-tegningens dekor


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
        self.planar: dict[int, tuple] = {}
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
        width = 2048 if any(i.width() > 1400 for i in self.textures.values()) else 1024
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
        planar = self.planar
        uv[:] = (0.5 / width * 4, (white * 0.5) / total)                  # midt i den hvite stripen
        for fi, tex in enumerate(self.texes):
            if tex is None:
                continue
            y0, y1 = rects[tex]
            if fi in planar:
                sx_, sy_ = planar[fi]
                vt, vb = y0 / total, y1 / total
                for k in range(4):
                    x, y = self.quads[fi][k][0], self.quads[fi][k][1]
                    uv[fi, k] = (x / sx_ + 0.5, vt + (0.5 - y / sy_) * (vb - vt))
                continue
            # bilde-rad 0 = øverst i atlaset; v regnes fra toppen (vi laster opp uten vertikal speiling)
            vt, vb = y0 / total, y1 / total
            # hjørner (-1,-1),(1,-1),(1,1),(-1,1) i (u,v) = (x,y): v øker mot +y, som er OPP i bildet
            uv[fi] = [(0, vb), (1, vb), (1, vt), (0, vt)]
        return uv, atlas


# ---------------------------------------------------------------------------------------------------------------------
def _rot(c, local, deg):
    a = math.radians(deg)
    return (c[0] + local[0] * math.cos(a) - local[1] * math.sin(a), c[1] + local[0] * math.sin(a) + local[1] * math.cos(a))


def _rounded_rect(half: float, r: float, seg: int = 7):
    pts = []
    for cx, cy, a0 in ((half - r, half - r, 0), (-half + r, half - r, 90), (-half + r, -half + r, 180), (half - r, -half + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def build_board(hi: bool = False) -> Model:
    """Det ekte kortet (50 x 50 mm) etter skjermbilde av PCB-en; se board_layout.py."""
    b = _Builder(hi)
    T = bl.BOARD_T
    zt = T / 2                                              # oversiden
    if hi:
        b.textures["pcb"] = textures.pcb_top_texture()
        outline = _rounded_rect(bl.BOARD_MM / 2, bl.CORNER_R)
        n = len(outline)
        for i in range(n):
            j = (i + 1) % n
            q = [(*outline[i], -zt), (*outline[j], -zt), (*outline[j], zt), (*outline[i], zt)]
            b._oriented(q, np.zeros(3), "#1c4146", 0.4)
        for i in range(n):
            j = (i + 1) % n
            q = [(0, 0, zt), (*outline[i], zt), (*outline[j], zt), (*outline[j], zt)]
            b._add(q, (0, 0, 1), "#ffffff", 0.45, "pcb")
            b.planar[len(b.quads) - 1] = (bl.BOARD_MM, bl.BOARD_MM)
            b._oriented([(0, 0, -zt), (*outline[i], -zt), (*outline[j], -zt), (*outline[j], -zt)], np.zeros(3), "#1c4146", 0.4)
    else:
        b.box((0, 0, 0), BOARD_SIZE_MM, "#1c4146", spec=0.4, bevel=0.0)       # første boks => oversiden er flate nr. 5
    IC, SIL, GOLD = "#17181b", "#aeb3ba", "#d4af37"

    def part(name, color, spec=0.35, dz=0.0, scale=(1, 1, 1), hmul=1.0):
        c, s, h = bl.PARTS[name]
        b.box((c[0], c[1], zt + h * hmul / 2 + dz), (s[0] * scale[0], s[1] * scale[1], h * hmul * scale[2]), color, spec=spec)
        return c, s, h

    # --- store deler ---
    c, s, h = part("usbc", SIL, 0.9)
    if hi:
        b.box((c[0] + s[0] / 2 - 0.05, c[1], zt + h / 2), (0.15, s[1] * 0.78, h * 0.4), "#0b0b0d", spec=0.1)
        b.box((c[0] + s[0] / 2 - 0.3, c[1], zt + h / 2), (0.3, s[1] * 0.70, 0.5), "#2a2c31", spec=0.3)
    c, s, h = part("sd", "#8a9099", 0.85)
    if hi:
        b.box((c[0] + s[0] / 2 - 0.05, c[1] - 0.5, zt + 0.7), (0.15, s[1] * 0.74, 0.9), "#0b0b0d", spec=0.1)
        b.box((c[0] - s[0] / 2 + 0.2, c[1] + 1.0, zt + h + 0.02), (0.6, 4.2, 0.04), GOLD, spec=0.9)
        for k in range(4):
            b.box((c[0] - s[0] / 2 + 1.7 + k * 0.9, c[1] + s[1] / 2 - 1.2, zt + h + 0.02), (0.5, 1.6, 0.04), GOLD, spec=0.9)
    c, s, h = part("dip", "#2f323a", 0.4)
    if hi:
        for k, dy in enumerate((-2.6, 0.0, 2.6)):
            b.box((c[0] - 0.4, c[1] + dy, zt + h + 0.15), (3.0, 1.7, 0.3), "#e8e8ea", spec=0.5)
            b.box((c[0] + s[0] / 2 + 0.3, c[1] + dy, zt + 0.35), (1.4, 1.4, 0.5), "#c88a2a", spec=0.8)
    c, s, h = part("header", "#1a1b1f", 0.3)
    if hi:
        b.box((c[0], c[1], zt + h + 0.02), (s[0] - 1.2, s[1] - 1.4, 0.05), "#0b0b0d", spec=0.2)
        for r in range(2):
            for k in range(5):
                b.box((c[0] + (k - 2) * 2.0, c[1] + (r - 0.5) * 2.0, zt + h - 0.6), (0.7, 0.7, 2.0), GOLD, spec=0.9)
    for name in ("btn_rst", "btn_usr"):
        c, s, h = part(name, "#9ea2a9", 0.85)
        b.cylinder((c[0], c[1], zt + h + 0.4), 2, 2.2, 2.2, 0.8, "#16171a", 28 if hi else 12, spec=0.3)
    c, s, h = part("marking", IC, 0.3)
    for name in ("tssop", "soic_a", "soic_b", "soic_c", "sot", "sq", "chip_l"):
        part(name, IC, 0.3)
    c, s, h = part("sensor", "#d7dbe6", 0.5)
    # --- MCU LQFP32 (rotert) ---
    mc, mb = bl.MCU_C, bl.MCU_BODY
    b.box((mc[0], mc[1], zt + 0.8), (mb, mb, 1.4), IC, rot_z_deg=bl.MCU_ROT, spec=0.3)
    if hi:
        for side in range(4):
            for k in range(8):
                lx, ly = mb / 2 + 0.7, (k - 3.5) * 0.8
                wx, wy = _rot(mc, (lx, ly), bl.MCU_ROT + side * 90)
                b.box((wx, wy, zt + 0.15), (1.5, 0.3, 0.2), GOLD, rot_z_deg=bl.MCU_ROT + side * 90, spec=0.85, bevel=0.0)
        px, py = _rot(mc, (-2.4, 2.4), bl.MCU_ROT)
        b.cylinder((px, py, zt + 1.52), 2, 0.35, 0.35, 0.05, "#c9ccd2", 10, spec=0.5)
    # --- lysdioder ---
    b.box((*bl.LED_R, zt + 0.35), (1.7, 1.0, 0.6), "#c0392b", spec=0.6)
    b.cur_emis = 0.5
    b.box((*bl.LED_G, zt + 0.35), (1.7, 1.0, 0.6), "#35c46b", spec=0.6)
    b.cur_emis = 0.0
    # --- passive komponenter ---
    cols = {"c": ("#d8d2c2", 0.3), "t": ("#d9902b", 0.45), "r": ("#222428", 0.3)}
    for x, y, rot, kind in bl.PASSIVES:
        col, sp = cols[kind]
        sx_, sy_ = (2.0, 1.2) if kind != "t" else (3.2, 1.6)
        hh = 0.55 if kind != "t" else 1.4
        b.box((x, y, zt + hh / 2), (sx_, sy_, hh), col, rot_z_deg=rot, spec=sp)
        if hi and kind != "t":
            for sgn in (-1, 1):
                ex, ey = _rot((x, y), (sgn * (sx_ / 2 - 0.2), 0), rot)
                b.box((ex, ey, zt + hh / 2), (0.4, sy_ + 0.05, hh + 0.03), "#b9bcc2", rot_z_deg=rot, spec=0.85, bevel=0.0)
    return b.finish("Kretskort", top_face=5)


def build_rocket(hi: bool = False) -> Model:
    """Ren, enkel sondrakett: hvit kropp, grafitt nese, to bånd, fire like finner og en dyseklokke."""
    b = _Builder(hi)
    R = 8.0
    L, steps = 32.0, (18 if hi else 7)
    rho = (R * R + L * L) / (2 * R)
    ogive = [(30 + L * i / steps, max(0.0, math.sqrt(rho * rho - (L - L * i / steps) ** 2) + R - rho)) for i in range(steps + 1)]
    b.lathe((0, 0, 0), 0, [(-30, R), (30, R)], "#e8ebef", spec=0.5, caps=(False, False))
    b.lathe((0, 0, 0), 0, ogive, "#30343c", spec=0.55)
    b.lathe((0, 0, 0), 0, [(-12, R + 0.15), (-6, R + 0.15)], "#23262c", spec=0.5, caps=(False, False))
    b.lathe((0, 0, 0), 0, [(14, R + 0.12), (15.4, R + 0.12)], "#c4452f", spec=0.5, caps=(False, False))
    b.lathe((0, 0, 0), 0, [(-30, 5.4), (-33, 5.1), (-37, 5.9), (-42, 7.3)], "#4a4f59", spec=0.85, caps=(False, False))
    b.lathe((0, 0, 0), 0, [(-42, 7.3), (-41.6, 7.0), (-34, 4.7)], "#16181c", spec=0.3, caps=(False, False))
    b.cylinder((-30.5, 0, 0), 0, R + 0.1, R + 0.1, 1.2, "#30343c", 40 if hi else 16, spec=0.5)
    fin = [(-4, 0.0), (-30, 0.0), (-30, 17.0), (-21, 17.0)]
    for sgn in (-1, 1):
        pts = [(x, sgn * (R - 0.6 + d)) for x, d in fin]
        b.prism(pts, 2, 0, 1.0, "#30343c", 0.5)
        b.prism(pts, 1, 0, 1.0, "#30343c", 0.5)
    if hi:
        b.cur_emis = 0.8
        b.lathe((0, 0, 0), 0, [(-39.5, 5.5), (-40.4, 5.1)], "#ff8a3c", 28, 0.2, caps=(True, False))
        b.cur_emis = 0.0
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
                  "Drone": build_drone}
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
