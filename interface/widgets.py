"""Shared UI building blocks: Screen base, background, top bar, hint bar,
generic list screen, confirm dialog and the on-screen keyboard."""
import math
import time

import pygame

from controllers.mappings import ACTION_LABELS
from interface import theme as T


class Screen:
    overlay = False            # draw on top of the screen below it

    def __init__(self, app):
        self.app = app

    def on_enter(self):
        pass

    def on_exit(self):
        pass

    def on_key(self, event):
        return False

    def on_text(self, text):
        pass

    def handle(self, press):
        pass

    def update(self, dt):
        pass

    def animating(self):
        return False

    def draw(self, surf):
        pass

    def hints(self):
        return []


# ---- background -----------------------------------------------------------------------
class Background:
    def __init__(self, ui):
        self.ui = ui
        self.color = self.target = T.ACCENT
        self._tint_key = None
        self._tinted = None

    def set_target(self, color, snap=False):
        self.target = color
        if snap:
            self.color = color

    def update(self, dt, smooth=True):
        if self.color == self.target:
            return False
        if not smooth:
            self.color = self.target
            return True
        k = 1 - math.exp(-5 * dt)
        new = tuple(int(round(T.lerp(self.color[i], self.target[i], k))) for i in range(3))
        if new == self.color:
            new = self.target
        self.color = new
        return True

    @property
    def settling(self):
        return self.color != self.target

    def draw(self, surf, t=0.0, drift=True):
        ui = self.ui
        w, h = surf.get_size()
        surf.blit(ui.static(("bg", w, h), lambda: T.vgradient(w, h, (15, 18, 31), (6, 7, 13))), (0, 0))
        gw, gh = int(w * 1.1), int(h * 1.25)
        base = ui.static(("glow", gw, gh), lambda: T.radial_glow(gw, gh))
        key = tuple(c // 3 for c in self.color)
        if key != self._tint_key or self._tinted is None or self._tinted.get_size() != base.get_size():
            self._tint_key = key
            tinted = base.copy()
            dim = tuple(int(c * 0.78) for c in self.color)
            tinted.fill(dim + (255,), special_flags=pygame.BLEND_RGBA_MULT)
            self._tinted = tinted
        dx = math.sin(t * 0.25) * w * 0.02 if drift else 0
        dy = math.cos(t * 0.21) * h * 0.015 if drift else 0
        surf.blit(self._tinted, (w // 2 - gw // 2 + dx, -int(gh * 0.38) + dy))


# ---- chrome -------------------------------------------------------------------------------
def draw_topbar(app, surf):
    ui = app.ui
    w = surf.get_width()
    m = ui.px(48)
    cy = ui.px(40)
    sq = ui.px(30)
    T.rrect(surf, T.ACCENT, (m, cy - sq // 2, sq, sq), ui.px(8))
    ui.draw_text(surf, "A", (m + sq // 2, cy), 20, (8, 12, 22), True, "center")
    ui.draw_text(surf, "A LUNCHER", (m + sq + ui.px(14), cy), 24, T.TEXT, True, "midleft")

    x = w - m
    clock = time.strftime("%H:%M")
    r = ui.draw_text(surf, clock, (x, cy), 22, T.TEXT, True, "midright")
    x = r.left - ui.px(28)
    mem = app.sysinfo()
    if mem:
        r = ui.draw_text(surf, "RAM %d%%" % mem[1], (x, cy), 16, T.MUTED, False, "midright")
        x = r.left - ui.px(28)
    reg = app.input.registry
    if reg.count:
        label = reg.primary.name if reg.count == 1 else "%d controllers" % reg.count
        r = ui.draw_text(surf, label, (x, cy), 16, T.TEXT, False, "midright", max_w=260)
        col = T.GOOD
    else:
        r = ui.draw_text(surf, "No controller", (x, cy), 16, T.MUTED, False, "midright")
        col = T.MUTED
    # gamepad icon
    ix = r.left - ui.px(14)
    gw, gh = ui.px(26), ui.px(16)
    body = pygame.Rect(ix - gw, cy - gh // 2, gw, gh)
    T.rrect(surf, col, body, ui.px(7))
    pygame.draw.circle(surf, T.BG, (body.left + ui.px(7), cy), ui.px(3))
    pygame.draw.circle(surf, T.BG, (body.right - ui.px(7), cy), ui.px(3))


def draw_hint_bar(app, surf, hints):
    ui = app.ui
    w, h = surf.get_size()
    cy = h - ui.px(34)
    x = ui.px(48)
    use_pad = app.input.registry.count > 0
    ctype = app.input.registry.controller_type()
    for action, label in hints:
        if use_pad:
            logical = (app.input.bindings.get(action) or [None])[0]
            x += T.draw_glyph(surf, ui, logical, x, cy, 24, ctype) if logical else 0
        else:
            x += T.draw_keycap(surf, ui, T.KEYCAPS.get(action, action), x, cy, 24)
        x += ui.px(8)
        r = ui.draw_text(surf, label, (x, cy), 16, T.MUTED, False, "midleft")
        x = r.right + ui.px(26)


# ---- list screen ----------------------------------------------------------------------------
def Action(label, fn, value="", danger=False):
    return {"kind": "action", "label": label, "fn": fn, "value": value, "danger": danger}


def Toggle(label, get, set_):
    return {"kind": "toggle", "label": label, "get": get, "set": set_}


def Choice(label, options, get, set_):
    return {"kind": "choice", "label": label, "options": options, "get": get, "set": set_}


def Section(label):
    return {"kind": "section", "label": label}


def Info(label, text):
    return {"kind": "info", "label": label, "text": text}


class ListScreen(Screen):
    ROW = 52

    def __init__(self, app, title, items, overlay=False, width=780, subtitle=""):
        super().__init__(app)
        self.title, self.items, self.overlay, self.width, self.subtitle = title, items, overlay, width, subtitle
        self.sel = self._first_selectable(0, 1)
        self.top = 0.0

    def _selectable(self, i):
        return self.items[i]["kind"] in ("action", "toggle", "choice")

    def _first_selectable(self, start, step):
        i = start
        for _ in range(len(self.items)):
            if 0 <= i < len(self.items) and self._selectable(i):
                return i
            i += step
        return 0

    def _move(self, step):
        i = self.sel
        for _ in range(len(self.items)):
            i = (i + step) % len(self.items)
            if self._selectable(i):
                self.sel = i
                self.app.input.vibrate(0.12, 25)
                return

    def _change(self, direction):
        it = self.items[self.sel]
        if it["kind"] == "toggle":
            it["set"](not it["get"]())
        elif it["kind"] == "choice":
            vals = [v for v, _ in it["options"]]
            cur = it["get"]()
            idx = vals.index(cur) if cur in vals else 0
            it["set"](vals[(idx + direction) % len(vals)])

    def handle(self, press):
        a = press.action
        it = self.items[self.sel] if self.items else None
        if a == "up":
            self._move(-1)
        elif a == "down":
            self._move(1)
        elif a in ("left", "right") and it:
            self._change(-1 if a == "left" else 1)
        elif a == "confirm" and it:
            if it["kind"] == "action":
                it["fn"]()
            else:
                self._change(1)
        elif a == "back":
            self.app.pop()

    def animating(self):
        return abs(self.top - self._target_top()) > 0.5

    def _target_top(self):
        ui, h = self.app.ui, self.app.ui.h
        view = (h - ui.px(260)) // ui.px(self.ROW)
        return max(0, self.sel - view // 2) * ui.px(self.ROW) if len(self.items) > view else 0

    def update(self, dt):
        tgt = self._target_top()
        if not self.app.settings.animations_enabled:
            self.top = tgt
        else:
            self.top += (tgt - self.top) * (1 - math.exp(-16 * dt))
            if abs(self.top - tgt) < 0.5:
                self.top = tgt

    def hints(self):
        h = [("confirm", "Select"), ("back", "Back")]
        if self.items and self.items[self.sel]["kind"] in ("toggle", "choice"):
            h.insert(1, ("left", "Change"))
        return h

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        if self.overlay:
            shade = ui.static(("shade", w, h), lambda: _shade(w, h))
            surf.blit(shade, (0, 0))
        pw = min(ui.px(self.width), w - ui.px(60))
        panel = pygame.Rect((w - pw) // 2, ui.px(96), pw, h - ui.px(96) - ui.px(84))
        T.rrect(surf, T.PANEL, panel, ui.px(20))
        T.rrect(surf, T.PANEL_LINE, panel, ui.px(20), 1)
        ui.draw_text(surf, self.title, (panel.x + ui.px(32), panel.y + ui.px(30)), 28, T.TEXT, True)
        if self.subtitle:
            ui.draw_text(surf, self.subtitle, (panel.right - ui.px(32), panel.y + ui.px(40)), 15, T.MUTED,
                         False, "midright", max_w=pw // 2)
        area = pygame.Rect(panel.x + ui.px(16), panel.y + ui.px(84), pw - ui.px(32), panel.h - ui.px(100))
        row = ui.px(self.ROW)
        clip = surf.get_clip()
        surf.set_clip(area)
        y = area.y - int(self.top)
        for i, it in enumerate(self.items):
            r = pygame.Rect(area.x, y, area.w, row - ui.px(6))
            y += row
            if r.bottom < area.top or r.top > area.bottom:
                continue
            kind = it["kind"]
            if kind == "section":
                ui.draw_text(surf, it["label"].upper(), (r.x + ui.px(16), r.bottom - ui.px(10)), 13, T.ACCENT, True,
                             "bottomleft")
                continue
            selected = i == self.sel
            if selected:
                T.rrect(surf, T.PANEL_HI, r, ui.px(12))
                T.rrect(surf, T.ACCENT, (r.x, r.y + ui.px(8), ui.px(4), r.h - ui.px(16)), ui.px(2))
            color = T.BAD if it.get("danger") else (T.TEXT if kind != "info" else T.MUTED)
            ui.draw_text(surf, it["label"], (r.x + ui.px(20), r.centery), 19, color, selected, "midleft",
                         max_w=(pw // 2 if kind != "action" or it.get("value") else pw - 100))
            rx = r.right - ui.px(20)
            if kind == "toggle":
                _draw_switch(surf, ui, rx, r.centery, it["get"]())
            elif kind == "choice":
                cur = it["get"]()
                txt = next((t for v, t in it["options"] if v == cur), str(cur))
                label = ("‹  %s  ›" % txt) if selected else txt
                ui.draw_text(surf, label, (rx, r.centery), 18, T.ACCENT if selected else T.MUTED, selected,
                             "midright", max_w=pw // 2)
            elif kind == "info":
                ui.draw_text(surf, it["text"] if isinstance(it["text"], str) else it["text"](), (rx, r.centery),
                             16, T.MUTED, False, "midright", max_w=pw // 2)
            elif kind == "action" and it.get("value"):
                v = it["value"]() if callable(it["value"]) else it["value"]
                ui.draw_text(surf, v, (rx, r.centery), 16, T.MUTED, False, "midright", max_w=pw // 2)
            elif kind == "action" and selected:
                ui.draw_text(surf, "›", (rx, r.centery), 24, T.ACCENT, True, "midright")
        surf.set_clip(clip)


def _shade(w, h):
    s = pygame.Surface((w, h), pygame.SRCALPHA)
    s.fill((4, 6, 12, 190))
    return s


def _draw_switch(surf, ui, right, cy, on):
    w, h = ui.px(52), ui.px(26)
    r = pygame.Rect(right - w, cy - h // 2, w, h)
    T.rrect(surf, T.ACCENT if on else T.PANEL_LINE, r, h // 2)
    k = h - ui.px(8)
    kx = r.right - ui.px(4) - k if on else r.left + ui.px(4)
    pygame.draw.ellipse(surf, (255, 255, 255), (kx, r.y + ui.px(4), k, k))


# ---- confirm dialog ---------------------------------------------------------------------------------
class ConfirmDialog(Screen):
    overlay = True

    def __init__(self, app, title, message, on_yes, yes_label="Yes", danger=False):
        super().__init__(app)
        self.title, self.message, self.on_yes = title, message, on_yes
        self.yes_label, self.danger = yes_label, danger
        self.sel = 1 if danger else 0           # dangerous actions default to "Cancel"

    def handle(self, press):
        if press.action in ("left", "right", "up", "down"):
            self.sel ^= 1
        elif press.action == "confirm":
            self.app.pop()
            if self.sel == 0:
                self.on_yes()
        elif press.action == "back":
            self.app.pop()

    def hints(self):
        return [("confirm", "Select"), ("back", "Cancel")]

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        surf.blit(ui.static(("shade", w, h), lambda: _shade(w, h)), (0, 0))
        pw, ph = ui.px(560), ui.px(250)
        panel = pygame.Rect((w - pw) // 2, (h - ph) // 2, pw, ph)
        T.rrect(surf, T.PANEL, panel, ui.px(20))
        T.rrect(surf, T.BAD if self.danger else T.ACCENT, panel, ui.px(20), 2)
        ui.draw_text(surf, self.title, (panel.centerx, panel.y + ui.px(46)), 26, T.TEXT, True, "center")
        ui.draw_text(surf, self.message, (panel.centerx, panel.y + ui.px(100)), 17, T.MUTED, False, "center",
                     max_w=pw - 60)
        for i, (label, col) in enumerate(((self.yes_label, T.BAD if self.danger else T.ACCENT), ("Cancel", T.PANEL_HI))):
            r = pygame.Rect(panel.x + ui.px(40) + i * (pw // 2 - ui.px(20)), panel.bottom - ui.px(88),
                            pw // 2 - ui.px(60), ui.px(52))
            T.rrect(surf, col if i == self.sel else T.PANEL_HI, r, ui.px(14))
            if i == self.sel:
                T.rrect(surf, T.TEXT, r, ui.px(14), 2)
            ui.draw_text(surf, label, r.center, 19, (8, 12, 22) if (i == self.sel and col != T.PANEL_HI) else T.TEXT,
                         True, "center")


# ---- on-screen keyboard -----------------------------------------------------------------------------------
LAYERS = {"abc": ["1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm_.:"],
          "sym": ["!@#$%^&*()", "-_=+/\\|:;.", "'\",?<>[]{}", "~`1234567890"]}
SPECIAL = [("layer", 0, 2), ("shift", 2, 2), ("space", 4, 4), ("del", 8, 1), ("ok", 9, 1)]


class OSKScreen(Screen):
    """Controller-friendly text entry. Also accepts a physical keyboard."""

    def __init__(self, app, title, initial, on_done, max_len=60, hint=""):
        super().__init__(app)
        self.title, self.text, self.on_done, self.max_len, self.hint = title, initial[:max_len], on_done, max_len, hint
        self.layer, self.shift = "abc", False
        self.row, self.col = 1, 0

    def on_enter(self):
        pygame.key.start_text_input()

    def on_exit(self):
        pygame.key.stop_text_input()

    # -- text -----------------------------------------------------------------
    def _type(self, ch):
        if len(self.text) < self.max_len:
            self.text += ch

    def on_text(self, text):
        for ch in text:
            if ch.isprintable():
                self._type(ch)

    def on_key(self, event):
        if event.key == pygame.K_BACKSPACE:
            self.text = self.text[:-1]
            return True
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._finish()
            return True
        if event.key == pygame.K_ESCAPE:
            self.app.pop()
            return True
        return event.key not in (pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT, pygame.K_TAB) \
            and event.unicode and event.unicode.isprintable()

    def _finish(self):
        text = self.text.strip()
        self.app.pop()
        self.on_done(text)

    # -- pad navigation ------------------------------------------------------------
    def _press_key(self):
        if self.row < 4:
            ch = LAYERS[self.layer][self.row][self.col]
            self._type(ch.upper() if self.shift else ch)
            return
        name = next(n for n, c, w in SPECIAL if c <= self.col < c + w)
        if name == "layer":
            self.layer = "sym" if self.layer == "abc" else "abc"
        elif name == "shift":
            self.shift = not self.shift
        elif name == "space":
            self._type(" ")
        elif name == "del":
            self.text = self.text[:-1]
        elif name == "ok":
            self._finish()

    def handle(self, press):
        a = press.action
        if a == "up":
            self.row = (self.row - 1) % 5
        elif a == "down":
            self.row = (self.row + 1) % 5
        elif a == "left":
            self.col = (self.col - 1) % 10
        elif a == "right":
            self.col = (self.col + 1) % 10
        elif a == "confirm":
            self._press_key()
        elif a == "back":
            self.text = self.text[:-1]
        elif a == "x":
            self._type(" ")
        elif a == "y":
            self.shift = not self.shift
        elif a == "select":
            self.layer = "sym" if self.layer == "abc" else "abc"
        elif a == "start":
            self._finish()

    def hints(self):
        return [("confirm", "Type"), ("back", "Delete"), ("x", "Space"), ("y", "Shift"), ("select", "123/abc"),
                ("start", "Done")]

    def animating(self):
        return self.app.settings.animations_enabled

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        surf.blit(ui.static(("shade", w, h), lambda: _shade(w, h)), (0, 0))
        pw = min(ui.px(900), w - ui.px(40))
        ph = ui.px(520)
        panel = pygame.Rect((w - pw) // 2, (h - ph) // 2 - ui.px(10), pw, ph)
        T.rrect(surf, T.PANEL, panel, ui.px(22))
        T.rrect(surf, T.PANEL_LINE, panel, ui.px(22), 1)
        ui.draw_text(surf, self.title, (panel.x + ui.px(30), panel.y + ui.px(26)), 22, T.TEXT, True)
        field = pygame.Rect(panel.x + ui.px(30), panel.y + ui.px(70), pw - ui.px(60), ui.px(54))
        T.rrect(surf, T.BG, field, ui.px(12))
        T.rrect(surf, T.ACCENT, field, ui.px(12), 2)
        shown = self.text
        r = ui.draw_text(surf, shown[-48:], (field.x + ui.px(16), field.centery), 20, T.TEXT, False, "midleft")
        if int(time.time() * 2) % 2 == 0:
            pygame.draw.line(surf, T.ACCENT, (r.right + 3, field.y + ui.px(12)), (r.right + 3, field.bottom - ui.px(12)), 2)
        if self.hint:
            ui.draw_text(surf, self.hint, (panel.right - ui.px(30), panel.y + ui.px(40)), 14, T.MUTED, False, "midright",
                         max_w=pw // 2)
        gx, gy = panel.x + ui.px(30), panel.y + ui.px(148)
        cw = (pw - ui.px(60)) // 10
        rh = ui.px(56)
        for ri, row in enumerate(LAYERS[self.layer]):
            for ci, ch in enumerate(row):
                r = pygame.Rect(gx + ci * cw + 3, gy + ri * rh + 3, cw - 6, rh - 6)
                sel = (ri, ci) == (self.row, self.col)
                T.rrect(surf, T.ACCENT if sel else T.PANEL_HI, r, ui.px(10))
                lab = ch.upper() if self.shift else ch
                ui.draw_text(surf, lab, r.center, 20, (8, 12, 22) if sel else T.TEXT, True, "center")
        for name, c0, span in SPECIAL:
            r = pygame.Rect(gx + c0 * cw + 3, gy + 4 * rh + 3, span * cw - 6, rh - 6)
            sel = self.row == 4 and c0 <= self.col < c0 + span
            T.rrect(surf, T.ACCENT if sel else T.PANEL_HI, r, ui.px(10))
            lab = {"layer": "123" if self.layer == "abc" else "ABC", "shift": "SHIFT", "space": "SPACE",
                   "del": "⌫", "ok": "OK"}[name]
            if name == "shift" and self.shift and not sel:
                T.rrect(surf, T.ACCENT, r, ui.px(10), 2)
            ui.draw_text(surf, lab, r.center, 16, (8, 12, 22) if sel else T.TEXT, True, "center")
