import math
import unittest

import numpy as np

from pc_app import motion_model as mm
from pc_app.estimator import MotionEstimator


def run(seconds=40.0, hz=500, seed=1):
    rng = np.random.default_rng(seed)
    est = MotionEstimator()
    out = []
    for i in range(int(seconds * hz)):
        t = i / hz
        tr = mm.truth(t)
        acc = tr["acc_g"] + rng.normal(0, 0.003, 3)
        gyr = tr["gyro_dps"] + mm.GYRO_BIAS_DPS + rng.normal(0, 0.12, 3)
        e = est.step(acc, gyr)
        out.append((t, e, tr))
    return out


class EstimatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run()

    def test_roll_pitch_error(self):
        errs = [max(abs(e.roll_deg - tr["euler_deg"][0]), abs(e.pitch_deg - tr["euler_deg"][1])) for t, e, tr in self.out if t > 5]
        self.assertLess(float(np.sqrt(np.mean(np.square(errs)))), 2.0)

    def test_yaw_drift_bounded(self):
        errs = [abs((e.yaw_deg - tr["euler_deg"][2] + 180) % 360 - 180) for t, e, tr in self.out if t > 5]
        self.assertLess(max(errs), 15.0)

    def test_speed_zero_at_rest(self):
        rest = [e.speed for t, e, tr in self.out if t > 5 and not tr["moving"] and (t % mm.CYCLE_S) > mm.MOVE_S + 1.0]
        self.assertLess(max(rest), 0.05)

    def test_velocity_during_motion(self):
        err = [np.linalg.norm(np.array(e.vel_world) - tr["vel_world"]) for t, e, tr in self.out if t > 5 and tr["moving"]]
        self.assertLess(float(np.sqrt(np.mean(np.square(err)))), 0.15)

    def test_gyro_bias_estimated(self):
        e = self.out[-1][1]
        self.assertTrue(np.allclose(e.gyro_bias_dps, mm.GYRO_BIAS_DPS, atol=0.25))

    def test_rotation_axis(self):
        # I bevegelsen roterer kortet om en fast akse i verdensrammen? Kroppsaksen skal i alle fall være en enhetsvektor.
        axes = [np.linalg.norm(e.axis_body) for t, e, tr in self.out if t > 5]
        self.assertTrue(np.allclose(axes, 1.0, atol=1e-6))


if __name__ == "__main__":
    unittest.main()
