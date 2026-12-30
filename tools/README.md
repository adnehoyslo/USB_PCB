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

## Estimat og 3D (visning «3D og estimat»)
Regnes på PC fra IMU-strømmen (`pc_app/estimator.py`), ikke på mikrokontrolleren:
- **Orientering** (roll, pitch, yaw): kalmanfilter (MEKF) med gyro-bias som tilstand. Tyngdekraften retter roll/pitch;
  yaw har ingen absolutt referanse (ingen magnetometer) og er relativ til start.
- **Rotasjonsakse og vinkelhastighet** fra bias-korrigert gyro.
- **Lineær akselerasjon** = akselerasjon uten tyngdekraft, i verdensrammen (z oppover).
- **Fart**: integrert lineær akselerasjon, med «fart = 0» når kortet ligger i ro (ZUPT). Driver ellers raskt:
  1° tiltfeil gir ca. 0,17 m/s² feil. Posisjon beregnes bevisst ikke.
Kortet må ligge i ro de første sekundene etter tilkobling, så filteret finner gyro-bias.
Tuning ligger i `EstimatorConfig`; 3D-modellens mål og akse-kobling i `scene3d.py` (`BOARD_*`, `AXIS_MAP`).
Test mot fysisk simulert bevegelse: `python3 -m unittest pc_app.test_estimator pc_app.test_model_estimate`.

## Cockpit-visning

`python3 -m pc_app.main --view render` (eller velg «3D-render» i Visning): 3D-kortet med skygge, stjernehimmel, orienteringsspor,
HUD med kunstig horisont, yaw-skive, målere (|a|, |ω|, fart), strøm/temperatur og sparklinjer.
Taster (klikk i bildet først): A = auto-rotér, T = spor av/på, V = alle vektorpiler av/på, 1/2/3 = kamera (skrå/oppefra/fra siden), R = nullstill kamera.

### GPU-tegning (OpenGL)

Modellen kan tegnes på GPU-en (avkryssingsboks «GPU» i verktøylinjen over 3D-visningen): per-piksel-lys med glansfelt, glatte
flater, 4× kantutjevning, teksturer (PCB-spor/silkscreen, solceller) og høyere detaljnivå. Krever `pip install moderngl`
(står i `requirements.txt`) og OpenGL 3.3. Starter OpenGL ikke, faller programmet automatisk tilbake til CPU-tegning
(QPainter, lavere detaljnivå). Tving CPU med miljøvariabelen `USB_PCB_RENDERER=cpu`.

## Kjørbar app (Windows)

Dobbeltklikk `bygg_exe.bat` i `tools`-mappen (krever Python og internett første gang). Resultatet havner i
`dist\USB_PCB\USB_PCB.exe`; hele mappen `dist\USB_PCB` kan kopieres til en annen PC. Opprett gjerne en snarvei
til exe-filen og legg til `--view render` som argument for å åpne rett på 3D-siden.
