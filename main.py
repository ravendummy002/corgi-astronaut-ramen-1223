#!/usr/bin/env python3
"""Corgi Astronaut Slurping Ramen in Zero Gravity.

Pure standard-library program: a tiny scanline rasterizer draws the scene
at 2x supersampling, box-downsamples to 1024x1024, and encodes a PNG with
zlib + struct. No third-party packages, no external assets.
"""

import math
import os
import struct
import zlib

W = 1024
H = 1024
SS = 2  # supersampling factor; scene coordinates are authored in 1024-space

# palette (r, g, b)
INK = (26, 24, 48)          # thick cartoon outline
WALL_TOP = (30, 58, 92)
WALL_BOT = (13, 26, 52)
PANEL = (22, 44, 74)
PANEL_LINE = (52, 92, 132)
METAL = (168, 184, 205)
METAL_D = (104, 122, 148)
SPACE = (6, 10, 34)
EARTH = (42, 116, 214)
EARTH_D = (28, 84, 176)
LAND = (74, 178, 96)
LAND_D = (48, 146, 76)
CLOUD = (245, 250, 255)
ATMO = (120, 210, 255)
FUR = (238, 146, 54)        # corgi orange
FUR_D = (214, 112, 34)
FUR_L = (250, 178, 92)
CREAM = (255, 244, 224)
PINK = (252, 150, 160)
CHEEK = (252, 138, 140)
NOSE = (40, 30, 44)
SUIT = (244, 247, 252)
SUIT_SH = (196, 208, 226)
SUIT_LINE = (140, 158, 184)
ACCENT = (232, 72, 72)      # mission red
ACCENT_D = (190, 44, 52)
TEAL = (38, 196, 188)
YELLOW = (252, 204, 64)
NOODLE = (252, 214, 120)
NOODLE_D = (232, 178, 80)
BROTH = (244, 160, 64)
CUP = (250, 248, 244)
CUP_RED = (226, 58, 62)
GREEN_ONION = (86, 196, 96)
EGG_WHITE = (255, 252, 240)
YOLK = (252, 176, 40)
WOOD = (146, 92, 48)
WOOD_D = (112, 66, 32)
GLASS_HI = (220, 244, 255)
STAR = (255, 240, 190)


