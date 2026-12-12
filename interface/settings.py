"""Settings, controller setup, control remapping, calibration and manual mapping."""
import os
import platform as pyplatform
import sys

import pygame

import config
from controllers import mappings as M
from controllers.calibration import MappingWizard, StickCalibrator
from interface import theme as T
from interface.library import add_scan_folder, start_add_game, start_scan
from interface.widgets import (Action, Choice, ConfirmDialog, Info, ListScreen, Screen, Section, Toggle,
                               draw_topbar)

DEADZONES = [(round(0.10 + 0.05 * i, 2), "%d%%" % round((0.10 + 0.05 * i) * 100)) for i in range(17)]


def startup_command():
    main = os.path.join(config.ROOT, "main.py")
    if config.is_frozen():
        return '"%s" --console' % sys.executable
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("python.exe"):
        pyw = exe[:-10] + "pythonw.exe"
        exe = pyw if os.path.isfile(pyw) else exe
    return '"%s" "%s" --console' % (exe, main)


def open_settings(app):
    s = app.settings

    def setting(key, after=None):
        def _set(v):
            s.set(key, v)
            if after:
                after()
        return _set

    def set_low(v):
        s.set("low_performance", v)
        app.on_performance_changed()

    def set_console(v):
        try:
            if v:
                app.platform.enable_startup(startup_command())
                app.toast("Console Mode ON - starts after sign-in. Turn it off here at any time.", "good")
            else:
                app.platform.disable_startup()
                app.toast("Console Mode OFF - startup entry removed", "good")
        except Exception as e:
            app.toast("Could not change startup: %s" % str(e)[:50], "bad")

    def set_confirm(v):
        s.set("confirm_button", v)
        app.input.reload_bindings()

    def about():
        mem = app.sysinfo()
        pg = pygame.version.ver
        return "v%s  |  %s  |  Python %s  |  pygame-ce %s  |  SDL %s  |  RAM %s" % (
            config.VERSION, app.platform.name, pyplatform.python_version(), pg,
            ".".join(map(str, pygame.get_sdl_version())), ("%d%% used" % mem[1]) if mem else "n/a")

    def change_pin():
        from interface.pin_screen import PinScreen
        app.push(PinScreen(app, "change"))

    def set_key():
        from interface.widgets import OSKScreen

        def done(text):
            s.set("steamgriddb_key", text)
            app.artwork.fatal = ""
            app.toast("API key saved" if text else "API key cleared", "good")
            app.queue_artwork()
        app.push(OSKScreen(app, "SteamGridDB API key", s.get("steamgriddb_key"), done, 64,
                           "steamgriddb.com -> Preferences -> API"))

    def fetch_missing():
        for g in app.games.games:
            g["meta"]["art_tried"] = 0
        n = app.artwork.request_missing(app.games.games) if app.artwork.enabled else 0
        app.toast("Fetching %d cover(s)..." % n if n else ("Set an API key first" if not app.artwork.enabled
                                                             else "Every game already has a cover"), "info")

    items = [
        Section("Display"),
        Toggle("Fullscreen", lambda: s.get("fullscreen"), setting("fullscreen", app.apply_display)),
        Choice("Animations", [("full", "Full"), ("reduced", "Reduced"), ("off", "Off")],
               lambda: s.get("animations"), setting("animations")),
        Choice("Frame rate limit", [(30, "30 FPS"), (60, "60 FPS"), (120, "120 FPS")],
               lambda: s.get("fps_limit"), setting("fps_limit")),
        Toggle("Low Performance Mode", lambda: s.get("low_performance"), set_low),
        Section("Controller"),
        Choice("Confirm button", [("south", "Bottom  (A / Cross)"), ("east", "Right  (B / Circle)")],
               lambda: s.get("confirm_button"), set_confirm),
        Choice("Stick dead zone", DEADZONES, lambda: min(DEADZONES, key=lambda d: abs(d[0] - s.get("deadzone")))[0],
               setting("deadzone")),
        Toggle("Vibration", lambda: s.get("vibration"), setting("vibration")),
        Action("Test vibration", lambda: app.input.registry.rumble_all(0.8, 400)),
        Action("Customize controls", lambda: app.push(ControlsScreen(app))),
        Action("Calibrate sticks", lambda: open_calibration(app)),
        Action("Map an unsupported controller", lambda: open_mapping(app)),
        Section("Library"),
        Action("Add game", lambda: start_add_game(app)),
        Action("Scan for games", lambda: start_scan(app)),
        Action("Add a folder to scan", lambda: add_scan_folder(app),
               value=lambda: "%d folder(s)" % len(s.get("scan_folders"))),
        Action("Clear scan folders", lambda: (s.set("scan_folders", []), app.toast("Scan folders cleared"))),
        Section("Artwork (SteamGridDB)"),
        Toggle("Download covers automatically", lambda: s.get("auto_artwork"),
               lambda v: (s.set("auto_artwork", v), app.queue_artwork())),
        Action("Set API key", set_key, value=lambda: "set" if s.get("steamgriddb_key") else "missing!"),
        Action("Download missing covers now", fetch_missing),
        Section("System"),
        Toggle("Console Mode (start with %s)" % ("Windows" if os.name == "nt" else "desktop"),
               app.platform.startup_enabled, set_console),
        Action("Change exit PIN", change_pin, value=lambda: "default!" if app.exit_manager.is_default else "custom"),
        Info("About", about),
    ]
    app.push(ListScreen(app, "Settings", items, width=900))


