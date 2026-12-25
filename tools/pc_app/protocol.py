"""Pakkeformat mellom STM32 og PC. Må holdes likt med App/Protocol/Packet.hpp."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator, Optional

START_TX = 0xAA
START_RX = 0xBB

TYPE_IMU = 0x01
TYPE_VBUS = 0x02
TYPE_TRIMMER = 0x03
TYPE_IMU_TEMP = 0x04
TYPE_STATUS = 0x10

PAYLOAD_SIZE = {TYPE_IMU: 12, TYPE_VBUS: 6, TYPE_TRIMMER: 6, TYPE_IMU_TEMP: 2, TYPE_STATUS: 8}

STREAM_IMU = 1 << 0
STREAM_VBUS = 1 << 1
STREAM_TRIMMER = 1 << 2
STREAM_SD_LOG = 1 << 3

CMD_SET_STREAMS = 0x01
CMD_GET_STATUS = 0x02

HEADER_SIZE = 7

IMU_RATE_HZ = 500            # må samsvare med TIM7 i firmware (App.cpp: IMU_SAMPLE_PERIOD_MS)
IMU_DT_S = 1.0 / IMU_RATE_HZ


def crc8(data: bytes, crc: int = 0) -> int:
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def build_packet(ptype: int, seq: int, timestamp_ms: int, payload: bytes) -> bytes:
    if len(payload) != PAYLOAD_SIZE[ptype]:
        raise ValueError("feil payload-lengde")
    body = bytes([ptype, seq & 0xFF]) + struct.pack("<I", timestamp_ms & 0xFFFFFFFF) + payload
    return bytes([START_TX]) + body + bytes([crc8(body)])


def build_command(cmd: int, arg: int) -> bytes:
    body = bytes([cmd, arg & 0xFF])
    return bytes([START_RX]) + body + bytes([crc8(body)])


@dataclass
class Packet:
    ptype: int
    seq: int
    timestamp_ms: int
    payload: bytes


class PacketParser:
    """Strøm-parser med resynkronisering. Mat inn vilkårlige byte-biter med feed()."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors = 0
        self.resync_bytes = 0  # byte som ble kastet mens vi lette etter ny startbyte

    def feed(self, data: bytes) -> Iterator[Packet]:
        self._buf.extend(data)
        buf = self._buf
        while True:
            # Finn startbyte
            idx = buf.find(bytes([START_TX]))
            if idx < 0:
                self.resync_bytes += len(buf)
                buf.clear()
                return
            if idx > 0:
                self.resync_bytes += idx
                del buf[:idx]
            if len(buf) < 2:
                return
            ptype = buf[1]
            size = PAYLOAD_SIZE.get(ptype)
            if size is None:
                # Ukjent type: dette var ikke en ekte startbyte
                self.resync_bytes += 1
                del buf[:1]
                continue
            total = HEADER_SIZE + size + 1
            if len(buf) < total:
                return
            if crc8(bytes(buf[1:total - 1])) != buf[total - 1]:
                self.crc_errors += 1
                self.resync_bytes += 1
                del buf[:1]  # prøv neste mulige startbyte
                continue
            seq = buf[2]
            ts = struct.unpack_from("<I", buf, 3)[0]
            payload = bytes(buf[HEADER_SIZE:HEADER_SIZE + size])
            del buf[:total]
            yield Packet(ptype, seq, ts, payload)


# --- Dekoding og skalering (rådata -> fysiske enheter) ---
ACC_LSB_PER_G = 4096.0       # ±8 g (antatt, verifiser mot BMI270-databladet)
GYR_LSB_PER_DPS = 16.4       # ±2000 dps (antatt, verifiser mot BMI270-databladet)
VBUS_V_PER_LSB = 1.6e-3      # INA236 bus voltage LSB = 1.6 mV
VBUS_CURRENT_MA_PER_LSB = 0.015259   # Current_LSB for VBUS-måleren
TRIMMER_CURRENT_MA_PER_LSB = 0.00390625
POWER_LSB_FACTOR = 32        # INA236: Power_LSB = 32 * Current_LSB


def decode_imu(payload: bytes) -> tuple[float, float, float, float, float, float]:
    ax, ay, az, gx, gy, gz = struct.unpack("<6h", payload)
    return (ax / ACC_LSB_PER_G, ay / ACC_LSB_PER_G, az / ACC_LSB_PER_G,
            gx / GYR_LSB_PER_DPS, gy / GYR_LSB_PER_DPS, gz / GYR_LSB_PER_DPS)


def decode_power(ptype: int, payload: bytes) -> tuple[float, float, float]:
    """Returnerer (V, mA, mW)."""
    v, i, p = struct.unpack("<HhH", payload)
    lsb = VBUS_CURRENT_MA_PER_LSB if ptype == TYPE_VBUS else TRIMMER_CURRENT_MA_PER_LSB
    return v * VBUS_V_PER_LSB, i * lsb, p * lsb * POWER_LSB_FACTOR


def decode_temp(payload: bytes) -> tuple[float]:
    """BMI270-temperatur i °C. Ugyldig måling (-32768) gir NaN."""
    (raw,) = struct.unpack("<h", payload)
    return (float("nan") if raw == -32768 else raw / 512.0 + 23.0,)


def encode_temp(celsius: float) -> bytes:
    return struct.pack("<h", int(round((celsius - 23.0) * 512)))


def decode_status(payload: bytes) -> dict:
    active, flags, dropped, sd_dropped = struct.unpack_from("<BBHH", payload)
    return {"active": active, "flags": flags, "dropped": dropped, "sd_dropped": sd_dropped,
            "sd_open": bool(flags & 1), "sd_error": bool(flags & 2)}


def encode_imu(values: tuple[int, ...]) -> bytes:
    return struct.pack("<6h", *values)


def encode_power(v: int, i: int, p: int) -> bytes:
    return struct.pack("<HhH", v, i, p)
