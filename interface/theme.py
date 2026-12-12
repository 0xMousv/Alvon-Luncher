"""Colours, fonts, text cache and small drawing helpers (no game logic here)."""
import colorsys
import hashlib
import os

import pygame

from config import ASSETS

BG = (9, 11, 19)
PANEL = (21, 26, 40)
PANEL_HI = (32, 40, 62)
PANEL_LINE = (44, 54, 80)
ACCENT = (82, 168, 255)
TEXT = (237, 242, 251)
MUTED = (135, 149, 173)
GOOD = (96, 214, 160)
BAD = (255, 107, 120)
WARN = (255, 196, 92)

XBOX_COLORS = {"a": (96, 190, 90), "b": (225, 70, 70), "x": (70, 130, 230), "y": (240, 190, 50)}
PS_COLORS = {"a": (110, 160, 235), "b": (235, 105, 110), "x": (215, 130, 200), "y": (90, 200, 150)}
KEYCAPS = {"confirm": "Enter", "back": "Esc", "start": "Tab", "select": "F2", "x": "X", "y": "Y",
           "page_prev": "Q", "page_next": "E", "up": "↑", "down": "↓", "left": "←", "right": "→"}


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def name_color(name, sat=0.55, val=0.62):
    h = int(hashlib.md5(name.encode("utf-8", "replace")).hexdigest()[:6], 16) % 360 / 360.0
    r, g, b = colorsys.hsv_to_rgb(h, sat, val)
    return int(r * 255), int(g * 255), int(b * 255)


class UI:
    """Scaled fonts + cached text rendering shared by every screen."""

    def __init__(self):
        self.w, self.h, self.scale = 1280, 720, 1.0
        self._fonts, self._text, self._static = {}, {}, {}
        self._font_files = {False: self._find("Inter-Medium.otf"), True: self._find("Inter-Bold.otf")}

    @staticmethod
    def _find(name):
        path = os.path.join(ASSETS, "fonts", name)
        return path if os.path.isfile(path) else None

    def set_size(self, w, h):
        self.w, self.h = w, h
        self.scale = max(0.55, h / 720.0)
        self._fonts.clear()
        self._text.clear()
        self._static.clear()

    def px(self, v):
        return max(1, int(round(v * self.scale)))

    def font(self, size, bold=False):
        key = (size, bold)
        f = self._fonts.get(key)
        if f is None:
            path = self._font_files[bold]
            try:
                f = pygame.font.Font(path, self.px(size))
            except (OSError, pygame.error):
                f = pygame.font.SysFont("arial,dejavusans", self.px(size), bold=bold)
            self._fonts[key] = f
        return f

    def text(self, s, size=20, color=TEXT, bold=False):
        key = (s, size, color, bold)
        surf = self._text.get(key)
        if surf is None:
            if len(self._text) > 400:
                self._text.clear()
            surf = self.font(size, bold).render(s, True, color)
            self._text[key] = surf
        return surf

    def fit(self, s, size, bold, max_w):
        """Ellipsize `s` so it fits `max_w` pixels."""
        f = self.font(size, bold)
        if f.size(s)[0] <= max_w:
            return s
        while len(s) > 1 and f.size(s + "…")[0] > max_w:
            s = s[:-1]
        return s.rstrip() + "…"

    def draw_text(self, surf, s, pos, size=20, color=TEXT, bold=False, anchor="topleft", max_w=None):
        if max_w:
            s = self.fit(s, size, bold, self.px(max_w))
        img = self.text(s, size, color, bold)
        rect = img.get_rect()
        setattr(rect, anchor, pos)
        surf.blit(img, rect)
        return rect

    def static(self, key, builder):
        """Cache for expensive pre-rendered surfaces; cleared on resize."""
        s = self._static.get(key)
        if s is None:
            s = self._static[key] = builder()
        return s


# ---- shapes ------------------------------------------------------------------
def rrect(surf, color, rect, radius, width=0):
    pygame.draw.rect(surf, color, rect, width, border_radius=radius)


def round_mask(surface, radius):
    w, h = surface.get_size()
    mask = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, w, h), border_radius=radius)
    out = surface.convert_alpha()
    out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return out


def vgradient(w, h, top, bottom):
    surf = pygame.Surface((w, h))
    for y in range(h):
        pygame.draw.line(surf, lerp_color(top, bottom, y / max(1, h - 1)), (0, y), (w, y))
    return surf


