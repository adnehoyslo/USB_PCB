"""Tegner appikonet (kretskort sett ovenfra) til assets/icon.png og assets/icon.ico."""
import math
import os
import sys

from PySide6 import QtCore, QtGui

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QtGui.QGuiApplication(sys.argv)
S = 512
img = QtGui.QImage(S, S, QtGui.QImage.Format_ARGB32)
img.fill(0)
p = QtGui.QPainter(img)
p.setRenderHint(QtGui.QPainter.Antialiasing)
m = 28
rect = QtCore.QRectF(m, m, S - 2 * m, S - 2 * m)
g = QtGui.QLinearGradient(0, 0, S, S)
g.setColorAt(0, QtGui.QColor(40, 92, 98))
g.setColorAt(1, QtGui.QColor(20, 52, 58))
p.setBrush(g)
p.setPen(QtGui.QPen(QtGui.QColor(214, 176, 62), 10))
p.drawRoundedRect(rect, 64, 64)
# spor
p.setBrush(QtCore.Qt.NoBrush)
p.setPen(QtGui.QPen(QtGui.QColor(90, 160, 160), 8, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
for a in range(8):
    ang = a * math.pi / 4
    x0, y0 = S / 2 + 110 * math.cos(ang), S / 2 + 110 * math.sin(ang)
    x1, y1 = S / 2 + 190 * math.cos(ang), S / 2 + 190 * math.sin(ang)
    p.drawLine(QtCore.QPointF(x0, y0), QtCore.QPointF(x1, y1))
# hull
p.setPen(QtCore.Qt.NoPen)
for cx, cy in ((90, 90), (S - 90, 90), (90, S - 90), (S - 90, S - 90)):
    p.setBrush(QtGui.QColor(214, 176, 62))
    p.drawEllipse(QtCore.QPointF(cx, cy), 28, 28)
    p.setBrush(QtGui.QColor(10, 18, 20))
    p.drawEllipse(QtCore.QPointF(cx, cy), 14, 14)
# brikke med bein (rotert 45 grader)
p.save()
p.translate(S / 2, S / 2)
p.rotate(45)
p.setBrush(QtGui.QColor(214, 176, 62))
for k in range(8):
    o = -84 + k * 24
    for r in (QtCore.QRectF(o, -118, 14, 236), QtCore.QRectF(-118, o, 236, 14)):
        p.drawRect(r)
p.setBrush(QtGui.QColor(24, 25, 28))
p.drawRoundedRect(QtCore.QRectF(-96, -96, 192, 192), 14, 14)
p.setBrush(QtGui.QColor(200, 204, 210))
p.drawEllipse(QtCore.QPointF(-68, -68), 9, 9)
p.setPen(QtGui.QColor(230, 233, 236))
f = QtGui.QFont("DejaVu Sans")
f.setPixelSize(54)
f.setBold(True)
p.setFont(f)
p.rotate(-45)
p.drawText(QtCore.QRectF(-96, -40, 192, 80), QtCore.Qt.AlignCenter, "USB")
p.restore()
p.end()
here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
img.save(os.path.join(here, "icon.png"))
from PIL import Image
Image.open(os.path.join(here, "icon.png")).save(os.path.join(here, "icon.ico"), sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
