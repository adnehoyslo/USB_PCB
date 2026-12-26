import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class ModelTest(unittest.TestCase):
    def test_all_models_both_detail_levels(self) -> None:
        from PySide6 import QtGui
        QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
        from pc_app.models3d import MODEL_BUILDERS, get_model
        for name in MODEL_BUILDERS:
            lo, hi = get_model(name, False), get_model(name, True)
            self.assertGreater(len(hi.corners), len(lo.corners))
            self.assertEqual(hi.vnormals.shape, (len(hi.corners), 4, 3))
            self.assertEqual(hi.uv.shape, (len(hi.corners), 4, 2))
            self.assertTrue(np.isfinite(hi.vnormals).all())
            self.assertIsNotNone(hi.atlas)


import numpy as np  # noqa: E402

if __name__ == "__main__":
    unittest.main()
