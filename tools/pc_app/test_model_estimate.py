"""Estimatet i datamodellen: pakker (med tapte pakker) -> roll/pitch/fart følger sann bevegelse."""
import unittest

import numpy as np

from pc_app import motion_model as mm
from pc_app import protocol as p
from pc_app.model import DataModel


def feed(model, seconds, drop_every=0):
    rng = np.random.default_rng(3)
    seq = 0
    rate = p.IMU_RATE_HZ
    last = None
    for i in range(int(seconds * rate)):
        t = i / rate
        tr = mm.truth(t)
        acc = tr["acc_g"] + rng.normal(0, 0.003, 3)
        gyr = tr["gyro_dps"] + mm.GYRO_BIAS_DPS + rng.normal(0, 0.12, 3)
        raw = (np.concatenate([acc * p.ACC_LSB_PER_G, gyr * p.GYR_LSB_PER_DPS])).round().astype(int)
        pkt = p.Packet(p.TYPE_IMU, seq & 0xFF, int(t * 1000), p.encode_imu(tuple(int(v) for v in raw)))
        seq += 1
        if drop_every and i % drop_every == 0 and i > 0:
            continue                                 # simuler tapt pakke (SEQ-hull)
        model.handle(pkt)
        last = tr
    return last


class ModelEstimateTest(unittest.TestCase):
    def test_estimate_tracks_truth(self):
        model = DataModel()
        tr = feed(model, 20.0)
        e = model.estimate
        self.assertAlmostEqual(e.roll_deg, tr["euler_deg"][0], delta=1.0)
        self.assertAlmostEqual(e.pitch_deg, tr["euler_deg"][1], delta=1.0)
        self.assertLess(e.speed, 0.05)                       # i ro etter første bevegelse
        self.assertGreater(model.est_series.n, 9000)

    def test_survives_packet_loss(self):
        model = DataModel()
        tr = feed(model, 20.0, drop_every=97)
        e = model.estimate
        self.assertAlmostEqual(e.roll_deg, tr["euler_deg"][0], delta=2.0)
        self.assertLess(e.speed, 0.1)

    def test_reset(self):
        model = DataModel()
        feed(model, 8.0)
        model.reset_estimator()
        self.assertIsNone(model.estimate)


if __name__ == "__main__":
    unittest.main()
