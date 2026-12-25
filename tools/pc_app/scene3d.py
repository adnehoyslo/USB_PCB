"""Enkel 3D-visning av kortet (ren QPainter, ingen OpenGL nødvendig).

Tegner kortet som en tynn boks med noen komponent-klosser, orientert etter estimatet. Dra med musen for å rotere
kameraet, bruk musehjulet for å zoome. Piler: kortets X (rød), Y (grønn), Z (blå); tyngdekraft (grå);
fart (oransje, i verdensrammen); rotasjonsakse (lilla).

Mål og komponentplassering er en grov skisse og kan justeres i BOARD_* under.
Kroppsaksene er sensorens (BMI270) X/Y/Z. Hvis sensoren ikke ligger parallelt med kortkantene, endre AXIS_MAP.
"""
from __future__ import annotations

import math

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


def _qcolor(hexcolor: str, shade: float) -> QtGui.QColor:
    c = QtGui.QColor(hexcolor)
    return QtGui.QColor(*(int(max(0, min(255, v * shade))) for v in (c.red(), c.green(), c.blue())))


class Scene3D(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(380, 300)
        self.azimuth = math.radians(-50)
        self.elevation = math.radians(25)
        self.zoom = 4.0                      # piksler per mm
        self._drag = None
        self.R = np.eye(3)                   # kropp -> verden
        self.axis_world = np.array([0.0, 0.0, 1.0])
        self.rate_dps = 0.0
        self.vel_world = np.zeros(3)

    # --- Tilstand inn ---
    def set_state(self, quat, axis_world, rate_dps: float, vel_world) -> None:
        self.R = quat_to_R(np.asarray(quat, float))
        self.axis_world = np.asarray(axis_world, float)
        self.rate_dps = float(rate_dps)
        self.vel_world = np.asarray(vel_world, float)
        self.update()

    # --- Kamera ---
    def _basis(self):
        f = -np.array([math.cos(self.elevation) * math.cos(self.azimuth),
                       math.cos(self.elevation) * math.sin(self.azimuth), math.sin(self.elevation)])
        right = np.cross(f, [0, 0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        return f, right, up

    def _project(self, p, right, up, f):
        cx, cy = self.width() / 2, self.height() / 2 + 10
        return QtCore.QPointF(cx + self.zoom * float(p @ right), cy - self.zoom * float(p @ up)), float(p @ f)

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

        self._draw_ground(p, right, up, f)

        # Alle boks-flater samles og sorteres bakfra og frem
        faces = []
        L, W, T = BOARD_SIZE_MM
        self._box_faces(faces, (0, 0, 0), (L, W, T), "#1f7a3a")
        for _name, center, size, color in BOARD_PARTS:
            self._box_faces(faces, center, size, color)
        faces.sort(key=lambda x: -x[0])
        light = np.array([0.3, -0.4, 0.85])
        light /= np.linalg.norm(light)
        for _depth, corners, normal, color in faces:
            if float(normal @ f) > 0:      # vender bort fra kameraet
                continue
            shade = 0.45 + 0.55 * max(0.0, float(normal @ light))
            poly = QtGui.QPolygonF([self._project(c, right, up, f)[0] for c in corners])
            p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 120), 1))
            p.setBrush(_qcolor(color, shade))
            p.drawPolygon(poly)

        self._draw_arrows(p, right, up, f)
        p.setPen(QtGui.QColor("#8b949e"))
        p.drawText(10, 18, "Dra for å rotere kameraet, hjul for zoom")
        p.end()

    def _box_faces(self, out, center, size, color) -> None:
        c = AXIS_MAP @ np.asarray(center, float)
        half = np.asarray(size, float) / 2
        for axis in range(3):
            for sign in (-1, 1):
                n_body = np.zeros(3)
                n_body[axis] = sign
                u, v = [a for a in range(3) if a != axis]
                corners = []
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    q = np.zeros(3)
                    q[axis] = sign * half[axis]
                    q[u] = su * half[u]
                    q[v] = sv * half[v]
                    corners.append(self.R @ (c + q))
                n = self.R @ n_body
                mid = np.mean(corners, axis=0)
                f = self._basis()[0]
                out.append((float(mid @ f), corners, n, color))

    def _draw_ground(self, p, right, up, f) -> None:
        z = -22.0
        p.setPen(QtGui.QPen(QtGui.QColor("#30363d"), 1))
        for i in range(-4, 5):
            a, _ = self._project(np.array([i * 15.0, -60.0, z]), right, up, f)
            b, _ = self._project(np.array([i * 15.0, 60.0, z]), right, up, f)
            p.drawLine(a, b)
            a, _ = self._project(np.array([-60.0, i * 15.0, z]), right, up, f)
            b, _ = self._project(np.array([60.0, i * 15.0, z]), right, up, f)
            p.drawLine(a, b)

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

    def _draw_arrows(self, p, right, up, f) -> None:
        origin = np.zeros(3)
        # Kortets egne akser (følger kortet)
        for i, (color, name) in enumerate((("#ff5c5c", "X"), ("#4cd964", "Y"), ("#5aa9ff", "Z"))):
            axis = np.zeros(3)
            axis[i] = 1.0
            self._arrow(p, origin, self.R @ (AXIS_MAP @ axis) * 38, color, right, up, f, 2.5, name)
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
