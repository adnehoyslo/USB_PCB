"""Enkel 3D-visning av kortet (ren QPainter, ingen OpenGL nødvendig).

Tegner kortet som en tynn boks med noen komponent-klosser, orientert etter estimatet. Dra med musen for å rotere
kameraet, bruk musehjulet for å zoome. Piler: kortets X (rød), Y (grønn), Z (blå); tyngdekraft (grå);
fart (oransje, i verdensrammen); rotasjonsakse (lilla).

Mål og komponentplassering er en grov skisse og kan justeres i BOARD_* under.
Kroppsaksene er sensorens (BMI270) X/Y/Z. Hvis sensoren ikke ligger parallelt med kortkantene, endre AXIS_MAP.
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from .estimator import quat_to_R

BOARD_SIZE_MM = (50.0, 30.0, 1.6)    # lengde (X), bredde (Y), tykkelse (Z)
# (navn, senter [mm] relativt kortets midte, størrelse [mm], farge)
BOARD_PARTS = [
    ("USB-C", (-22.5, 0.0, 2.4), (9.0, 8.5, 3.2), "#b0b7c3"),
    ("microSD", (17.0, 0.0, 1.6), (14.0, 12.0, 1.6), "#4a4f57"),
    ("IMU", (3.0, 6.0, 1.0), (3.0, 2.5, 0.8), "#222222"),
    ("MCU", (-4.0, -3.0, 1.0), (7.0, 7.0, 1.0), "#222222"),
]
# Sensor -> kort. Identitet = sensorens akser er parallelle med kortets (X langs lengden).
AXIS_MAP = np.eye(3)


LIGHT = np.array([0.3, -0.4, 0.85]) / np.linalg.norm([0.3, -0.4, 0.85])
MAX_EXTRAPOLATION_S = 0.04     # lengste tid vi gjetter frem i tid (hvis data uteblir, fryser modellen heller)
PIPELINE_LEAD_S = 0.004        # typisk forsinkelse USB + parsing som ikke er synlig på PC-klokka


def _build_faces():
    """Alle boks-flater i kroppsrammen, bygget én gang: hjørner (F,4,3), normaler (F,3), basisfarger (F,3)."""
    corners, normals, colors = [], [], []
    boxes = [((0.0, 0.0, 0.0), BOARD_SIZE_MM, "#1f7a3a")] + [(c, s, col) for _n, c, s, col in BOARD_PARTS]
    for center, size, color in boxes:
        c = AXIS_MAP @ np.asarray(center, float)
        half = np.asarray(size, float) / 2
        qc = QtGui.QColor(color)
        for axis in range(3):
            for sign in (-1, 1):
                n = np.zeros(3)
                n[axis] = sign
                u, v = [a for a in range(3) if a != axis]
                quad = []
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    q = np.zeros(3)
                    q[axis] = sign * half[axis]
                    q[u] = su * half[u]
                    q[v] = sv * half[v]
                    quad.append(c + q)
                corners.append(quad)
                normals.append(n)
                colors.append((qc.red(), qc.green(), qc.blue()))
    return np.array(corners), np.array(normals), np.array(colors, float)


_FACE_CORNERS, _FACE_NORMALS, _FACE_COLORS = _build_faces()


def _rodrigues(omega_rad: np.ndarray) -> np.ndarray:
    """Rotasjonsmatrise for en liten rotasjonsvektor."""
    th = float(np.linalg.norm(omega_rad))
    if th < 1e-9:
        return np.eye(3)
    k = omega_rad / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


class Scene3D(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(380, 300)
        self.azimuth = math.radians(-50)
        self.elevation = math.radians(25)
        self.zoom = 4.0                      # piksler per mm
        self._drag = None
        self.R0 = np.eye(3)                  # kropp -> verden ved siste estimat
        self.omega_body = np.zeros(3)        # rad/s, brukes til å gjette frem til tegnetidspunktet
        self.t_state = time.monotonic()      # når estimatet ble til (ankomst på PC)
        self.axis_world = np.array([0.0, 0.0, 1.0])
        self.rate_dps = 0.0
        self.vel_world = np.zeros(3)
        self._cam_key = None
        self._ground = []

    # --- Tilstand inn ---
    def set_state(self, quat, axis_world, rate_dps: float, vel_world, omega_dps=None, t_rx: float | None = None) -> None:
        """t_rx: monotonic-tid da estimatet ble beregnet. Med omega_dps gjettes orienteringen frem til tegnetidspunktet,
        slik at modellen følger kortet uten merkbar etterslep selv om data kommer i rykk."""
        self.R0 = quat_to_R(np.asarray(quat, float))
        self.omega_body = np.zeros(3) if omega_dps is None else np.radians(np.asarray(omega_dps, float))
        self.t_state = time.monotonic() if t_rx is None else t_rx
        self.axis_world = np.asarray(axis_world, float)
        self.rate_dps = float(rate_dps)
        self.vel_world = np.asarray(vel_world, float)
        self.update()

    def _current_R(self) -> np.ndarray:
        dt = min(MAX_EXTRAPOLATION_S, max(0.0, time.monotonic() - self.t_state + PIPELINE_LEAD_S))
        if dt <= 0 or not self.omega_body.any():
            return self.R0
        return self.R0 @ _rodrigues(self.omega_body * dt)

    # --- Kamera ---
    def _basis(self):
        f = -np.array([math.cos(self.elevation) * math.cos(self.azimuth),
                       math.cos(self.elevation) * math.sin(self.azimuth), math.sin(self.elevation)])
        right = np.cross(f, [0, 0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        return f, right, up

    def _proj(self, pts, right, up):
        """Projiser (...,3) til skjermkoordinater (x, y)."""
        cx, cy = self.width() / 2, self.height() / 2 + 10
        return cx + self.zoom * (pts @ right), cy - self.zoom * (pts @ up)

    def _project(self, p, right, up, f):
        x, y = self._proj(np.asarray(p, float), right, up)
        return QtCore.QPointF(float(x), float(y)), float(p @ f)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self._drag = e.position()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._drag is None:
            return
        d = e.position() - self._drag
        self._drag = e.position()
        self.azimuth -= d.x() * 0.01
        self.elevation = max(math.radians(-85), min(math.radians(85), self.elevation + d.y() * 0.01))
        self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        self._drag = None

    def wheelEvent(self, e) -> None:  # noqa: N802
        self.zoom = max(1.0, min(20.0, self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1)))
        self.update()

    # --- Tegning ---
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.fillRect(self.rect(), QtGui.QColor("#161b22"))
        f, right, up = self._basis()
        R = self._current_R()
        self._draw_ground(p, right, up)

        # Alle flater på en gang: roter, kast de som vender bort, sorter bakfra og frem, skygg
        wc = _FACE_CORNERS @ R.T                       # (F,4,3)
        wn = _FACE_NORMALS @ R.T                       # (F,3)
        visible = np.nonzero(wn @ f <= 0)[0]
        depth = wc[visible].mean(axis=1) @ f
        order = visible[np.argsort(-depth)]
        sx, sy = self._proj(wc[order], right, up)      # (V,4)
        shade = 0.45 + 0.55 * np.maximum(0.0, wn[order] @ LIGHT)
        rgb = np.clip(_FACE_COLORS[order] * shade[:, None], 0, 255).astype(int)
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 120), 1))
        for k in range(len(order)):
            poly = QtGui.QPolygonF([QtCore.QPointF(sx[k, j], sy[k, j]) for j in range(4)])
            p.setBrush(QtGui.QColor(int(rgb[k, 0]), int(rgb[k, 1]), int(rgb[k, 2])))
            p.drawPolygon(poly)

        self._draw_arrows(p, right, up, f, R)
        p.setPen(QtGui.QColor("#8b949e"))
        p.drawText(10, 18, "Dra for å rotere kameraet, hjul for zoom")
        p.end()

    def _draw_ground(self, p, right, up) -> None:
        key = (self.azimuth, self.elevation, self.zoom, self.width(), self.height())
        if key != self._cam_key:                       # rutenettet avhenger bare av kameraet
            z = -22.0
            lines = []
            for i in range(-4, 5):
                for a, b in (((i * 15.0, -60.0, z), (i * 15.0, 60.0, z)), ((-60.0, i * 15.0, z), (60.0, i * 15.0, z))):
                    (x0, y0), (x1, y1) = (self._proj(np.array(q), right, up) for q in (a, b))
                    lines.append(QtCore.QLineF(float(x0), float(y0), float(x1), float(y1)))
            self._ground, self._cam_key = lines, key
        p.setPen(QtGui.QPen(QtGui.QColor("#30363d"), 1))
        p.drawLines(self._ground)

    def _arrow(self, p, start, end, color, right, up, f, width=2.0, label="") -> None:
        a, _ = self._project(start, right, up, f)
        b, _ = self._project(end, right, up, f)
        pen = QtGui.QPen(QtGui.QColor(color), width)
        p.setPen(pen)
        p.drawLine(a, b)
        d = b - a
        n = math.hypot(d.x(), d.y())
        if n > 6:
            ux, uy = d.x() / n, d.y() / n
            head = QtGui.QPolygonF([b, QtCore.QPointF(b.x() - 8 * ux + 4 * uy, b.y() - 8 * uy - 4 * ux),
                                    QtCore.QPointF(b.x() - 8 * ux - 4 * uy, b.y() - 8 * uy + 4 * ux)])
            p.setBrush(QtGui.QColor(color))
            p.drawPolygon(head)
        if label:
            p.drawText(b + QtCore.QPointF(4, -4), label)

    def _draw_arrows(self, p, right, up, f, R) -> None:
        origin = np.zeros(3)
        # Kortets egne akser (følger kortet)
        for i, (color, name) in enumerate((("#ff5c5c", "X"), ("#4cd964", "Y"), ("#5aa9ff", "Z"))):
            axis = np.zeros(3)
            axis[i] = 1.0
            self._arrow(p, origin, R @ (AXIS_MAP @ axis) * 38, color, right, up, f, 2.5, name)
        # Tyngdekraft (ned)
        self._arrow(p, np.array([0, 0, 0.0]), np.array([0, 0, -34.0]), "#8b949e", right, up, f, 1.5, "g")
        # Fart (verdensramme), 1 m/s = 60 mm
        speed = float(np.linalg.norm(self.vel_world))
        if speed > 0.02:
            self._arrow(p, origin, self.vel_world * 60.0, "#ffa657", right, up, f, 3.0, f"{speed:.2f} m/s")
        # Rotasjonsakse
        if self.rate_dps > 3.0:
            ax = self.axis_world * 45.0
            self._arrow(p, -ax, ax, "#d2a8ff", right, up, f, 2.0, f"{self.rate_dps:.0f}°/s")
