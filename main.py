#!/usr/bin/env python3
"""Draw Your AI's Shopfront: one picture, drawn entirely in code.

The shop is The Dry Spell, an umbrella shop at No. 7. The building
itself is the product: a giant striped umbrella forms its roof, its
ribs curving from the finial to a scalloped, bulb-lit rim, rain
falls everywhere except the warm dry pool of light under the canopy,
and the window displays polka-dot open umbrellas above folded ones.
Folded umbrellas wait in the rain barrel, the door pull is an
umbrella handle under an OPEN plaque, and the puddles carry wobbly
vertical reflections of the canopy colours. The name is on the sign
and the number is on a plaque on the door.

Pure standard library. Everything is rasterised from geometry at
twice final size and box-downsampled to a deterministic 600x800 PNG.
No external assets, no fonts, no randomness beyond a fixed-seed
generator used for rain and brick speckle.
"""

import math
import os
import struct
import zlib

W, H = 600, 800          # final picture size, portrait
SS = 2                   # supersampling factor
CW, CH = W * SS, H * SS  # canvas size

# ---------------------------------------------------------------- canvas

canvas = bytearray(CW * CH * 3)


def put(px, py, colour, alpha=1.0):
    if 0 <= px < CW and 0 <= py < CH:
        i = (py * CW + px) * 3
        if alpha >= 1.0:
            canvas[i:i + 3] = bytes(colour)
        else:
            for k in range(3):
                canvas[i + k] = int(canvas[i + k] * (1 - alpha)
                                    + colour[k] * alpha)


def span(py, x0, x1, colour):
    """Fill a horizontal run on one canvas row."""
    x0 = max(0, x0)
    x1 = min(CW - 1, x1)
    if x1 < x0 or not (0 <= py < CH):
        return
    i = (py * CW + x0) * 3
    canvas[i:i + (x1 - x0 + 1) * 3] = bytes(colour) * (x1 - x0 + 1)


def rect(x, y, w, h, colour):
    for py in range(int(y * SS), int((y + h) * SS)):
        span(py, int(x * SS), int((x + w) * SS) - 1, colour)


def rrect(x, y, w, h, r, colour):
    for py in range(int(y * SS), int((y + h) * SS)):
        fy = py / SS
        dy = max(y + r - fy, fy - (y + h - r), 0.0)
        inset = r - math.sqrt(max(r * r - dy * dy, 0.0)) if dy else 0.0
        span(py, int((x + inset) * SS), int((x + w - inset) * SS) - 1,
             colour)


def ellipse(cx, cy, rx, ry, colour, top_half=False, bottom_half=False):
    y0 = cy if bottom_half else cy - ry
    y1 = cy if top_half else cy + ry
    for py in range(int(y0 * SS), int(y1 * SS) + 1):
        fy = (py / SS - cy) / ry
        if abs(fy) > 1:
            continue
        dx = rx * math.sqrt(1 - fy * fy)
        span(py, int((cx - dx) * SS), int((cx + dx) * SS), colour)


def circle(cx, cy, r, colour):
    ellipse(cx, cy, r, r, colour)


def ellipse_alpha(cx, cy, rx, ry, colour, alpha):
    for py in range(int((cy - ry) * SS), int((cy + ry) * SS) + 1):
        fy = (py / SS - cy) / ry
        if abs(fy) > 1:
            continue
        dx = rx * math.sqrt(1 - fy * fy)
        for px in range(int((cx - dx) * SS), int((cx + dx) * SS) + 1):
            put(px, py, colour, alpha)


def ring(cx, cy, rx, ry, width, colour, top_half=False, bottom_half=False):
    """Ellipse outline of the given stroke width."""
    for py in range(int((cy - ry - width) * SS),
                    int((cy + ry + width) * SS) + 1):
        fy = py / SS
        if top_half and fy > cy:
            continue
        if bottom_half and fy < cy:
            continue
        for px in range(int((cx - rx - width) * SS),
                        int((cx + rx + width) * SS) + 1):
            fx = px / SS
            d = math.sqrt(((fx - cx) / rx) ** 2 + ((fy - cy) / ry) ** 2)
            if abs(d - 1.0) * min(rx, ry) <= width / 2:
                put(px, py, colour)


