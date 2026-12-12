"""Platform interface. All OS-specific behaviour lives behind this class."""
import os
import subprocess


class Platform:
    name = "generic"

    # -- startup (Console Mode) -------------------------------------------
    def startup_enabled(self):
        return False

    def enable_startup(self, command):
        raise NotImplementedError

    def disable_startup(self):
        raise NotImplementedError

    # -- launching ---------------------------------------------------------
    def open_uri(self, uri):
        raise NotImplementedError

    def open_path(self, path):
        raise NotImplementedError

    def build_command(self, path, args):
        import shlex
        if isinstance(args, list):
            args = " ".join(shlex.quote(a) for a in args)
        return [path] + (shlex.split(args) if args else [])

    def spawn(self, path, args, cwd):
        return subprocess.Popen(self.build_command(path, args), cwd=cwd or None)

    # -- window ------------------------------------------------------------
    def focus_window(self, hwnd):
        """Bring our window back in front after a game closes."""

    # -- system ------------------------------------------------------------
    def memory_info(self):
        """-> (total_bytes, used_percent) or None"""
        return None

    def list_drives(self):
        return ["/"]

    def single_instance(self, lock_dir):
        """Return a handle (kept alive) or None if another instance runs."""
        return _FileLock(os.path.join(lock_dir, "aluncher.lock")).acquire()


class _FileLock:
    """Cross-platform best-effort lock file."""

    def __init__(self, path):
        self.path = path
        self.fh = None

    def acquire(self):
        try:
            self.fh = open(self.path, "a+")
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self
        except (OSError, ImportError):
            if self.fh:
                self.fh.close()
            return None
