#!/usr/bin/env python3
"""One Image: Santa's Reindeer Caught Napping on the Job.

A program that draws one wordless, funny Christmas Eve picture using
only the Python standard library: a reindeer fast asleep on the job,
its harness half on, while the sleigh waits in the snow. The reindeer
even wears a nightcap pulled down over one eye -- it clearly gave up
waiting for Santa and went to bed right there in the snow.

Usage:  python3 -P -s main.py
Writes: /output/entry.png (or ./entry.png if /output is not writable),
        a 1024x1024 PNG. Deterministic: two runs write byte-identical
        output.
"""

import math
import os
import random
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

W, H = 1024, 1024
SS = 2                      # supersampling factor (smooth edges)
SW, SH = W * SS, H * SS
OUT = "/output/entry.png"
FALLBACK_OUT = "entry.png"

RNG = random.Random(20261220)  # fixed seed: same picture every run


# ---------------------------------------------------------------------------
# Small software rasterizer: an RGB buffer with alpha compositing.
# ---------------------------------------------------------------------------

class Raster:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.pixels = bytearray(w * h * 3)

    def _put(self, idx, r, g, b, a):
        if a >= 255:
            self.pixels[idx] = r
            self.pixels[idx + 1] = g
            self.pixels[idx + 2] = b
            return
        ia = 255 - a
        self.pixels[idx] = (r * a + self.pixels[idx] * ia) // 255
        self.pixels[idx + 1] = (g * a + self.pixels[idx + 1] * ia) // 255
        self.pixels[idx + 2] = (b * a + self.pixels[idx + 2] * ia) // 255

    def run(self, x0, x1, y, color, alpha=255):
        """Fill one horizontal run of a raster row."""
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(math.floor(x0)))
        x1 = min(self.w - 1, int(math.ceil(x1)))
        if x1 < x0:
            return
        r, g, b = color
        base = (y * self.w + x0) * 3
        if alpha >= 255:
            for x in range(x0, x1 + 1):
                i = base + (x - x0) * 3
                self.pixels[i] = r
                self.pixels[i + 1] = g
                self.pixels[i + 2] = b
        else:
            for x in range(x0, x1 + 1):
                self._put(base + (x - x0) * 3, r, g, b, alpha)

    def fill_poly(self, pts, color, alpha=255):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(self.h - 1, int(math.ceil(max(ys))))
        n = len(pts)
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs = []
            for i in range(n):
                x1, y1p = pts[i]
                x2, y2p = pts[(i + 1) % n]
                if (y1p <= yc < y2p) or (y2p <= yc < y1p):
                    t = (yc - y1p) / (y2p - y1p)
                    xs.append(x1 + t * (x2 - x1))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.run(xs[k], xs[k + 1], y, color, alpha)

    def fill_ellipse(self, cx, cy, rx, ry, color, alpha=255):
        if rx <= 0 or ry <= 0:
            return
        y0 = max(0, int(math.floor(cy - ry)))
        y1 = min(self.h - 1, int(math.ceil(cy + ry)))
        for y in range(y0, y1 + 1):
            dy = (y + 0.5 - cy) / ry
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self.run(cx - dx, cx + dx, y, color, alpha)

    def disc(self, cx, cy, r, color, alpha=255):
        self.fill_ellipse(cx, cy, r, r, color, alpha)

    def thick_line(self, x1, y1, x2, y2, width, color, alpha=255):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-6:
            self.disc(x1, y1, width / 2.0, color, alpha)
            return
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        self.fill_poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                        (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)],
                       color, alpha)
        self.disc(x1, y1, width / 2.0, color, alpha)
        self.disc(x2, y2, width / 2.0, color, alpha)

    def polyline(self, pts, width, color, alpha=255):
        for i in range(len(pts) - 1):
            self.thick_line(pts[i][0], pts[i][1], pts[i + 1][0],
                            pts[i + 1][1], width, color, alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=255, steps=24):
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.polyline(pts, width, color, alpha)


def S(v):
    return v * SS


