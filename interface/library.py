"""Cover art (lazy + cached), file browser, scanning and per-game menus."""
import os
import threading
from collections import OrderedDict

import pygame

from core import discovery
from interface import theme as T
from interface.widgets import (Action, ConfirmDialog, ListScreen, OSKScreen, Screen, Toggle, draw_topbar)

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
EXE_EXT_NT = (".exe", ".bat", ".cmd", ".lnk", ".url")


def initials(name):
    words = [w for w in "".join(c if c.isalnum() else " " for c in name).split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


class CoverCache:
    """Procedural cover instantly, real artwork loaded lazily (one per frame)
    and kept in a small LRU so memory stays bounded."""

    def __init__(self, ui, limit=40):
        self.ui, self.limit = ui, limit
        self.cache = OrderedDict()       # (id, w, h) -> Surface
        self.real = set()                # keys holding real artwork
        self.pending = OrderedDict()     # key -> game
        self.accents = {}

    def clear(self):
        self.cache.clear()
        self.real.clear()
        self.pending.clear()

    def invalidate(self, game_id):
        for k in [k for k in self.cache if k[0] == game_id]:
            del self.cache[k]
            self.real.discard(k)
        for k in [k for k in self.pending if k[0] == game_id]:
            del self.pending[k]
        self.accents.pop(game_id, None)

    def accent(self, game):
        return self.accents.get(game["id"]) or T.name_color(game["name"])

    def get(self, game, w, h):
        key = (game["id"], w, h)
        surf = self.cache.get(key)
        if surf is None:
            surf = self._procedural(game, w, h)
            self._store(key, surf)
            if game["cover"] and os.path.isfile(game["cover"]):
                self.pending[key] = game
        else:
            self.cache.move_to_end(key)
        return surf

    def _store(self, key, surf):
        self.cache[key] = surf
        while len(self.cache) > self.limit:
            old, _ = self.cache.popitem(last=False)
            self.real.discard(old)

    def pump(self):
        """Load at most one real cover. Returns True if something changed."""
        while self.pending:
            key, game = self.pending.popitem(last=False)
            if key not in self.cache:
                continue
            try:
                img = pygame.image.load(game["cover"])
                img = img.convert_alpha() if img.get_alpha() else img.convert()
                _, w, h = key
                iw, ih = img.get_size()
                s = max(w / iw, h / ih)
                scaled = pygame.transform.smoothscale(img, (max(w, int(iw * s + .5)), max(h, int(ih * s + .5))))
                crop = pygame.Surface((w, h))
                crop.blit(scaled, ((w - scaled.get_width()) // 2, (h - scaled.get_height()) // 2))
                self.accents[game["id"]] = pygame.transform.average_color(crop)[:3]
                self._store(key, T.round_mask(crop, self.ui.px(14)))
                self.real.add(key)
                return True
            except (pygame.error, OSError, ValueError):
                game["cover"] = ""          # unreadable artwork: stay procedural
                continue
        return False

    def _procedural(self, game, w, h):
        ui = self.ui
        base = T.name_color(game["name"], 0.58, 0.55)
        dark = T.name_color(game["name"][::-1] + "x", 0.65, 0.22)
        surf = T.vgradient(w, h, base, dark)
        shine = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.polygon(shine, (255, 255, 255, 22), [(0, 0), (int(w * .8), 0), (0, int(h * .55))])
        surf.blit(shine, (0, 0))
        surf = surf.convert_alpha()
        ini = ui.font(max(24, int(w / ui.scale * 0.34)), True).render(initials(game["name"]), True, (255, 255, 255))
        ini.set_alpha(235)
        surf.blit(ini, ini.get_rect(center=(w // 2, int(h * 0.42))))
        name = ui.fit(game["name"], 15, True, w - ui.px(24))
        label = ui.font(15, True).render(name, True, (255, 255, 255))
        surf.blit(label, label.get_rect(midbottom=(w // 2, h - ui.px(30))))
        tag = ui.font(12, False).render(game["platform"].upper(), True, (255, 255, 255))
        tag.set_alpha(170)
        surf.blit(tag, tag.get_rect(midbottom=(w // 2, h - ui.px(12))))
        return T.round_mask(surf, ui.px(14))


# ---- file browser ------------------------------------------------------------------------
class FileBrowser(Screen):
    """mode: 'file' (executables), 'image', or 'dir'."""

    def __init__(self, app, title, mode, on_pick, start=None):
        super().__init__(app)
        self.title, self.mode, self.on_pick = title, mode, on_pick
        self.path = None
        self.entries = []
        self.sel = 0
        self.top = 0
        self.error = ""
        self.go(start or os.path.expanduser("~"))

    # -- listing ----------------------------------------------------------------------
    def _wanted(self, name, folder):
        low = name.lower()
        if self.mode == "image":
            return low.endswith(IMAGE_EXT)
        if os.name == "nt":
            return low.endswith(EXE_EXT_NT)
        full = os.path.join(folder, name)
        return low.endswith((".sh", ".appimage", ".x86_64")) or os.access(full, os.X_OK)

    def go(self, path):
        self.error = ""
        entries = []
        if path is None:
            self.path = None
            entries = [("drive", d, d) for d in self.app.platform.list_drives()]
        else:
            try:
                dirs, files = [], []
                with os.scandir(path) as it:
                    for e in it:
                        if e.name.startswith(".") or e.name.startswith("$"):
                            continue
                        try:
                            if e.is_dir():
                                dirs.append(e.name)
                            elif self.mode != "dir" and e.is_file() and self._wanted(e.name, path):
                                files.append(e.name)
                        except OSError:
                            continue
                self.path = os.path.abspath(path)
                if self.mode == "dir":
                    entries.append(("use", "✔  Use this folder", self.path))
                entries.append(("up", "..  (parent folder)", None))
                entries += [("dir", d, os.path.join(self.path, d)) for d in sorted(dirs, key=str.lower)]
                entries += [("file", f, os.path.join(self.path, f)) for f in sorted(files, key=str.lower)]
            except PermissionError:
                self.error = "Access denied"
                return
            except OSError as e:
                self.error = "Cannot open folder: %s" % str(e)[:50]
                return
        self.entries, self.sel, self.top = entries, 0, 0

    def _up(self):
        if self.path is None:
            return False
        parent = os.path.dirname(self.path)
        if parent == self.path or not parent:
            self.go(None)
        else:
            self.go(parent)
        return True

    # -- input -------------------------------------------------------------------------------
    def handle(self, press):
        a = press.action
        n = len(self.entries)
        if a == "up" and n:
            self.sel = (self.sel - 1) % n
        elif a == "down" and n:
            self.sel = (self.sel + 1) % n
        elif a == "page_prev" and n:
            self.sel = max(0, self.sel - 8)
        elif a == "page_next" and n:
            self.sel = min(n - 1, self.sel + 8)
        elif a == "confirm" and n:
            kind, _, target = self.entries[self.sel]
            if kind in ("dir", "drive"):
                self.go(target)
            elif kind == "up":
                self._up()
            elif kind == "use":
                self.app.pop()
                self.on_pick(target)
            else:
                self.app.pop()
                self.on_pick(target)
        elif a == "back":
            if not self._up():
                self.app.pop()
        elif a == "start":
            self.app.pop()

    def hints(self):
        return [("confirm", "Open / Pick"), ("back", "Up one folder"), ("page_prev", "Page"), ("start", "Cancel")]

    # -- drawing ---------------------------------------------------------------------------------
    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        draw_topbar(self.app, surf)
        pw = min(ui.px(980), w - ui.px(60))
        panel = pygame.Rect((w - pw) // 2, ui.px(96), pw, h - ui.px(96) - ui.px(84))
        T.rrect(surf, T.PANEL, panel, ui.px(20))
        T.rrect(surf, T.PANEL_LINE, panel, ui.px(20), 1)
        ui.draw_text(surf, self.title, (panel.x + ui.px(28), panel.y + ui.px(24)), 24, T.TEXT, True)
        shown = self.path or "This computer"
        if len(shown) > 60:
            shown = "…" + shown[-59:]
        ui.draw_text(surf, shown, (panel.x + ui.px(28), panel.y + ui.px(64)), 14, T.MUTED)
        row = ui.px(44)
        area = pygame.Rect(panel.x + ui.px(16), panel.y + ui.px(96), pw - ui.px(32), panel.h - ui.px(112))
        visible = max(1, area.h // row)
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + visible:
            self.top = self.sel - visible + 1
        if self.error:
            ui.draw_text(surf, self.error, (area.x + 10, area.y + 10), 18, T.BAD)
        for i in range(self.top, min(len(self.entries), self.top + visible)):
            kind, label, _ = self.entries[i]
            r = pygame.Rect(area.x, area.y + (i - self.top) * row, area.w, row - ui.px(4))
            if i == self.sel:
                T.rrect(surf, T.PANEL_HI, r, ui.px(10))
                T.rrect(surf, T.ACCENT, (r.x, r.y + 6, ui.px(4), r.h - 12), 2)
            col = {"dir": T.ACCENT, "drive": T.ACCENT, "use": T.GOOD, "up": T.MUTED}.get(kind, T.TEXT)
            icon = {"dir": "▸", "drive": "▣", "file": "●", "use": "", "up": ""}[kind]
            if icon:
                ui.draw_text(surf, icon, (r.x + ui.px(16), r.centery), 14, col, False, "midleft")
            ui.draw_text(surf, label, (r.x + ui.px(44), r.centery), 18, col if kind != "file" else T.TEXT,
                         i == self.sel, "midleft", max_w=pw - 120)
        if len(self.entries) > visible:
            frac = self.top / max(1, len(self.entries) - visible)
            bar_h = max(ui.px(30), int(area.h * visible / len(self.entries)))
            T.rrect(surf, T.PANEL_LINE, (area.right - ui.px(6), area.y + int((area.h - bar_h) * frac), ui.px(4), bar_h),
                    ui.px(2))
        elif not self.entries and not self.error:
            ui.draw_text(surf, "Nothing here", (area.x + 10, area.y + 10), 18, T.MUTED)


# ---- add / scan flows -----------------------------------------------------------------------------
def default_name(path):
    base = os.path.splitext(os.path.basename(path))[0]
    generic = {"game", "launcher", "start", "run", "main", "play", "bin", "win64", "x64"}
    if base.lower() in generic:
        parent = os.path.basename(os.path.dirname(path))
        base = parent or base
    return base.replace("_", " ").replace("-", " ").strip().title() if base.islower() else base


def start_add_game(app):
    def picked(path):
        def named(name):
            if not name:
                return
            try:
                game = app.games.add({"name": name, "path": path, "install_dir": os.path.dirname(path)})
            except (ValueError, OSError) as e:
                app.toast("Could not add game: %s" % e, "bad")
                return
            if game is None:
                app.toast("That game is already in your library", "warn")
            else:
                app.toast("Added " + name, "good")
                app.home_select(game)
        app.push(OSKScreen(app, "Game name", default_name(path), named, 60, "Press Done when finished"))
    app.push(FileBrowser(app, "Add game - choose the game's executable", "file", picked,
                         start=app.last_browse_dir()))


def start_scan(app):
    app.push(ScanScreen(app))


class ScanScreen(Screen):
    """Runs discovery in a worker thread so the UI never freezes."""

    def __init__(self, app):
        super().__init__(app)
        self.results, self.done, self.progress = [], False, "Looking for Steam..."
        self.cancelled = False
        self.t = 0.0
        self.thread = threading.Thread(target=self._work, daemon=True)

    def on_enter(self):
        self.thread.start()

    def _work(self):
        found = []
        try:
            self.progress = "Scanning Steam libraries..."
            found += discovery.scan_steam()
            if os.name == "nt":
                self.progress = "Scanning Epic Games..."
                found += discovery.scan_epic()
            for folder in self.app.settings.get("scan_folders"):
                self.progress = "Scanning " + os.path.basename(folder.rstrip("/\\"))
                found += discovery.scan_folder(folder)
        except Exception as e:                    # never let a scan crash the launcher
            self.progress = "Scan error: %s" % str(e)[:50]
        self.results = found
        self.done = True

    def update(self, dt):
        self.t += dt
        if self.done and not self.cancelled:
            added = self.app.games.add_many(self.results)
            self.app.pop()
            msg = ("Found %d games - added %d new" % (len(self.results), added)) if self.results else \
                "No games found. Add a scan folder in Settings."
            self.app.toast(msg, "good" if added else "info")
            self.app.refresh_home()

    def animating(self):
        return True

    def handle(self, press):
        if press.action == "back":
            self.cancelled = True      # worker finishes in the background; results are discarded
            self.app.pop()

    def hints(self):
        return [("back", "Cancel")]

    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        draw_topbar(self.app, surf)
        cx, cy = w // 2, h // 2 - ui.px(20)
        import math
        for i in range(10):
            a = self.t * 4 - i * 0.5
            r = ui.px(36)
            pos = (cx + int(math.cos(a) * r), cy + int(math.sin(a) * r))
            pygame.draw.circle(surf, T.lerp_color(T.ACCENT, T.BG, i / 10), pos, ui.px(7 - i * 0.5))
        ui.draw_text(surf, "Scanning for games", (cx, cy + ui.px(80)), 26, T.TEXT, True, "center")
        ui.draw_text(surf, self.progress, (cx, cy + ui.px(118)), 16, T.MUTED, False, "center", max_w=700)


def add_scan_folder(app):
    def picked(path):
        folders = list(app.settings.get("scan_folders"))
        if path not in folders:
            folders.append(path)
            app.settings.set("scan_folders", folders)
        app.toast("Scan folder added. Use Scan for games.", "good")
    app.push(FileBrowser(app, "Choose a folder that contains your games", "dir", picked, start=app.last_browse_dir()))


# ---- per-game options -----------------------------------------------------------------------------------
def open_game_options(app, game):
    def play():
        app.pop()
        app.launch_game(game)

    def fav():
        app.games.update(game, favorite=not game["favorite"])
        app.pop()
        app.toast("Added to favorites" if game["favorite"] else "Removed from favorites")
        app.refresh_home(keep=game)

    def rename():
        app.pop()

        def done(text):
            if text:
                app.games.update(game, name=text)
                app.covers.clear()
                app.refresh_home(keep=game)
        app.push(OSKScreen(app, "Rename game", game["name"], done, 60))

    def args():
        app.pop()
        app.push(OSKScreen(app, "Launch arguments", game["args"], lambda t: app.games.update(game, args=t), 200,
                           "e.g.  -windowed -w 1280"))

    def cover():
        app.pop()

        def picked(path):
            try:
                app.games.set_cover(game, path)
                app.covers.clear()
                app.toast("Cover updated", "good")
            except OSError as e:
                app.toast("Could not copy image: %s" % str(e)[:40], "bad")
        app.push(FileBrowser(app, "Choose cover art (PNG / JPG)", "image", picked, start=app.last_browse_dir()))

    def art(next_option):
        def run():
            app.pop()
            app.fetch_art(game, next_option)
        return run

    def remove():
        def do():
            app.games.remove(game)
            app.toast("Removed " + game["name"])
            app.refresh_home()
        app.pop()
        app.push(ConfirmDialog(app, "Remove from library?", "Your game files are not deleted.", do, "Remove", True))

    items = [Action("Play", play),
             Action("Remove from favorites" if game["favorite"] else "Add to favorites", fav),
             Action("Rename", rename),
             Action("Launch arguments", args, value=lambda: game["args"] or "none"),
             Action("Change cover art", cover),
             Action("Download cover (SteamGridDB)", art(False)),
             Action("Try a different cover", art(True)),
             Action("Remove from library", remove, danger=True)]
    app.push(ListScreen(app, game["name"], items, overlay=True, width=620))
