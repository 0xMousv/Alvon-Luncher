"""Configuration, paths and persistent settings for A LUNCHER.

All JSON is written atomically (tmp file + os.replace) with a .bak copy, and a
corrupt file never crashes the launcher: it is moved aside and defaults load.
"""
import json
import os
import re
import shutil
import sys
import time

APP_NAME = "A LUNCHER"
VERSION = "0.2.0"
# In a PyInstaller one-file build, bundled read-only resources live in _MEIPASS,
# while persistent user data must live beside the executable (or in AppData).
ROOT = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ROOT
ASSETS = os.path.join(ROOT, "assets")


def _writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_test")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return True
    except OSError:
        return False


def resolve_data_dir():
    """Portable `database/` next to the app, else a per-user directory."""
    override = os.environ.get("ALUNCHER_DATA")
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    portable = os.path.join(APP_ROOT, "database")
    if _writable_dir(portable):
        return portable
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "ALUNCHER")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        path = os.path.join(base, "aluncher")
    os.makedirs(path, exist_ok=True)
    return path


def read_json(path, default):
    """Read JSON; on corruption move the file aside and return `default`."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        try:
            os.replace(path, path + ".corrupt-%d" % int(time.time()))
        except OSError:
            pass
        bak = path + ".bak"
        if os.path.exists(bak):
            try:
                with open(bak, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    if os.path.exists(path):
        try:
            shutil.copyfile(path, path + ".bak")
        except OSError:
            pass
    os.replace(tmp, path)


# ---- validators -----------------------------------------------------------
def _bool(v):
    if isinstance(v, bool):
        return v
    raise ValueError


def _choice(*options):
    def check(v):
        if v in options:
            return v
        raise ValueError
    return check


def _num(lo, hi, cast=float):
    def check(v):
        if isinstance(v, bool):
            raise ValueError
        return max(lo, min(hi, cast(v)))
    return check


def _dict(v):
    if isinstance(v, dict):
        return v
    raise ValueError


def _list(v):
    if isinstance(v, list):
        return v
    raise ValueError


# key: (default, validator)
SCHEMA = {
    "fullscreen": (True, _bool),
    "window_width": (1280, _num(640, 7680, int)),
    "window_height": (720, _num(480, 4320, int)),
    "low_performance": (False, _bool),
    "animations": ("full", _choice("full", "reduced", "off")),
    "fps_limit": (60, _choice(30, 60, 120)),
    "sort": ("recent", _choice("recent", "name", "added", "favorites")),
    "confirm_button": ("south", _choice("south", "east")),
    "deadzone": (0.45, _num(0.10, 0.90)),
    "vibration": (True, _bool),
    "bindings": ({}, _dict),          # user overrides: action -> [logical buttons]
    "device_maps": ({}, _dict),       # guid -> manual mapping for non-SDL pads
    "calibration": ({}, _dict),       # guid -> {axis: offset}
    "scan_folders": ([], _list),
    "pin": ({}, _dict),               # {salt, hash, iterations}
    "pin_is_default": (True, _bool),
    "pin_failures": (0, _num(0, 1000, int)),
    "pin_lock_until": (0.0, _num(0, 4e12)),
    "steamgriddb_key": ("", lambda v: re.sub(r"[^A-Za-z0-9]", "", str(v))[:64]),
    "auto_artwork": (True, _bool),
    "first_run_done": (False, _bool),
}


class Settings:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "settings.json")
        self.data = {k: self._copy(v[0]) for k, v in SCHEMA.items()}
        self.loaded_from_legacy = False

    @staticmethod
    def _copy(v):
        return json.loads(json.dumps(v))

    def load(self):
        raw = read_json(self.path, {})
        if isinstance(raw, dict):
            for key, (default, check) in SCHEMA.items():
                if key in raw:
                    try:
                        self.data[key] = check(raw[key])
                    except (ValueError, TypeError):
                        self.data[key] = self._copy(default)
        return self

    def save(self):
        try:
            write_json(self.path, self.data)
            return True
        except OSError:
            return False

    def get(self, key):
        return self.data[key]

    def set(self, key, value, save=True):
        default, check = SCHEMA[key]
        self.data[key] = check(value)
        if save:
            self.save()
        return self.data[key]

    @property
    def animations_enabled(self):
        return not self.data["low_performance"] and self.data["animations"] != "off"


def legacy_paths():
    """v0.1 stored games.json/config.json next to main.py."""
    return os.path.join(APP_ROOT, "games.json"), os.path.join(APP_ROOT, "config.json")


def is_frozen():
    return bool(getattr(sys, "frozen", False))