class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)
        self.clip = None  # (cx, cy, r) in device pixels, or None
        self._stamp_cache = {}

    # ---- low level -------------------------------------------------
    def hspan(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        if self.clip is not None:
            cx, cy, r = self.clip
            dy = y - cy
            if dy > r or dy < -r:
                return
            dx = int(math.sqrt(r * r - dy * dy))
            if x0 < cx - dx:
                x0 = cx - dx
            if x1 > cx + dx:
                x1 = cx + dx
        if x0 < 0:
            x0 = 0
        if x1 >= self.w:
            x1 = self.w - 1
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        n = x1 - x0 + 1
        self.px[i:i + n * 3] = bytes(color) * n

    def blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= self.h:
            return
        if x0 < 0:
            x0 = 0
        if x1 >= self.w:
            x1 = self.w - 1
        if x1 < x0:
            return
        px = self.px
        r, g, b = color
        ia = 1.0 - alpha
        i = (y * self.w + x0) * 3
        for _ in range(x0, x1 + 1):
            px[i] = int(r * alpha + px[i] * ia)
            px[i + 1] = int(g * alpha + px[i + 1] * ia)
            px[i + 2] = int(b * alpha + px[i + 2] * ia)
            i += 3

    # ---- shapes (authored coords, scaled by SS) --------------------
    def rect(self, x, y, w, h, color):
        x0, y0 = int(x * SS), int(y * SS)
        x1, y1 = int((x + w) * SS) - 1, int((y + h) * SS) - 1
        for yy in range(y0, y1 + 1):
            self.hspan(yy, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry)
        for y in range(y0, y1 + 1):
            t = (y - cy) / ry
            if t < -1.0 or t > 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            self.hspan(y, int(cx - dx), int(cx + dx), color)

    def ellipse_blend(self, cx, cy, rx, ry, color, alpha):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry)
        for y in range(y0, y1 + 1):
            t = (y - cy) / ry
            if t < -1.0 or t > 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            self.blend_span(y, int(cx - dx), int(cx + dx), color, alpha)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def ring(self, cx, cy, r, width, color):
        self.circle(cx, cy, r, color)
        # punch the middle back out is impossible without the backdrop,
        # so rings are drawn as thick arc strokes instead
        raise AssertionError("use arc()")

    def polygon(self, pts, color):
        p = [(x * SS, y * SS) for x, y in pts]
        ys = [q[1] for q in p]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(p)
        for y in range(y0, y1 + 1):
            nodes = []
            for i in range(n):
                x1, yy1 = p[i]
                x2, yy2 = p[(i + 1) % n]
                if yy1 == yy2:
                    continue
                if (yy1 <= y < yy2) or (yy2 <= y < yy1):
                    nodes.append(x1 + (y - yy1) * (x2 - x1) / (yy2 - yy1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.hspan(y, int(nodes[i]), int(nodes[i + 1]), color)

    def rounded_rect(self, x, y, w, h, r, color):
        self.rect(x + r, y, w - 2 * r, h, color)
        self.rect(x, y + r, w, h - 2 * r, color)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, color)

    def _stamp(self, cx, cy, r, color, alpha=None):
        """Filled circle stamp in device pixels, row spans cached by radius."""
        ri = int(round(r))
        rows = self._stamp_cache.get(ri)
        if rows is None:
            rows = []
            for dy in range(-ri, ri + 1):
                dx = int(math.sqrt(max(0, ri * ri - dy * dy)))
                rows.append((dy, dx))
            self._stamp_cache[ri] = rows
        cxi, cyi = int(round(cx)), int(round(cy))
        if alpha is None:
            for dy, dx in rows:
                self.hspan(cyi + dy, cxi - dx, cxi + dx, color)
        else:
            for dy, dx in rows:
                self.blend_span(cyi + dy, cxi - dx, cxi + dx, color, alpha)

    def line(self, x1, y1, x2, y2, width, color, alpha=None):
        x1, y1, x2, y2 = x1 * SS, y1 * SS, x2 * SS, y2 * SS
        r = width * SS / 2.0
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(dist / max(2.0, r * 0.55)))
        for i in range(steps + 1):
            t = i / steps
            self._stamp(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r, color, alpha)

    def polyline(self, pts, width, color, closed=False, alpha=None):
        seq = list(pts) + ([pts[0]] if closed else [])
        for i in range(len(seq) - 1):
            self.line(seq[i][0], seq[i][1], seq[i + 1][0], seq[i + 1][1],
                      width, color, alpha)

    def curve(self, p0, p1, p2, width, color, alpha=None):
        """Quadratic bezier as a thick stroke."""
        pts = []
        for i in range(41):
            t = i / 40.0
            u = 1.0 - t
            pts.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                        u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
        self.polyline(pts, width, color, alpha=alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, alpha=None):
        """Elliptical arc stroke, angles in degrees (0 = +x, CCW positive
        in math space; screen y is flipped so positive sweeps upward)."""
        sweep = abs(a1 - a0)
        steps = max(8, int(sweep / 3))
        pts = []
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append((cx + rx * math.cos(a), cy - ry * math.sin(a)))
        self.polyline(pts, width, color, alpha=alpha)

    def outlined_ellipse(self, cx, cy, rx, ry, color, ow=5):
        self.ellipse(cx, cy, rx + ow, ry + ow, INK)
        self.ellipse(cx, cy, rx, ry, color)

    def outlined_polygon(self, pts, color, ow=9):
        self.polygon(pts, color)
        self.polyline(pts, ow, INK, closed=True)

    def outlined_rrect(self, x, y, w, h, r, color, ow=5):
        self.rounded_rect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, INK)
        self.rounded_rect(x, y, w, h, r, color)


