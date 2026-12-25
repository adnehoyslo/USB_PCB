"""Fysisk konsistent testbevegelse: kortet hviler 6 s, flyttes og vris i 2 s (glatt), hviler, og går tilbake osv.

Gir sann akselerasjon/gyro (slik BMI270 ville målt det), sann orientering og sann fart. Brukes av simulatoren og testene.
"""
from __future__ import annotations

import math

import numpy as np

G = 9.80665
CYCLE_S = 8.0
MOVE_S = 2.0
START_REST_S = 6.0
GYRO_BIAS_DPS = np.array([0.5, -0.3, 0.2])


def _progress(t: float) -> tuple[float, float, float]:
    """Glatt (minimum-jerk) fremdrift f(t) i [0,1] som veksler fram/tilbake, med f' og f''."""
    t = t - START_REST_S
    if t < 0:
        return 0.0, 0.0, 0.0       # starter i ro, slik at filteret kan kalibrere gyro-bias
    k = int(t // CYCLE_S)
    u = min(max((t - k * CYCLE_S) / MOVE_S, 0.0), 1.0)
    p = 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5
    dp = (30 * u ** 2 - 60 * u ** 3 + 30 * u ** 4) / MOVE_S
    ddp = (60 * u - 180 * u ** 2 + 120 * u ** 3) / MOVE_S ** 2
    return (p, dp, ddp) if k % 2 == 0 else (1 - p, -dp, -ddp)


def euler_to_R(roll: float, pitch: float, yaw: float) -> np.ndarray:
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


def _R_at(t: float) -> np.ndarray:
    f = _progress(t)[0]
    return euler_to_R(math.radians(30) * f, math.radians(20) * f, math.radians(60) * f)


def truth(t: float) -> dict:
    """Sann tilstand ved tid t: acc_g (kropp), gyro_dps (kropp, uten bias), euler_deg, vel_world, speed."""
    f, df, ddf = _progress(t)
    R = _R_at(t)
    a_world = np.array([0.5, 0.2, 0.0]) * ddf
    v_world = np.array([0.5, 0.2, 0.0]) * df
    h = 1e-4
    S = R.T @ (_R_at(t + h) - _R_at(t - h)) / (2 * h)     # [ω]× i kroppsakser
    omega = np.array([S[2, 1], S[0, 2], S[1, 0]])
    acc_g = R.T @ (a_world + np.array([0, 0, G])) / G
    return {"acc_g": acc_g, "gyro_dps": np.degrees(omega), "euler_deg": (30 * f, 20 * f, 60 * f),
            "vel_world": v_world, "speed": float(np.linalg.norm(v_world)), "moving": df != 0.0}
