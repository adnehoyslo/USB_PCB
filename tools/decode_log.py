"""Gjør en LOGnnn.BIN fra SD-kortet om til CSV (imu.csv, vbus.csv, trimmer.csv ved siden av filen).

Bruk:  python3 decode_log.py LOG001.BIN
"""
import sys
from pathlib import Path

from pc_app import protocol as p
from pc_app.recorder import Recorder


def main(path: str) -> None:
    data = Path(path).read_bytes()
    parser = p.PacketParser()
    out_dir = Path(path).resolve().parent
    rec = Recorder(out_dir / (Path(path).stem + "_csv"))
    names = {p.TYPE_IMU: "imu", p.TYPE_VBUS: "vbus", p.TYPE_TRIMMER: "trimmer", p.TYPE_IMU_TEMP: "temp"}
    last, lost, n = {}, 0, 0
    for pkt in parser.feed(data):
        if pkt.ptype not in names:
            continue
        if pkt.ptype in last:
            lost += (pkt.seq - last[pkt.ptype] - 1) & 0xFF
        last[pkt.ptype] = pkt.seq
        if pkt.ptype == p.TYPE_IMU:
            values = p.decode_imu(pkt.payload)
        elif pkt.ptype == p.TYPE_IMU_TEMP:
            values = p.decode_temp(pkt.payload)
        else:
            values = p.decode_power(pkt.ptype, pkt.payload)
        rec.write(names[pkt.ptype], pkt.timestamp_ms, pkt.seq, values)
        n += 1
    rec.close()
    print(f"{n} pakker -> {rec.dir}  (tapt: {lost}, CRC-feil: {parser.crc_errors})")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
