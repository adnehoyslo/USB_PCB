"""Kretskortets ekte utseende (50 x 50 mm), lest av fra skjermbilde av PCB-en.

Koordinater i mm, origo i kortets midte, +x mot høyre og +y opp slik skjermbildet vises ovenfra.
Posisjoner er målt fra bildet (omtrent ±0.5 mm); juster her om noe avviker.
"""
from __future__ import annotations

import math
import random

BOARD_MM = 50.0
BOARD_T = 1.6
CORNER_R = 3.6
PX = 11.7                      # piksler per mm i referansebildet
_CX, _CY = 303.0, 292.5


def mm(px: float, py: float) -> tuple[float, float]:
    return ((px - _CX) / PX, (_CY - py) / PX)


def sz(w_px: float, h_px: float) -> tuple[float, float]:
    return (w_px / PX, h_px / PX)


HOLES = [mm(548, 30), mm(548, 548), mm(45, 550), mm(40, 30)]      # monteringshull (gullring)
HOLE_RING_R, HOLE_R = 2.3, 1.35

# store komponenter: navn -> (senter mm, størrelse (x, y) mm, høyde mm)
PARTS = {
    "usbc": (mm(545, 262), sz(85, 105), 3.2),
    "sd": (mm(485, 430), sz(190, 145), 1.9),
    "dip": (mm(68, 240), sz(78, 100), 3.2),
    "header": (mm(85, 135), sz(120, 78), 6.0),
    "btn_rst": (mm(115, 38), sz(78, 70), 3.6),
    "btn_usr": (mm(250, 487), sz(80, 80), 3.6),
    "marking": (mm(250, 155), sz(52, 58), 1.8),
    "tssop": (mm(378, 130), sz(50, 100), 1.1),
    "soic_a": (mm(305, 150), sz(38, 48), 1.5),
    "soic_b": (mm(440, 213), sz(36, 48), 1.5),
    "soic_c": (mm(400, 300), sz(40, 56), 1.5),
    "sot": (mm(505, 157), sz(24, 34), 1.0),
    "sq": (mm(328, 297), sz(44, 44), 0.9),
    "chip_l": (mm(63, 360), sz(34, 48), 1.0),
    "sensor": (mm(55, 447), sz(28, 34), 1.0),
}
MCU_C, MCU_ROT, MCU_BODY = mm(243, 336), 40.0, 7.0
LED_R = mm(555, 160)
LED_G = mm(555, 185)
LED2_POS = (LED_G[0], LED_G[1], BOARD_T / 2 + 0.6)

# passive komponenter: (px, py, rotasjon, type) c = keramisk, t = tantal (oransje), r = motstand (svart)
_P = [
    (296, 38, 0, "c"), (296, 62, 0, "c"), (296, 92, 0, "c"), (296, 118, 0, "r"),
    (425, 42, 0, "t"), (425, 62, 0, "c"), (440, 100, 0, "c"), (430, 125, 0, "r"), (437, 142, 0, "c"),
    (520, 122, 90, "c"), (545, 122, 90, "c"), (570, 122, 90, "r"),
    (346, 184, 90, "t"), (363, 190, 90, "t"), (380, 190, 90, "t"), (398, 190, 90, "t"),
    (292, 140, 0, "c"), (292, 168, 0, "c"), (238, 210, 0, "c"), (265, 212, 0, "r"),
    (35, 320, 0, "c"), (100, 355, 90, "c"), (110, 380, 90, "r"), (148, 330, 0, "c"), (138, 390, 0, "t"),
    (42, 495, 0, "c"), (60, 495, 0, "c"), (60, 470, 0, "r"), (115, 520, 90, "c"), (120, 495, 90, "r"),
    (160, 470, 90, "c"), (160, 500, 90, "r"), (190, 492, 90, "c"), (305, 355, 0, "c"), (300, 330, 0, "r"),
    (355, 333, 0, "r"), (388, 385, 90, "c"), (378, 495, 90, "c"), (405, 497, 0, "r"), (470, 90, 0, "c"),
    (455, 160, 90, "c"), (480, 215, 90, "r"), (360, 235, 0, "c"), (205, 300, 0, "c"), (320, 410, 90, "c"),
]
PASSIVES = [(*mm(x, y), r, k) for x, y, r, k in _P]


def _fill_passives(n: int = 22) -> list:
    """Noen flere små komponenter for tetthet (tilfeldig, men unngår de store delene)."""
    rng = random.Random(11)
    out = []
    boxes = [(c, s) for c, s, _h in PARTS.values()] + [(MCU_C, (9.5, 9.5))]
    tries = 0
    while len(out) < n and tries < 2000:
        tries += 1
        x, y = rng.uniform(-22.5, 22.5), rng.uniform(-22.5, 22.5)
        if any(abs(x - c[0]) < s[0] / 2 + 1.0 and abs(y - c[1]) < s[1] / 2 + 1.0 for c, s in boxes):
            continue
        if any((x - px) ** 2 + (y - py) ** 2 < 2.2 for px, py, _r, _k in PASSIVES + out):
            continue
        if any(math.hypot(x - h[0], y - h[1]) < 3.6 for h in HOLES):
            continue
        out.append((x, y, rng.choice((0, 90)), rng.choice(("c", "c", "r"))))
    return out


PASSIVES = PASSIVES + _fill_passives()


def mcu_pins() -> list[tuple[float, float]]:
    """Kontaktflater rundt LQFP32-kapselen (verdenskoordinater, mm)."""
    a = math.radians(MCU_ROT)
    ca, sa = math.cos(a), math.sin(a)
    pts = []
    for side in range(4):
        for k in range(8):
            lx, ly = 4.45, (k - 3.5) * 0.8
            for _ in range(side):
                lx, ly = -ly, lx
            pts.append((MCU_C[0] + lx * ca - ly * sa, MCU_C[1] + lx * sa + ly * ca))
    return pts


def traces() -> list[list[tuple[float, float]]]:
    """Plausible spor: fra MCU-pinner og de store delene til nærmeste komponenter (45°-føring)."""
    rng = random.Random(3)
    targets = [(c[0], c[1]) for c, _s, _h in PARTS.values()] + [(x, y) for x, y, _r, _k in PASSIVES]
    lines = []

    def route(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = min(abs(dx), abs(dy))
        mid = (a[0] + math.copysign(d, dx), a[1] + math.copysign(d, dy))
        return [a, mid, b]
    for (px, py) in mcu_pins():
        near = sorted(targets, key=lambda t: (t[0] - px) ** 2 + (t[1] - py) ** 2)[:7]
        lines.append(route((px, py), rng.choice(near)))
    for _ in range(40):
        a = rng.choice(targets)
        near = sorted(targets, key=lambda t: (t[0] - a[0]) ** 2 + (t[1] - a[1]) ** 2)[1:5]
        lines.append(route(a, rng.choice(near)))
    return lines