# ---- tiny 5x7 block font -------------------------------------------
FONT = {
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "G": (".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    "!": ("..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."),
    " ": (".....",) * 7,
}


def draw_text(cv, text, cx, cy, scale, color):
    """Centered block text; scale = authored pixels per font pixel."""
    tw = len(text) * 6 * scale - scale
    x = cx - tw / 2.0
    y = cy - 3.5 * scale
    for ch in text:
        glyph = FONT.get(ch, FONT[" "])
        for row, line in enumerate(glyph):
            for col, cell in enumerate(line):
                if cell == "#":
                    cv.rect(x + col * scale, y + row * scale, scale, scale, color)
        x += 6 * scale


def sparkle(cv, cx, cy, r, color):
    cv.polygon([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22),
                (cx + r, cy), (cx + r * 0.22, cy + r * 0.22),
                (cx, cy + r), (cx - r * 0.22, cy + r * 0.22),
                (cx - r, cy), (cx - r * 0.22, cy - r * 0.22)], color)


def rot(pts, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]


# ---- PNG output ------------------------------------------------------
def encode_png(px, w, h):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += px[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def downsample(cv):
    """Box-average the supersampled canvas down to W x H."""
    out = bytearray(W * H * 3)
    src, sw = cv.px, cv.w
    for y in range(H):
        r0 = (2 * y) * sw * 3
        r1 = (2 * y + 1) * sw * 3
        o = y * W * 3
        for x in range(W):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            out[o] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3]) >> 2
            out[o + 1] = (src[i0 + 1] + src[i0 + 4] + src[i1 + 1] + src[i1 + 4]) >> 2
            out[o + 2] = (src[i0 + 2] + src[i0 + 5] + src[i1 + 2] + src[i1 + 5]) >> 2
            o += 3
    return out


# ---- scene -----------------------------------------------------------
def wavy(cv, x0, y0, x1, y1, amp, waves, width, color, phase=0.0):
    pts = []
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    for i in range(61):
        t = i / 60.0
        off = amp * math.sin(phase + t * waves * 2 * math.pi) * math.sin(t * math.pi)
        pts.append((x0 + dx * t + nx * off, y0 + dy * t + ny * off))
    cv.polyline(pts, width, color)


def limb(cv, pts, width, color):
    cv.polyline(pts, width + 13, INK)
    cv.polyline(pts, width, color)


def draw_wall(cv):
    for y in range(H):
        t = y / (H - 1)
        c = tuple(int(WALL_TOP[i] + (WALL_BOT[i] - WALL_TOP[i]) * t)
                  for i in range(3))
        cv.rect(0, y, W, 1, c)
    # cabin panels
    for x in (64, 960):
        cv.line(x, 0, x, H, 4, PANEL_LINE)
    cv.line(0, 72, W, 72, 4, PANEL_LINE)
    cv.line(0, 952, W, 952, 4, PANEL_LINE)
    cv.rect(0, 956, W, 68, PANEL)
    for i in range(16):  # hazard chevrons along the floor panel
        x = i * 64
        cv.polygon([(x, 1024), (x + 32, 956), (x + 64, 956), (x + 32, 1024)],
                   YELLOW if i % 2 == 0 else PANEL)
    for x in range(40, W, 92):  # rivets
        cv.circle(x, 40, 6, METAL_D)
        cv.circle(x - 2, 38, 2.5, METAL)
    # wall plaque
    cv.outlined_rrect(96, 852, 196, 64, 14, (240, 244, 248), ow=4)
    cv.rect(96, 852, 196, 16, ACCENT)
    draw_text(cv, "ZERO G", 194, 892, 4.6, INK)
    # little control lights on the right wall
    for i, c in enumerate((ACCENT, YELLOW, TEAL)):
        cv.outlined_ellipse(962, 300 + i * 56, 13, 13, c, ow=3.5)


