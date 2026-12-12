"""Game library storage, launching and statistics."""
import os
import shutil
import subprocess
import time
import uuid

import config
from core.process_monitor import GameSession


class Game(dict):
    """Thin dict wrapper so JSON round-trips trivially."""
    FIELDS = {"id": "", "name": "Unnamed", "path": "", "args": "", "cwd": "", "cover": "",
              "platform": "PC", "kind": "exe", "install_dir": "", "favorite": False,
              "added": 0.0, "last_played": 0.0, "play_time": 0.0, "play_count": 0, "meta": {}}

    @classmethod
    def from_raw(cls, raw):
        g = cls()
        for key, default in cls.FIELDS.items():
            val = raw.get(key, default)
            g[key] = dict(val) if isinstance(val, dict) else val
        if isinstance(g["args"], list):            # v0.1 stored args as a list
            g["args"] = subprocess.list2cmdline(g["args"])
        g["path"] = str(g["path"])
        if not g["id"]:
            g["id"] = uuid.uuid4().hex[:10]
        if not g["added"]:
            g["added"] = time.time()
        return g

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)


class LaunchResult:
    def __init__(self, ok, message, session=None):
        self.ok, self.message, self.session = ok, message, session


class GameManager:
    def __init__(self, data_dir, settings, platform):
        self.data_dir = data_dir
        self.settings = settings
        self.platform = platform
        self.path = os.path.join(data_dir, "games.json")
        self.covers_dir = os.path.join(data_dir, "covers")
        self.games = []
        self.session = None
        self._last_launch = 0.0

    # -- persistence -------------------------------------------------------
    def load(self):
        raw = config.read_json(self.path, [])
        self.games = [Game.from_raw(r) for r in raw if isinstance(r, dict)]
        return self

    def save(self):
        config.write_json(self.path, [dict(g) for g in self.games])

    def migrate_v01(self):
        """Import games from the v0.1 layout once, if the library is empty."""
        legacy_games, _ = config.legacy_paths()
        if self.games or not os.path.isfile(legacy_games):
            return 0
        raw = config.read_json(legacy_games, [])
        n = 0
        for r in raw if isinstance(raw, list) else []:
            if isinstance(r, dict) and r.get("path") and "Example" not in r.get("name", ""):
                self.games.append(Game.from_raw(r))
                n += 1
        if n:
            self.save()
        return n

    # -- CRUD ---------------------------------------------------------------
    def find_duplicate(self, game):
        for g in self.games:
            if g["path"].lower() == game["path"].lower() and g["kind"] == game["kind"]:
                return g
        return None

    def add(self, raw):
        game = Game.from_raw(raw)
        if not game["path"] or not game["name"].strip():
            raise ValueError("Game needs a name and a path")
        if self.find_duplicate(game):
            return None
        self.games.append(game)
        self.save()
        return game

    def add_many(self, raws):
        added = 0
        for r in raws:
            try:
                if self.add(r):
                    added += 1
            except ValueError:
                pass
        return added

    def update(self, game, **fields):
        game.update(fields)
        self.save()

    def remove(self, game):
        self.games = [g for g in self.games if g["id"] != game["id"]]
        self.save()

    def set_cover(self, game, image_path):
        os.makedirs(self.covers_dir, exist_ok=True)
        ext = os.path.splitext(image_path)[1].lower() or ".png"
        dest = os.path.join(self.covers_dir, game["id"] + ext)
        shutil.copyfile(image_path, dest)
        self.update(game, cover=dest)

    # -- ordering -------------------------------------------------------------
    def sorted_games(self):
        mode = self.settings.get("sort")
        key = {"name": lambda g: g["name"].lower(),
               "added": lambda g: -g["added"],
               "recent": lambda g: (-g["last_played"], g["name"].lower()),
               "favorites": lambda g: (not g["favorite"], -g["last_played"], g["name"].lower())}[mode]
        return sorted(self.games, key=key)

    # -- launching ------------------------------------------------------------
    @property
    def running(self):
        return self.session is not None and not self.session.finished

    def launch(self, game):
        if self.running:
            return LaunchResult(False, "A game is already running")
        if time.monotonic() - self._last_launch < 2.0:
            return LaunchResult(False, "Please wait a moment")
        self._last_launch = time.monotonic()
        path = os.path.expandvars(os.path.expanduser(game["path"]))
        try:
            if game["kind"] == "uri":
                self.platform.open_uri(path)
                popen = None
                watch = game["install_dir"]
            else:
                if not os.path.isfile(path):
                    return LaunchResult(False, "File not found: " + os.path.basename(path))
                cwd = game["cwd"] or os.path.dirname(path)
                if path.lower().endswith((".lnk", ".url")):
                    self.platform.open_path(path)
                    popen, watch = None, game["install_dir"] or cwd
                else:
                    popen = self.platform.spawn(path, game["args"], cwd)
                    watch = game["install_dir"] or cwd
        except PermissionError:
            return LaunchResult(False, "Permission denied")
        except OSError as e:
            if getattr(e, "winerror", None) == 740:
                return LaunchResult(False, "This game needs administrator rights")
            return LaunchResult(False, "Launch failed: %s" % str(e)[:60])
        self.session = GameSession(game, popen=popen, watch_dir=watch)
        return LaunchResult(True, "Launching " + game["name"], self.session)

    def end_session(self):
        """Record statistics for the finished session."""
        s = self.session
        self.session = None
        if not s:
            return None
        if s.first_seen is None:          # the game never actually started
            return s
        game = s.game
        seconds = s.play_seconds
        game["last_played"] = time.time()
        game["play_count"] += 1
        game["play_time"] += seconds
        try:
            self.save()
        except OSError:
            pass
        return s
