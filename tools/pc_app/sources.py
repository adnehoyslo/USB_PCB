"""Datakilder: ekte seriell port og en simulator som oppfører seg som kortet."""
from __future__ import annotations

import math
import random
import time

from . import motion_model
from . import protocol as p

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pyserial er valgfritt når man bare kjører simulatoren
    serial = None
    list_ports = None


def available_ports() -> list[str]:
    if list_ports is None:
        return []
    return [port.device for port in list_ports.comports()]


class SerialSource:
    def __init__(self, port: str, baud: int = 115200) -> None:
        if serial is None:
            raise RuntimeError("pyserial er ikke installert (pip install pyserial)")
        # USB CDC ignorerer baudrate, men pyserial krever en verdi.
        self._ser = serial.Serial(port, baud, timeout=0.002, write_timeout=1)

    def read(self) -> bytes:
        # Blokkerer maks 2 ms og returnerer så snart første byte kommer (lesetråden bruker dette i stedet for polling)
        return self._ser.read(max(1, self._ser.in_waiting))

    def write(self, data: bytes) -> None:
        self._ser.write(data)

    def close(self) -> None:
        self._ser.close()


class SimulatorSource:
    """Genererer pakker i samme byte-format som firmwaren, i sanntid.

    Mottar kommandoer (SET_STREAMS/GET_STATUS) og sender bare aktive strømmer, akkurat som MCU-en.
    drop_prob / corrupt_prob brukes til å teste tapsdeteksjon og CRC-håndtering.
    """

    IMU_HZ = 500
    VBUS_HZ = 100
    TRIMMER_HZ = 50

    def __init__(self, drop_prob: float = 0.0, corrupt_prob: float = 0.0, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._t0 = time.monotonic()
        self._next = {p.TYPE_IMU: 0.0, p.TYPE_VBUS: 0.0, p.TYPE_TRIMMER: 0.0, p.TYPE_IMU_TEMP: 0.0}
        self._period = {p.TYPE_IMU: 1 / self.IMU_HZ, p.TYPE_VBUS: 1 / self.VBUS_HZ, p.TYPE_TRIMMER: 1 / self.TRIMMER_HZ, p.TYPE_IMU_TEMP: 1.0}
        self._seq = {p.TYPE_IMU: 0, p.TYPE_VBUS: 0, p.TYPE_TRIMMER: 0, p.TYPE_IMU_TEMP: 0, p.TYPE_STATUS: 0}
        self._active = 0
        self._cmd_buf = bytearray()
        self._pending_status = False
        self._drop = drop_prob
        self._corrupt = corrupt_prob

    # --- Kommandoer ---
    def write(self, data: bytes) -> None:
        self._cmd_buf.extend(data)
        buf = self._cmd_buf
        while len(buf) >= 4:
            if buf[0] != p.START_RX:
                del buf[0]
                continue
            if p.crc8(bytes(buf[1:3])) != buf[3]:
                del buf[0]
                continue
            cmd, arg = buf[1], buf[2]
            del buf[:4]
            if cmd == p.CMD_SET_STREAMS:
                self._active = arg & 0x0F
                now = time.monotonic() - self._t0
                for t in self._next:  # start strømmene "nå", ikke med etterslep
                    self._next[t] = now
                self._pending_status = True
            elif cmd == p.CMD_GET_STATUS:
                self._pending_status = True

    # --- Dataproduksjon ---
    def _emit(self, ptype: int, ts_ms: int, payload: bytes, out: bytearray) -> None:
        seq = self._seq[ptype]
        self._seq[ptype] = (seq + 1) & 0xFF
        if self._rng.random() < self._drop:
            return
        pkt = bytearray(p.build_packet(ptype, seq, ts_ms, payload))
        if self._rng.random() < self._corrupt:
            pkt[self._rng.randrange(1, len(pkt))] ^= 0x5A
        out.extend(pkt)

    def _imu_payload(self, t: float) -> bytes:
        """Fysisk konsistent bevegelse (se motion_model): hvile, så en glatt flytting og vridning, osv."""
        g = p.ACC_LSB_PER_G
        n = lambda s: self._rng.gauss(0, s)
        tr = motion_model.truth(t)
        ax, ay, az = (float(tr["acc_g"][i]) + n(0.003) for i in range(3))
        bias = motion_model.GYRO_BIAS_DPS
        gx, gy, gz = (float(tr["gyro_dps"][i] + bias[i]) + n(0.12) for i in range(3))
        clamp = lambda v: max(-32768, min(32767, int(v)))
        return p.encode_imu((clamp(ax * g), clamp(ay * g), clamp(az * g),
                             clamp(gx * p.GYR_LSB_PER_DPS), clamp(gy * p.GYR_LSB_PER_DPS), clamp(gz * p.GYR_LSB_PER_DPS)))

    def _power_payload(self, ptype: int, t: float) -> bytes:
        if ptype == p.TYPE_VBUS:
            volts = 5.0 + 0.05 * math.sin(2 * math.pi * 0.7 * t) + self._rng.gauss(0, 0.005)
            ma = 250 + 120 * math.sin(2 * math.pi * 0.25 * t) + self._rng.gauss(0, 3)
            lsb = p.VBUS_CURRENT_MA_PER_LSB
        else:
            volts = 3.3 + 0.02 * math.sin(2 * math.pi * 0.5 * t) + self._rng.gauss(0, 0.003)
            ma = 25 + 15 * math.sin(2 * math.pi * 0.15 * t) + self._rng.gauss(0, 0.3)
            lsb = p.TRIMMER_CURRENT_MA_PER_LSB
        v_raw = int(volts / p.VBUS_V_PER_LSB)
        i_raw = int(ma / lsb)
        p_raw = int(volts * ma / (lsb * p.POWER_LSB_FACTOR))
        return p.encode_power(v_raw, max(-32768, min(32767, i_raw)), min(65535, p_raw))

    def read(self) -> bytes:
        now = time.monotonic() - self._t0
        ts = int(now * 1000)
        out = bytearray()
        for ptype, stream in ((p.TYPE_IMU, p.STREAM_IMU), (p.TYPE_IMU_TEMP, p.STREAM_IMU),
                              (p.TYPE_VBUS, p.STREAM_VBUS), (p.TYPE_TRIMMER, p.STREAM_TRIMMER)):
            if not self._active & stream:
                continue
            while self._next[ptype] <= now:
                t = self._next[ptype]
                if ptype == p.TYPE_IMU:
                    payload = self._imu_payload(t)
                elif ptype == p.TYPE_IMU_TEMP:
                    payload = p.encode_temp(28.0 + 0.5 * math.sin(2 * math.pi * 0.02 * t) + self._rng.gauss(0, 0.05))
                else:
                    payload = self._power_payload(ptype, t)
                self._emit(ptype, int(t * 1000), payload, out)
                self._next[ptype] += self._period[ptype]
        if self._pending_status:
            self._pending_status = False
            seq = self._seq[p.TYPE_STATUS]
            self._seq[p.TYPE_STATUS] = (seq + 1) & 0xFF
            flags = 1 if self._active & p.STREAM_SD_LOG else 0
            payload = bytes([self._active, flags]) + bytes(6)
            out.extend(p.build_packet(p.TYPE_STATUS, seq, ts, payload))
        return bytes(out)

    def close(self) -> None:
        pass