def radial_glow(w, h, strength=170):
    """White radial alpha mask at 1/8 resolution, scaled once (cheap)."""
    sw, sh = max(8, w // 8), max(8, h // 8)
    small = pygame.Surface((sw, sh), pygame.SRCALPHA)
    cx, cy = sw / 2, sh / 2
    maxd = (cx ** 2 + cy ** 2) ** 0.5
    for y in range(sh):
        for x in range(sw):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 / maxd
            a = max(0.0, 1.0 - d * 1.35)
            small.set_at((x, y), (255, 255, 255, int(strength * a * a)))
    return pygame.transform.smoothscale(small, (w, h))


# ---- controller glyphs ---------------------------------------------------------
def draw_glyph(surf, ui, logical, x, y, size, ctype="generic"):
    """Draw a button icon with its left edge at x, vertically centred on y.
    Returns the glyph width."""
    r = ui.px(size) // 2
    cy = y
    if logical in ("a", "b", "x", "y"):
        if ctype == "playstation":
            col = PS_COLORS[logical]
            c = (x + r, cy)
            pygame.draw.circle(surf, PANEL_HI, c, r)
            pygame.draw.circle(surf, col, c, r, max(1, r // 6))
            k, lw = int(r * 0.5), max(2, r // 5)
            if logical == "a":      # cross
                pygame.draw.line(surf, col, (c[0] - k, c[1] - k), (c[0] + k, c[1] + k), lw)
                pygame.draw.line(surf, col, (c[0] - k, c[1] + k), (c[0] + k, c[1] - k), lw)
            elif logical == "b":    # circle
                pygame.draw.circle(surf, col, c, k, lw)
            elif logical == "x":    # square
                pygame.draw.rect(surf, col, (c[0] - k, c[1] - k, 2 * k, 2 * k), lw)
            else:                   # triangle
                pygame.draw.polygon(surf, col, [(c[0], c[1] - k), (c[0] + k, c[1] + k), (c[0] - k, c[1] + k)], lw)
        else:
            col = XBOX_COLORS[logical] if ctype in ("xbox", "generic") else (150, 160, 180)
            c = (x + r, cy)
            pygame.draw.circle(surf, col, c, r)
            label = ui.text(logical.upper(), int(size * 0.62), (12, 14, 22), True)
            surf.blit(label, label.get_rect(center=c))
        return 2 * r
    if logical in ("leftshoulder", "rightshoulder", "lefttrigger", "righttrigger"):
        ps = ctype == "playstation"
        lab = {"leftshoulder": "L1" if ps else "LB", "rightshoulder": "R1" if ps else "RB",
               "lefttrigger": "L2" if ps else "LT", "righttrigger": "R2" if ps else "RT"}[logical]
        img = ui.text(lab, int(size * 0.55), TEXT, True)
        rect = pygame.Rect(x, cy - r, img.get_width() + ui.px(14), 2 * r)
        rrect(surf, PANEL_HI, rect, r // 2)
        rrect(surf, MUTED, rect, r // 2, 1)
        surf.blit(img, img.get_rect(center=rect.center))
        return rect.width
    if logical in ("start", "back"):
        lab = {"start": "≡" if ctype != "playstation" else "OPT", "back": "⧉" if ctype != "playstation" else "SHARE"}[logical]
        text = {"start": "MENU", "back": "VIEW"}[logical] if ctype != "playstation" else lab
        img = ui.text(text, int(size * 0.46), TEXT, True)
        rect = pygame.Rect(x, cy - r, img.get_width() + ui.px(16), 2 * r)
        rrect(surf, PANEL_HI, rect, r)
        rrect(surf, MUTED, rect, r, 1)
        surf.blit(img, img.get_rect(center=rect.center))
        return rect.width
    if logical.startswith("dp"):
        c = (x + r, cy)
        t = max(2, r // 3)
        pygame.draw.rect(surf, PANEL_HI, (c[0] - r, c[1] - t, 2 * r, 2 * t), border_radius=2)
        pygame.draw.rect(surf, PANEL_HI, (c[0] - t, c[1] - r, 2 * t, 2 * r), border_radius=2)
        d = {"dpup": (0, -1), "dpdown": (0, 1), "dpleft": (-1, 0), "dpright": (1, 0)}.get(logical)
        if d:
            pygame.draw.circle(surf, ACCENT, (c[0] + d[0] * int(r * 0.62), c[1] + d[1] * int(r * 0.62)), max(2, t))
        return 2 * r
    img = ui.text(logical[:6].upper(), int(size * 0.5), TEXT, True)
    rect = pygame.Rect(x, cy - r, img.get_width() + ui.px(14), 2 * r)
    rrect(surf, PANEL_HI, rect, r // 2)
    surf.blit(img, img.get_rect(center=rect.center))
    return rect.width


def draw_keycap(surf, ui, label, x, y, size=24):
    img = ui.text(label, int(size * 0.55), TEXT, True)
    h = ui.px(size)
    rect = pygame.Rect(x, y - h // 2, max(h, img.get_width() + ui.px(14)), h)
    rrect(surf, PANEL_HI, rect, ui.px(6))
    rrect(surf, MUTED, rect, ui.px(6), 1)
    surf.blit(img, img.get_rect(center=rect.center))
    return rect.width
