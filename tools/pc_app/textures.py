"""Prosedyrale teksturer til GPU-modellene: kortets overside (spor, pads, silkscreen) og solcellepaneler."""
from __future__ import annotations

import random

from PySide6 import QtCore, QtGui

# Spor og hull (kortkoordinater i mm, origo i kortets midte, +x mot USB-fri side, +y opp)
TRACES = [
    [(-4, -3), (-4, -9), (-10, -9.5)], [(-4, 0), (3, 0), (3, 6)], [(0, -3), (8, -3), (8, -11)], [(0, -1), (10.5, -1), (10.5, -11)],
    [(-7, -3), (-14, -3), (-14, -8)], [(-7, 0), (-14, 0), (-14, 8)], [(-2, 0.5), (-2, 11.5)], [(2, 1), (2, 6)],
    [(4, -3), (13, -3), (13, -11)], [(-4, 0.5), (-9, 6), (-9, 11.5)], [(5, 0), (5, 11.5)], [(1, 0), (17, 0)],
    [(-18, 3), (-9, 3), (-7, 1)], [(-18, -3), (-12, -3), (-7, -2)], [(-4, 3.5), (-4, 8), (-1, 11.5)], [(7, 0), (7, -6), (13, -6)],
]
HOLES = [(-23.0, 12.5), (23.0, 12.5), (-23.0, -12.5), (23.0, -12.5)]
# (navn, senter, størrelse) for silkscreen-omriss og pads
OUTLINES = [("U1", (-4.0, -3.0), (7.0, 7.0)), ("U2", (3.0, 6.0), (3.0, 2.5)), ("U3", (-14.0, 8.0), (2.0, 2.0)),
            ("U4", (-14.0, -8.0), (2.0, 2.0)), ("Y1", (-10.0, -9.5), (3.2, 1.6)), ("SW1", (-9.0, 11.5), (4.0, 3.0)),
            ("SW2", (-2.0, 11.5), (4.0, 3.0)), ("SW3", (5.0, 11.5), (4.0, 3.0)), ("D1", (8.0, -11.0), (1.6, 0.9)),
            ("D2", (10.5, -11.0), (1.6, 0.9)), ("D3", (13.0, -11.0), (1.6, 0.9))]

PX_PER_MM = 30
BOARD_W_MM, BOARD_H_MM = 50.0, 50.0


def pcb_top_texture() -> QtGui.QImage:
    """Oversiden av det ekte kortet (50 x 50 mm): mørk bluegrønn loddemaske, spor, gullkant, hull og silkscreen."""
    from . import board_layout as bl
    w = h = int(BOARD_W_MM * PX_PER_MM)
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    g = QtGui.QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QtGui.QColor(28, 66, 70))
    g.setColorAt(1, QtGui.QColor(24, 58, 64))
    p.fillRect(0, 0, w, h, g)
    rng = random.Random(5)
    p.setPen(QtCore.Qt.NoPen)
    for _ in range(3500):
        p.setBrush(QtGui.QColor(255, 255, 255, rng.randint(0, 8)) if rng.random() < 0.5 else QtGui.QColor(0, 0, 0, rng.randint(0, 12)))
        p.drawRect(rng.randrange(w), rng.randrange(h), rng.randint(2, 12), rng.randint(2, 12))
    p.translate(w / 2, h / 2)
    p.scale(PX_PER_MM, -PX_PER_MM)
    # spor (kobber under masken: litt lysere enn masken)
    p.setBrush(QtCore.Qt.NoBrush)
    for i, line in enumerate(bl.traces()):
        width = 0.22 if i % 6 else 0.45
        p.setPen(QtGui.QPen(QtGui.QColor(54, 108, 108, 255), width, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in line]))
    p.setPen(QtCore.Qt.NoPen)
    for line in bl.traces()[::3]:                                              # vias
        x, y = line[-1]
        p.setBrush(QtGui.QColor(190, 160, 70))
        p.drawEllipse(QtCore.QPointF(x, y), 0.32, 0.32)
        p.setBrush(QtGui.QColor(14, 30, 32))
        p.drawEllipse(QtCore.QPointF(x, y), 0.13, 0.13)
    # gullkant langs brettkanten
    path = QtGui.QPainterPath()
    path.addRoundedRect(QtCore.QRectF(-24.55, -24.55, 49.1, 49.1), bl.CORNER_R - 0.1, bl.CORNER_R - 0.1)
    p.setPen(QtGui.QPen(QtGui.QColor(214, 176, 62), 0.6))
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawPath(path)
    # monteringshull med gullring
    for hx, hy in bl.HOLES:
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(214, 176, 62))
        p.drawEllipse(QtCore.QPointF(hx, hy), bl.HOLE_RING_R, bl.HOLE_RING_R)
        p.setBrush(QtGui.QColor(8, 14, 16))
        p.drawEllipse(QtCore.QPointF(hx, hy), bl.HOLE_R, bl.HOLE_R)
    # silkscreen
    f = QtGui.QFont("DejaVu Sans")
    f.setPixelSize(13)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QtGui.QColor(232, 238, 236))

    def label(text, px, py, rot=0.0):
        x, y = bl.mm(px, py)
        p.save()
        p.translate(x, y)
        p.scale(0.1, -0.1)
        p.rotate(-rot)
        p.drawText(QtCore.QPointF(0, 0), text)
        p.restore()
    label("RST1", 40, 85)
    label("VCC", 187, 62, -90)
    label("3V3", 225, 62, -90)
    label("USR1", 105, 540, -90)
    label("USR2", 148, 540, -90)
    label("USR3", 190, 540, -90)
    label("ON", 30, 300, -90)
    for txt, py in (("3", 228), ("2", 262), ("1", 296)):
        label(txt, 140, py)
    p.end()
    return img


def solar_texture() -> QtGui.QImage:
    w, h = 512, 256
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    g = QtGui.QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QtGui.QColor("#1c3f86"))
    g.setColorAt(1, QtGui.QColor("#0f2a63"))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QtGui.QPen(QtGui.QColor(190, 205, 230, 190), 1.5))                # celleskille
    for i in range(1, 6):
        p.drawLine(i * w // 6, 0, i * w // 6, h)
    for j in range(1, 4):
        p.drawLine(0, j * h // 4, w, j * h // 4)
    p.setPen(QtGui.QPen(QtGui.QColor(230, 200, 110, 200), 1))                   # samleskinner
    for i in range(6):
        for k in (0.33, 0.66):
            x = int((i + k) * w / 6)
            p.drawLine(x, 0, x, h)
    p.setPen(QtGui.QPen(QtGui.QColor("#c8b068"), 6))
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawRect(0, 0, w - 1, h - 1)
    p.end()
    return img