def open_controller_setup(app):
    reg = app.input.registry
    items = [Section("Connected controllers")]
    if not reg.count:
        items.append(Info("No controller detected", "Connect one - it is detected automatically"))
    for d in reg.devices.values():
        items.append(Info(d.name, "%s  |  %s" % (d.type, d.status)))
    items += [Section("Setup"),
              Action("Customize controls", lambda: app.push(ControlsScreen(app))),
              Action("Calibrate sticks", lambda: open_calibration(app)),
              Action("Map an unsupported controller", lambda: open_mapping(app)),
              Action("Test vibration", lambda: reg.rumble_all(0.8, 400))]
    app.push(ListScreen(app, "Controller setup", items, width=760))


# ---- control remapping --------------------------------------------------------------------------------
class ControlsScreen(Screen):
    ORDER = ["confirm", "back", "start", "select", "x", "y", "page_prev", "page_next"]

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0
        self.waiting = False

    def _logical_for(self, action):
        return (self.app.input.bindings.get(action) or ["?"])

    def handle(self, press):
        if self.waiting:
            return
        a = press.action
        if a == "up":
            self.sel = (self.sel - 1) % len(self.ORDER)
        elif a == "down":
            self.sel = (self.sel + 1) % len(self.ORDER)
        elif a == "confirm":
            self._wait()
        elif a == "x":
            self.app.settings.set("bindings", {})
            self.app.input.reload_bindings()
            self.app.toast("Controls reset to defaults", "good")
        elif a == "back":
            self.app.pop()

    def _wait(self):
        self.waiting = True
        action = self.ORDER[self.sel]

        def got(ev):
            if ev["kind"] != "logical" or ev["name"] in ("dpup", "dpdown", "dpleft", "dpright"):
                return False
            self.app.input.capture = None
            b = dict(self.app.settings.get("bindings"))
            b[action] = [ev["name"]]
            self.app.settings.set("bindings", b)
            self.app.input.reload_bindings()
            self.waiting = False
            return True
        self.app.input.capture = got

    def on_key(self, event):
        if self.waiting and event.key == pygame.K_ESCAPE:
            self.app.input.capture = None
            self.waiting = False
            return True
        return False

    def on_exit(self):
        self.app.input.capture = None

    def hints(self):
        return [("confirm", "Rebind"), ("x", "Reset all"), ("back", "Back")]

    def animating(self):
        return self.waiting

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        draw_topbar(self.app, surf)
        pw = min(ui.px(760), w - ui.px(60))
        panel = pygame.Rect((w - pw) // 2, ui.px(96), pw, h - ui.px(96) - ui.px(84))
        T.rrect(surf, T.PANEL, panel, ui.px(20))
        T.rrect(surf, T.PANEL_LINE, panel, ui.px(20), 1)
        ui.draw_text(surf, "Customize controls", (panel.x + ui.px(32), panel.y + ui.px(30)), 28, T.TEXT, True)
        ui.draw_text(surf, "D-pad directions stay fixed so you can always navigate",
                     (panel.right - ui.px(32), panel.y + ui.px(44)), 13, T.MUTED, False, "midright", max_w=pw // 2)
        ctype = self.app.input.registry.controller_type()
        row = ui.px(48)
        for i, action in enumerate(self.ORDER):
            r = pygame.Rect(panel.x + ui.px(16), panel.y + ui.px(90) + i * row, pw - ui.px(32), row - ui.px(6))
            sel = i == self.sel
            if sel:
                T.rrect(surf, T.PANEL_HI, r, ui.px(12))
                T.rrect(surf, T.ACCENT, (r.x, r.y + 8, ui.px(4), r.h - 16), 2)
            ui.draw_text(surf, M.ACTION_LABELS[action], (r.x + ui.px(22), r.centery), 19, T.TEXT, sel, "midleft")
            if self.waiting and sel:
                ui.draw_text(surf, "Press a button...", (r.right - ui.px(20), r.centery), 18, T.WARN, True, "midright")
            else:
                x = r.right - ui.px(20)
                names = self._logical_for(action)
                total = sum(ui.px(34) + ui.px(8) for _ in names)
                x -= total
                for n in names:
                    x += T.draw_glyph(surf, ui, n, x, r.centery, 26, ctype) + ui.px(8)


# ---- calibration -----------------------------------------------------------------------------------------------
def open_calibration(app):
    reg = app.input.registry
    if not reg.count:
        app.toast("Connect a controller first", "warn")
        return
    app.push(CalibrationScreen(app, reg.primary))


class CalibrationScreen(Screen):
    def __init__(self, app, device):
        super().__init__(app)
        self.device = device
        self.cal = StickCalibrator()
        self.msg = "Leave the left stick untouched, then press A"

    def handle(self, press):
        a = press.action
        s = self.app.settings
        if a == "confirm" and not self.cal.running:
            self.cal.begin()
            self.msg = "Measuring... do not touch the stick"
        elif a == "x":
            c = dict(s.get("calibration"))
            c.pop(self.device.guid, None)
            s.set("calibration", c)
            self.msg = "Calibration cleared"
        elif a in ("left", "right") and not self.cal.running:
            dz = s.get("deadzone") + (0.05 if a == "right" else -0.05)
            s.set("deadzone", round(dz, 2))
        elif a == "back":
            self.app.pop()

    def update(self, dt):
        inp = self.app.input
        if self.cal.running:
            rx, ry, _, _ = inp.stick_values(self.device.instance_id)
            # measure against the *uncalibrated* stick
            self.cal.feed(rx, ry, dt)
            if self.cal.done:
                if self.cal.ok:
                    c = dict(self.app.settings.get("calibration"))
                    c[self.device.guid] = {"x": self.cal.offset[0], "y": self.cal.offset[1]}
                    self.app.settings.set("calibration", c)
                    self.msg = "Saved. Centre offset  x=%+.2f  y=%+.2f" % self.cal.offset
                    self.app.toast("Stick calibrated", "good")
                else:
                    self.msg = "Stick was not at rest - try again"

    def animating(self):
        return True

    def hints(self):
        return [("confirm", "Calibrate"), ("left", "Dead zone"), ("x", "Clear"), ("back", "Back")]

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        draw_topbar(self.app, surf)
        cx, cy, R = w // 2, int(h * 0.44), ui.px(130)
        ui.draw_text(surf, "Stick calibration", (cx, ui.px(110)), 28, T.TEXT, True, "midtop")
        ui.draw_text(surf, self.device.name, (cx, ui.px(150)), 15, T.MUTED, False, "midtop", max_w=600)
        pygame.draw.circle(surf, T.PANEL, (cx, cy), R)
        pygame.draw.circle(surf, T.PANEL_LINE, (cx, cy), R, 2)
        dz = self.app.settings.get("deadzone")
        pygame.draw.circle(surf, T.ACCENT, (cx, cy), int(R * dz), 1)
        pygame.draw.line(surf, T.PANEL_LINE, (cx - R, cy), (cx + R, cy))
        pygame.draw.line(surf, T.PANEL_LINE, (cx, cy - R), (cx, cy + R))
        rx, ry, ax, ay = self.app.input.stick_values(self.device.instance_id)
        pygame.draw.circle(surf, T.MUTED, (cx + int(rx * R), cy + int(ry * R)), ui.px(7), 2)       # raw
        pygame.draw.circle(surf, T.GOOD, (cx + int(ax * R), cy + int(ay * R)), ui.px(9))            # calibrated
        ui.draw_text(surf, "raw x=%+.2f y=%+.2f      dead zone %d%%" % (rx, ry, round(dz * 100)),
                     (cx, cy + R + ui.px(26)), 15, T.MUTED, False, "midtop")
        bar = pygame.Rect(cx - ui.px(160), cy + R + ui.px(64), ui.px(320), ui.px(8))
        T.rrect(surf, T.PANEL_LINE, bar, ui.px(4))
        if self.cal.running or self.cal.done:
            T.rrect(surf, T.ACCENT, (bar.x, bar.y, int(bar.w * self.cal.progress), bar.h), ui.px(4))
        ui.draw_text(surf, self.msg, (cx, bar.bottom + ui.px(22)), 18, T.TEXT, False, "midtop", max_w=w - 100)


# ---- manual mapping wizard ---------------------------------------------------------------------------------------
def open_mapping(app):
    reg = app.input.registry
    cands = [d for d in reg.devices.values() if d.kind == "joystick"]
    if not cands:
        if reg.count:
            app.toast("Your controller is already fully supported - no manual mapping needed", "good")
        else:
            app.toast("Connect the controller you want to map first", "warn")
        return
    app.push(MappingScreen(app, cands[0]))


class MappingScreen(Screen):
    COOLDOWN = 0.4

    def __init__(self, app, device):
        super().__init__(app)
        self.device = device
        self.wiz = MappingWizard(device.name)
        self.cool = 0.0
        self.saved = False

    def on_enter(self):
        self.app.input.capture = self._got

    def on_exit(self):
        self.app.input.capture = None

    def _got(self, ev):
        if ev["kind"] == "raw" and self.cool <= 0 and not self.wiz.done and ev.get("device") == self.device.instance_id:
            if self.wiz.feed(ev["input"]):
                self.cool = self.COOLDOWN
                self.app.input.vibrate(0.3, 40)
                if self.wiz.done:
                    self._save()
        return True

    def _save(self):
        s = self.app.settings
        maps = dict(s.get("device_maps"))
        maps[self.device.guid] = self.wiz.result()
        s.set("device_maps", maps)
        self.app.input.registry.reload_profile(self.device)
        self.saved = True
        self.app.toast("Controller mapped and saved", "good")

    def on_key(self, event):
        if event.key == pygame.K_ESCAPE:
            self.app.pop()
            return True
        if event.key == pygame.K_TAB and not self.wiz.done:
            self.wiz.skip()
            return True
        if event.key in (pygame.K_RETURN,) and self.wiz.done:
            self.app.pop()
            return True
        return True

    def handle(self, press):
        pass

    def update(self, dt):
        self.cool = max(0.0, self.cool - dt)

    def animating(self):
        return self.cool > 0

    def hints(self):
        return []

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        draw_topbar(self.app, surf)
        cx = w // 2
        ui.draw_text(surf, "Keyboard:  Esc = cancel     Tab = skip this step", (cx, h - ui.px(40)), 15, T.MUTED,
                     False, "center")
        ui.draw_text(surf, "Map controller", (cx, ui.px(110)), 28, T.TEXT, True, "midtop")
        ui.draw_text(surf, self.device.name, (cx, ui.px(150)), 15, T.MUTED, False, "midtop", max_w=600)
        total = len(M.WIZARD_STEPS)
        bar = pygame.Rect(cx - ui.px(260), ui.px(200), ui.px(520), ui.px(8))
        T.rrect(surf, T.PANEL_LINE, bar, ui.px(4))
        T.rrect(surf, T.ACCENT, (bar.x, bar.y, int(bar.w * min(1, self.wiz.i / total)), bar.h), ui.px(4))
        if self.wiz.done:
            ui.draw_text(surf, "All done", (cx, h // 2 - ui.px(20)), 40, T.GOOD, True, "center")
            ui.draw_text(surf, "This controller will now work in the whole launcher. Press Esc / Enter to close.",
                         (cx, h // 2 + ui.px(30)), 17, T.MUTED, False, "center", max_w=w - 100)
            return
        logical, prompt = self.wiz.current
        ui.draw_text(surf, "Step %d of %d" % (self.wiz.i + 1, total), (cx, h // 2 - ui.px(70)), 15, T.ACCENT, True, "center")
        ui.draw_text(surf, prompt, (cx, h // 2 - ui.px(20)), 30, T.TEXT, True, "center", max_w=w - 100)
        if self.wiz.message:
            ui.draw_text(surf, self.wiz.message, (cx, h // 2 + ui.px(40)), 17, T.WARN, False, "center")