def draw_window(cv):
    cx, cy = 292, 372
    cv.circle(cx, cy, 266, INK)
    cv.circle(cx, cy, 258, METAL_D)
    cv.circle(cx, cy, 244, METAL)
    cv.circle(cx, cy, 228, INK)
    cv.circle(cx, cy, 222, SPACE)
    cv.clip = (cx * SS, cy * SS, 222 * SS)
    # stars inside the window
    seed = 1234567
    for _ in range(90):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        sx = 70 + seed % 450
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        sy = 150 + seed % 300
        r = 2.2 if seed % 5 else 3.6
        cv.circle(sx, sy, r, STAR if seed % 3 else CLOUD)
    # Earth, big and low in the porthole
    ex, ey, er = 262, 512, 208
    cv.circle(ex, ey, er + 10, ATMO)
    cv.circle(ex, ey, er, EARTH)
    cv.ellipse(ex + 78, ey + 66, 150, 128, EARTH_D)  # night-side shading
    # continents: blobby overlapping ellipses
    for bx, by, brx, bry, c in (
            (168, 420, 74, 46, LAND), (128, 462, 48, 58, LAND_D),
            (196, 486, 40, 34, LAND), (330, 402, 62, 40, LAND),
            (372, 448, 44, 52, LAND_D), (300, 520, 56, 36, LAND),
            (210, 578, 66, 34, LAND_D), (392, 540, 38, 30, LAND),
            (222, 404, 34, 24, LAND_D), (104, 420, 30, 36, LAND),
            (356, 486, 30, 26, LAND), (158, 540, 36, 26, LAND),
            (268, 466, 26, 20, LAND_D), (420, 470, 24, 34, LAND_D)):
        cv.ellipse(bx, by, brx, bry, c)
    # cloud swirls
    for bx, by, brx, bry in ((170, 398, 66, 17), (330, 452, 78, 19),
                              (226, 530, 88, 20), (376, 366, 48, 14),
                              (128, 512, 52, 15), (292, 600, 70, 16)):
        cv.ellipse(bx, by, brx, bry, CLOUD)
        cv.ellipse(bx - brx * 0.4, by - 8, brx * 0.45, bry * 0.8, CLOUD)
    cv.arc(ex, ey, er + 4, er + 4, 18, 162, 7, ATMO)  # atmosphere rim light
    # crescent moon
    cv.circle(438, 216, 30, (250, 240, 200))
    cv.circle(424, 206, 26, SPACE)
    cv.clip = None
    # frame rivets + glass sheen
    for i in range(12):
        a = math.radians(i * 30 + 15)
        rx, ry = cx + 251 * math.cos(a), cy + 251 * math.sin(a)
        cv.circle(rx, ry, 8, INK)
        cv.circle(rx, ry, 5.5, METAL)
    cv.arc(cx, cy, 196, 196, 96, 158, 10, (150, 190, 226), alpha=0.13)
    cv.arc(cx, cy, 172, 172, 104, 142, 6, (150, 190, 226), alpha=0.11)


def draw_floating(cv):
    # escaped noodle strand drifting away with a broth droplet
    wavy(cv, 356, 668, 452, 596, 20, 2.2, 9, INK)
    wavy(cv, 356, 668, 452, 596, 20, 2.2, 5.5, NOODLE)
    cv.circle(468, 588, 11, BROTH)
    cv.circle(464, 584, 4, (255, 214, 150))
    # floating spoon, lower left
    cv.line(150, 742, 216, 806, 15, INK)
    cv.line(150, 742, 216, 806, 8, METAL)
    cv.outlined_ellipse(138, 730, 30, 20, METAL, ow=4)
    cv.ellipse(138, 730, 19, 11, METAL_D)
    # sauce packet tumbling top-right
    pkt = rot([(896, 196), (962, 196), (962, 262), (896, 262)], 929, 229, 24)
    cv.outlined_polygon(pkt, ACCENT, ow=8)
    cv.line(906, 214, 952, 240, 7, CLOUD)
    sparkle(cv, 929, 238, 13, YELLOW)
    # broth droplets + sparkles
    for x, y, r in ((420, 300, 8), (884, 420, 9), (150, 676, 7), (946, 700, 8)):
        cv.circle(x, y, r, BROTH)
        cv.circle(x - r * 0.35, y - r * 0.35, r * 0.32, (255, 220, 160))
    for x, y, r in ((120, 120, 17), (934, 120, 14), (884, 836, 16),
                    (84, 806, 13), (486, 128, 12)):
        sparkle(cv, x, y, r, STAR)