def poly(points, colour):
    ys = [p[1] for p in points]
    for py in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
        fy = py / SS
        nodes = []
        for i in range(len(points)):
            x1, y1 = points[i]
            x2, y2 = points[(i + 1) % len(points)]
            if (y1 <= fy < y2) or (y2 <= fy < y1):
                nodes.append(x1 + (fy - y1) / (y2 - y1) * (x2 - x1))
        nodes.sort()
        for i in range(0, len(nodes) - 1, 2):
            span(py, int(nodes[i] * SS), int(nodes[i + 1] * SS), colour)


def line(x1, y1, x2, y2, width, colour, alpha=1.0):
    pad = width
    for py in range(int((min(y1, y2) - pad) * SS),
                    int((max(y1, y2) + pad) * SS) + 1):
        fy = py / SS
        for px in range(int((min(x1, x2) - pad) * SS),
                        int((max(x1, x2) + pad) * SS) + 1):
            fx = px / SS
            dx, dy = x2 - x1, y2 - y1
            t = max(0.0, min(1.0, ((fx - x1) * dx + (fy - y1) * dy)
                             / (dx * dx + dy * dy or 1)))
            if math.hypot(fx - (x1 + t * dx), fy - (y1 + t * dy)) <= width / 2:
                put(px, py, colour, alpha)


def lerp(a, b, t):
    return tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


class Rng:
    """Fixed-seed linear congruential generator: same rain every run."""

    def __init__(self, seed):
        self.state = seed

    def next(self):
        self.state = (self.state * 1103515245 + 12345) % (1 << 31)
        return self.state / (1 << 31)


# ------------------------------------------------------------------- text
# Stroke glyphs on a unit grid, drawn as thick polylines. Only the
# letters the sign and the door plaque need.

GLYPHS = {
    "A": [[(0, 1), (.36, 0), (.72, 1)], [(.15, .64), (.57, .64)]],
    "B": [[(0, 0), (0, 1)],
          [(0, 0), (.4, 0), (.58, .16), (.58, .34), (.4, .5), (0, .5)],
          [(0, .5), (.46, .5), (.64, .68), (.64, .84), (.46, 1), (0, 1)]],
    "D": [[(0, 0), (0, 1)],
          [(0, 0), (.36, 0), (.64, .28), (.64, .72), (.36, 1), (0, 1)]],
    "E": [[(.6, 0), (0, 0), (0, 1), (.6, 1)], [(0, .5), (.48, .5)]],
    "H": [[(0, 0), (0, 1)], [(.66, 0), (.66, 1)], [(0, .5), (.66, .5)]],
    "L": [[(0, 0), (0, 1), (.58, 1)]],
    "M": [[(0, 1), (0, 0), (.36, .52), (.72, 0), (.72, 1)]],
    "N": [[(0, 1), (0, 0), (.66, 1), (.66, 0)]],
    "O": [[(.18, 0), (.48, 0), (.66, .24), (.66, .76), (.48, 1),
           (.18, 1), (0, .76), (0, .24), (.18, 0)]],
    "P": [[(0, 1), (0, 0), (.44, 0), (.64, .2), (.64, .42), (.44, .58),
           (0, .58)]],
    "R": [[(0, 1), (0, 0), (.44, 0), (.64, .2), (.64, .42), (.44, .58),
           (0, .58)], [(.38, .58), (.66, 1)]],
    "S": [[(.6, .16), (.4, .02), (.15, .08), (0, .3), (.14, .48),
           (.5, .56), (.66, .72), (.52, .94), (.22, .98), (0, .86)]],
    "T": [[(0, 0), (.72, 0)], [(.36, 0), (.36, 1)]],
    "U": [[(0, 0), (0, .7), (.17, .95), (.49, .95), (.66, .7), (.66, 0)]],
    "Y": [[(0, 0), (.36, .44), (.72, 0)], [(.36, .44), (.36, 1)]],
    "7": [[(0, 0), (.66, 0), (.28, 1)]],
    " ": [],
}


