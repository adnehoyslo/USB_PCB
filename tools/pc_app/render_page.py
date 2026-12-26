"""Egen 3D-side: rent produkt-render (studiolys) med et ryddig sidepanel for orientering, bevegelse og strøm."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from . import protocol as p
from .gl_renderer_envs import CLEAN_ENVS
from .models3d import MODEL_BUILDERS
from .scene3d import ARROW_KINDS, SceneHost

STALE_AFTER_S = 0.5
MONO = "Consolas, 'DejaVu Sans Mono', monospace"

STYLE = f"""
QFrame#card {{ background: #ffffff; border: 1px solid #dde1e7; border-radius: 10px; }}
QFrame#card QLabel#cardTitle {{ color: #6b7280; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QFrame#card QLabel#key {{ color: #4b5563; font-size: 12px; }}
QFrame#card QLabel#val {{ color: #111827; font-size: 13px; font-weight: 600; font-family: {MONO}; }}
QFrame#card QLabel#big {{ color: #111827; font-size: 22px; font-weight: 600; font-family: {MONO}; }}
QFrame#card QLabel#unit {{ color: #9ca3af; font-size: 11px; }}
QFrame#card QLabel#statusOk {{ color: #15803d; font-weight: 600; }}
QFrame#card QLabel#statusBad {{ color: #b91c1c; font-weight: 600; }}
QFrame#card QCheckBox {{ color: #111827; spacing: 6px; }}
QFrame#card QLabel {{ color: #111827; }}
QFrame#card QComboBox {{ color: #111827; background: #ffffff; border: 1px solid #cfd4dc; border-radius: 6px; padding: 3px 8px; }}
QFrame#card QComboBox QAbstractItemView {{ color: #111827; background: #ffffff; selection-background-color: #dbeafe; selection-color: #111827; }}
QPushButton#chip {{ color: #111827; }}
QPushButton#chip {{ background: #f3f4f6; border: 1px solid #e5e7eb; border-radius: 6px; padding: 4px 10px; }}
QPushButton#chip:hover {{ background: #e5e7eb; }}
"""


def _card(title: str) -> tuple[QtWidgets.QFrame, QtWidgets.QGridLayout]:
    f = QtWidgets.QFrame()
    f.setObjectName("card")
    outer = QtWidgets.QVBoxLayout(f)
    outer.setContentsMargins(14, 12, 14, 12)
    outer.setSpacing(8)
    t = QtWidgets.QLabel(title.upper())
    t.setObjectName("cardTitle")
    outer.addWidget(t)
    g = QtWidgets.QGridLayout()
    g.setHorizontalSpacing(10)
    g.setVerticalSpacing(5)
    g.setColumnStretch(0, 1)
    outer.addLayout(g)
    return f, g


class RenderPage(QtWidgets.QWidget):
    """3D-render til venstre, ryddig sidepanel til høyre."""

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(STYLE)
        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        self.scene = SceneHost()
        self.scene.clean = True
        self.scene.hud = None
        self.scene.show_trail = False
        for kind, _ in ARROW_KINDS:
            self.scene.set_arrow(kind, kind == "axes")
        root.addWidget(self.scene, 1)

        side = QtWidgets.QWidget()
        side.setFixedWidth(310)
        sl = QtWidgets.QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        root.addWidget(side)

        # --- visning ---
        card, g = _card("Visning")
        self.model_box = QtWidgets.QComboBox()
        self.model_box.addItems(list(MODEL_BUILDERS))
        self.env_box = QtWidgets.QComboBox()
        g.addWidget(self._k("Modell"), 0, 0)
        g.addWidget(self.model_box, 0, 1)
        g.addWidget(self._k("Miljø"), 1, 0)
        g.addWidget(self.env_box, 1, 1)
        chips = QtWidgets.QHBoxLayout()
        chips.setSpacing(6)
        for name, az, el in (("Skrått", -50, 24), ("Topp", -90, 88), ("Side", -90, 3), ("Front", 0, 3)):
            b = QtWidgets.QPushButton(name)
            b.setObjectName("chip")
            b.clicked.connect(lambda _=False, a=az, e=el: self._camera(a, e))
            chips.addWidget(b)
        g.addLayout(chips, 2, 0, 1, 2)
        self.axes_box = QtWidgets.QCheckBox("Akser")
        self.axes_box.setChecked(True)
        self.grav_box = QtWidgets.QCheckBox("Tyngde")
        self.vel_box = QtWidgets.QCheckBox("Fart")
        self.rot_box = QtWidgets.QCheckBox("Rotasjonsakse")
        self.trail_box = QtWidgets.QCheckBox("Spor")
        self.orbit_box = QtWidgets.QCheckBox("Auto-rotér")
        self.gpu_box = QtWidgets.QCheckBox("GPU")
        boxes = (self.axes_box, self.grav_box, self.vel_box, self.rot_box, self.trail_box, self.orbit_box)
        for i, bx in enumerate(boxes):
            g.addWidget(bx, 3 + i // 2, i % 2)
        g.addWidget(self.gpu_box, 6, 0)
        sl.addWidget(card)

        # --- orientering ---
        card, g = _card("Orientering")
        self.l_roll, self.l_pitch, self.l_yaw = (self._big() for _ in range(3))
        for r, (name, w) in enumerate((("Roll", self.l_roll), ("Pitch", self.l_pitch), ("Yaw", self.l_yaw))):
            g.addWidget(self._k(name), r, 0)
            g.addWidget(w, r, 1)
            g.addWidget(self._unit("°"), r, 2)
        sl.addWidget(card)

        # --- bevegelse ---
        card, g = _card("Bevegelse")
        self.l_acc, self.l_gyro, self.l_speed, self.l_state = (self._val() for _ in range(4))
        rows = (("Akselerasjon", self.l_acc, "g"), ("Rotasjon", self.l_gyro, "°/s"), ("Fart", self.l_speed, "m/s"), ("Tilstand", self.l_state, ""))
        for r, (name, w, u) in enumerate(rows):
            g.addWidget(self._k(name), r, 0)
            g.addWidget(w, r, 1)
            g.addWidget(self._unit(u), r, 2)
        sl.addWidget(card)

        # --- effekt ---
        card, g = _card("Strøm og spenning")
        self.pw = {}
        for r, (key, name) in enumerate((("vbus", "VBUS"), ("trimmer", "Trimmer"))):
            g.addWidget(self._k(name), r, 0)
            labels = []
            for c, u in enumerate(("V", "mA", "mW")):
                lab = self._val()
                lab.setMinimumWidth(52)
                lab.setAlignment(QtCore.Qt.AlignRight)
                g.addWidget(lab, r, 1 + c)
                labels.append(lab)
            self.pw[key] = labels
        g.addWidget(self._unit(""), 2, 0)
        for c, u in enumerate(("V", "mA", "mW")):
            lab = self._unit(u)
            lab.setAlignment(QtCore.Qt.AlignRight)
            g.addWidget(lab, 2, 1 + c)
        sl.addWidget(card)

        # --- forbindelse ---
        card, g = _card("Forbindelse")
        self.l_link = QtWidgets.QLabel("–")
        self.l_rate = self._val()
        self.l_lost = self._val()
        self.l_sd = self._val()
        for r, (name, w) in enumerate((("Status", self.l_link), ("IMU-rate", self.l_rate), ("Tapte pakker", self.l_lost), ("SD-logging", self.l_sd))):
            g.addWidget(self._k(name), r, 0)
            g.addWidget(w, r, 1, 1, 2, QtCore.Qt.AlignRight)
        sl.addWidget(card)
        sl.addStretch(1)

        # signaler
        self.model_box.currentTextChanged.connect(lambda n: self.scene.set_model(n))
        self.env_box.currentTextChanged.connect(self.scene.set_env)
        for kind, bx in (("axes", self.axes_box), ("gravity", self.grav_box), ("velocity", self.vel_box), ("rotation", self.rot_box)):
            bx.toggled.connect(lambda on, k=kind: self.scene.set_arrow(k, on))
        self.trail_box.toggled.connect(self._trail)
        self.orbit_box.toggled.connect(self._orbit)
        self.gpu_box.toggled.connect(self.scene.set_gpu)
        self.scene.gpu_changed.connect(self._gpu_changed)
        self._gpu_changed(self.scene.is_gpu)

        self._text_t = 0.0
        self._power_t = 0.0
        self._rate_t = time.monotonic()
        self._rate_n = 0
        self._imu_hz = 0.0

    # --- små byggeklosser ---
    @staticmethod
    def _k(text):
        l = QtWidgets.QLabel(text)
        l.setObjectName("key")
        return l

    @staticmethod
    def _val():
        l = QtWidgets.QLabel("–")
        l.setObjectName("val")
        l.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        return l

    @staticmethod
    def _big():
        l = QtWidgets.QLabel("–")
        l.setObjectName("big")
        l.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        return l

    @staticmethod
    def _unit(text):
        l = QtWidgets.QLabel(text)
        l.setObjectName("unit")
        return l

    # --- handlinger ---
    def _camera(self, az: float, el: float) -> None:
        self.scene.azimuth = math.radians(az)
        self.scene.elevation = math.radians(el)
        self.scene.update()

    def _trail(self, on: bool) -> None:
        self.scene.show_trail = on
        self.scene._trail.clear()

    def _orbit(self, on: bool) -> None:
        self.scene.auto_orbit = on
        self.scene.update()

    def _gpu_changed(self, on: bool) -> None:
        self.gpu_box.blockSignals(True)
        self.gpu_box.setChecked(on)
        self.gpu_box.blockSignals(False)
        names = CLEAN_ENVS if on else self.scene.ENV_NAMES
        self.env_box.blockSignals(True)
        self.env_box.clear()
        self.env_box.addItems(names)
        cur = self.scene._env_name if self.scene._env_name in names else names[0]
        self.env_box.setCurrentText(cur)
        self.env_box.blockSignals(False)
        self.scene.set_env(cur)
        self.scene.clean = True
        for kind, bx in (("axes", self.axes_box), ("gravity", self.grav_box), ("velocity", self.vel_box), ("rotation", self.rot_box)):
            self.scene.set_arrow(kind, bx.isChecked())
        self.scene.show_trail = self.trail_box.isChecked()

    # --- data inn (kalles fra hovedvinduet) ---
    def update_scene(self, model, reader, rate_text: str) -> None:
        now = time.monotonic()
        with model.lock:
            e = model.estimate
            t_rx = model.last_rx.get("imu")
            latest = dict(model.latest)
            st = model.mcu_status
            lost = sum(model.lost.values())
            received = model.received[p.TYPE_IMU]
        fresh = t_rx is not None and now - t_rx < STALE_AFTER_S
        if now - self._rate_t >= 0.5:
            self._imu_hz = (received - self._rate_n) / (now - self._rate_t)
            self._rate_n, self._rate_t = received, now
        if fresh and e is not None:
            self.scene.flame_level = min(1.0, math.sqrt(sum(x * x for x in e.lin_acc_world)) / 12.0)
            self.scene.set_state(e.quat, e.axis_world, e.rate_dps, e.vel_world, e.omega_dps, t_rx)
        if st is not None:
            self.scene.sd_logging = bool(st["sd_open"])
        if now - self._text_t >= 0.1:                           # tekst 10 Hz
            self._text_t = now
            self.l_link.setText("Tilkoblet" if fresh else "Ingen data")
            self.l_link.setObjectName("statusOk" if fresh else "statusBad")
            self.l_link.style().unpolish(self.l_link)
            self.l_link.style().polish(self.l_link)
            self.l_rate.setText(f"{self._imu_hz:.0f} Hz" if fresh else "–")
            self.l_lost.setText(str(lost))
            self.l_sd.setText("–" if st is None else ("FEIL" if st["sd_error"] else ("logger" if st["sd_open"] else "av")))
            if e is not None and fresh:
                self.l_roll.setText(f"{e.roll_deg:+.1f}")
                self.l_pitch.setText(f"{e.pitch_deg:+.1f}")
                self.l_yaw.setText(f"{e.yaw_deg:+.1f}")
                ax = latest.get("imu")
                if ax is not None:
                    self.l_acc.setText(f"{float(np.linalg.norm(np.array(ax[:3]))):.2f}")
                self.l_gyro.setText(f"{e.rate_dps:.1f}")
                self.l_speed.setText(f"{e.speed:.2f}")
                self.l_state.setText("stille" if e.stationary else "i bevegelse")
        if now - self._power_t >= 0.2:                          # strøm 5 Hz
            self._power_t = now
            for key, labels in self.pw.items():
                v = latest.get(key)
                if v is None:
                    continue
                labels[0].setText(f"{v[0]:.2f}")
                labels[1].setText(f"{v[1]:.1f}")
                labels[2].setText(f"{v[2]:.0f}")
        self.scene.update()
