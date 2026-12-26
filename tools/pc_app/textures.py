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

PX_PER_MM = 36
BOARD_W_MM, BOARD_H_MM = 50.0, 30.0


def pcb_top_texture() -> QtGui.QImage:
    w, h = int(BOARD_W_MM * PX_PER_MM), int(BOARD_H_MM * PX_PER_MM)
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    g = QtGui.QLinearGradient(0, 0, w, h)                                     # loddemaske
    g.setColorAt(0, QtGui.QColor("#1b6b33"))
    g.setColorAt(1, QtGui.QColor("#23823d"))
    p.fillRect(0, 0, w, h, g)
    rng = random.Random(5)
    p.setPen(QtCore.Qt.NoPen)
    for _ in range(2200):                                                     # svak støy/struktur
        p.setBrush(QtGui.QColor(255, 255, 255, rng.randint(0, 9)) if rng.random() < 0.5 else QtGui.QColor(0, 0, 0, rng.randint(0, 12)))
        p.drawRect(rng.randrange(w), rng.randrange(h), rng.randint(2, 9), rng.randint(2, 9))
    p.translate(w / 2, h / 2)
    p.scale(PX_PER_MM, -PX_PER_MM)                                            # mm, y opp
    # kobberflate (jordplan) langs kantene
    p.setBrush(QtGui.QColor(60, 160, 85, 70))
    p.drawRect(QtCore.QRectF(-24.4, -14.4, 48.8, 2.2))
    p.drawRect(QtCore.QRectF(-24.4, 12.2, 48.8, 2.2))
    # spor
    pen = QtGui.QPen(QtGui.QColor(105, 205, 130, 230), 0.42, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin)
    p.setBrush(QtCore.Qt.NoBrush)
    p.setPen(pen)
    for line in TRACES:
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in line]))
    # vias
    p.setPen(QtCore.Qt.NoPen)
    for line in TRACES:
        for x, y in (line[0], line[-1]):
            p.setBrush(QtGui.QColor("#d9b44a"))
            p.drawEllipse(QtCore.QPointF(x, y), 0.45, 0.45)
            p.setBrush(QtGui.QColor("#0d3a1a"))
            p.drawEllipse(QtCore.QPointF(x, y), 0.18, 0.18)
    # pads under komponentene
    p.setBrush(QtGui.QColor("#d9b44a"))
    for name, (cx, cy), (sx, sy) in OUTLINES:
        if name == "U1":                                                      # QFN-pads rundt MCU
            for k in range(12):
                t = -3.0 + k * 0.55
                for (px, py, pw, ph) in ((t, -3.0 + 3.6, 0.28, 0.8), (t, -3.0 - 3.6, 0.28, 0.8), (cx - 3.6, cy + t, 0.8, 0.28), (cx + 3.6, cy + t, 0.8, 0.28)):
                    p.drawRect(QtCore.QRectF(cx + px - 0.14 if pw < 0.5 else px - 0.4, py - 0.4 if pw < 0.5 else py - 0.14, pw, ph))
        else:
            p.drawRect(QtCore.QRectF(cx - sx / 2 - 0.5, cy - 0.4, 0.7, 0.8))
            p.drawRect(QtCore.QRectF(cx + sx / 2 - 0.2, cy - 0.4, 0.7, 0.8))
    for k in range(12):                                                       # kontaktrad langs øvre kant
        p.drawRoundedRect(QtCore.QRectF(-14.0 + 2.2 * k - 0.6, 13.3, 1.2, 1.4), 0.25, 0.25)
        p.setBrush(QtGui.QColor("#0d3a1a"))
        p.drawEllipse(QtCore.QPointF(-14.0 + 2.2 * k, 14.0), 0.3, 0.3)
        p.setBrush(QtGui.QColor("#d9b44a"))
    # monteringshull
    for x, y in HOLES:
        p.setBrush(QtGui.QColor("#d9b44a"))
        p.drawEllipse(QtCore.QPointF(x, y), 1.9, 1.9)
        p.setBrush(QtGui.QColor("#0b0f0c"))
        p.drawEllipse(QtCore.QPointF(x, y), 1.25, 1.25)
    # silkscreen: omriss, tekst
    p.setPen(QtGui.QPen(QtGui.QColor(240, 243, 238, 230), 0.14))
    p.setBrush(QtCore.Qt.NoBrush)
    for name, (cx, cy), (sx, sy) in OUTLINES:
        p.drawRect(QtCore.QRectF(cx - sx / 2 - 0.5, cy - sy / 2 - 0.5, sx + 1.0, sy + 1.0))
    p.setBrush(QtGui.QColor(240, 243, 238, 230))
    p.drawEllipse(QtCore.QPointF(-7.6, -6.6), 0.28, 0.28)                       # pinne 1 på MCU
    p.save()
    p.scale(0.1, -0.1)                                                         # tekst: y opp -> snu
    f = QtGui.QFont("Consolas")
    f.setBold(True)
    f.setPixelSize(24)
    p.setFont(f)
    p.setPen(QtGui.QColor(245, 247, 243))
    p.drawText(QtCore.QPointF(-228, -128), "USB_PCB")
    f.setPixelSize(9)
    f.setBold(False)
    p.setFont(f)
    p.drawText(QtCore.QPointF(-228, -139), "rev A · STM32G431 · BMI270 · 2×INA236")
    f.setPixelSize(10)
    p.setFont(f)
    for name, (cx, cy), (sx, sy) in OUTLINES:
        p.drawText(QtCore.QPointF((cx - sx / 2 - 0.3) * 10, -(cy + sy / 2 + 0.9) * 10), name)
    p.restore()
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