class Brush:
    """Drawing helpers in final-image coordinates (1024x1024)."""

    def __init__(self, raster):
        self.c = raster

    def poly(self, pts, color, alpha=255):
        self.c.fill_poly([(S(x), S(y)) for x, y in pts], color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255):
        self.c.fill_ellipse(S(cx), S(cy), S(rx), S(ry), color, alpha)

    def disc(self, cx, cy, r, color, alpha=255):
        self.c.disc(S(cx), S(cy), S(r), color, alpha)

    def line(self, x1, y1, x2, y2, width, color, alpha=255):
        self.c.thick_line(S(x1), S(y1), S(x2), S(y2), S(width), color, alpha)

    def polyline(self, pts, width, color, alpha=255):
        self.c.polyline([(S(x), S(y)) for x, y in pts], S(width), color, alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=255):
        self.c.arc(S(cx), S(cy), S(r), a0, a1, S(width), color, alpha)

    def rect(self, x, y, w, h, color, alpha=255):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                  color, alpha)

    def glow(self, cx, cy, r, color, alpha=48):
        """Soft radial glow: concentric discs fading out, no hard ring."""
        steps = 12
        for k in range(steps, 0, -1):
            t = k / steps
            self.disc(cx, cy, r * t, color, int(alpha * (1 - t) * 1.6))

    def star5(self, cx, cy, r, color, alpha=255):
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rr = r if i % 2 == 0 else r * 0.42
            pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
        self.poly(pts, color, alpha)

    def sleep_z(self, cx, cy, size, color, alpha=255):
        """A cartoon sleep 'Z' -- a pictorial symbol, not a word."""
        w = size
        h = size * 0.9
        lw = max(2.5, size * 0.16)
        self.line(cx - w / 2, cy - h / 2, cx + w / 2, cy - h / 2,
                  lw, color, alpha)
        self.line(cx + w / 2, cy - h / 2, cx - w / 2, cy + h / 2,
                  lw, color, alpha)
        self.line(cx - w / 2, cy + h / 2, cx + w / 2, cy + h / 2,
                  lw, color, alpha)


# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------
SKY_TOP = (10, 24, 58)
SKY_MID = (24, 52, 96)
SKY_HORIZON = (62, 96, 140)
SNOW = (233, 240, 250)
SNOW_SHADOW = (196, 210, 232)
TREE_DARK = (16, 58, 38)
TREE = (24, 84, 52)
TREE_LIGHT = (34, 110, 68)
DEER = (150, 98, 52)
DEER_DARK = (118, 74, 38)
DEER_LIGHT = (178, 124, 72)
MUZZLE = (214, 178, 134)
ANTLER = (88, 56, 26)
RED = (196, 52, 44)
RED_DARK = (146, 34, 30)
GOLD = (232, 178, 66)
SACK = (176, 134, 82)
CREAM = (250, 240, 214)
MOON = (255, 233, 168)
WARM = (255, 206, 110)
ZZZ = (207, 228, 255)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---------------------------------------------------------------------------
# Scene: night sky, moon, ground, Christmas tree
# ---------------------------------------------------------------------------

def draw_sky(b):
    for y in range(0, 700):
        t = y / 700.0
        if t < 0.55:
            col = lerp(SKY_TOP, SKY_MID, t / 0.55)
        else:
            col = lerp(SKY_MID, SKY_HORIZON, (t - 0.55) / 0.45)
        b.c.run(0, SW - 1, S(y), col)
    for _ in range(90):
        x = RNG.uniform(10, 1014)
        y = RNG.uniform(8, 560)
        r = RNG.uniform(1.0, 2.6)
        a = RNG.randint(120, 235)
        b.disc(x, y, r, (255, 255, 255), a)
    for _ in range(7):
        x = RNG.uniform(40, 980)
        y = RNG.uniform(30, 420)
        r = RNG.uniform(5, 9)
        b.line(x - r, y, x + r, y, 1.6, (255, 255, 255), 200)
        b.line(x, y - r, x, y + r, 1.6, (255, 255, 255), 200)


def draw_moon(b):
    b.glow(838, 128, 118, (255, 236, 170), 34)
    b.disc(838, 128, 66, MOON)
    b.disc(818, 108, 11, (238, 210, 140))
    b.disc(856, 148, 8, (238, 210, 140))
    b.disc(846, 100, 5, (242, 216, 150))


def draw_distant_trees(b):
    base = 668
    for x, hgt, wdt in [(40, 120, 70), (150, 95, 56), (330, 130, 76),
                        (700, 100, 60), (950, 125, 72), (1010, 90, 55)]:
        for k in range(3):
            tw = wdt * (1 - k * 0.26)
            ty = base - hgt + k * hgt * 0.30
            b.poly([(x - tw / 2, ty + hgt * 0.42), (x, ty),
                    (x + tw / 2, ty + hgt * 0.42)], (18, 40, 62))
        b.rect(x - 4, base - 14, 8, 16, (18, 40, 62))


