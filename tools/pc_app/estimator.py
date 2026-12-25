"""Bevegelsesestimat fra IMU-data (akselerasjon + gyro): orientering, vinkelhastighet/-akse, lineær akselerasjon og fart.

To små kalmanfiltre i serie:

1. Orientering: multiplikativt EKF (MEKF) med tilstand [feilvinkel i VERDENSRAMMEN (3), gyro-bias (3)].
   (Feilvinkel i verdensrammen gjør at tyngdekraften per konstruksjon ikke kan flytte yaw.)
   Gyroen driver filteret, akselerometerets tyngdekraftretning retter opp roll/pitch, og når kortet ligger i ro
   brukes «gyro = bias» som måling (det stabiliserer også yaw, som ellers ikke kan observeres uten magnetometer).
2. Fart: tilstand [fart i verden (3), akselerometer-bias (3)]. Lineær akselerasjon = R·(a − bias) − g integreres.
   I ro brukes «fart = 0» (ZUPT) som måling.

Begrensninger (fysikk, ikke feil i koden):
- Yaw har ingen absolutt referanse og vil drive litt under bevegelse. Roll/pitch er absolutte.
- Fart fra akselerometer driver raskt: en tiltfeil på 1° gir ca. 0,17 m/s² feil i lineær akselerasjon.
  Farten er derfor pålitelig bare over korte bevegelser mellom hvileøyeblikk der ZUPT nullstiller den.
- Posisjon beregnes ikke (ville drevet kvadratisk).

Koordinater: verden har z oppover, x/y er fri (yaw = 0 ved start). Kroppsaksene er sensorens X/Y/Z.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, replace

import numpy as np

G = 9.80665
E3 = np.array([0.0, 0.0, 1.0])
DEG = math.pi / 180.0


def skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([aw * bw - ax * bx - ay * by - az * bz,
                     aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw])


def quat_exp(rotvec: np.ndarray) -> np.ndarray:
    angle = float(np.linalg.norm(rotvec))
    if angle < 1e-9:
        q = np.array([1.0, *(0.5 * rotvec)])
    else:
        s = math.sin(angle / 2) / angle
        q = np.array([math.cos(angle / 2), *(rotvec * s)])
    return q / np.linalg.norm(q)


def quat_to_R(q: np.ndarray) -> np.ndarray:
    """Rotasjonsmatrise kropp -> verden."""
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def R_to_euler_deg(R: np.ndarray) -> tuple[float, float, float]:
    """(roll, pitch, yaw) i grader, ZYX-konvensjon (R = Rz(yaw)·Ry(pitch)·Rx(roll))."""
    pitch = math.asin(max(-1.0, min(1.0, -R[2, 0])))
    roll = math.atan2(R[2, 1], R[2, 2])
    yaw = math.atan2(R[1, 0], R[0, 0])
    return roll / DEG, pitch / DEG, yaw / DEG


def quat_from_gravity(acc: np.ndarray) -> np.ndarray:
    """Start-orientering fra tyngdekraftretningen (yaw = 0)."""
    a = acc / np.linalg.norm(acc)
    roll = math.atan2(a[1], a[2])
    pitch = math.atan2(-a[0], math.hypot(a[1], a[2]))
    cr, sr, cp, sp = math.cos(roll / 2), math.sin(roll / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    return np.array([cr * cp, sr * cp, cr * sp, -sr * sp])


@dataclass
class EstimatorConfig:
    # Støy- og prosessparametre (justerbare)
    gyro_noise: float = 4e-4          # rad/s/√Hz (BMI270: ca. 1.4e-4, litt romslig)
    gyro_bias_walk: float = 5e-5      # rad/s/√s
    acc_dir_noise: float = 0.01       # enhetsvektor-støy for tyngderetning i ro
    acc_dir_noise_moving: float = 0.2 # i bevegelse tolkes lineær akselerasjon lett som tilt, så gyroen stoles mest på
    acc_gate_g: float = 0.15          # hopp over tyngde-oppdatering hvis ||a|| avviker mer enn dette fra 1 g
    gyro_zupt_noise: float = 0.15 * DEG   # rad/s, målestøy for «gyro = bias» i ro
    vel_process_acc: float = 0.2      # m/s², romslig pga. orienteringsfeil
    acc_bias_walk: float = 1e-3       # m/s²/√s
    zupt_noise: float = 0.01          # m/s
    # Hviledeteksjon
    still_window: int = 100           # samples (200 ms ved 500 Hz)
    still_acc_std_g: float = 0.015
    still_gyro_std_dps: float = 0.6
    still_gyro_mean_dps: float = 1.0
    still_gyro_mean_start_dps: float = 5.0   # første sekunder, før biasen er estimert
    still_gyro_drift_dps: float = 0.3        # maks endring i snitt-gyro mellom første og andre halvdel av vinduet
    start_phase_samples: int = 1500
    nominal_dt: float = 1 / 500


@dataclass
class Estimate:
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    yaw_deg: float = 0.0
    quat: tuple = (1.0, 0.0, 0.0, 0.0)          # kropp -> verden (w, x, y, z)
    omega_dps: tuple = (0.0, 0.0, 0.0)          # bias-korrigert vinkelhastighet i kroppsakser
    rate_dps: float = 0.0                       # |ω|
    axis_body: tuple = (0.0, 0.0, 1.0)          # rotasjonsakse (enhetsvektor) i kroppsakser
    axis_world: tuple = (0.0, 0.0, 1.0)
    lin_acc_world: tuple = (0.0, 0.0, 0.0)      # m/s², tyngdekraft fjernet
    vel_world: tuple = (0.0, 0.0, 0.0)          # m/s
    speed: float = 0.0
    gyro_bias_dps: tuple = (0.0, 0.0, 0.0)
    stationary: bool = True


class MotionEstimator:
    def __init__(self, config: EstimatorConfig | None = None) -> None:
        self.cfg = config or EstimatorConfig()
        self.reset()

    def reset(self) -> None:
        self._initialized = False
        self.q = np.array([1.0, 0.0, 0.0, 0.0])
        self.b = np.zeros(3)
        self.P = np.diag([0.1 ** 2, 0.1 ** 2, 0.01 ** 2] + [0.05 ** 2] * 3)   # yaw defineres som 0 ved start
        self.v = np.zeros(3)
        self.ba = np.zeros(3)
        self.Pv = np.diag([1.0 ** 2] * 3 + [0.2 ** 2] * 3)
        n = self.cfg.still_window
        self._acc_norm = deque(maxlen=n)
        self._gyro = deque(maxlen=n)
        self._count = 0
        self.est = Estimate()

    # --- Hjelpere ---
    def _is_still(self) -> bool:
        c = self.cfg
        if len(self._acc_norm) < c.still_window:
            return False
        a = np.fromiter(self._acc_norm, float)
        g = np.array(self._gyro)
        if a.std() > c.still_acc_std_g:
            return False
        if g.std(axis=0).max() > c.still_gyro_std_dps:
            return False
        half = len(g) // 2
        if np.abs(g[:half].mean(axis=0) - g[half:].mean(axis=0)).max() > c.still_gyro_drift_dps:
            return False  # rotasjonen akselererer/bremser: ikke i ro
        # De første sekundene er biasen ukjent, så vi tillater større avvik (antar at kortet starter i ro)
        limit = c.still_gyro_mean_start_dps if self._count < c.start_phase_samples else c.still_gyro_mean_dps
        return float(np.linalg.norm(g.mean(axis=0) - self.b / DEG)) < limit

    # --- Ett steg ---
    def step(self, acc_g, gyro_dps, dt: float | None = None) -> Estimate:
        """acc_g: [g], gyro_dps: [°/s], begge i kroppsakser. dt i sekunder (standard: nominelt sampleintervall)."""
        c = self.cfg
        dt = c.nominal_dt if dt is None else dt
        acc_g = np.asarray(acc_g, float)
        gyro_dps = np.asarray(gyro_dps, float)
        acc = acc_g * G
        gyro = gyro_dps * DEG

        if not self._initialized:
            self.q = quat_from_gravity(acc)
            self._initialized = True

        self._acc_norm.append(float(np.linalg.norm(acc_g)))
        self._gyro.append(gyro_dps)
        self._count += 1
        still = self._is_still()

        # ---- 1) Orientering: propagering ----
        w = gyro - self.b
        self.q = quat_mul(self.q, quat_exp(w * dt))
        self.q /= np.linalg.norm(self.q)
        Phi = np.eye(6)
        Phi[:3, 3:] = -quat_to_R(self.q) * dt      # biasfeil roterer verdens-feilvinkelen
        Q = np.diag([c.gyro_noise ** 2 * dt] * 3 + [c.gyro_bias_walk ** 2 * dt] * 3)
        self.P = Phi @ self.P @ Phi.T + Q

        # ---- Orientering: tyngde-måling ----
        norm = float(np.linalg.norm(acc_g))
        dev = abs(norm - 1.0)
        if dev < c.acc_gate_g:
            R = quat_to_R(self.q)
            h = R[2, :]                               # R^T e3 = predikert tyngderetning i kroppsakser
            H = np.zeros((3, 6))
            H[:, :3] = R.T @ skew(E3)                 # tredje kolonne er null: yaw påvirkes aldri
            sigma = c.acc_dir_noise if still else c.acc_dir_noise_moving
            r = sigma ** 2 * (1.0 + (dev / 0.03) ** 2)
            self._update(H, acc_g / norm - h, r)

        # ---- Orientering: «gyro = bias» i ro (hvert 10. sample, billigere) ----
        if still and self._count % 10 == 0:
            H = np.zeros((3, 6))
            H[:, 3:] = np.eye(3)
            self._update(H, gyro - self.b, c.gyro_zupt_noise ** 2)

        # ---- 2) Fart ----
        R = quat_to_R(self.q)
        a_lin = R @ (acc - self.ba) - G * E3
        self.v = self.v + a_lin * dt
        F = np.eye(6)
        F[:3, 3:] = -R * dt
        Qv = np.diag([(c.vel_process_acc * dt) ** 2] * 3 + [c.acc_bias_walk ** 2 * dt] * 3)
        self.Pv = F @ self.Pv @ F.T + Qv
        if still:
            Hv = np.zeros((3, 6))
            Hv[:, :3] = np.eye(3)
            S = Hv @ self.Pv @ Hv.T + np.eye(3) * c.zupt_noise ** 2
            K = self.Pv @ Hv.T @ np.linalg.inv(S)
            dx = K @ (0.0 - self.v)
            self.v = self.v + dx[:3]
            self.ba = self.ba + dx[3:]
            IKH = np.eye(6) - K @ Hv
            self.Pv = IKH @ self.Pv @ IKH.T + K @ (np.eye(3) * c.zupt_noise ** 2) @ K.T

        # ---- Utdata ----
        e = self.est
        e.roll_deg, e.pitch_deg, e.yaw_deg = R_to_euler_deg(R)
        e.quat = tuple(float(x) for x in self.q)
        w_dps = w / DEG
        e.omega_dps = tuple(float(x) for x in w_dps)
        rate = float(np.linalg.norm(w_dps))
        e.rate_dps = rate
        if rate > 3.0:  # under ca. 3 °/s er aksen bare støy; behold forrige
            axis_b = w / np.linalg.norm(w)
            e.axis_body = tuple(float(x) for x in axis_b)
            e.axis_world = tuple(float(x) for x in R @ axis_b)
        e.lin_acc_world = tuple(float(x) for x in a_lin)
        e.vel_world = tuple(float(x) for x in self.v)
        e.speed = float(np.linalg.norm(self.v))
        e.gyro_bias_dps = tuple(float(x) for x in self.b / DEG)
        e.stationary = still
        return replace(e)   # kopi, slik at kaller kan lagre resultatene

    def _update(self, H: np.ndarray, y: np.ndarray, r: float) -> None:
        S = H @ self.P @ H.T + np.eye(3) * r
        K = self.P @ H.T @ np.linalg.inv(S)
        dx = K @ y
        self.q = quat_mul(quat_exp(dx[:3]), self.q)   # feilvinkelen er i verdensrammen
        self.q /= np.linalg.norm(self.q)
        self.b = self.b + dx[3:]
        IKH = np.eye(6) - K @ H
        self.P = IKH @ self.P @ IKH.T + K @ (np.eye(3) * r) @ K.T

