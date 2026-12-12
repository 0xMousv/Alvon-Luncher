"""Home screen (game carousel), 'now playing' screen and the system menu."""
import math
import time

import pygame

from interface import theme as T
from interface.library import open_game_options, start_add_game, start_scan
from interface.widgets import (Action, ConfirmDialog, ListScreen, Screen, draw_topbar)

SORT_LABELS = {"recent": "Recently played", "name": "A - Z", "added": "Recently added", "favorites": "Favorites first"}


def fmt_duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    return "%dh %02dm" % (seconds // 3600, seconds % 3600 // 60)


def fmt_ago(ts):
    if not ts:
        return "Never played"
    d = time.time() - ts
    if d < 120:
        return "Played just now"
    if d < 3600:
        return "Played %d min ago" % (d // 60)
    if d < 86400:
        return "Played %d h ago" % (d // 3600)
    return "Played %d days ago" % (d // 86400)


class HomeScreen(Screen):
    BASE_W, BASE_H, GAP, SCALE_UP = 190, 270, 26, 1.28

    def __init__(self, app):
        super().__init__(app)
        self.list = []
        self.sel = 0
        self.pos = 0.0               # animated carousel position
        self.t = 0.0
        self.refresh()
        self.pos = float(self.sel)

    # -- model ---------------------------------------------------------------------------------
    def refresh(self, keep=None):
        keep_id = (keep or (self.list[self.sel] if self.list else None) or {}).get("id") if (keep or self.list) else None
        self.list = self.app.games.sorted_games()
        self.sel = 0
        for i, g in enumerate(self.list):
            if g["id"] == keep_id:
                self.sel = i
        self.sel = min(self.sel, max(0, len(self.list) - 1))
        self._sync_accent(snap=True)

    def select_game(self, game):
        self.refresh(keep=game)
        self.pos = float(self.sel)

    def current(self):
        return self.list[self.sel] if self.list else None

    def _sync_accent(self, snap=False):
        g = self.current()
        self.app.bg.set_target(self.app.covers.accent(g) if g else T.ACCENT, snap=snap)

    def on_enter(self):
        self.refresh()

    # -- input ---------------------------------------------------------------------------------------
    def handle(self, press):
        a, n = press.action, len(self.list)
        if a == "right" and n:
            self._move(1)
        elif a == "left" and n:
            self._move(-1)
        elif a == "page_next" and n:
            self._move(5)
        elif a == "page_prev" and n:
            self._move(-5)
        elif a == "up" and n:
            self._jump(0)
        elif a == "down" and n:
            self._jump(n - 1)
        elif a == "confirm":
            g = self.current()
            if g:
                self.app.input.vibrate(0.5, 90)
                self.app.launch_game(g)
            else:
                start_add_game(self.app)
        elif a == "y" and self.current():
            open_game_options(self.app, self.current())
        elif a == "x":
            start_add_game(self.app)
        elif a == "select":
            order = list(SORT_LABELS)
            cur = self.app.settings.get("sort")
            new = order[(order.index(cur) + 1) % len(order)]
            self.app.settings.set("sort", new)
            self.refresh()
            self.pos = float(self.sel)
            self.app.toast("Sorted: " + SORT_LABELS[new])
        elif a == "start" or (a == "back" and press.source == "keyboard"):
            open_system_menu(self.app)

    def _move(self, d):
        new = max(0, min(len(self.list) - 1, self.sel + d))
        if new != self.sel:
            self.sel = new
            self._sync_accent()
            self.app.input.vibrate(0.15, 30)

    def _jump(self, idx):
        if idx != self.sel:
            self.sel = idx
            self._sync_accent()

    def hints(self):
        if not self.list:
            return [("confirm", "Add a game"), ("x", "Add game"), ("start", "Menu")]
        return [("confirm", "Play"), ("y", "Options"), ("x", "Add game"), ("select", "Sort"), ("start", "Menu")]

    # -- animation ---------------------------------------------------------------------------------------
    def update(self, dt):
        self.t += dt
        diff = self.sel - self.pos
        if not self.app.anim_level:
            self.pos = float(self.sel)
        elif abs(diff) > 0.002:
            self.pos += diff * (1 - math.exp(-13 * dt))
        else:
            self.pos = float(self.sel)

    def animating(self):
        return abs(self.sel - self.pos) > 0.002 or self.app.bg.settling or self.app.anim_level == 2 \
            or bool(self.app.covers.pending)

    # -- drawing -------------------------------------------------------------------------------------------
    def draw(self, surf):
        app, ui = self.app, self.app.ui
        w, h = surf.get_size()
        draw_topbar(app, surf)
        if not self.list:
            self._draw_empty(surf, w, h)
            return
        cw, ch = ui.px(self.BASE_W), ui.px(self.BASE_H)
        gap = ui.px(self.GAP)
        cx, cy = w // 2, int(h * 0.40)
        big = (int(cw * self.SCALE_UP), int(ch * self.SCALE_UP))
        lo = max(0, int(self.pos) - 6)
        hi = min(len(self.list), int(self.pos) + 8)
        order = sorted(range(lo, hi), key=lambda i: -abs(i - self.pos))
        extra = (big[0] - cw) // 2 + ui.px(8)
        for i in order:
            dist = i - self.pos
            focus = max(0.0, 1.0 - abs(dist))
            f = focus if app.anim_level else (1.0 if i == self.sel else 0.0)
            cardw = int(cw + (big[0] - cw) * f)
            cardh = int(ch + (big[1] - ch) * f)
            x = cx + dist * (cw + gap) + max(-1, min(1, dist)) * extra - cardw // 2
            if x > w or x + cardw < 0:
                continue
            y = cy - cardh // 2 + int((1 - f) * ui.px(14))
            game = self.list[i]
            cover = app.covers.get(game, big[0], big[1])
            if (cardw, cardh) != cover.get_size():
                cover = pygame.transform.smoothscale(cover, (cardw, cardh)) if app.anim_level == 2 \
                    else pygame.transform.scale(cover, (cardw, cardh))
            if f > 0.05:
                glow = pygame.Rect(x - ui.px(6), y - ui.px(6), cardw + ui.px(12), cardh + ui.px(12))
                T.rrect(surf, T.lerp_color(T.PANEL_LINE, app.bg.color, f), glow, ui.px(18), ui.px(3))
            cover.set_alpha(int(150 + 105 * f))
            surf.blit(cover, (x, y))
            if game["favorite"]:
                ui.draw_text(surf, "★", (x + cardw - ui.px(18), y + ui.px(18)), 20, T.WARN, True, "center")
        g = self.current()
        ty = cy + big[1] // 2 + ui.px(36)
        ui.draw_text(surf, g["name"], (w // 2, ty), 34, T.TEXT, True, "midtop", max_w=w - 200)
        parts = [g["platform"], fmt_ago(g["last_played"])]
        if g["play_time"] >= 60:
            parts.append(fmt_duration(g["play_time"]) + " played")
        ui.draw_text(surf, "   •   ".join(parts), (w // 2, ty + ui.px(48)), 17, T.MUTED, False, "midtop")
        ui.draw_text(surf, "%d / %d" % (self.sel + 1, len(self.list)), (w - ui.px(48), h - ui.px(34)), 16, T.MUTED,
                     False, "midright")
        ui.draw_text(surf, SORT_LABELS[app.settings.get("sort")], (w - ui.px(48), h - ui.px(60)), 13, T.MUTED,
                     False, "midright")

    def _draw_empty(self, surf, w, h):
        ui = self.app.ui
        cx, cy = w // 2, h // 2 - ui.px(30)
        r = pygame.Rect(0, 0, ui.px(150), ui.px(210))
        r.center = (cx, cy - ui.px(20))
        T.rrect(surf, T.PANEL_LINE, r, ui.px(18), 2)
        ui.draw_text(surf, "+", r.center, 64, T.PANEL_LINE, True, "center")
        ui.draw_text(surf, "Your library is empty", (cx, r.bottom + ui.px(34)), 30, T.TEXT, True, "center")
        ui.draw_text(surf, "Press the first button to add a game, or open the menu to scan for Steam / Epic games.",
                     (cx, r.bottom + ui.px(78)), 16, T.MUTED, False, "center", max_w=w - 120)


# ---- now playing ------------------------------------------------------------------------------------------------
class PlayingScreen(Screen):
    def __init__(self, app, session):
        super().__init__(app)
        self.session = session
        self._next_poll = 0.0
        self.t = 0.0

    def update(self, dt):
        self.t += dt
        if self.t >= self._next_poll:
            self._next_poll = self.t + 0.25
            if not self.session.poll():
                self.app.finish_session()

    def animating(self):
        return True

    def handle(self, press):
        if press.action == "start":
            self.app.push(ConfirmDialog(
                self.app, "Return to launcher?",
                "The game keeps running. Playtime stops being tracked.",
                self._stop_tracking, "Return", False))

    def _stop_tracking(self):
        self.session.stop_tracking()

    def hints(self):
        return [("start", "Return to launcher")]

    def draw(self, surf):
        app, ui = self.app, self.app.ui
        w, h = surf.get_size()
        draw_topbar(app, surf)
        g = self.session.game
        cw, ch = ui.px(190), ui.px(270)
        cover = app.covers.get(g, int(cw * HomeScreen.SCALE_UP), int(ch * HomeScreen.SCALE_UP))
        cover = pygame.transform.smoothscale(cover, (cw, ch))
        surf.blit(cover, cover.get_rect(center=(w // 2, int(h * 0.38))))
        ui.draw_text(surf, "NOW PLAYING", (w // 2, int(h * 0.38) + ch // 2 + ui.px(26)), 14, T.ACCENT, True, "midtop")
        ui.draw_text(surf, g["name"], (w // 2, int(h * 0.38) + ch // 2 + ui.px(50)), 32, T.TEXT, True, "midtop",
                     max_w=w - 200)
        elapsed = time.monotonic() - self.session.started
        if self.session.first_seen is None:
            status = "Starting..." if int(self.t * 2) % 2 else "Starting.."
        else:
            status = fmt_duration(self.session.play_seconds)
        ui.draw_text(surf, status, (w // 2, int(h * 0.38) + ch // 2 + ui.px(100)), 20, T.MUTED, False, "midtop")


# ---- system menu ----------------------------------------------------------------------------------------------------
def open_system_menu(app):
    from interface.pin_screen import PinScreen
    from interface.settings import open_controller_setup, open_settings

    def close_then(fn):
        def run():
            app.pop()
            fn()
        return run

    items = [
        Action("Settings", close_then(lambda: open_settings(app))),
        Action("Add game", close_then(lambda: start_add_game(app))),
        Action("Scan for games", close_then(lambda: start_scan(app))),
        Action("Controller setup", close_then(lambda: open_controller_setup(app))),
        Action("Exit to desktop  (PIN required)", close_then(lambda: app.push(PinScreen(app, "exit"))), danger=True),
    ]
    app.push(ListScreen(app, "Menu", items, overlay=True, width=560))
