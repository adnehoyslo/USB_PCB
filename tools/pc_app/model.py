"""Datamodell uten Qt: tar imot pakker, skalerer, teller tap og holder tidsserier."""
from __future__ import annotations

import threading
import time

import numpy as np

from . import protocol as p
from .estimator import EstimatorConfig, MotionEstimator
from .recorder import Recorder


class Series:
    """Tidsserie med flere kanaler i en forhåndsallokert buffer."""

    def __init__(self, channels: int, capacity: int = 120000) -> None:
        self.t = np.zeros(capacity)
        self.y = np.zeros((channels, capacity))
        self.n = 0
        self._cap = capacity

    def append(self, t: float, values: tuple) -> None:
        if self.n == self._cap:  # kast eldste halvdel
            half = self._cap // 2
            self.t[:half] = self.t[half:]
            self.y[:, :half] = self.y[:, half:]
            self.n = half
        self.t[self.n] = t
        for c, v in enumerate(values):
            self.y[c, self.n] = v
        self.n += 1

    def clear(self) -> None:
        self.n = 0

    def window(self, seconds: float) -> tuple[np.ndarray, np.ndarray]:
        if self.n == 0:
            return self.t[:0], self.y[:, :0]
        t = self.t[:self.n]
        start = np.searchsorted(t, t[-1] - seconds)
        return t[start:].copy(), self.y[:, start:self.n].copy()   # kopi: bufferet kan endres av lesetråden


STREAM_NAMES = {p.TYPE_IMU: "imu", p.TYPE_VBUS: "vbus", p.TYPE_TRIMMER: "trimmer", p.TYPE_IMU_TEMP: "temp"}


class DataModel:
    def __init__(self, capacity: int = 60000) -> None:
        # Lesetråden skriver (handle), GUI-tråden leser. All tilgang til serier/estimat tas under denne låsen.
        self.lock = threading.RLock()
        self.series = {"imu": Series(6, capacity), "vbus": Series(3, capacity), "trimmer": Series(3, capacity),
                       "temp": Series(1, min(capacity, 5000))}
        # Estimat (orientering, lineær akselerasjon, fart) beregnet på PC fra IMU-strømmen
        self.estimator = MotionEstimator(EstimatorConfig(nominal_dt=p.IMU_DT_S))
        self.estimate = None
        self.est_series = Series(10, capacity)   # roll, pitch, yaw, ax, ay, az, vx, vy, vz, fart
        self.latest: dict[str, tuple] = {}          # siste verdi per strøm (til tallvisning)
        self.last_rx: dict[str, float] = {}         # tidspunkt (monotonic) for siste pakke per strøm
        self.received = {t: 0 for t in STREAM_NAMES}
        self.lost = {t: 0 for t in STREAM_NAMES}
        self._last_seq: dict[int, int] = {}
        self.mcu_status: dict | None = None
        self.recorder: Recorder | None = None
        self.t0_ms: int | None = None

    def reset(self) -> None:
        with self.lock:
            for s in self.series.values():
                s.clear()
            for t in STREAM_NAMES:
                self.received[t] = 0
                self.lost[t] = 0
            self._last_seq.clear()
            self.reset_estimator()
            self.est_series.clear()
            self.latest.clear()
            self.last_rx.clear()
            self.t0_ms = None

    def reset_estimator(self) -> None:
        with self.lock:
            self.estimator.reset()
            self.estimate = None

    def start_recording(self, base_dir: str = "recordings") -> str:
        self.stop_recording()
        self.recorder = Recorder(base_dir)
        return str(self.recorder.dir)

    def stop_recording(self) -> None:
        if self.recorder:
            self.recorder.close()
            self.recorder = None

    def handle(self, pkt: p.Packet) -> None:
        with self.lock:
            self._handle(pkt)

    def _handle(self, pkt: p.Packet) -> None:
        if pkt.ptype == p.TYPE_STATUS:
            self.mcu_status = p.decode_status(pkt.payload)
            return
        if pkt.ptype not in STREAM_NAMES:
            return
        # Tapte pakker: SEQ er 8-bit og teller per strøm
        last = self._last_seq.get(pkt.ptype)
        gap = 0
        if last is not None:
            gap = (pkt.seq - last - 1) & 0xFF
            self.lost[pkt.ptype] += gap
        self._last_seq[pkt.ptype] = pkt.seq
        self.received[pkt.ptype] += 1

        if self.t0_ms is None:
            self.t0_ms = pkt.timestamp_ms
        t = (pkt.timestamp_ms - self.t0_ms) / 1000.0
        name = STREAM_NAMES[pkt.ptype]
        if pkt.ptype == p.TYPE_IMU:
            values = p.decode_imu(pkt.payload)
        elif pkt.ptype == p.TYPE_IMU_TEMP:
            values = p.decode_temp(pkt.payload)
        else:
            values = p.decode_power(pkt.ptype, pkt.payload)
        self.series[name].append(t, values)
        if pkt.ptype == p.TYPE_IMU:
            self._run_estimator(t, values, gap)
        self.latest[name] = values
        self.last_rx[name] = time.monotonic()
        if self.recorder:
            self.recorder.write(name, pkt.timestamp_ms, pkt.seq, values)

    def _run_estimator(self, t: float, values: tuple, gap: int) -> None:
        dt = p.IMU_DT_S * (gap + 1)        # tapte pakker = lengre steg
        if dt > 0.1:                        # for langt hull til å integrere over: start estimatet på nytt
            self.estimator.reset()
        e = self.estimator.step(values[:3], values[3:6], dt)
        self.estimate = e
        self.est_series.append(t, (e.roll_deg, e.pitch_deg, e.yaw_deg, *e.lin_acc_world, *e.vel_world, e.speed))

    def latest_time(self) -> float:
        with self.lock:
            return max((s.t[s.n - 1] for s in self.series.values() if s.n), default=0.0)