def draw_cup(cv):
    # peeled foil lid flapping in zero g
    lid = [(618, 716), (712, 668), (748, 706), (656, 752)]
    cv.outlined_polygon(lid, METAL, ow=8)
    cv.line(640, 712, 722, 686, 8, CUP_RED)
    # cup body
    body = [(402, 736), (638, 736), (606, 910), (434, 910)]
    cv.outlined_polygon(body, CUP, ow=10)
    cv.polygon([(402, 736), (638, 736), (632, 792), (408, 792)], CUP_RED)
    cv.polygon([(414, 852), (626, 852), (618, 884), (422, 884)], YELLOW)
    draw_text(cv, "RAMEN", 520, 824, 5.6, ACCENT_D)
    sparkle(cv, 452, 764, 14, YELLOW)
    sparkle(cv, 592, 764, 14, YELLOW)
    # broth surface + noodle mound
    cv.outlined_ellipse(520, 736, 118, 35, BROTH, ow=5)
    for bx, by, brx, bry in ((478, 724, 58, 22), (548, 720, 62, 24),
                              (514, 708, 52, 20)):
        cv.ellipse(bx, by, brx, bry, NOODLE)
    for i in range(5):  # noodle squiggles on the surface
        wavy(cv, 446 + i * 8, 716 + i * 7, 596 - i * 6, 712 + i * 8,
             7, 3.2, 4.5, NOODLE_D, phase=i * 1.7)
    # halved egg
    cv.outlined_ellipse(448, 716, 34, 25, EGG_WHITE, ow=4)
    cv.circle(448, 716, 14, YOLK)
    cv.circle(443, 711, 4.5, (255, 214, 110))
    # narutomaki swirl
    cv.outlined_ellipse(592, 724, 27, 21, EGG_WHITE, ow=4)
    cv.arc(592, 724, 15, 11, 0, 300, 5, PINK)
    cv.arc(592, 724, 7, 5, 40, 340, 4.5, PINK)
    # green onions
    for x, y in ((500, 700), (540, 730), (486, 736), (566, 702), (522, 716)):
        cv.circle(x, y, 7, GREEN_ONION)
        cv.circle(x, y, 3.2, (190, 240, 180))
    # steam curls escaping upward
    for x0, ph in ((452, 0.0), (520, 2.1)):
        wavy(cv, x0, 688, x0 - 26, 596, 16, 1.6, 9, CLOUD, phase=ph)


def draw_corgi(cv):
    # tether cable curling off to the right wall
    pts = [(856, 560)]
    for i in range(1, 25):
        t = i / 24.0
        pts.append((856 + 150 * t, 560 + 130 * t + 34 * math.sin(t * 9.0)))
    cv.polyline(pts, 15, INK)
    cv.polyline(pts, 8, YELLOW)
    # backpack
    cv.outlined_rrect(812, 520, 96, 190, 34, SUIT_SH, ow=5)
    cv.outlined_rrect(832, 548, 56, 66, 14, TEAL, ow=4)
    cv.circle(860, 648, 15, ACCENT)
    cv.circle(860, 648, 15, ACCENT)
    cv.outlined_ellipse(860, 648, 15, 15, ACCENT, ow=3.5)
    # wagging tail with motion arcs
    cv.outlined_ellipse(856, 748, 52, 34, FUR, ow=5)
    cv.ellipse(878, 740, 30, 20, CREAM)
    cv.arc(856, 748, 78, 56, -38, 42, 7, PANEL_LINE)
    cv.arc(856, 748, 100, 74, -30, 36, 7, PANEL_LINE)
    # kicking legs (the left boot is drawn after the cup so it peeks out)
    limb(cv, [(606, 782), (536, 856), (482, 900)], 56, SUIT)
    limb(cv, [(758, 782), (812, 838), (846, 872)], 56, SUIT)
    boot_r = rot([(800, 852), (892, 852), (902, 904), (794, 904)], 848, 878, 18)
    cv.outlined_polygon(boot_r, ACCENT, ow=9)
    cv.line(806, 890, 894, 876, 9, CLOUD)
    # round suit body
    cv.outlined_ellipse(680, 668, 168, 158, SUIT, ow=6)
    cv.ellipse(680, 726, 118, 92, (228, 236, 246))      # belly shading
    cv.arc(680, 668, 150, 140, 200, 320, 7, SUIT_LINE)  # suit seam
    # chest control panel
    cv.outlined_rrect(612, 584, 136, 96, 18, SUIT_SH, ow=4.5)
    for i, c in enumerate((ACCENT, TEAL, YELLOW)):
        cv.outlined_ellipse(646 + i * 34, 618, 12, 12, c, ow=3)
    cv.outlined_rrect(632, 640, 96, 24, 8, (52, 84, 120), ow=3)
    cv.line(642, 652, 700, 652, 6, TEAL)
    # mission patch + name tag
    cv.outlined_ellipse(566, 606, 34, 34, TEAL, ow=4)
    sparkle(cv, 566, 606, 19, YELLOW)
    cv.outlined_rrect(736, 706, 74, 26, 9, YELLOW, ow=3.5)
    draw_text(cv, "PUP", 773, 720, 2.6, INK)
    # left arm reaching for the cup
    limb(cv, [(540, 646), (478, 700), (446, 758)], 54, SUIT)


