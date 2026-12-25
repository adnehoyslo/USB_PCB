"""3D-modeller som kan byttes mellom i visningen. Alle er bygget av fire-kantede flater (trekanter = firkant med et
gjentatt hjørne), slik at hele modellen kan roteres, sorteres og skygges i ett numpy-kall per bilde.

Kroppsakser: +X = «fremover» (nese), +Y = venstre, +Z = opp, samme som sensorens akser (se AXIS_MAP i scene3d).
Mål er i mm og er bare ment å se bra ut.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PySide6 import QtGui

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


@dataclass
class Model:
    name: str
    corners: np.ndarray          # (F,4,3)
    normals: np.ndarray          # (F,3)
    colors: np.ndarray           # (F,3) 0..255
    radius: float = 30.0         # største avstand fra origo (mm)
    top_face: int | None = None  # flate som får dekor (bare kortet)
    flame: tuple | None = None   # (dyseposisjon, retning, lengde mm, radius mm) – rakettflamme
    hull_pts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))

    @property
    def zoom_hint(self) -> float:
        return 190.0 / self.radius


class _Builder:
    def __init__(self) -> None:
        self.quads: list[np.ndarray] = []
        self.norms: list[np.ndarray] = []
        self.cols: list[tuple] = []

    def _add(self, quad, n, color) -> None:
        self.quads.append(np.asarray(quad, float))
        self.norms.append(np.asarray(n, float))
        c = QtGui.QColor(color)
        self.cols.append((c.red(), c.green(), c.blue()))

    def box(self, center, size, color, rot_z_deg: float = 0.0) -> None:
        c = np.asarray(center, float)
        half = np.asarray(size, float) / 2
        a = math.radians(rot_z_deg)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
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
                self._add(quad, Rz @ n, color)

    def _oriented(self, quad, center, color) -> None:
        quad = np.asarray(quad, float)
        n = np.zeros(3)                                   # Newells metode (tåler gjentatt hjørne)
        for i in range(4):
            a, b = quad[i], quad[(i + 1) % 4]
            n += np.cross(a, b)
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            return                                        # degenerert flate
        n /= ln
        if n @ (quad.mean(axis=0) - center) < 0:
            n = -n
        self._add(quad, n, color)

    def cylinder(self, center, axis: int, r1: float, r2: float, length: float, color, n: int = 18, caps=(True, True)) -> None:
        """Sylinder/kjegle langs en akse: radius r1 ved -length/2 og r2 ved +length/2 (r=0 gir spiss)."""
        c = np.asarray(center, float)
        u, v = [k for k in range(3) if k != axis]

        def ring(r, z):
            pts = []
            for i in range(n):
                th = 2 * math.pi * i / n
                p = np.zeros(3)
                p[axis], p[u], p[v] = z, r * math.cos(th), r * math.sin(th)
                pts.append(c + p)
            return pts
        a, b = ring(r1, -length / 2), ring(r2, length / 2)
        for i in range(n):
            j = (i + 1) % n
            self._oriented([a[i], a[j], b[j], b[i]], c, color)
        for pts, z, on in ((a, -length / 2, caps[0]), (b, length / 2, caps[1])):
            if not on:
                continue
            cc = c.copy()
            cc[axis] += z
            for i in range(n):
                j = (i + 1) % n
                self._oriented([cc, pts[i], pts[j], pts[j]], c, color)

    def sphere(self, center, r: float, color, nlat: int = 8, nlon: int = 14) -> None:
        c = np.asarray(center, float)

        def pt(la, lo):
            return c + r * np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
        for i in range(nlat):
            la0, la1 = -math.pi / 2 + math.pi * i / nlat, -math.pi / 2 + math.pi * (i + 1) / nlat
            for j in range(nlon):
                lo0, lo1 = 2 * math.pi * j / nlon, 2 * math.pi * (j + 1) / nlon
                self._oriented([pt(la0, lo0), pt(la0, lo1), pt(la1, lo1), pt(la1, lo0)], c, color)

    def finish(self, name: str, **kw) -> Model:
        corners = np.array(self.quads)
        pts = corners.reshape(-1, 3)
        radius = float(np.linalg.norm(pts, axis=1).max())
        # ekstrempunkter langs faste retninger: grunnlag for skyggen (konveks innhylling av få punkter)
        rng = np.random.default_rng(3)
        dirs = rng.normal(size=(48, 3))
        dirs /= np.linalg.norm(dirs, axis=1)[:, None]
        hull = np.unique(pts[np.argmax(pts @ dirs.T, axis=0)], axis=0)
        return Model(name, corners, np.array(self.norms), np.array(self.cols, float), radius, hull_pts=hull, **kw)


def build_board() -> Model:
    b = _Builder()
    b.box((0, 0, 0), BOARD_SIZE_MM, "#1f7a3a")                  # første boks => oversiden er flate nr. 5
    for _n, c, s, col in BOARD_PARTS:
        b.box(c, s, col)
    return b.finish("Kretskort", top_face=5)


def build_rocket() -> Model:
    b = _Builder()
    b.cylinder((0, 0, 0), 0, 8, 8, 64, "#e9edf3", 20)                      # skrog
    b.cylinder((6, 0, 0), 0, 8.25, 8.25, 6, "#d9413b", 20, (False, False))   # stripe
    b.cylinder((-14, 0, 0), 0, 8.25, 8.25, 3, "#2b3a55", 20, (False, False))
    b.cylinder((42, 0, 0), 0, 8, 0.0, 20, "#d9413b", 20)                     # nesekjegle
    b.cylinder((-37, 0, 0), 0, 4.5, 7.0, 10, "#454b57", 18)                   # dyse
    for sgn in (-1, 1):                                                        # finner
        b.box((-26, sgn * 13, 0), (14, 9, 0.9), "#2b3a55")
        b.box((-26, 0, sgn * 13), (14, 0.9, 9), "#2b3a55")
    b.sphere((18, 0, 7.4), 2.2, "#1b2a44", 5, 10)                              # vindu
    return b.finish("Rakett", flame=((-42.0, 0.0, 0.0), (-1.0, 0.0, 0.0), 46.0, 6.0))


def build_satellite() -> Model:
    b = _Builder()
    b.box((0, 0, 0), (30, 10, 10), "#c3a85a")                                # 3U-kropp
    b.box((0, 0, 5.15), (28, 8.5, 0.4), "#2a2d36")
    for sgn in (-1, 1):                                                       # solcellevinger i tre segmenter
        b.box((0, sgn * 6.2, 0), (2, 2.4, 1.2), "#8e939c")                     # hengsel
        for k in range(3):
            b.box((0, sgn * (11.5 + 13.5 * k), 0), (24, 13.0, 0.7), "#1d3f7d" if k % 2 == 0 else "#17336b")
    b.cylinder((0, 0, 11), 2, 0.9, 0.9, 12, "#e0e3ea", 8)                    # antenne
    b.cylinder((0, 0, 18), 2, 0.0, 6.5, 3.5, "#f2f4f8", 18)                  # parabol
    b.cylinder((-17, 0, 0), 0, 2.5, 3.2, 4, "#555b66", 14)                   # thruster
    b.sphere((16, 0, 0), 2.2, "#101521", 5, 10)                              # kamera/sensor
    return b.finish("Satellitt")


def build_plane() -> Model:
    b = _Builder()
    b.cylinder((0, 0, 0), 0, 4.5, 4.5, 50, "#eef1f6", 18)                    # skrog
    b.cylinder((30, 0, 0), 0, 4.5, 0.0, 10, "#d9413b", 18)                   # nese
    b.cylinder((-32, 0, 0), 0, 4.5, 1.6, 14, "#eef1f6", 18)                  # hale
    b.box((2, 0, -0.5), (14, 74, 1.1), "#cfd6e2")                             # vinger
    b.box((-30, 0, 0.5), (8, 26, 0.9), "#cfd6e2")                             # haleplan
    b.box((-30, 0, 6.5), (9, 1.0, 12), "#d9413b")                             # finne
    for sgn in (-1, 1):
        b.cylinder((6, sgn * 15, -3.5), 0, 2.4, 2.4, 11, "#8a909c", 14)       # motorer
        b.box((2, sgn * 36.5, 1.5), (5, 1.0, 5), "#d9413b")                   # winglets
    b.sphere((20, 0, 3.3), 3.0, "#1b2a44", 5, 10)                              # cockpit
    return b.finish("Fly")


def build_drone() -> Model:
    b = _Builder()
    b.box((0, 0, 0), (16, 16, 4.5), "#2a2e38")
    b.box((0, 0, 3.0), (12, 12, 1.6), "#c7ccd6")
    for ang in (45, -45):
        b.box((0, 0, 0), (56, 3.2, 1.6), "#454b57", rot_z_deg=ang)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = sx * 19.8, sy * 19.8
            b.cylinder((x, y, 1.8), 2, 2.4, 2.4, 3.5, "#1b1d24", 12)
            b.cylinder((x, y, 4.2), 2, 11, 11, 0.6, "#d9413b" if sx > 0 else "#e9edf3", 22)   # propeller (røde foran)
    b.sphere((9, 0, -1.5), 2.6, "#10131a", 5, 10)                              # kamera
    return b.finish("Drone")


MODEL_BUILDERS = {"Kretskort": build_board, "Rakett": build_rocket, "Satellitt": build_satellite,
                  "Fly": build_plane, "Drone": build_drone}
_CACHE: dict[str, Model] = {}


def get_model(name: str) -> Model:
    if name not in _CACHE:
        _CACHE[name] = MODEL_BUILDERS[name]()
    return _CACHE[name]