def text(string, cx, top, height, colour, weight=None, tracking=0.30):
    """Draw string centred on cx, cap height `height`."""
    weight = weight or height * 0.17
    advance = height * (0.72 + tracking)
    total = advance * len(string) - height * tracking
    x = cx - total / 2
    for ch in string:
        for stroke in GLYPHS[ch]:
            for (ax, ay), (bx, by) in zip(stroke, stroke[1:]):
                line(x + ax * height, top + ay * height,
                     x + bx * height, top + by * height, weight, colour)
        x += advance


# ---------------------------------------------------------------- palette

INK = (43, 52, 60)
CORAL = (216, 76, 58)
CREAM = (248, 234, 201)
TEAL = (35, 128, 128)
DEEP_TEAL = (23, 72, 78)
GOLD = (232, 170, 62)
WALL = (242, 224, 189)
WALL_SHADE = (222, 198, 158)
GLASS = (168, 205, 210)
RAIN = (205, 228, 238)


def canopy_colour(u):
    """Stripe colour across the umbrella roof, u in [-1, 1]."""
    a = abs(u)
    if a < 0.17:
        return CORAL
    if a < 0.40:
        return CREAM
    if a < 0.64:
        return TEAL
    if a < 0.86:
        return CREAM
    return CORAL


def mini_umbrella(cx, cy, r, colour):
    """A small open umbrella: striped half-dome, shaft, hooked handle."""
    ellipse(cx, cy, r, r * 0.72, colour, top_half=True)
    for dx, dy in [(-0.62, -0.34), (-0.28, -0.58), (0.08, -0.40),
                   (0.44, -0.60), (0.68, -0.28), (-0.05, -0.72)]:
        circle(cx + dx * r, cy + dy * r * 0.72, max(2.6, r * 0.11), CREAM)
    for k in (-0.5, 0.0, 0.5):
        line(cx, cy - r * 0.72, cx + k * 2 * r * 0.82, cy - 1,
             2.2, INK)
    line(cx, cy - r * 0.72 - 5, cx, cy + r * 0.95, 3.4, INK)
    # hook of the handle
    for i in range(9):
        a = math.pi * i / 8
        put(int((cx + 6 - 6 * math.cos(a)) * SS),
            int((cy + r * 0.95 + 6 * math.sin(a)) * SS), INK)
        circle(cx + 6 - 6 * math.cos(a), cy + r * 0.95 + 6 * math.sin(a),
               1.9, INK)


