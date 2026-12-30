"""PC-program for STM32-kortet: live-grafer, strømstyring og CSV-opptak.

Start:  python3 -m pc_app.main            (fra tools/)
        python3 -m pc_app.main --simulate  (uten kort)
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from . import protocol as p
from .model import DataModel
from .reader import Reader
from .render_page import RenderPage
from .scene3d import SceneControls, SceneHost
import numpy as np
from .sources import SerialSource, SimulatorSource, available_ports

sys.setswitchinterval(0.001)   # lesetråden skal få slippe til raskt selv om GUI-tråden tegner
pg.setConfigOptions(antialias=True)  # glatte linjer (uten dette tegnes kurvene med pikselhakk)

SCENE_INTERVAL_MS = 16          # 3D-modellen tegnes uavhengig av grafene, ca. 60 bilder/s
SIMULATOR = "Simulator"
COLORS = ["#6cb6ff", "#ff9e64", "#7ee787", "#d2a8ff", "#ffa657", "#79c0ff"]
BG = "#161b22"


def make_plot(title: str, unit: str, names: list[str], colors: list[str]) -> tuple[pg.PlotWidget, list[pg.PlotDataItem]]:
    w = pg.PlotWidget(background=BG)
    w.setTitle(title, color="#c9d1d9", size="11pt")
    w.showGrid(x=True, y=True, alpha=0.2)
    w.setLabel("left", unit)
    w.getAxis("left").enableAutoSIPrefix(False)   # ikke «(x0.001)» på aksene
    w.setLabel("bottom", "tid", units="s")
    w.enableAutoRange(axis="x", enable=False)  # x styres av vindusinnstillingen
    w.setClipToView(True)
    w.setDownsampling(auto=True, mode="subsample")  # tegn aldri flere punkter enn det er piksler (raskere ved 500 Hz)
    w.addLegend(offset=(5, 5))
    curves = [w.plot(pen=pg.mkPen(c, width=1), name=n) for n, c in zip(names, colors)]
    return w, curves


# (gruppe, [(etikett, enhet, strøm, kanal, desimaler)])
NUMBER_LAYOUT = [
    ("Akselerasjon", [("X", "g", "imu", 0, 3), ("Y", "g", "imu", 1, 3), ("Z", "g", "imu", 2, 3)]),
    ("Gyro", [("X", "°/s", "imu", 3, 1), ("Y", "°/s", "imu", 4, 1), ("Z", "°/s", "imu", 5, 1)]),
    ("Temperatur (BMI270)", [("Temp", "°C", "temp", 0, 2)]),
    ("VBUS", [("Spenning", "V", "vbus", 0, 3), ("Strøm", "mA", "vbus", 1, 2), ("Effekt", "mW", "vbus", 2, 1)]),
    ("Trimmer", [("Spenning", "V", "trimmer", 0, 3), ("Strøm", "mA", "trimmer", 1, 3), ("Effekt", "mW", "trimmer", 2, 2)]),
]
STALE_AFTER_S = 1.5  # temp kommer bare ca. 1 Hz, andre strømmer mye oftere


class NumbersPage(QtWidgets.QWidget):
    """Tallvisning: siste verdi per kanal. Viser «–» hvis strømmen ikke har sendt på en stund."""

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(f"QGroupBox {{ font-weight: bold; }} QLabel#val {{ font-family: Consolas, monospace; font-size: 22pt; color: #6cb6ff; }}")
        grid = QtWidgets.QGridLayout(self)
        self.cells: list[tuple[QtWidgets.QLabel, str, int, int]] = []
        for gi, (title, rows) in enumerate(NUMBER_LAYOUT):
            box = QtWidgets.QGroupBox(title)
            form = QtWidgets.QGridLayout(box)
            for r, (label, unit, stream, ch, dec) in enumerate(rows):
                form.addWidget(QtWidgets.QLabel(label), r, 0)
                val = QtWidgets.QLabel("–")
                val.setObjectName("val")
                val.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                form.addWidget(val, r, 1)
                form.addWidget(QtWidgets.QLabel(unit), r, 2)
                self.cells.append((val, stream, ch, dec))
            grid.addWidget(box, gi // 2, gi % 2)
        grid.setRowStretch(3, 1)
        self._slow_t: dict[str, float] = {}
        self._slow_v: dict[str, tuple | None] = {}

    SLOW_STREAMS = ("vbus", "trimmer")      # spenning/strøm/effekt oppdateres sakte (lesbart), grafene er uberørt
    SLOW_PERIOD_S = 0.2                     # 5 Hz

    def _value(self, model: DataModel, stream: str, now: float):
        if stream not in self.SLOW_STREAMS:
            return model.latest.get(stream)
        if now - self._slow_t.get(stream, 0.0) >= self.SLOW_PERIOD_S:
            self._slow_t[stream] = now
            self._slow_v[stream] = model.latest.get(stream)
        return self._slow_v.get(stream)

    def update_values(self, model: DataModel) -> None:
        now = time.monotonic()
        for val, stream, ch, dec in self.cells:
            v = self._value(model, stream, now)
            fresh = stream in model.last_rx and now - model.last_rx[stream] < STALE_AFTER_S
            if v is None or not fresh or math.isnan(v[ch]):
                val.setText("–")
            else:
                val.setText(f"{v[ch]:+.{dec}f}")


class EstimatePage(QtWidgets.QWidget):
    """3D-visning av kortet + estimerte størrelser (orientering, rotasjonsakse, lineær akselerasjon, fart)."""

    READOUTS = [("Roll", "°"), ("Pitch", "°"), ("Yaw (relativ)", "°"), ("Vinkelhastighet", "°/s"),
                ("Rotasjonsakse (verden)", ""), ("Lin. akselerasjon", "m/s²"), ("Fart", "m/s"), ("Gyro-bias", "°/s")]

    def __init__(self, reset_cb) -> None:
        super().__init__()
        self.setStyleSheet("QLabel#val { font-family: Consolas, monospace; font-size: 14pt; color: #6cb6ff; }")
        outer = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.scene = SceneHost()
        left = QtWidgets.QVBoxLayout()
        left.addWidget(SceneControls(self.scene))
        left.addWidget(self.scene, 1)
        top.addLayout(left, 3)
        side = QtWidgets.QVBoxLayout()
        grid = QtWidgets.QGridLayout()
        self.vals: list[QtWidgets.QLabel] = []
        for r, (name, unit) in enumerate(self.READOUTS):
            grid.addWidget(QtWidgets.QLabel(name), r, 0)
            v = QtWidgets.QLabel("–")
            v.setObjectName("val")
            v.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            grid.addWidget(v, r, 1)
            grid.addWidget(QtWidgets.QLabel(unit), r, 2)
            self.vals.append(v)
        side.addLayout(grid)
        self.still_label = QtWidgets.QLabel("")
        side.addWidget(self.still_label)
        btn = QtWidgets.QPushButton("Nullstill estimat (yaw = 0, fart = 0)")
        btn.clicked.connect(reset_cb)
        side.addWidget(btn)
        note = QtWidgets.QLabel("Yaw har ingen absolutt referanse og driver sakte. Fart nullstilles hver gang kortet "
                                "ligger i ro; mellom hvileøyeblikk er den bare pålitelig over korte bevegelser.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8b949e;")
        side.addWidget(note)
        side.addStretch(1)
        top.addLayout(side, 2)
        outer.addLayout(top, 3)

        self.plots_box = QtWidgets.QCheckBox("Vis grafer under 3D-modellen (tyngre, kan gi små hakk i 3D)")
        outer.addWidget(self.plots_box)
        self.plot_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.plot_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.plot_row.setVisible(False)
        self.plots_box.toggled.connect(self.plot_row.setVisible)
        c = COLORS
        self.plot_ang, self.cur_ang = make_plot("Orientering", "°", ["Roll", "Pitch", "Yaw"], c[:3])
        self.plot_la, self.cur_la = make_plot("Lineær akselerasjon (verden)", "m/s²", ["x", "y", "z"], c[:3])
        self.plot_vel, self.cur_vel = make_plot("Fart", "m/s", ["x", "y", "z", "|v|"], [c[0], c[1], c[2], "#ffffff"])
        for w in (self.plot_ang, self.plot_la, self.plot_vel):
            w.setAntialiasing(False)           # små grafer her; hold GUI-tråden fri til 3D-modellen
        for w in (self.plot_ang, self.plot_la, self.plot_vel):
            row.addWidget(w)
        outer.addWidget(self.plot_row, 2)

    def update_scene(self, model: DataModel) -> None:
        """Rask vei (kalles fra egen timer): bare 3D-modellen, med siste estimat og ekstrapolering til nå."""
        e = model.estimate
        t_rx = model.last_rx.get("imu")
        if e is None or t_rx is None or time.monotonic() - t_rx > STALE_AFTER_S:
            return
        self.scene.flame_level = min(1.0, math.sqrt(sum(x * x for x in e.lin_acc_world)) / 12.0)
        self.scene.set_state(e.quat, e.axis_world, e.rate_dps, e.vel_world, e.omega_dps, t_rx)

    def update_view(self, model: DataModel, window: float) -> None:
        with model.lock:
            e = model.estimate
            fresh = "imu" in model.last_rx and time.monotonic() - model.last_rx["imu"] < STALE_AFTER_S
            t, y = model.est_series.window(window)
        if e is None or not fresh:
            for v in self.vals:
                v.setText("–")
            self.still_label.setText("Slå på IMU-strømmen for å se estimatet.")
        else:
            ax = e.axis_world
            self.vals[0].setText(f"{e.roll_deg:+.1f}")
            self.vals[1].setText(f"{e.pitch_deg:+.1f}")
            self.vals[2].setText(f"{e.yaw_deg:+.1f}")
            self.vals[3].setText(f"{e.rate_dps:.1f}")
            self.vals[4].setText(f"({ax[0]:+.2f} {ax[1]:+.2f} {ax[2]:+.2f})" if e.rate_dps > 3 else "–")
            self.vals[5].setText(f"{math.sqrt(sum(x * x for x in e.lin_acc_world)):.2f}")
            self.vals[6].setText(f"{e.speed:.2f}")
            self.vals[7].setText(f"({e.gyro_bias_dps[0]:+.2f} {e.gyro_bias_dps[1]:+.2f} {e.gyro_bias_dps[2]:+.2f})")
            self.still_label.setText("Kortet ligger i ro (fart nullstilles)" if e.stationary else "Kortet beveger seg")
        if not self.plot_row.isVisible():
            return
        stride = max(1, len(t) // 400)          # maks ca. 400 punkter per kurve: tegningen er det dyre, ikke dataene
        t, y = t[::stride], y[:, ::stride]
        for k in range(3):
            self.cur_ang[k].setData(t, y[k])
            self.cur_la[k].setData(t, y[3 + k])
            self.cur_vel[k].setData(t, y[6 + k])
        self.cur_vel[3].setData(t, y[9])
        if len(t):
            for w in (self.plot_ang, self.plot_la, self.plot_vel):
                w.setXRange(max(0.0, t[-1] - window), max(window, t[-1]), padding=0)


class CockpitPage(QtWidgets.QWidget):
    """Helskjerms 3D-visning med HUD: kortet i bevegelse, kunstig horisont, målere, strøm og sparklinjer."""

    def __init__(self) -> None:
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scene = SceneHost()
        self.scene.zoom = 6.5
        self.scene.hud = {}
        self.controls = SceneControls(self.scene)
        lay.addWidget(self.controls)
        lay.addWidget(self.scene, 1)
        self._hist_t = 0.0
        self._hist: tuple = (None, None)
        self._power_t = 0.0
        self._power: dict = {}
        self._rate_t = time.monotonic()
        self._rate_n = 0
        self._imu_hz = 0.0

    def update_scene(self, model: DataModel, reader, rate_text: str) -> None:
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
        if now - self._hist_t > 0.05:                       # sparklinjer: 20 Hz er nok
            self._hist_t = now
            with model.lock:
                t, y = model.series["imu"].window(4.0)
            if len(t) > 10:
                stride = max(1, len(t) // 220)
                gyro = np.linalg.norm(y[3:6, ::stride], axis=0)
                acc = np.linalg.norm(y[0:3, ::stride], axis=0)
                self._hist = (gyro, acc)
        d: dict = {"fresh": fresh, "imu_hz": self._imu_hz if fresh else 0.0, "lost": lost, "rate_kbs": rate_text,
                   "gyro_hist": self._hist[0], "acc_hist": self._hist[1]}
        sd = "–"
        if st is not None:
            sd = "FEIL" if st["sd_error"] else ("logger" if st["sd_open"] else "av")
            self.scene.sd_logging = bool(st["sd_open"])
        d["sd"] = sd
        if e is not None:
            ax = latest.get("imu")
            d.update(roll=e.roll_deg, pitch=e.pitch_deg, yaw=e.yaw_deg, rate_dps=e.rate_dps, speed=e.speed,
                     stationary=e.stationary)
            if ax is not None:
                d["acc_g"] = float(np.linalg.norm(np.array(ax[:3])))
        if "temp" in latest:
            d["temp"] = float(latest["temp"][0])
        if now - self._power_t >= 0.2:                      # strøm/spenning/effekt: 5 Hz så tallene er lesbare
            self._power_t = now
            self._power = {k: latest[k] for k in ("vbus", "trimmer") if k in latest}
        d.update(self._power)
        self.scene.hud = d
        self.scene.update()


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, source_name: str | None = None, sim_drop: float = 0.0, sim_corrupt: float = 0.0) -> None:
        super().__init__()
        self.setWindowTitle("USB_PCB datavisning")
        self.resize(1300, 850)
        self.model = DataModel()
        self.reader: Reader | None = None
        self.sim_drop, self.sim_corrupt = sim_drop, sim_corrupt
        self._rate_t = time.monotonic()
        self._rate_bytes = 0
        self._rate_text = "0 kB/s"

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        central.setStyleSheet("QPushButton:checked { background-color: #2ea043; color: white; font-weight: bold; }")

        # --- Topplinje: tilkobling ---
        top = QtWidgets.QHBoxLayout()
        self.port_box = QtWidgets.QComboBox()
        self.refresh_btn = QtWidgets.QPushButton("Oppdater porter")
        self.connect_btn = QtWidgets.QPushButton("Koble til")
        self.window_spin = QtWidgets.QDoubleSpinBox()
        self.window_spin.setRange(1, 120)
        self.window_spin.setValue(10)
        self.window_spin.setSuffix(" s vindu")
        self.clear_btn = QtWidgets.QPushButton("Nullstill grafer")
        self.smooth_box = QtWidgets.QCheckBox("Glatte linjer")
        self.smooth_box.setChecked(True)
        self.smooth_box.setToolTip("Antialiasing. Slå av hvis grafene henger etter på en treg PC.")
        self.record_btn = QtWidgets.QPushButton("Ta opp til CSV")
        self.record_btn.setCheckable(True)
        self.view_box = QtWidgets.QComboBox()
        self.view_box.addItems(["Grafer", "Tall", "3D og estimat", "3D-render"])
        for wdg in (QtWidgets.QLabel("Port:"), self.port_box, self.refresh_btn, self.connect_btn):
            top.addWidget(wdg)
        top.addStretch(1)
        for wdg in (QtWidgets.QLabel("Visning:"), self.view_box, self.smooth_box, self.window_spin, self.clear_btn, self.record_btn):
            top.addWidget(wdg)
        root.addLayout(top)

        # --- Strømknapper ---
        streams = QtWidgets.QHBoxLayout()
        streams.addWidget(QtWidgets.QLabel("Strømmer fra kortet:"))
        self.stream_btns: dict[int, QtWidgets.QPushButton] = {}
        for bit, label in ((p.STREAM_IMU, "IMU"), (p.STREAM_VBUS, "VBUS-effekt"),
                           (p.STREAM_TRIMMER, "Trimmer-effekt"), (p.STREAM_SD_LOG, "SD-logging")):
            b = QtWidgets.QPushButton(label)
            b.setCheckable(True)
            b.setEnabled(False)
            b.toggled.connect(self.send_streams)
            streams.addWidget(b)
            self.stream_btns[bit] = b
        streams.addStretch(1)
        root.addLayout(streams)

        # --- Grafer ---
        grid = QtWidgets.QGridLayout()
        page_plots = QtWidgets.QWidget()
        page_plots.setLayout(grid)
        c = COLORS
        self.plot_acc, self.cur_acc = make_plot("Akselerasjon", "g", ["X", "Y", "Z"], c[:3])
        self.plot_gyr, self.cur_gyr = make_plot("Gyro", "°/s", ["X", "Y", "Z"], c[:3])
        self.plot_vi, self.cur_vi = make_plot("Strøm VBUS", "mA", ["VBUS"], [c[0]])
        self.plot_ti, self.cur_ti = make_plot("Strøm Trimmer", "mA", ["Trimmer"], [c[1]])
        self.plot_v, self.cur_v = make_plot("Spenning", "V", ["VBUS", "Trimmer"], [c[0], c[1]])
        self.plot_pw, self.cur_pw = make_plot("Effekt", "mW", ["VBUS", "Trimmer"], [c[0], c[1]])
        self.plot_temp, self.cur_temp = make_plot("Temperatur (BMI270)", "°C", ["Temp"], [c[2]])
        plots = [self.plot_acc, self.plot_gyr, self.plot_vi, self.plot_ti, self.plot_v, self.plot_pw]
        for i, w in enumerate(plots):
            grid.addWidget(w, i // 2, i % 2)
        grid.addWidget(self.plot_temp, 3, 0, 1, 2)
        grid.setRowStretch(3, 1)
        for r in range(3):
            grid.setRowStretch(r, 2)

        self.numbers = NumbersPage()
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(page_plots)
        self.stack.addWidget(self.numbers)
        self.estimate_page = EstimatePage(self.model.reset_estimator)
        self.stack.addWidget(self.estimate_page)
        self.cockpit = RenderPage()
        self.stack.addWidget(self.cockpit)
        root.addWidget(self.stack, 1)

        # --- Statuslinje ---
        self.status = QtWidgets.QLabel("Ikke tilkoblet")
        self.statusBar().addWidget(self.status, 1)

        self.refresh_btn.clicked.connect(self.refresh_ports)
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.clear_btn.clicked.connect(self.model.reset)
        self.record_btn.toggled.connect(self.toggle_recording)
        self.view_box.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.smooth_box.toggled.connect(self.set_smooth)
        self.refresh_ports()
        if source_name:
            idx = self.port_box.findText(source_name)
            if idx >= 0:
                self.port_box.setCurrentIndex(idx)
            self.toggle_connection()

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(10)               # grafer/tall/status; tegningen begrenses i tick()
        self._last_draw = 0.0
        self._last_est_draw = 0.0
        self._draws = 0
        self._fps_t = time.monotonic()
        self._fps_text = "0 bilder/s"
        # 3D-modellen har egen rask timer, uavhengig av de tunge grafene (lesing skjer i egen tråd)
        self.scene_timer = QtCore.QTimer(self)
        self.scene_timer.setTimerType(QtCore.Qt.CoarseTimer)   # Windows gir ofte ikke presise timere; grov timer (ca. 16 ms) holder til 60 bilder/s
        self.scene_timer.timeout.connect(self.scene_tick)
        self.scene_timer.start(SCENE_INTERVAL_MS)

    # --- Tilkobling ---
    def refresh_ports(self) -> None:
        current = self.port_box.currentText()
        self.port_box.clear()
        self.port_box.addItems([SIMULATOR, *available_ports()])
        idx = self.port_box.findText(current)
        if idx >= 0:
            self.port_box.setCurrentIndex(idx)

    def toggle_connection(self) -> None:
        if self.reader is not None:
            self.disconnect_source()
            return
        name = self.port_box.currentText()
        try:
            source = SimulatorSource(self.sim_drop, self.sim_corrupt) if name == SIMULATOR else SerialSource(name)
        except Exception as e:  # noqa: BLE001 - vis feilen til brukeren
            QtWidgets.QMessageBox.warning(self, "Tilkobling feilet", str(e))
            return
        self.model.reset()
        self.reader = Reader(source, self.model)
        self._rate_bytes0 = 0
        self.reader.start()
        self.connect_btn.setText("Koble fra")
        self.port_box.setEnabled(False)
        for b in self.stream_btns.values():
            b.setEnabled(True)
        self.write(p.build_command(p.CMD_GET_STATUS, 0))

    def disconnect_source(self) -> None:
        if self.reader:
            try:
                self.write(p.build_command(p.CMD_SET_STREAMS, 0))
            except Exception:  # noqa: BLE001
                pass
            self.reader.stop()
            try:
                self.reader.source.close()
            except Exception:  # noqa: BLE001
                pass
        self.reader = None
        self.record_btn.setChecked(False)
        self.connect_btn.setText("Koble til")
        self.port_box.setEnabled(True)
        for b in self.stream_btns.values():
            b.blockSignals(True)
            b.setChecked(False)
            b.setEnabled(False)
            b.blockSignals(False)

    def write(self, data: bytes) -> None:
        if self.reader is None:
            return
        try:
            self.reader.write(data)
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"Skrivefeil: {e}")
            self.disconnect_source()

    def send_streams(self) -> None:
        mask = sum(bit for bit, b in self.stream_btns.items() if b.isChecked())
        self.write(p.build_command(p.CMD_SET_STREAMS, mask))

    def set_smooth(self, on: bool) -> None:
        pages = [self.plot_acc, self.plot_gyr, self.plot_vi, self.plot_ti, self.plot_v, self.plot_pw, self.plot_temp]
        for w in pages:
            w.setAntialiasing(on)

    def toggle_recording(self, on: bool) -> None:
        if on:
            self.status.setText(f"Tar opp til {self.model.start_recording()}")
        else:
            self.model.stop_recording()

    # --- Hovedløkke ---
    def tick(self) -> None:
        if self.reader is not None and self.reader.error:
            self.status.setText(self.reader.error)
            self.disconnect_source()
            return
        now = time.monotonic()
        if now - self._fps_t >= 1.0:
            self._fps_text = f"{self._draws / (now - self._fps_t):.0f} bilder/s"
            self._draws = 0
            self._fps_t = now
        if self.reader is not None and now - self._rate_t >= 1.0:
            total = self.reader.bytes_total
            self._rate_text = f"{(total - self._rate_bytes0) / (now - self._rate_t) / 1000:.1f} kB/s"
            self._rate_bytes0 = total
            self._rate_t = now
        # Lesing skjer i egen tråd, så det er ufarlig å tegne så fort GUI-tråden rekker: bildet er da alltid så ferskt som mulig.
        # (Tidligere begrenset jeg tegnetakten kunstig, og det ga et gammelt bilde.)
        self._last_draw = now
        self._draws += 1
        page = self.stack.currentIndex()
        if page == 0:
            self.update_plots()
        elif page == 1:
            self.numbers.update_values(self.model)
        else:
            # estimat-grafene er tunge å tegne: bare ca. 8 ganger i sekundet (3D-modellen går på egen timer)
            if now - self._last_est_draw >= (0.25 if self.estimate_page.plot_row.isVisible() else 0.1):
                self._last_est_draw = now
                self.estimate_page.update_view(self.model, self.window_spin.value())
        self.update_status()

    def scene_tick(self) -> None:
        page = self.stack.currentIndex()
        if page == 2 and self.reader is not None:
            self.estimate_page.update_scene(self.model)
        elif page == 3:
            self.cockpit.update_scene(self.model, self.reader, self._rate_text)

    def update_plots(self) -> None:
        win = self.window_spin.value()
        with self.model.lock:
            t, y = self.model.series["imu"].window(win)
            tv, yv = self.model.series["vbus"].window(win)
            tt, yt = self.model.series["trimmer"].window(win)
            tm, ym = self.model.series["temp"].window(win)
        for k in range(3):
            self.cur_acc[k].setData(t, y[k])
            self.cur_gyr[k].setData(t, y[3 + k])
        self.cur_v[0].setData(tv, yv[0])
        self.cur_vi[0].setData(tv, yv[1])
        self.cur_pw[0].setData(tv, yv[2])
        self.cur_v[1].setData(tt, yt[0])
        self.cur_ti[0].setData(tt, yt[1])
        self.cur_pw[1].setData(tt, yt[2])
        self.cur_temp[0].setData(tm, ym[0])
        tmax = self.model.latest_time()
        # Eksplisitt x-område på ALLE plott (ingen XLink: koblede visninger slåss og henger flere sekunder etter)
        lo, hi = max(0.0, tmax - win), max(win, tmax)
        for w in (self.plot_acc, self.plot_gyr, self.plot_vi, self.plot_ti, self.plot_v, self.plot_pw, self.plot_temp):
            w.setXRange(lo, hi, padding=0)

    def update_status(self) -> None:
        if self.reader is None:
            return
        m = self.model
        names = {p.TYPE_IMU: "IMU", p.TYPE_VBUS: "VBUS", p.TYPE_TRIMMER: "Trimmer"}
        parts = [f"{n}: {m.received[t]} mottatt / {m.lost[t]} tapt" for t, n in names.items()]
        text = " | ".join(parts) + f" | CRC-feil: {self.reader.parser.crc_errors} | {self._rate_text} | {self._fps_text}"
        if m.mcu_status is not None:
            st = m.mcu_status
            sd = "FEIL" if st["sd_error"] else ("logger" if st["sd_open"] else "av")
            text += f" | MCU aktiv=0x{st['active']:02X}, droppet USB/SD: {st['dropped']}/{st['sd_dropped']}, SD: {sd}"
        self.status.setText(text)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.disconnect_source()
        self.model.stop_recording()
        super().closeEvent(event)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simulate", action="store_true", help="koble til simulatoren ved oppstart")
    ap.add_argument("--port", help="seriell port å koble til ved oppstart")
    ap.add_argument("--sim-drop", type=float, default=0.0, help="simulator: sannsynlighet for tapt pakke")
    ap.add_argument("--sim-corrupt", type=float, default=0.0, help="simulator: sannsynlighet for korrupt pakke")
    ap.add_argument("--autostart", action="store_true", help="slå på alle strømmer ved tilkobling")
    ap.add_argument("--view", choices=["grafer", "tall", "3d", "cockpit", "render"], default="grafer", help="startvisning")
    ap.add_argument("--screenshot", help="lagre skjermbilde til fil og avslutt (til testing)")
    ap.add_argument("--screenshot-after", type=float, default=4.0, help="sekunder før skjermbilde")
    args = ap.parse_args()

    if sys.platform == "win32":                      # eget ikon på oppgavelinjen (ikke Pythons)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("adnehoyslo.USB_PCB")
        except Exception:
            pass
    app = QtWidgets.QApplication(sys.argv)
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    icon_path = os.path.join(base, "assets", "icon.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QtGui.QIcon(icon_path))
    win = MainWindow(SIMULATOR if args.simulate else args.port, args.sim_drop, args.sim_corrupt)
    if args.autostart:
        for b in win.stream_btns.values():
            if b.isEnabled():
                b.setChecked(True)
    win.view_box.setCurrentIndex({"grafer": 0, "tall": 1, "3d": 2, "cockpit": 3, "render": 3}[args.view])
    win.show()
    if args.screenshot:
        def grab() -> None:
            win.grab().save(args.screenshot)
            app.quit()
        QtCore.QTimer.singleShot(int(args.screenshot_after * 1000), grab)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
