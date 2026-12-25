"""PC-program for STM32-kortet: live-grafer, strømstyring og CSV-opptak.

Start:  python3 -m pc_app.main            (fra tools/)
        python3 -m pc_app.main --simulate  (uten kort)
"""
from __future__ import annotations

import argparse
import sys
import time

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from . import protocol as p
from .model import DataModel
from .sources import SerialSource, SimulatorSource, available_ports

SIMULATOR = "Simulator"
COLORS = ["#6cb6ff", "#ff9e64", "#7ee787", "#d2a8ff", "#ffa657", "#79c0ff"]
BG = "#161b22"


def make_plot(title: str, unit: str, names: list[str], colors: list[str]) -> tuple[pg.PlotWidget, list[pg.PlotDataItem]]:
    w = pg.PlotWidget(background=BG)
    w.setTitle(title, color="#c9d1d9", size="11pt")
    w.showGrid(x=True, y=True, alpha=0.2)
    w.setLabel("left", unit)
    w.setLabel("bottom", "tid", units="s")
    w.addLegend(offset=(5, 5))
    curves = [w.plot(pen=pg.mkPen(c, width=1.5), name=n) for n, c in zip(names, colors)]
    return w, curves


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, source_name: str | None = None, sim_drop: float = 0.0, sim_corrupt: float = 0.0) -> None:
        super().__init__()
        self.setWindowTitle("USB_PCB datavisning")
        self.resize(1300, 850)
        self.model = DataModel()
        self.parser = p.PacketParser()
        self.source = None
        self.sim_drop, self.sim_corrupt = sim_drop, sim_corrupt
        self.bytes_total = 0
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
        self.record_btn = QtWidgets.QPushButton("Ta opp til CSV")
        self.record_btn.setCheckable(True)
        for wdg in (QtWidgets.QLabel("Port:"), self.port_box, self.refresh_btn, self.connect_btn):
            top.addWidget(wdg)
        top.addStretch(1)
        for wdg in (self.window_spin, self.clear_btn, self.record_btn):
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
        c = COLORS
        self.plot_acc, self.cur_acc = make_plot("Akselerasjon", "g", ["X", "Y", "Z"], c[:3])
        self.plot_gyr, self.cur_gyr = make_plot("Gyro", "°/s", ["X", "Y", "Z"], c[:3])
        self.plot_vi, self.cur_vi = make_plot("Strøm VBUS", "mA", ["VBUS"], [c[0]])
        self.plot_ti, self.cur_ti = make_plot("Strøm Trimmer", "mA", ["Trimmer"], [c[1]])
        self.plot_v, self.cur_v = make_plot("Spenning", "V", ["VBUS", "Trimmer"], [c[0], c[1]])
        self.plot_pw, self.cur_pw = make_plot("Effekt", "mW", ["VBUS", "Trimmer"], [c[0], c[1]])
        plots = [self.plot_acc, self.plot_gyr, self.plot_vi, self.plot_ti, self.plot_v, self.plot_pw]
        for i, w in enumerate(plots):
            grid.addWidget(w, i // 2, i % 2)
            if i:
                w.setXLink(plots[0])
        root.addLayout(grid, 1)

        # --- Statuslinje ---
        self.status = QtWidgets.QLabel("Ikke tilkoblet")
        self.statusBar().addWidget(self.status, 1)

        self.refresh_btn.clicked.connect(self.refresh_ports)
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.clear_btn.clicked.connect(self.model.reset)
        self.record_btn.toggled.connect(self.toggle_recording)
        self.refresh_ports()
        if source_name:
            idx = self.port_box.findText(source_name)
            if idx >= 0:
                self.port_box.setCurrentIndex(idx)
            self.toggle_connection()

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30)

    # --- Tilkobling ---
    def refresh_ports(self) -> None:
        current = self.port_box.currentText()
        self.port_box.clear()
        self.port_box.addItems([SIMULATOR, *available_ports()])
        idx = self.port_box.findText(current)
        if idx >= 0:
            self.port_box.setCurrentIndex(idx)

    def toggle_connection(self) -> None:
        if self.source is not None:
            self.disconnect_source()
            return
        name = self.port_box.currentText()
        try:
            self.source = SimulatorSource(self.sim_drop, self.sim_corrupt) if name == SIMULATOR else SerialSource(name)
        except Exception as e:  # noqa: BLE001 - vis feilen til brukeren
            QtWidgets.QMessageBox.warning(self, "Tilkobling feilet", str(e))
            return
        self.parser = p.PacketParser()
        self.model.reset()
        self.connect_btn.setText("Koble fra")
        self.port_box.setEnabled(False)
        for b in self.stream_btns.values():
            b.setEnabled(True)
        self.write(p.build_command(p.CMD_GET_STATUS, 0))

    def disconnect_source(self) -> None:
        if self.source:
            try:
                self.write(p.build_command(p.CMD_SET_STREAMS, 0))
                self.source.close()
            except Exception:  # noqa: BLE001
                pass
        self.source = None
        self.record_btn.setChecked(False)
        self.connect_btn.setText("Koble til")
        self.port_box.setEnabled(True)
        for b in self.stream_btns.values():
            b.blockSignals(True)
            b.setChecked(False)
            b.setEnabled(False)
            b.blockSignals(False)

    def write(self, data: bytes) -> None:
        if self.source is None:
            return
        try:
            self.source.write(data)
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"Skrivefeil: {e}")
            self.disconnect_source()

    def send_streams(self) -> None:
        mask = sum(bit for bit, b in self.stream_btns.items() if b.isChecked())
        self.write(p.build_command(p.CMD_SET_STREAMS, mask))

    def toggle_recording(self, on: bool) -> None:
        if on:
            self.status.setText(f"Tar opp til {self.model.start_recording()}")
        else:
            self.model.stop_recording()

    # --- Hovedløkke ---
    def tick(self) -> None:
        if self.source is not None:
            try:
                data = self.source.read()
            except Exception as e:  # noqa: BLE001
                self.status.setText(f"Lesefeil: {e}")
                self.disconnect_source()
                return
            self.bytes_total += len(data)
            self._rate_bytes += len(data)
            for pkt in self.parser.feed(data):
                self.model.handle(pkt)
        now = time.monotonic()
        if now - self._rate_t >= 1.0:
            self._rate_text = f"{self._rate_bytes / (now - self._rate_t) / 1000:.1f} kB/s"
            self._rate_bytes = 0
            self._rate_t = now
        self.update_plots()
        self.update_status()

    def update_plots(self) -> None:
        win = self.window_spin.value()
        t, y = self.model.series["imu"].window(win)
        for k in range(3):
            self.cur_acc[k].setData(t, y[k])
            self.cur_gyr[k].setData(t, y[3 + k])
        tv, yv = self.model.series["vbus"].window(win)
        tt, yt = self.model.series["trimmer"].window(win)
        self.cur_v[0].setData(tv, yv[0])
        self.cur_vi[0].setData(tv, yv[1])
        self.cur_pw[0].setData(tv, yv[2])
        self.cur_v[1].setData(tt, yt[0])
        self.cur_ti[0].setData(tt, yt[1])
        self.cur_pw[1].setData(tt, yt[2])
        tmax = self.model.latest_time()
        self.plot_acc.setXRange(max(0.0, tmax - win), max(win, tmax), padding=0)

    def update_status(self) -> None:
        if self.source is None:
            return
        m = self.model
        names = {p.TYPE_IMU: "IMU", p.TYPE_VBUS: "VBUS", p.TYPE_TRIMMER: "Trimmer"}
        parts = [f"{n}: {m.received[t]} mottatt / {m.lost[t]} tapt" for t, n in names.items()]
        text = " | ".join(parts) + f" | CRC-feil: {self.parser.crc_errors} | {self._rate_text}"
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
    ap.add_argument("--screenshot", help="lagre skjermbilde til fil og avslutt (til testing)")
    ap.add_argument("--screenshot-after", type=float, default=4.0, help="sekunder før skjermbilde")
    args = ap.parse_args()

    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow(SIMULATOR if args.simulate else args.port, args.sim_drop, args.sim_corrupt)
    if args.autostart:
        for b in win.stream_btns.values():
            if b.isEnabled():
                b.setChecked(True)
    win.show()
    if args.screenshot:
        def grab() -> None:
            win.grab().save(args.screenshot)
            app.quit()
        QtCore.QTimer.singleShot(int(args.screenshot_after * 1000), grab)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
