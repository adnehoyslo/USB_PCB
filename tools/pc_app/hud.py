"""HUD-overlegg for cockpit-visningen: kunstig horisont, yaw-skive, målere, sparklinjer og strøm/temperatur."""
from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui

TEXT = QtGui.QColor("#cfe3ff")
DIM = QtGui.QColor("#6b86a8")
ACCENT = QtGui.QColor("#4cc9f0")
GOOD = QtGui.QColor("#5be37d")
WARN = QtGui.QColor("#ffb454")
BAD = QtGui.QColor("#ff6b6b")
PANEL = QtGui.QColor(8, 14, 28, 170)
BORDER = QtGui.QColor(76, 201, 240, 70)


def _font(px: int, bold: bool = False, mono: bool = True) -> QtGui.QFont:
    f = QtGui.QFont("Consolas" if mono else "Segoe UI")
    f.setStyleHint(QtGui.QFont.Monospace if mono else QtGui.QFont.SansSerif)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def _panel(p, x, y, w, h) -> None:
    p.setPen(QtGui.QPen(BORDER, 1))
    p.setBrush(PANEL)
    p.drawRoundedRect(QtCore.QRectF(x, y, w, h), 8, 8)


def _text(p, x, y, s, color=TEXT, px=12, bold=False, align=QtCore.Qt.AlignLeft, w=200) -> None:
    p.setFont(_font(px, bold))
    p.setPen(color)
    if align == QtCore.Qt.AlignLeft:
        left = x
    elif align == QtCore.Qt.AlignHCenter:
        left = x - w / 2
    else:
        left = x - w
    rect = QtCore.QRectF(left, y - px, w, px * 1.6)
    p.drawText(rect, int(align | QtCore.Qt.AlignVCenter), s)


def _bar(p, x, y, w, label, value, vmax, color, text) -> None:
    _text(p, x, y + 4, label, DIM, 11)
    _text(p, x + w, y + 4, text, TEXT, 12, True, QtCore.Qt.AlignRight, 120)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor(255, 255, 255, 25))
    p.drawRoundedRect(QtCore.QRectF(x, y + 10, w, 6), 3, 3)
    frac = max(0.0, min(1.0, value / vmax))
    p.setBrush(color)
    p.drawRoundedRect(QtCore.QRectF(x, y + 10, max(3.0, w * frac), 6), 3, 3)


def _horizon(p, cx, cy, r, roll, pitch) -> None:
    p.save()
    clip = QtGui.QPainterPath()
    clip.addEllipse(QtCore.QPointF(cx, cy), r, r)
    p.setClipPath(clip)
    p.translate(cx, cy)
    p.rotate(-roll)
    off = max(-r * 1.5, min(r * 1.5, pitch * r / 45.0))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor("#2a6fb5"))
    p.drawRect(QtCore.QRectF(-2 * r, -3 * r + off, 4 * r, 3 * r))
    p.setBrush(QtGui.QColor("#7a5230"))
    p.drawRect(QtCore.QRectF(-2 * r, off, 4 * r, 3 * r))
    p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 220), 1.5))
    p.drawLine(QtCore.QPointF(-2 * r, off), QtCore.QPointF(2 * r, off))
    p.setFont(_font(9))
    for deg in (-30, -20, -10, 10, 20, 30):               # stigningsskala
        y = off - deg * r / 45.0
        half = r * (0.3 if deg % 20 == 0 else 0.18)
        p.drawLine(QtCore.QPointF(-half, y), QtCore.QPointF(half, y))
    p.restore()
    p.setBrush(QtCore.Qt.NoBrush)
    p.setPen(QtGui.QPen(ACCENT, 2))
    p.drawEllipse(QtCore.QPointF(cx, cy), r, r)
    p.setPen(QtGui.QPen(WARN, 2.5))                       # flysymbol (fast)
    p.drawLine(QtCore.QPointF(cx - r * 0.55, cy), QtCore.QPointF(cx - r * 0.2, cy))
    p.drawLine(QtCore.QPointF(cx + r * 0.2, cy), QtCore.QPointF(cx + r * 0.55, cy))
    p.drawEllipse(QtCore.QPointF(cx, cy), 3, 3)


def _yaw_dial(p, cx, cy, r, yaw) -> None:
    p.setPen(QtGui.QPen(ACCENT, 1.5))
    p.setBrush(QtGui.QColor(8, 14, 28, 120))
    p.drawEllipse(QtCore.QPointF(cx, cy), r, r)
    p.save()
    p.translate(cx, cy)
    p.rotate(-yaw)
    for k in range(36):
        a = k * 10
        long = a % 90 == 0
        p.setPen(QtGui.QPen(TEXT if long else DIM, 1.5 if long else 1))
        p.drawLine(QtCore.QPointF(0, -r), QtCore.QPointF(0, -r + (9 if long else 5)))
        p.rotate(10)
    p.restore()
    p.setPen(QtGui.QPen(WARN, 2))
    p.drawLine(QtCore.QPointF(cx, cy - r + 2), QtCore.QPointF(cx, cy - r * 0.45))   # fast peker = kortets X
    p.setBrush(WARN)
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(cx, cy - r * 0.45 - 2), QtCore.QPointF(cx - 4, cy - r * 0.45 + 6),
                                   QtCore.QPointF(cx + 4, cy - r * 0.45 + 6)]))


