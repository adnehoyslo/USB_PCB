"""Lesetråd: leser fra kilden, parser og fyller modellen (inkl. estimatoren) uavhengig av GUI-tegningen.

Da venter ikke nye data på at GUI-tråden er ferdig med å tegne, og forsinkelsen fra kort til skjerm blir
bare USB + (kort) tegnetid.
"""
from __future__ import annotations

import threading
import time

from . import protocol as p
from .model import DataModel


class Reader:
    def __init__(self, source, model: DataModel) -> None:
        self.source = source
        self.model = model
        self.parser = p.PacketParser()
        self.bytes_total = 0
        self.error: str | None = None
        self._io = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="reader", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)

    def write(self, data: bytes) -> None:
        with self._io:
            self.source.write(data)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                with self._io:
                    data = self.source.read()
            except Exception as e:  # noqa: BLE001
                self.error = f"Lesefeil: {e}"
                return
            if not data:
                time.sleep(0.0002)
                continue
            self.bytes_total += len(data)
            for pkt in self.parser.feed(data):
                self.model.handle(pkt)
