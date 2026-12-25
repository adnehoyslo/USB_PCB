"""Skriver mottatte data til CSV på PC-siden (én fil per strøm)."""
from __future__ import annotations

import csv
import time
from pathlib import Path


class Recorder:
    HEADERS = {
        "imu": ["t_ms", "seq", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"],
        "vbus": ["t_ms", "seq", "v_V", "i_mA", "p_mW"],
        "trimmer": ["t_ms", "seq", "v_V", "i_mA", "p_mW"],
        "temp": ["t_ms", "seq", "temp_C"],
    }

    def __init__(self, base_dir: str | Path = "recordings") -> None:
        self.dir = Path(base_dir) / time.strftime("%Y%m%d_%H%M%S")
        self.dir.mkdir(parents=True, exist_ok=True)
        self._files: dict[str, tuple] = {}
        self.rows = 0

    def write(self, stream: str, t_ms: int, seq: int, values: tuple) -> None:
        if stream not in self._files:
            f = open(self.dir / f"{stream}.csv", "w", newline="")
            w = csv.writer(f)
            w.writerow(self.HEADERS[stream])
            self._files[stream] = (f, w)
        self._files[stream][1].writerow([t_ms, seq, *(f"{v:.6g}" for v in values)])
        self.rows += 1

    def close(self) -> None:
        for f, _ in self._files.values():
            f.close()
        self._files.clear()
