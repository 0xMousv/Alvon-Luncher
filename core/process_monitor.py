"""Tracks a running game, including launchers that spawn the real game and
exit (Steam URIs, bootstrap .exe files). Never terminates any process."""
import os
import time

try:
    import psutil
except ImportError:          # optional dependency
    psutil = None


def _norm(p):
    return os.path.normcase(os.path.abspath(p)) if p else ""


class GameSession:
    SCAN_INTERVAL = 2.0          # steady state
    FAST_INTERVAL = 0.25         # right after launch: catch launchers that
    FAST_WINDOW = 15.0           # spawn the real game and exit quickly

    def __init__(self, game, popen=None, watch_dir="", grace=45.0,
                 clock=time.monotonic, ps=psutil):
        self.game = game
        self.popen = popen
        self.watch_dir = _norm(watch_dir)
        self.grace = grace
        self.clock = clock
        self.ps = ps
        self.started = clock()
        self.first_seen = self.started if popen is not None else None
        self.exit_code = None
        self.finished = False
        self.reason = ""
        self._tracked = {}           # pid -> psutil.Process
        self._last_scan = -1e9
        self._me = os.getpid()

    # -- helpers ----------------------------------------------------------
    def _scan(self, now):
        if self.ps is None:
            return
        interval = self.FAST_INTERVAL if now - self.started < self.FAST_WINDOW else self.SCAN_INTERVAL
        if now - self._last_scan < interval:
            return
        self._last_scan = now
        ps = self.ps
        if self.popen is not None and self.popen.poll() is None:
            try:
                root = ps.Process(self.popen.pid)
                self._tracked[root.pid] = root
                for child in root.children(recursive=True):
                    self._tracked[child.pid] = child
            except ps.Error:
                pass
        for pid, proc in list(self._tracked.items()):
            try:
                for child in proc.children(recursive=True):
                    self._tracked.setdefault(child.pid, child)
            except ps.Error:
                pass
        prefix = self.watch_dir.rstrip(os.sep) + os.sep if self.watch_dir else None
        launched_pid = self.popen.pid if self.popen is not None else None
        if prefix or launched_pid:
            for proc in ps.process_iter(["pid", "ppid", "exe"]):
                info = proc.info
                if info["pid"] == self._me:
                    continue
                exe = info.get("exe")
                in_dir = bool(prefix and exe and _norm(exe).startswith(prefix))
                # Windows keeps the parent PID of orphans, so children of a
                # launcher that already exited are still recognisable.
                child_of_launcher = launched_pid is not None and info.get("ppid") == launched_pid
                if in_dir or child_of_launcher:
                    self._tracked.setdefault(info["pid"], proc)
        for pid, proc in list(self._tracked.items()):
            try:
                if not proc.is_running() or proc.status() == ps.STATUS_ZOMBIE:
                    del self._tracked[pid]
            except ps.Error:
                del self._tracked[pid]

    def _alive_via_tree(self):
        return bool(self._tracked)

    # -- main API ----------------------------------------------------------
    def poll(self):
        """Returns True while the game is considered running."""
        if self.finished:
            return False
        now = self.clock()
        direct = False
        if self.popen is not None:
            code = self.popen.poll()
            if code is None:
                direct = True
            elif self.exit_code is None:
                self.exit_code = code
        self._scan(now)
        tree = self._alive_via_tree()
        if direct or tree:
            if self.first_seen is None:
                self.first_seen = now
            return True
        # nothing alive
        if self.popen is None and self.first_seen is None and now - self.started < self.grace:
            return True            # URI launch: still waiting for the game window
        if self.popen is None and self.first_seen is None:
            self.reason = "Could not detect the game process"
        elif self.exit_code not in (None, 0) and now - self.started < 5:
            self.reason = "Exited immediately (code %s)" % self.exit_code
        self.finished = True
        return False

    @property
    def play_seconds(self):
        if self.first_seen is None:
            return 0.0
        return max(0.0, self.clock() - self.first_seen)

    def stop_tracking(self):
        """Forget the game without touching it; the game keeps running."""
        self.finished = True
        self.reason = "Tracking stopped"
