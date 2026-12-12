import os
import shutil
import subprocess

from .base import Platform

DESKTOP_TEMPLATE = """[Desktop Entry]
Type=Application
Name=A LUNCHER
Comment=Console-style game launcher
Exec={command}
Terminal=false
X-GNOME-Autostart-enabled=true
"""


class LinuxPlatform(Platform):
    name = "linux"

    def __init__(self, autostart_dir=None):
        self.autostart_dir = autostart_dir or os.path.join(
            os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart")
        self.entry = os.path.join(self.autostart_dir, "aluncher.desktop")

    def startup_enabled(self):
        return os.path.isfile(self.entry)

    def enable_startup(self, command):
        os.makedirs(self.autostart_dir, exist_ok=True)
        with open(self.entry, "w", encoding="utf-8") as f:
            f.write(DESKTOP_TEMPLATE.format(command=command))

    def disable_startup(self):
        try:
            os.remove(self.entry)
        except FileNotFoundError:
            pass

    def open_uri(self, uri):
        opener = shutil.which("xdg-open")
        if not opener:
            raise OSError("xdg-open not found")
        return subprocess.Popen([opener, uri])

    open_path = open_uri

    def memory_info(self):
        try:
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0]) * 1024
            total, avail = info["MemTotal"], info["MemAvailable"]
            return total, round(100 * (total - avail) / total)
        except (OSError, KeyError, ValueError, ZeroDivisionError):
            return None

    def list_drives(self):
        roots = ["/", os.path.expanduser("~")]
        for base in ("/media", "/mnt", "/run/media"):
            if os.path.isdir(base):
                try:
                    roots += [os.path.join(base, d) for d in sorted(os.listdir(base))]
                except OSError:
                    pass
        return roots
