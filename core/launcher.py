"""Application core: window, main loop, screen stack, sessions."""
import logging
import logging.handlers
import os
import time
import traceback

import pygame

import config
from controllers.detector import ControllerRegistry, configure_sdl_environment
from controllers.input_manager import InputManager
from core.artwork import ArtworkService
from core.exit_manager import ExitManager
from core.game_manager import GameManager
from interface import theme as T
from interface.dashboard import HomeScreen, PlayingScreen, fmt_duration
from interface.library import CoverCache
from interface.widgets import Background, draw_hint_bar

log = logging.getLogger("aluncher")
TOAST_COLORS = {"info": T.ACCENT, "good": T.GOOD, "warn": T.WARN, "bad": T.BAD}


def setup_logging(data_dir):
    handler = logging.handlers.RotatingFileHandler(os.path.join(data_dir, "launcher.log"), maxBytes=200_000,
                                                   backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


class Launcher:
    def __init__(self, platform, force_windowed=False, force_console=False, data_dir=None):
        self.data_dir = data_dir or config.resolve_data_dir()
        setup_logging(self.data_dir)
        configure_sdl_environment()
        pygame.init()
        pygame.display.set_caption(config.APP_NAME)
        self.platform = platform
        self.force_windowed, self.force_console = force_windowed, force_console
        self.settings = config.Settings(self.data_dir).load()
        self.exit_manager = ExitManager(self.settings)
        self.games = GameManager(self.data_dir, self.settings, platform).load()
        self.artwork = ArtworkService(self.settings, self.games.covers_dir)
        self.registry = ControllerRegistry(self.settings)
        self.input = InputManager(self.settings, self.registry)
        self.ui = T.UI()
        self.covers = CoverCache(self.ui)
        self.bg = Background(self.ui)
        self.stack = []
        self.toasts = []
        self.running = True
        self.exit_reason = ""
        self.clock = pygame.time.Clock()
        self.t = 0.0
        self._last = time.monotonic()
        self._last_draw = 0.0
        self._sys = (0.0, None)
        self._last_dir = os.path.expanduser("~")
        self._errors = 0
        self.dirty = True
        self.screen = None
        self.apply_display()
        self._first_run()
        self.registry.scan()
        self.stack.append(HomeScreen(self))
        self.home = self.stack[0]
        self.queue_artwork()
        log.info("started v%s on %s", config.VERSION, platform.name)

    # -- setup ---------------------------------------------------------------------------------
    def _first_run(self):
        if self.settings.get("first_run_done"):
            return
        imported = self.games.migrate_v01()
        legacy_cfg = config.legacy_paths()[1]
        if os.path.isfile(legacy_cfg):
            plain = config.read_json(legacy_cfg, {}).get("pin")
            if plain:
                self.exit_manager.migrate_plain_pin(plain)
        self.settings.set("first_run_done", True)
        msg = "Welcome to A LUNCHER. Press MENU to scan for games."
        if imported:
            msg = "Imported %d game(s) from v0.1" % imported
        self.toast(msg + "  Default exit PIN: 1234" if self.exit_manager.is_default else msg, "info", 8)

    @property
    def anim_level(self):
        s = self.settings
        if s.get("low_performance") or s.get("animations") == "off":
            return 0
        return 1 if s.get("animations") == "reduced" else 2

    def on_performance_changed(self):
        self.covers.clear()
        self.dirty = True
        self.toast("Low Performance Mode " + ("ON" if self.settings.get("low_performance") else "OFF"))

    # -- window -------------------------------------------------------------------------------------
    def apply_display(self):
        s = self.settings
        want_full = (s.get("fullscreen") or self.force_console) and not self.force_windowed
        surf = None
        if want_full:
            try:
                surf = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
                if min(surf.get_size()) < 320:
                    surf = None
            except pygame.error:
                surf = None
        if surf is None:
            want_full = False
            surf = pygame.display.set_mode((s.get("window_width"), s.get("window_height")), pygame.RESIZABLE)
        self.fullscreen_active = want_full
        pygame.mouse.set_visible(not want_full)
        self.screen = surf
        self.ui.set_size(*surf.get_size())
        self.covers.clear()
        self.dirty = True

    def _on_resize(self):
        surf = pygame.display.get_surface()
        if surf and surf.get_size() != (self.ui.w, self.ui.h):
            self.screen = surf
            self.ui.set_size(*surf.get_size())
            self.covers.clear()
            if not self.fullscreen_active:
                self.settings.set("window_width", surf.get_width(), save=False)
                self.settings.set("window_height", surf.get_height(), save=False)
        self.dirty = True

    # -- helpers used by screens ---------------------------------------------------------------------------
    @property
    def top(self):
        return self.stack[-1]

    def push(self, screen):
        self.stack.append(screen)
        self.input.release_all()
        screen.on_enter()
        self.dirty = True

    def pop(self):
        if len(self.stack) > 1:
            self.stack.pop().on_exit()
            self.input.release_all()
            self.dirty = True

    def toast(self, msg, kind="info", seconds=3.5):
        self.toasts = [{"msg": msg, "kind": kind, "until": time.monotonic() + seconds}]
        self.dirty = True

    def sysinfo(self):
        now = time.monotonic()
        if now - self._sys[0] > 5:
            try:
                self._sys = (now, self.platform.memory_info())
            except Exception:
                self._sys = (now, None)
        return self._sys[1]

    def last_browse_dir(self):
        return self._last_dir

    def refresh_home(self, keep=None):
        self.home.refresh(keep=keep)
        self.home.pos = float(self.home.sel)
        self.queue_artwork()

    def queue_artwork(self):
        if self.settings.get("auto_artwork") and self.artwork.enabled:
            self.artwork.request_missing(self.games.games)

    def fetch_art(self, game, next_option=False):
        if not self.artwork.enabled:
            self.toast(self.artwork.fatal or "Add your SteamGridDB API key in Settings", "warn", 5)
            return
        skip = (game["meta"].get("art_index", -1) + 1) if next_option else 0
        game["meta"]["art_index"] = skip
        if self.artwork.request(game, force=True, skip=skip):
            self.toast("Fetching cover for %s..." % game["name"])

    def _apply_artwork(self):
        by_id = {g["id"]: g for g in self.games.games}
        done = 0
        for r in self.artwork.poll():
            g = by_id.get(r["id"])
            if r["status"] == "ok" and g:
                self.games.update(g, cover=r["path"])
                g["meta"]["art_tried"] = 0
                self.covers.invalidate(g["id"])
                done += 1
            elif r["status"] == "none" and g:
                g["meta"]["art_tried"] = time.time()
                self.games.save()
            elif r["status"] == "fatal":
                self.toast(r["message"] + " (Settings -> SteamGridDB)", "bad", 7)
            elif r["status"] == "transient":
                log.info("artwork transient error: %s", r["message"])
        if done:
            self.dirty = True
            if not self.artwork.busy:
                self.toast("Downloaded %d cover(s)" % done, "good")

    def home_select(self, game):
        self.home.select_game(game)

    # -- sessions ----------------------------------------------------------------------------------------------
    def launch_game(self, game):
        res = self.games.launch(game)
        if not res.ok:
            self.toast(res.message, "bad", 5)
            return
        self.push(PlayingScreen(self, res.session))
        log.info("launched %s", game["name"])
        if not os.environ.get("ALUNCHER_NO_ICONIFY"):
            try:
                pygame.display.iconify()
            except pygame.error:
                pass

    def finish_session(self):
        session = self.games.end_session()
        while len(self.stack) > 1:
            self.stack.pop().on_exit()
        self.input.release_all()
        try:
            info = pygame.display.get_wm_info()
            self.platform.focus_window(info.get("window"))
        except Exception:
            pass
        self.apply_display()
        pygame.event.clear()
        if session:
            game = session.game
            self.refresh_home(keep=game)
            if session.reason and session.first_seen is None:
                self.toast("%s: %s" % (game["name"], session.reason), "warn", 6)
            elif session.reason.startswith("Exited immediately"):
                self.toast("%s %s" % (game["name"], session.reason.lower()), "warn", 6)
            elif session.first_seen is not None:
                self.toast("Welcome back  -  played %s" % fmt_duration(session.play_seconds), "good", 5)
        log.info("session finished")

    def exit_to_desktop(self):
        log.info("exit via PIN")
        self.exit_reason = "pin"
        self.running = False

    # -- event handling -----------------------------------------------------------------------------------------
    def dispatch(self, press):
        self.dirty = True
        try:
            self.top.handle(press)
        except Exception:
            self._report_error()

    def process_events(self, events):
        for e in events:
            t = e.type
            if t == pygame.QUIT:
                self.running = False
                continue
            if t in (pygame.VIDEORESIZE, getattr(pygame, "WINDOWSIZECHANGED", -1), getattr(pygame, "WINDOWRESIZED", -1)):
                self._on_resize()
                continue
            if t in (getattr(pygame, "WINDOWRESTORED", -1), getattr(pygame, "WINDOWFOCUSGAINED", -1),
                     getattr(pygame, "WINDOWEXPOSED", -1)):
                self.dirty = True
                continue
            if t == pygame.TEXTINPUT:
                self.top.on_text(e.text)
                self.dirty = True
                continue
            if t == pygame.MOUSEMOTION and self.fullscreen_active:
                continue
            if t == pygame.KEYDOWN and self.top.on_key(e):
                self.dirty = True
                continue
            for press in self.input.handle_event(e):
                self.dispatch(press)
            self.dirty = True
        for press in self.input.update():
            self.dispatch(press)
        for note in self.input.notices:
            self.toast(note, "good" if "connected:" in note and "dis" not in note else "warn")
            self.home.dirty = True
        self.input.notices.clear()

    # -- frame --------------------------------------------------------------------------------------------------------
    def _animating(self):
        return bool(self.top.animating() or self.input.held or self.bg.settling
                    or self.covers.pending or self.artwork.busy)

    def frame(self):
        playing = isinstance(self.top, PlayingScreen)
        animating = self._animating()
        if animating and not playing:
            fps = 30 if self.settings.get("low_performance") else self.settings.get("fps_limit")
            self.clock.tick(fps)
            events = pygame.event.get()
        else:
            first = pygame.event.wait(250 if playing else 120)
            events = ([first] + pygame.event.get()) if first.type != pygame.NOEVENT else []
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now
        self.t += dt
        self.process_events(events)
        if self.toasts and self.toasts[-1]["until"] <= now:
            self.toasts = []
            self.dirty = True
        if not self.running:
            return
        self.top.update(dt)
        if self.top is not self.home and isinstance(self.stack[0], HomeScreen):
            pass
        if self.artwork.inflight or not self.artwork.results.empty():
            self._apply_artwork()
        if self.covers.pump():
            self.dirty = True
        self.bg.update(dt, smooth=self.anim_level > 0)
        if self.dirty or animating or now - self._last_draw > 1.0:
            self.draw()
            self._last_draw = now
            self.dirty = False

    def draw(self):
        surf = self.screen
        base = len(self.stack) - 1
        while base > 0 and self.stack[base].overlay:
            base -= 1
        self.bg.draw(surf, self.t, drift=self.anim_level == 2)
        for scr in self.stack[base:]:
            scr.draw(surf)
        draw_hint_bar(self, surf, self.top.hints())
        self._draw_toast(surf)
        pygame.display.flip()

    def _draw_toast(self, surf):
        if not self.toasts:
            return
        ui = self.ui
        w, h = surf.get_size()
        t = self.toasts[-1]
        col = TOAST_COLORS.get(t["kind"], T.ACCENT)
        img = ui.text(ui.fit(t["msg"], 17, False, w - ui.px(200)), 17, T.TEXT)
        r = pygame.Rect(0, 0, img.get_width() + ui.px(64), ui.px(46))
        r.midbottom = (w // 2, h - ui.px(74))
        T.rrect(surf, T.PANEL, r, ui.px(23))
        T.rrect(surf, col, r, ui.px(23), 2)
        pygame.draw.circle(surf, col, (r.x + ui.px(22), r.centery), ui.px(5))
        surf.blit(img, img.get_rect(midleft=(r.x + ui.px(38), r.centery)))

    def _report_error(self):
        self._errors += 1
        log.error("frame error:\n%s", traceback.format_exc())
        self.toast("Internal error (logged). Press MENU if the screen looks wrong.", "bad", 5)

    def run(self):
        try:
            while self.running:
                try:
                    self.frame()
                    self._errors = max(0, self._errors - 0) if self._errors < 8 else self._errors
                except Exception:
                    self._report_error()
                    if self._errors >= 8:
                        log.error("too many errors, exiting")
                        break
                    time.sleep(0.05)
        finally:
            self.settings.save()
            pygame.quit()
        return 0
