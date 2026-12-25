"""Plotter .bin-loggfiler fra SD-kortet (LOGnnn.BIN).

Start:  python3 -m pc_app.log_viewer LOG001.BIN     (fra tools/)
        python3 -m pc_app.log_viewer                (åpner filvelger; du kan også dra en fil inn i vinduet)
Zoom med musehjulet, dra for å panorere, høyreklikk for flere valg. Alle grafene følger samme tidsakse.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from . import protocol as p
from .main import COLORS, NumbersPage, make_plot  # noqa: F401 (gjenbruker utseendet fra live-programmet)
from .model import STREAM_NAMES, DataModel


class LogStats:
    def __init__(self) -> None:
        self.packets = 0
        self.lost = 0
        self.crc_errors = 0
        self.duration_s = 0.0
        self.per_stream: dict[str, int] = {}


def load_log(path: str | Path) -> tuple[DataModel, LogStats]:
    """Leser en hel loggfil. Gir datamodellen (alle målinger) og litt statistikk."""
    data = Path(path).read_bytes()
    # Hver pakke er minst 10 byte, så dette er en øvre grense for antall punkter per strøm
    model = DataModel(capacity=len(data) // 10 + 1000)
    parser = p.PacketParser()
    for pkt in parser.feed(data):
        model.handle(pkt)
    stats = LogStats()
    stats.packets = sum(model.received.values())
    stats.lost = sum(model.lost.values())
    stats.crc_errors = parser.crc_errors
    stats.per_stream = {name: model.received[t] for t, name in STREAM_NAMES.items()}
    stats.duration_s = max((s.t[s.n - 1] - s.t[0] for s in model.series.values() if s.n > 1), default=0.0)
    return model, stats


class LogViewer(QtWidgets.QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("USB_PCB loggviser")
        self.resize(1300, 850)
        self.setAcceptDrops(True)

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)

        top = QtWidgets.QHBoxLayout()
        self.open_btn = QtWidgets.QPushButton("Åpne loggfil …")
        self.reset_btn = QtWidgets.QPushButton("Vis hele")
        self.info = QtWidgets.QLabel("Ingen fil åpnet (dra en .BIN-fil hit eller trykk «Åpne»)")
        top.addWidget(self.open_btn)
        top.addWidget(self.reset_btn)
        top.addWidget(self.info, 1)
        root.addLayout(top)

        c = COLORS
        self.plot_acc, self.cur_acc = make_plot("Akselerasjon", "g", ["X", "Y", "Z"], c[:3])
        self.plot_gyr, self.cur_gyr = make_plot("Gyro", "°/s", ["X", "Y", "Z"], c[:3])
        self.plot_vi, self.cur_vi = make_plot("Strøm VBUS", "mA", ["VBUS"], [c[0]])
        self.plot_ti, self.cur_ti = make_plot("Strøm Trimmer", "mA", ["Trimmer"], [c[1]])
        self.plot_v, self.cur_v = make_plot("Spenning", "V", ["VBUS", "Trimmer"], [c[0], c[1]])
        self.plot_pw, self.cur_pw = make_plot("Effekt", "mW", ["VBUS", "Trimmer"], [c[0], c[1]])
        self.plot_temp, self.cur_temp = make_plot("Temperatur (BMI270)", "°C", ["Temp"], [c[2]])
        self.plots = [self.plot_acc, self.plot_gyr, self.plot_vi, self.plot_ti, self.plot_v, self.plot_pw, self.plot_temp]

        grid = QtWidgets.QGridLayout()
        for i, w in enumerate(self.plots[:6]):
            grid.addWidget(w, i // 2, i % 2)
        grid.addWidget(self.plot_temp, 3, 0, 1, 2)
        for r in range(3):
            grid.setRowStretch(r, 2)
        grid.setRowStretch(3, 1)
        root.addLayout(grid, 1)

        self._syncing = False
        self._t_range = (0.0, 1.0)
        for w in self.plots:
            w.enableAutoRange(axis="x", enable=False)  # x settes fra hele filens tidsrom (se show_all)
            w.setClipToView(True)
            w.setDownsampling(auto=True, mode="peak")  # raskt også for lange logger
            # Egen synkronisering av tidsaksen (setXLink ga feil på den brede temperaturgrafen)
            w.sigXRangeChanged.connect(self._sync_x)

        self.open_btn.clicked.connect(self.choose_file)
        self.reset_btn.clicked.connect(self.show_all)

    def choose_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Åpne loggfil", "", "Loggfiler (*.bin *.BIN);;Alle filer (*)")
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        try:
            model, stats = load_log(path)
        except Exception as e:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Kunne ikke lese filen", str(e))
            return
        s = model.series
        for k in range(3):
            self.cur_acc[k].setData(s["imu"].t[:s["imu"].n], s["imu"].y[k, :s["imu"].n])
            self.cur_gyr[k].setData(s["imu"].t[:s["imu"].n], s["imu"].y[3 + k, :s["imu"].n])
        for name, curves_v, curves_i, curves_p, idx in (("vbus", self.cur_v, self.cur_vi, self.cur_pw, 0),
                                                         ("trimmer", self.cur_v, self.cur_ti, self.cur_pw, 1)):
            ser = s[name]
            t = ser.t[:ser.n]
            curves_v[idx].setData(t, ser.y[0, :ser.n])
            curves_i[0].setData(t, ser.y[1, :ser.n])
            curves_p[idx].setData(t, ser.y[2, :ser.n])
        ser = s["temp"]
        self.cur_temp[0].setData(ser.t[:ser.n], ser.y[0, :ser.n])
        times = [(ser.t[0], ser.t[ser.n - 1]) for ser in s.values() if ser.n]
        self._t_range = (min(a for a, _ in times), max(b for _, b in times)) if times else (0.0, 1.0)
        self.show_all()

        counts = ", ".join(f"{n}: {c}" for n, c in stats.per_stream.items() if c)
        self.info.setText(f"{Path(path).name} | {stats.duration_s:.1f} s | {counts or 'ingen data'} | "
                          f"tapt: {stats.lost}, CRC-feil: {stats.crc_errors}")
        self.setWindowTitle(f"USB_PCB loggviser – {Path(path).name}")

    def _sync_x(self, view, rng) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            for w in self.plots:
                if w.getViewBox() is not view:
                    w.setXRange(rng[0], rng[1], padding=0)
        finally:
            self._syncing = False

    def show_all(self) -> None:
        t0, t1 = self._t_range
        self.plot_acc.setXRange(t0, t1 if t1 > t0 else t0 + 1, padding=0.01)
        for w in self.plots:
            w.enableAutoRange(axis="y", enable=True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            self.open_file(urls[0].toLocalFile())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="loggfil (LOGnnn.BIN)")
    ap.add_argument("--screenshot", help="lagre skjermbilde og avslutt (til testing)")
    args = ap.parse_args()

    app = QtWidgets.QApplication(sys.argv)
    win = LogViewer()
    win.show()
    if args.file:
        win.open_file(args.file)
    if args.screenshot:
        def grab() -> None:
            win.grab().save(args.screenshot)
            app.quit()
        QtCore.QTimer.singleShot(1500, grab)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