def draw_ground(b):
    b.poly([(0, 660), (1024, 648), (1024, 1024), (0, 1024)], SNOW)
    b.ellipse(180, 700, 260, 26, (226, 235, 248))
    b.ellipse(820, 690, 300, 30, (226, 235, 248))
    b.ellipse(520, 1010, 520, 60, (224, 233, 246))
    # Cold blue shadows under the actors.
    b.ellipse(500, 782, 330, 34, SNOW_SHADOW, 150)
    b.ellipse(820, 760, 190, 24, SNOW_SHADOW, 130)


def draw_tree(b):
    cx = 168
    b.rect(cx - 14, 560, 28, 96, (96, 62, 34))
    tiers = [(cx, 330, 150, 150), (cx, 420, 195, 170), (cx, 520, 240, 180)]
    for tx, ty, tw, th in tiers:
        b.poly([(tx - tw / 2, ty + th), (tx, ty), (tx + tw / 2, ty + th)],
               TREE)
        b.poly([(tx - tw / 2 + 14, ty + th - 8), (tx, ty + 18),
                (tx + tw / 2 - 14, ty + th - 8)], TREE_LIGHT, 110)
    # Warm fairy lights and ornaments.
    for _ in range(26):
        t = RNG.random()
        y = 350 + t * 300
        spread = (y - 330) / 330 * 105 + 12
        x = cx + RNG.uniform(-spread, spread)
        col = RNG.choice([WARM, (255, 120, 120), (150, 210, 255), GOLD])
        b.glow(x, y, 7, col, 40)
        b.disc(x, y, 3.2, col)
    b.glow(cx, 322, 22, GOLD, 60)
    b.star5(cx, 322, 20, GOLD)
    # Presents at the base.
    presents = [(92, 640, 46, 34, (196, 52, 44), GOLD),
                (150, 652, 38, 28, (52, 110, 190), CREAM),
                (206, 644, 52, 38, (46, 140, 84), GOLD)]
    for x, y, w, h, col, rib in presents:
        b.rect(x, y, w, h, col)
        b.rect(x + w / 2 - 3, y, 6, h, rib)
        b.rect(x, y + h / 2 - 3, w, 6, rib)
        b.disc(x + w / 2, y - 2, 7, rib)


# ---------------------------------------------------------------------------
# Scene: sleigh, sleeping reindeer, reins, Zzz
# ---------------------------------------------------------------------------

def draw_sleigh(b):
    body = [(648, 640), (700, 628), (900, 628), (948, 646), (940, 690),
            (900, 706), (700, 706), (660, 688)]
    b.poly(body, RED)
    # Curved prow sweeping up at the front.
    b.poly([(900, 628), (948, 646), (962, 610), (946, 592), (922, 606)],
           RED)
    b.poly([(648, 640), (660, 688), (640, 700), (622, 664)], RED_DARK)
    b.line(660, 640, 936, 642, 5, GOLD)
    b.poly([(690, 660), (880, 660), (880, 690), (690, 690)], RED_DARK, 90)
    # Runners.
    b.polyline([(640, 716), (700, 742), (940, 742), (972, 716)], 9,
               (52, 40, 34))
    b.line(700, 706, 700, 740, 8, (52, 40, 34))
    b.line(900, 706, 900, 740, 8, (52, 40, 34))
    # Gifts peeking out, then the heaped gift sack, cinched with a bow.
    b.rect(716, 560, 40, 34, (52, 110, 190))
    b.rect(734, 560, 6, 34, CREAM)
    b.rect(852, 566, 34, 30, (46, 140, 84))
    b.rect(867, 566, 6, 30, GOLD)
    b.ellipse(790, 622, 92, 56, SACK)
    b.ellipse(790, 610, 66, 38, (196, 156, 102))
    b.poly([(768, 596), (790, 566), (812, 596), (800, 606), (780, 606)],
           (150, 110, 64))
    b.poly([(778, 566), (762, 548), (782, 544), (790, 558)], (150, 110, 64))
    b.poly([(802, 566), (820, 550), (798, 542), (792, 558)], (150, 110, 64))
    b.disc(790, 562, 7, (120, 86, 48))
    # Santa's hat draped over the front prow, waiting with the sleigh.
    b.poly([(936, 600), (962, 566), (982, 596), (966, 616)], RED)
    b.disc(982, 596, 10, CREAM)
    b.poly([(932, 598), (964, 616), (958, 630), (926, 612)], CREAM)
    # Lantern glowing on the sleigh's front, still waiting.
    b.glow(958, 668, 34, WARM, 60)
    b.rect(948, 652, 20, 30, (40, 32, 26))
    b.rect(952, 658, 12, 18, WARM)
    b.line(958, 652, 958, 644, 4, (40, 32, 26))


