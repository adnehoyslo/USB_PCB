import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class GuiSmokeTest(unittest.TestCase):
    def test_all_views_render(self) -> None:
        from PySide6 import QtWidgets
        from pc_app import main as m
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        win = m.MainWindow(m.SIMULATOR)
        for b in win.stream_btns.values():
            b.setChecked(True)
        win.show()
        for view in range(4):
            win.view_box.setCurrentIndex(view)
            t0 = time.time()
            while time.time() - t0 < 1.2:
                app.processEvents()
                time.sleep(0.005)
            img = win.grab()
            self.assertFalse(img.isNull())
        self.assertGreater(win.model.received[1], 500)
        win.disconnect_source()
        win.close()


if __name__ == "__main__":
    unittest.main()