def draw_left_leg(cv):
    # left boot kicking out from behind the cup, toe below its base
    boot_l = rot([(398, 900), (494, 900), (506, 952), (392, 952)], 449, 926, -14)
    cv.outlined_polygon(boot_l, ACCENT, ow=9)
    cv.line(408, 938, 498, 922, 9, CLOUD)


def draw_head(cv):
    # upright corgi ears (inside the helmet bubble)
    cv.outlined_polygon([(592, 312), (556, 198), (662, 244)], FUR, ow=10)
    cv.outlined_polygon([(768, 312), (806, 196), (700, 244)], FUR, ow=10)
    cv.polygon([(596, 288), (578, 226), (634, 254)], PINK)
    cv.polygon([(764, 288), (784, 224), (728, 254)], PINK)
    # head
    cv.outlined_ellipse(680, 378, 150, 130, FUR, ow=6)
    cv.ellipse(680, 322, 58, 82, CREAM)                 # forehead blaze
    cv.ellipse(572, 420, 46, 58, FUR_L)                 # cheek fluff
    cv.ellipse(788, 420, 46, 58, FUR_L)
    cv.outlined_ellipse(680, 448, 92, 64, CREAM, ow=4)  # muzzle
    cv.ellipse(566, 442, 30, 18, CHEEK)                 # rosy cheeks
    cv.ellipse(794, 442, 30, 18, CHEEK)
    # happy raised brows
    cv.arc(616, 352, 30, 20, 25, 155, 9, FUR_D)
    cv.arc(744, 352, 30, 20, 25, 155, 9, FUR_D)
    # big shiny eyes glancing down at the noodles
    for ex in (616, 744):
        cv.ellipse(ex, 384, 19, 26, NOSE)
        cv.circle(ex - 6, 372, 7, CLOUD)
        cv.circle(ex + 6, 394, 3.6, CLOUD)
    # nose + open slurping mouth with tongue
    cv.outlined_ellipse(680, 432, 31, 21, NOSE, ow=3.5)
    cv.ellipse(668, 424, 10, 6, (110, 96, 120))
    cv.ellipse(680, 486, 37, 29, (120, 44, 52))
    cv.ellipse(680, 500, 24, 15, PINK)
    cv.arc(680, 486, 37, 29, 180, 360, 6, INK)
    # collar ring where the bubble meets the suit (noodles pass over it)
    cv.outlined_ellipse(680, 548, 126, 32, METAL, ow=5)
    cv.ellipse(680, 541, 110, 22, METAL_D)