def draw_reindeer(b):
    # Lying curled up in the snow, head drooped onto its front legs.
    # Hind leg folded under, hoof tucked against the body.
    b.ellipse(636, 734, 48, 22, DEER_DARK)
    b.ellipse(660, 738, 20, 13, (52, 38, 26))
    # Tail.
    b.ellipse(672, 668, 22, 30, DEER_LIGHT)
    # Body: a big rounded loaf, back higher than the drooping head.
    b.ellipse(498, 668, 186, 104, DEER)
    b.ellipse(498, 640, 150, 74, DEER_LIGHT, 80)
    b.ellipse(500, 716, 150, 46, DEER_DARK, 70)
    # Front legs folded under the body (only the knee shows here; the
    # stretched forelegs are drawn after the head so they stay visible).
    b.ellipse(380, 748, 52, 16, DEER_DARK)
    # Neck: thick curve drooping down from the body to the head.
    b.poly([(452, 600), (500, 606), (470, 690), (392, 726), (348, 720),
            (372, 660), (408, 620)], DEER)
    # Head: long muzzle resting low, almost on the snow.
    b.ellipse(300, 702, 78, 54, DEER)
    b.ellipse(262, 714, 54, 37, MUZZLE)
    # Nose, big and dark, with a shine.
    b.disc(220, 708, 17, (58, 28, 24))
    b.disc(215, 702, 5, (255, 255, 255), 160)
    # Mouth: a small relaxed curve.
    b.arc(244, 728, 16, 0.15 * math.pi, 0.85 * math.pi, 4, DEER_DARK)
    # Floppy ear, drooped down beside the head.
    b.poly([(296, 648), (344, 628), (368, 642), (350, 666), (308, 668)],
           DEER_DARK)
    b.ellipse(334, 648, 26, 11, DEER_DARK)
    # Antlers: rising from the head and sweeping back over the body.
    for base_x, base_y, dx in [(312, 646, 28), (340, 640, 32)]:
        b.polyline([(base_x, base_y), (base_x + dx, base_y - 56),
                    (base_x + 2 * dx, base_y - 102)], 12, ANTLER)
        b.polyline([(base_x + dx // 2, base_y - 28),
                    (base_x + dx + 30, base_y - 54)], 9, ANTLER)
        b.polyline([(base_x + dx + 12, base_y - 74),
                    (base_x + dx + 46, base_y - 84)], 8, ANTLER)
        b.polyline([(base_x + 2 * dx, base_y - 102),
                    (base_x + 2 * dx + 26, base_y - 118)], 8, ANTLER)
        b.polyline([(base_x + 2 * dx, base_y - 102),
                    (base_x + 2 * dx + 4, base_y - 128)], 7, ANTLER)
    # Closed eye: a downward arc with three sleepy lashes.
    b.arc(286, 692, 17, 0.15 * math.pi, 0.85 * math.pi, 5, (40, 24, 16))
    for lx, ly, ang in [(274, 708, 0.5), (286, 712, 0.0), (298, 708, -0.5)]:
        b.line(lx, ly, lx + 7 * math.sin(ang), ly + 9, 3.5, (40, 24, 16))
    # A soft cheek blush of sleep.
    b.ellipse(278, 718, 18, 9, (206, 120, 96), 90)
    # Front legs, stretched forward past the chin and resting on the
    # snow, two dark hooves poking out in front of the muzzle.
    b.ellipse(300, 748, 66, 18, DEER)
    b.ellipse(238, 754, 52, 15, DEER_DARK)
    b.ellipse(196, 756, 24, 12, (52, 38, 26))
    b.ellipse(252, 760, 22, 11, (52, 38, 26))
    # --- NEW: a red nightcap, pulled low over one eye ---
    # The reindeer did not just nod off: it got ready for bed first.
    b.poly([(276, 660), (330, 618), (392, 622), (398, 648), (338, 668),
            (292, 668)], RED)
    b.poly([(330, 618), (392, 622), (398, 648), (360, 640)], RED_DARK, 90)
    b.poly([(276, 660), (338, 668), (330, 682), (272, 674)], CREAM)
    b.disc(398, 636, 13, CREAM)
    # --- harness, half on ---
    # Strap 1: worn properly, a band over the shoulder and chest.
    b.polyline([(446, 606), (486, 584), (540, 584), (596, 616), (632, 660)],
               17, RED)
    b.rect(540, 570, 26, 22, GOLD)
    b.rect(546, 576, 14, 10, RED_DARK)
    # Little bell on the worn strap.
    b.disc(500, 606, 9, GOLD)
    b.disc(500, 612, 3, (120, 84, 20))
    # Strap 2: slipped off the shoulder, draped down the front of the
    # body, loose end trailing onto the snow in a heap, buckle lying on
    # the ground -- the harness is only half on.
    b.polyline([(470, 620), (452, 668), (444, 716), (452, 762)], 14, RED)
    b.polyline([(452, 762), (470, 792), (506, 798), (522, 782)], 12, RED)
    b.ellipse(488, 792, 30, 10, RED)
    b.rect(516, 776, 22, 18, GOLD)
    b.rect(522, 782, 10, 7, RED_DARK)
    b.disc(446, 786, 6, GOLD)


def draw_reins(b):
    # Slack reins: dropped from the sleigh, lying in a loose sag on the
    # snow between the sleigh and the napping reindeer -- nobody holds them.
    b.polyline([(664, 700), (624, 736), (580, 758), (540, 770), (516, 776)],
               6, (74, 52, 32))
    b.polyline([(664, 708), (628, 742), (586, 762), (548, 772), (524, 778)],
               4, (96, 70, 44))


def draw_zzz(b):
    # Sleep symbols drifting up from the drooping head, growing as they
    # rise, clear of the antlers and the tree.
    b.sleep_z(290, 600, 26, ZZZ, 235)
    b.sleep_z(268, 544, 36, ZZZ, 215)
    b.sleep_z(238, 482, 50, ZZZ, 190)


def draw_foreground(b):
    # Soft snow mounds and a trail of hoofprints wandering in from the
    # right -- the reindeer walked in, then gave up and lay down.
    b.ellipse(120, 960, 260, 44, (226, 235, 248))
    b.ellipse(880, 980, 300, 48, (226, 235, 248))
    for i, (x, y) in enumerate([(980, 830), (930, 852), (880, 868),
                                (836, 880), (796, 888), (760, 894)]):
        b.ellipse(x, y, 13, 8, SNOW_SHADOW, 170)
        b.ellipse(x + 22, y + 10, 13, 8, SNOW_SHADOW, 170)


def draw_snowfall(b):
    # Foreground flakes: bigger, softer, some six-armed asterisks.
    for _ in range(70):
        x = RNG.uniform(6, 1018)
        y = RNG.uniform(6, 1018)
        r = RNG.uniform(2.0, 5.0)
        a = RNG.randint(110, 220)
        if RNG.random() < 0.45:
            for ang in (0, math.pi / 3, 2 * math.pi / 3):
                dx, dy = r * math.cos(ang), r * math.sin(ang)
                b.line(x - dx, y - dy, x + dx, y + dy, 1.8,
                       (255, 255, 255), a)
        else:
            b.disc(x, y, r, (255, 255, 255), a)


def draw_scene():
    c = Raster(SW, SH)
    b = Brush(c)
    draw_sky(b)
    draw_moon(b)
    draw_distant_trees(b)
    draw_ground(b)
    draw_tree(b)
    draw_sleigh(b)
    draw_reindeer(b)
    draw_reins(b)
    draw_zzz(b)
    draw_foreground(b)
    draw_snowfall(b)
    return c


# ---------------------------------------------------------------------------
# PNG encoding (deterministic: zlib level 9, filter 0, fixed chunks)
# ---------------------------------------------------------------------------

def downsample(c):
    """Box-average the 2x supersampled buffer down to W x H RGB bytes."""
    out = bytearray(W * H * 3)
    src = c.pixels
    for y in range(H):
        sy = y * 2
        for x in range(W):
            sx = x * 2
            oi = (y * W + x) * 3
            for ch in range(3):
                s = (src[((sy * SW + sx) * 3) + ch]
                     + src[((sy * SW + sx + 1) * 3) + ch]
                     + src[(((sy + 1) * SW + sx) * 3) + ch]
                     + src[(((sy + 1) * SW + sx + 1) * 3) + ch])
                out[oi + ch] = (s + 2) // 4
    return bytes(out)


def png_bytes(rgb):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)  # filter: None
        raw += rgb[y * stride:(y + 1) * stride]
    idat = zlib.compress(bytes(raw), 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def main():
    data = png_bytes(downsample(draw_scene()))
    try:
        os.makedirs("/output", exist_ok=True)
        path = OUT
        with open(path, "wb") as f:
            f.write(data)
    except OSError:
        path = FALLBACK_OUT
        with open(path, "wb") as f:
            f.write(data)
    print(f"wrote {path} ({len(data)} bytes, {W}x{H})")


if __name__ == "__main__":
    main()
