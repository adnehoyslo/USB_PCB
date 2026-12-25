import time
import unittest

import numpy as np

from pc_app import protocol as p
from pc_app.model import DataModel
from pc_app.reader import Reader
from pc_app.sources import SimulatorSource


class ReaderTest(unittest.TestCase):
    def test_thread_fills_model(self) -> None:
        model = DataModel()
        r = Reader(SimulatorSource(seed=1), model)
        r.start()
        r.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_IMU))
        time.sleep(1.0)
        r.stop()
        self.assertIsNone(r.error)
        self.assertGreater(model.received[p.TYPE_IMU], 400)
        self.assertEqual(model.lost[p.TYPE_IMU], 0)
        with model.lock:
            t, y = model.series["imu"].window(5)
        self.assertEqual(y.shape[0], 6)
        self.assertEqual(len(t), y.shape[1])


class ExtrapolationTest(unittest.TestCase):
    def test_rodrigues_and_prediction(self) -> None:
        from pc_app.scene3d import _rodrigues
        R = _rodrigues(np.array([0, 0, np.pi / 2]))
        np.testing.assert_allclose(R @ [1, 0, 0], [0, 1, 0], atol=1e-12)
        np.testing.assert_allclose(_rodrigues(np.zeros(3)), np.eye(3))


if __name__ == "__main__":
    unittest.main()