def draw_noodles_and_paws(cv):
    # noodle bundle lifted high by the chopsticks, right beside the mouth,
    # with long strands raining back down to the cup
    for i, off in enumerate((-34, -17, 0, 17, 34)):
        wavy(cv, 756 + off * 0.4, 488, 540 + off, 716, 17, 2.8, 10, INK,
             phase=i * 1.3)
        wavy(cv, 756 + off * 0.4, 488, 540 + off, 716, 17, 2.8, 6, NOODLE,
             phase=i * 1.3)
    # the slurp: strands from the bundle straight into the open mouth
    for off, ph in ((-12, 0.4), (0, 2.2), (12, 4.0)):
        wavy(cv, 736 + off, 486, 692 + off // 2, 488, 9, 1.6, 11, INK, phase=ph)
        wavy(cv, 736 + off, 486, 692 + off // 2, 488, 9, 1.6, 7, NOODLE,
             phase=ph)
    # one strand escaping the corner of the mouth
    wavy(cv, 652, 502, 626, 566, 10, 1.8, 9, INK, phase=1.1)
    wavy(cv, 652, 502, 626, 566, 10, 1.8, 5.5, NOODLE, phase=1.1)
    cv.ellipse(756, 486, 36, 24, NOODLE)  # bundle knot on the sticks
    cv.arc(756, 486, 36, 24, 0, 360, 5, NOODLE_D)
    cv.arc(756, 486, 21, 13, 20, 330, 4.5, NOODLE_D)
    # chopsticks reaching from the glove up to the bundle
    for x1, y1, x2, y2 in ((922, 596, 742, 472), (902, 630, 764, 502)):
        cv.line(x1, y1, x2, y2, 16, INK)
        cv.line(x1, y1, x2, y2, 10, WOOD)
        cv.line(x1 - 6, y1 - 3, x2 + 30, y2 + 12, 3.5, WOOD_D)
    # right arm + glove gripping the sticks
    limb(cv, [(812, 642), (856, 626), (878, 616)], 54, SUIT)
    cv.outlined_ellipse(880, 614, 40, 36, SUIT, ow=5)
    for fx, fy in ((852, 592), (846, 620), (856, 646)):
        cv.outlined_ellipse(fx, fy, 17, 14, SUIT, ow=4)
    # left glove steadying the cup
    cv.outlined_ellipse(436, 768, 38, 34, SUIT, ow=5)
    for fx, fy in ((414, 742), (408, 770), (416, 796)):
        cv.outlined_ellipse(fx, fy, 16, 13, SUIT, ow=4)


def draw_helmet(cv):
    # glass tint + bubble rim + highlights
    cv.ellipse_blend(680, 362, 206, 206, GLASS_HI, 0.10)
    cv.arc(680, 362, 212, 212, 0, 360, 13, METAL)
    cv.arc(680, 362, 212, 212, 0, 360, 4, INK)
    cv.arc(680, 362, 178, 178, 108, 162, 15, GLASS_HI, alpha=0.5)
    cv.arc(680, 362, 150, 150, 116, 150, 8, GLASS_HI, alpha=0.4)
    cv.circle(548, 252, 10, CLOUD)
    # helmet lamp: a tiny astronaut detail
    cv.outlined_rrect(858, 300, 34, 44, 10, YELLOW, ow=4)
    cv.circle(875, 322, 9, CLOUD)


def draw_bubble(cv):
    cv.polygon([(796, 148), (836, 196), (748, 158)], CLOUD)
    cv.outlined_ellipse(846, 104, 132, 56, CLOUD, ow=5)
    draw_text(cv, "SLURP!", 846, 104, 6.4, ACCENT_D)


def render():
    cv = Canvas(W * SS, H * SS)
    draw_wall(cv)
    draw_window(cv)
    draw_floating(cv)
    draw_corgi(cv)
    draw_cup(cv)
    draw_left_leg(cv)
    draw_head(cv)
    draw_noodles_and_paws(cv)
    draw_helmet(cv)
    draw_bubble(cv)
    return encode_png(downsample(cv), W, H)


def main():
    png = render()
    targets = []
    env_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if env_dir:
        targets.append(os.path.join(env_dir, "entry.png"))
    targets.append("/output/entry.png")
    targets.append(os.path.join("output", "entry.png"))
    written = []
    for path in targets:
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(png)
            written.append(path)
        except OSError:
            pass
    if not written:
        raise SystemExit("could not write entry.png to any output location")
    print("wrote %s (%d bytes, %dx%d)" % (", ".join(written), len(png), W, H))


if __name__ == "__main__":
    main()