def draw():
    rng = Rng(20261226)

    # Sky: rainy dusk gradient, dark clouds in the top corners.
    for py in range(int(700 * SS)):
        t = py / (700 * SS)
        top, mid, low = (40, 66, 86), (98, 134, 150), (198, 192, 162)
        colour = lerp(top, mid, t / 0.55) if t < 0.55 \
            else lerp(mid, low, (t - 0.55) / 0.45)
        span(py, 0, CW - 1, colour)
    for cx, cy, rx, ry in [(70, 46, 150, 42), (540, 34, 160, 46),
                           (300, 8, 210, 34)]:
        ellipse(cx, cy, rx, ry, (52, 78, 98))

    # Pavement with slab joints running away from the shop.
    rect(0, 688, W, H - 688, (106, 112, 118))
    rect(0, 688, W, 10, (88, 94, 100))
    for i in range(7):
        x = 30 + i * 92
        line(x, 700, x - 46 + i * 15, 800, 3, (84, 90, 96))
    line(0, 738, W, 738, 3, (88, 94, 100))
    line(0, 776, W, 776, 3, (88, 94, 100))
    ellipse(300, 700, 252, 20, (82, 88, 94))  # building shadow

    # Building body under the canopy.
    rect(118, 352, 364, 340, WALL)
    rect(452, 352, 30, 340, WALL_SHADE)
    rect(118, 352, 10, 340, (250, 238, 210))
    for _ in range(260):  # brick speckle
        x = 126 + rng.next() * 348
        y = 360 + rng.next() * 322
        rect(x, y, 9, 3, (228, 204, 164))
    rect(110, 682, 380, 12, (196, 168, 128))  # plinth

    # The umbrella roof: striped dome with a scalloped edge. Scallops
    # go down first so the dome covers their top halves.
    cx, cy, rx, ry = 300, 322, 268, 208
    for i in range(9):
        sx = 62 + i * 59.5
        circle(sx, cy, 30, canopy_colour((sx - cx) / rx))
    for py in range(int((cy - ry) * SS), int(cy * SS) + 1):
        fy = (py / SS - cy) / ry
        dx = rx * math.sqrt(max(1 - fy * fy, 0.0))
        for px in range(int((cx - dx) * SS), int((cx + dx) * SS) + 1):
            u = (px / SS - cx) / rx
            # Gore coordinate: position across the dome's width at
            # this height, so the stripes are umbrella gores that
            # converge on the finial and widen toward the rim,
            # instead of vertical awning stripes.
            half = max(math.sqrt(max(1 - fy * fy, 0.0)), 0.08)
            u = max(-1.0, min(1.0, u / half))
            colour = canopy_colour(u)
            # Panel shading: each gore is lit at its centre and falls
            # into shade at its seams, and the whole dome darkens
            # toward the rim, so the roof reads as a curved canopy
            # rather than a flat striped awning.
            bounds = (-1.0, -0.86, -0.64, -0.40, -0.17, 0.17, 0.40,
                      0.64, 0.86, 1.0)
            for lo, hi in zip(bounds, bounds[1:]):
                if lo <= u < hi:
                    phase = (u - lo) / (hi - lo)
                    break
            else:
                phase = 0.5
            shade = abs(phase - 0.5) * 2          # 0 centre, 1 seam
            colour = lerp(colour, (255, 250, 232), 0.16 * (1 - shade))
            colour = lerp(colour, (24, 30, 38), 0.30 * shade * shade)
            colour = lerp(colour, (24, 30, 38), 0.18 * (1 + fy))
            put(px, py, colour)
    # Curved ribs sweeping from the finial out to each scallop joint.
    for b in (-0.86, -0.64, -0.40, -0.17, 0.17, 0.40, 0.64, 0.86):
        prev = None
        for i in range(25):
            phi = (i / 24) * math.asin(b)   # meridian from finial to rim
            x = cx + rx * math.sin(phi)
            y = cy - ry * math.cos(phi)
            if prev is not None:
                line(prev[0], prev[1], x, y, 3.6, INK)
            prev = (x, y)
    for i in range(9):  # scallop outlines and gilt tips along the rim
        sx = 62 + i * 59.5
        ring(sx, cy, 30, 30, 4, INK, bottom_half=True)
        circle(sx, cy + 30, 4.5, GOLD)
        # warm bulb glowing in the hollow of each scallop
        ellipse_alpha(sx, cy + 17, 15, 13, (250, 196, 96), 0.35)
        circle(sx, cy + 17, 5.5, (252, 214, 130))
        circle(sx - 2, cy + 15, 1.8, CREAM)
    ring(cx, cy, rx, ry, 5, INK, top_half=True)
    line(cx, cy - ry + 4, cx, cy - ry - 34, 7, INK)   # finial spike
    circle(cx, cy - ry - 42, 11, GOLD)
    circle(cx - 4, cy - ry - 46, 3.5, CREAM)

    # Drips falling from the scallop tips, outside the dry zone.
    for i in (0, 8):
        sx = 62 + i * 59.5
        for dy in (44, 66, 88):
            ellipse(sx, cy + dy, 3.2, 6, RAIN)

    # Sign fascia across the front, name and trade.
    rrect(104, 354, 392, 80, 12, DEEP_TEAL)
    rrect(112, 362, 376, 64, 9, (31, 92, 98))
    text("THE DRY SPELL", 300, 368, 30, CREAM, tracking=0.18)
    text("UMBRELLAS", 300, 404, 14, GOLD, tracking=0.80)

    # Lanterns hanging from the canopy corners.
    for lx in (70, 530):
        line(lx, 338, lx, 378, 3.5, INK)
        ellipse(lx, 400, 29, 29, (250, 196, 96))
        ellipse(lx, 400, 16, 22, (252, 214, 130))
        rrect(lx - 12, 374, 24, 9, 3, INK)
        rrect(lx - 12, 420, 24, 8, 3, INK)
        line(lx, 383, lx, 420, 2.5, (196, 120, 52))

    # Arched display window, umbrellas inside.
    rrect(146, 492, 178, 144, 8, DEEP_TEAL)
    ellipse(235, 492, 89, 58, DEEP_TEAL, top_half=True)
    rrect(156, 498, 158, 128, 6, GLASS)
    ellipse(235, 498, 79, 48, GLASS, top_half=True)
    for py in range(int(492 * SS), int(624 * SS)):  # warm interior glow
        t = (py / SS - 450) / 214
        span(py, int(160 * SS), int(310 * SS),
             lerp((214, 226, 214), (240, 214, 160), t))
    ellipse(235, 498, 76, 46, (226, 232, 210), top_half=True)
    rect(156, 562, 158, 7, (146, 104, 66))          # shelf
    mini_umbrella(196, 518, 32, CORAL)
    mini_umbrella(252, 510, 36, TEAL)
    mini_umbrella(296, 522, 26, GOLD)
    for i, colour in enumerate((TEAL, CORAL, GOLD, DEEP_TEAL, CORAL)):
        fx = 178 + i * 30                            # folded umbrellas
        poly([(fx, 574), (fx + 13, 574), (fx + 6.5, 618)], colour)
        line(fx + 6.5, 570, fx + 6.5, 624, 3.2, INK)
    line(235, 438, 235, 634, 6, DEEP_TEAL)           # mullions
    line(150, 562, 320, 562, 6, DEEP_TEAL)
    ring(235, 492, 89, 58, 7, DEEP_TEAL, top_half=True)
    rrect(140, 630, 190, 12, 4, (196, 168, 128))     # sill
    for i in range(6):                               # flowers on the sill
        fx = 162 + i * 30
        circle(fx, 626, 8, (74, 138, 84))
        circle(fx + 4, 620, 5.5, (232, 120, 140))

    # Arched door with round window and the number plaque.
    rrect(356, 492, 104, 200, 8, DEEP_TEAL)
    ellipse(408, 492, 52, 42, DEEP_TEAL, top_half=True)
    rrect(364, 498, 88, 194, 6, TEAL)
    ellipse(408, 498, 44, 34, TEAL, top_half=True)
    circle(408, 514, 24, GOLD)
    circle(408, 514, 18, (214, 232, 226))
    line(408, 496, 408, 532, 4, GOLD)
    line(390, 514, 426, 514, 4, GOLD)
    circle(408, 578, 27, CREAM)                      # number plaque
    ring(408, 578, 27, 27, 4.5, GOLD)
    text("7", 408, 561, 34, DEEP_TEAL, weight=7)
    rrect(376, 622, 64, 52, 6, (30, 108, 110))       # lower panel
    rrect(380, 630, 56, 36, 5, CREAM)                # OPEN plaque
    text("OPEN", 408, 639, 17, DEEP_TEAL, weight=3.4, tracking=0.22)
    # Door pull shaped as an umbrella handle: straight shaft, hook.
    line(442, 584, 442, 612, 5, GOLD)
    for i in range(9):
        a = math.pi * i / 8
        circle(442 - 7 + 7 * math.cos(a), 612 + 7 * math.sin(a), 2.6, GOLD)
    circle(442, 582, 5, GOLD)
    rect(344, 692, 128, 13, (150, 154, 158))         # step
    rect(366, 705, 84, 8, (120, 84, 62))             # mat

    # A cat sitting dry on the step, watching the rain.
    ellipse(332, 668, 17, 24, INK)
    circle(332, 640, 14, INK)
    poly([(321, 632), (323, 618), (331, 629)], INK)  # ears
    poly([(343, 632), (341, 618), (333, 629)], INK)
    for i in range(13):                              # tail curled round
        a = math.pi * (0.15 + 0.85 * i / 12)
        circle(332 + 24 * math.cos(a), 684 - 9 * math.sin(a), 4.2, INK)
    circle(327, 640, 2.4, GOLD)
    circle(337, 640, 2.4, GOLD)
    line(321, 652, 343, 652, 4.5, CORAL)             # collar and bell
    circle(332, 657, 4, GOLD)

    # Rain barrel catching the drips on the left, plant pot on the right.
    # Folded umbrellas for sale stand in the barrel, tips up.
    for bx, tilt, colour in [(90, -13, CORAL), (103, 0, TEAL),
                             (116, 13, GOLD)]:
        poly([(bx + tilt - 8, 548), (bx + tilt + 8, 548), (bx, 612)],
             colour)
        line(bx + tilt, 540, bx, 612, 3.2, INK)
        circle(bx + tilt, 538, 3.4, GOLD)
    poly([(76, 606), (130, 606), (124, 692), (82, 692)], (146, 104, 66))
    for i in range(5):
        line(86 + i * 10, 610, 88 + i * 9, 688, 3, (116, 80, 48))
    ellipse(103, 606, 27, 8, (120, 168, 184))
    ring(103, 606, 13, 4, 2.5, RAIN)
    poly([(468, 646), (520, 646), (510, 692), (478, 692)], (188, 96, 64))
    rect(464, 636, 60, 14, (204, 112, 74))
    for dx, dy in [(-18, -34), (0, -46), (18, -34), (-9, -24), (10, -26)]:
        ellipse(494 + dx, 636 + dy, 13, 20, (74, 138, 84))
    circle(486, 606, 5, (232, 120, 140))
    circle(504, 598, 5, (248, 234, 201))

    # Warm dry pool of lantern light spilling from under the canopy:
    # the one dry patch of pavement in the rain, with stepping stones
    # leading from the door through the wet ground.
    ellipse_alpha(300, 714, 268, 30, (250, 196, 96), 0.20)
    ellipse_alpha(300, 712, 196, 22, (252, 214, 130), 0.20)

    # Puddles reflecting the canopy colours as wobbly vertical
    # streaks, broken by rain rings.
    for cxp, cyp, rxp in [(148, 742, 98), (438, 762, 124), (296, 724, 62)]:
        ellipse(cxp, cyp, rxp, 15, (126, 156, 168))
        ellipse(cxp, cyp - 3, rxp - 10, 11, (142, 172, 182))
        for i, colour in enumerate((CORAL, CREAM, TEAL, CREAM, CORAL)):
            sx = cxp - rxp * 0.66 + i * rxp * 0.33
            for j in range(2):
                ellipse_alpha(sx + (4 if j % 2 else -3), cyp - 5 + j * 10,
                              rxp * 0.11, 3.2, colour, 0.55)
        ring(cxp - rxp * 0.4, cyp + 2, 12, 3.5, 2.2, RAIN)
        ring(cxp + rxp * 0.45, cyp - 3, 9, 3, 2.2, RAIN)
    for sx, sy, srx in [(408, 726, 34), (398, 752, 40), (412, 780, 46)]:
        ellipse(sx, sy, srx, 10, (150, 146, 138))
        ellipse(sx, sy - 3, srx - 7, 7, (172, 166, 154))

    # Rain: everywhere except the dry ground under the canopy.
    for _ in range(420):
        x = rng.next() * W
        y = rng.next() * 740
        if 104 < x < 496 and 326 < y < 700:
            continue
        line(x, y, x - 5, y + 17, 2.0, RAIN, alpha=0.55)


# -------------------------------------------------------------------- PNG

def downsample():
    out = bytearray(W * H * 3)
    for y in range(H):
        for x in range(W):
            i = (y * W + x) * 3
            for k in range(3):
                total = 0
                for dy in range(SS):
                    base = ((y * SS + dy) * CW + x * SS) * 3 + k
                    total += canvas[base] + canvas[base + 3]
                out[i + k] = total // (SS * SS)
    return out


def write_png(path, pixels):
    raw = bytearray()
    for y in range(H):
        raw.append(0)
        raw += pixels[y * W * 3:(y + 1) * W * 3]

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    os.chmod(path, 0o644)


def main():
    draw()
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or (
        "/output" if os.path.isdir("/output")
        else os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), downsample())


if __name__ == "__main__":
    main()