def _spark(p, x, y, w, h, data, color, vmax, label) -> None:
    p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 30), 1))
    p.drawLine(QtCore.QPointF(x, y + h), QtCore.QPointF(x + w, y + h))
    _text(p, x, y - 2, label, DIM, 10)
    if data is None or len(data) < 2:
        return
    n = len(data)
    xs = x + w * np.arange(n) / (n - 1)
    ys = y + h - h * np.clip(data / vmax, 0, 1)
    path = QtGui.QPainterPath(QtCore.QPointF(xs[0], ys[0]))
    for a, b in zip(xs[1:], ys[1:]):
        path.lineTo(a, b)
    p.setBrush(QtCore.Qt.NoBrush)
    p.setPen(QtGui.QPen(color, 1.6))
    p.drawPath(path)


def draw_hud(p: QtGui.QPainter, w: int, h: int, d: dict) -> None:
    p.save()
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    fresh = d.get("fresh", False)

    # --- Øverst til venstre: lenkestatus ---
    _panel(p, 14, 14, 250, 64)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(GOOD if fresh else BAD)
    p.drawEllipse(QtCore.QPointF(30, 33), 5, 5)
    _text(p, 42, 34, "LIVE" if fresh else "INGEN DATA", GOOD if fresh else BAD, 14, True)
    _text(p, 110, 34, f"{d.get('imu_hz', 0):.0f} Hz IMU", TEXT, 12)
    lost = d.get("lost", 0)
    _text(p, 24, 56, f"tapt {lost} · {d.get('rate_kbs', '–')}", GOOD if lost == 0 else WARN, 11)
    _text(p, 24, 70, f"SD: {d.get('sd', '–')}", DIM, 11)

    # --- Venstre bunn: kunstig horisont + yaw ---
    r = 62
    bx, by = 14, h - 14
    _panel(p, bx, by - 2 * r - 62, 2 * r + 130, 2 * r + 62)
    _horizon(p, bx + r + 12, by - r - 40, r, d.get("roll", 0.0), d.get("pitch", 0.0))
    _yaw_dial(p, bx + 2 * r + 80, by - r - 40, 40, d.get("yaw", 0.0))
    _text(p, bx + 12, by - 18, f"ROLL {d.get('roll', 0):+6.1f}°   PITCH {d.get('pitch', 0):+6.1f}°", TEXT, 11, True)
    _text(p, bx + 12, by - 4, f"YAW (rel) {d.get('yaw', 0):+7.1f}°", DIM, 11)

    # --- Øverst til høyre: målere ---
    pw = 250
    px, py = w - pw - 14, 14
    _panel(p, px, py, pw, 150)
    _bar(p, px + 14, py + 16, pw - 28, "|a|  AKSELERASJON", d.get("acc_g", 1.0), 4.0, ACCENT, f"{d.get('acc_g', 1.0):.2f} g")
    _bar(p, px + 14, py + 50, pw - 28, "|ω|  ROTASJON", d.get("rate_dps", 0.0), 500.0, WARN, f"{d.get('rate_dps', 0.0):.0f} °/s")
    _bar(p, px + 14, py + 84, pw - 28, "FART (estimat)", d.get("speed", 0.0), 2.0, GOOD, f"{d.get('speed', 0.0):.2f} m/s")
    still = d.get("stationary", True)
    _text(p, px + 14, py + 130, "● I RO" if still else "● I BEVEGELSE", GOOD if still else WARN, 12, True)
    temp = d.get("temp")
    _text(p, px + pw - 14, py + 130, f"{temp:.1f} °C" if temp is not None else "– °C", TEXT, 12, True, QtCore.Qt.AlignRight, 100)

    # --- Høyre bunn: strøm ---
    qx, qy, qw, qh = w - 250 - 14, h - 14 - 112, 250, 112
    _panel(p, qx, qy, qw, qh)
    for k, (name, vals) in enumerate((("VBUS", d.get("vbus")), ("TRIMMER", d.get("trimmer")))):
        yy = qy + 28 + k * 42
        _text(p, qx + 14, yy, name, DIM, 11)
        if vals is None:
            _text(p, qx + 14, yy + 20, "–", DIM, 14, True)
        else:
            v, ma, mw = vals
            _text(p, qx + 14, yy + 20, f"{v:5.2f} V", ACCENT, 15, True)
            _text(p, qx + 100, yy + 20, f"{ma:6.1f} mA", TEXT, 15, True)
            _text(p, qx + qw - 14, yy + 20, f"{mw:6.0f} mW", WARN, 13, True, QtCore.Qt.AlignRight, 90)

    # --- Nederst i midten: sparklinjer siste sekunder ---
    sw = min(520, max(260, w - 2 * 14 - 2 * 270 - 40))
    sx, sy, sh = (w - sw) / 2, h - 14 - 96, 96
    _panel(p, sx, sy, sw, sh)
    _spark(p, sx + 14, sy + 24, sw - 28, 26, d.get("gyro_hist"), WARN, 500.0, "|ω| siste 4 s (0–500 °/s)")
    _spark(p, sx + 14, sy + 66, sw - 28, 20, d.get("acc_hist"), ACCENT, 3.0, "|a| siste 4 s (0–3 g)")

    # --- Hjelpetekst ---
    _text(p, w / 2, 26, "dra: roter · hjul: zoom · A: auto-rotér · T: spor · 1/2/3/R: kamera", DIM, 11, False,
          QtCore.Qt.AlignHCenter, 520)
    p.restore()
