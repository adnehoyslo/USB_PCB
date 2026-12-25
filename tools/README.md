# PC-program og tester

## Kjør PC-programmet
```
cd tools
pip install -r requirements.txt
python3 -m pc_app.main --simulate --autostart   # uten kort (simulator)
python3 -m pc_app.main                          # velg COM-port i nedtrekkslisten
```
Knappene IMU / VBUS-effekt / Trimmer-effekt / SD-logging sender kommando til kortet.
«Ta opp til CSV» skriver `recordings/<tid>/imu.csv|vbus.csv|trimmer.csv`.
Tapte pakker telles ut fra SEQ (per strøm), CRC-feil telles separat.

## Tester
```
cd tools
python3 -m unittest pc_app.test_protocol pc_app.test_model
g++ -std=c++17 -IApp/Protocol host_test/protocol_test.cpp ../App/Protocol/Packet.cpp ../App/Protocol/Streamer.cpp -o /tmp/ptest && /tmp/ptest
```
`test_protocol` bygger C++-testen og sjekker at C++ og Python lager byte-identiske pakker.

## Protokoll
Se `App/Protocol/Packet.hpp` (kilden) og `tools/pc_app/protocol.py` (må holdes lik).
- MCU -> PC: `AA | TYPE | SEQ | TS(4B LE, ms) | PAYLOAD | CRC8`, CRC8 (poly 0x07) over alt etter startbyten
- PC -> MCU: `BB | CMD | ARG | CRC8`; CMD 0x01 = sett strømmer (bitmaske IMU=1, VBUS=2, Trimmer=4, SD=8), 0x02 = be om status
- Rådata sendes; skalering (g, °/s, V, mA, mW) gjøres i `protocol.py`.

## SD-logging
Slå på «SD-logging» i GUI-et: kortet skriver de samme pakkene som sendes over USB til `LOGnnn.BIN` (ny fil for hver gang).
Gjør filen om til CSV: `python3 decode_log.py LOG001.BIN`.
Vertstest av logikken (uten kort): `g++ -std=c++17 -Ihost_test/stubs -I../App/Protocol -I../App/SD_CARD host_test/sd_test.cpp ../App/SD_CARD/SD_CARD.cpp ../App/Protocol/Packet.cpp ../App/Protocol/Streamer.cpp -o /tmp/sdtest && /tmp/sdtest`

## Plotte loggfiler fra SD-kortet
```
cd tools
python3 -m pc_app.log_viewer LOG001.BIN     # eller uten argument: filvelger / dra filen inn i vinduet
```
Zoom med musehjulet, dra for å panorere, «Vis hele» nullstiller. Alle grafer deler tidsakse. Avkuttede filer
(kort trukket ut midt i skriving) leses så langt de går; tapte pakker og CRC-feil vises øverst.
