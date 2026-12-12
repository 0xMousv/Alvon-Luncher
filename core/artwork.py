"""SteamGridDB cover downloader. Network work runs in ONE background thread;
only the main thread touches game data (results are handed back via poll())."""
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = os.environ.get("ALUNCHER_SGDB_URL", "https://www.steamgriddb.com/api/v2")
MAX_BYTES = 6 * 1024 * 1024
RETRY_AFTER = 7 * 86400
DIMENSIONS = "600x900,342x482,660x930"
UA = "ALUNCHER/0.3 (+console launcher)"


class ArtError(Exception):
    def __init__(self, msg, fatal=False, transient=False):
        super().__init__(msg)
        self.fatal, self.transient = fatal, transient


def clean_name(name):
    n = re.sub(r"[™®©]", "", name)
    n = re.sub(r"\s*[\(\[].*?[\)\]]", "", n)
    return re.sub(r"\s+", " ", n).strip() or name


class SteamGridDB:
    def __init__(self, key, base=None, timeout=12):
        self.key, self.base, self.timeout = key, (base or BASE_URL).rstrip("/"), timeout

    def _req(self, url, binary=False, auth=True):
        headers = {"User-Agent": UA}
        if auth:
            headers["Authorization"] = "Bearer " + self.key
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=self.timeout) as r:
                data = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise ArtError("Invalid SteamGridDB API key", fatal=True)
            if e.code == 404:
                raise ArtError("not found")
            raise ArtError("HTTP %d" % e.code, transient=True)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise ArtError("Network error: %s" % e, transient=True)
        if len(data) > MAX_BYTES:
            raise ArtError("image too large")
        if binary:
            return data
        try:
            return json.loads(data.decode("utf-8"))
        except ValueError:
            raise ArtError("bad response", transient=True)

    def find_game_id(self, name):
        term = clean_name(name)
        res = self._req("%s/search/autocomplete/%s" % (self.base, urllib.parse.quote(term, safe="")))
        items = res.get("data") or []
        for it in items:
            if it.get("name", "").lower() == term.lower():
                return it["id"]
        return items[0]["id"] if items else None

    def grids(self, game_id=None, steam_appid=None):
        q = "?dimensions=%s&types=static&nsfw=false&humor=false" % DIMENSIONS
        url = ("%s/grids/steam/%s" % (self.base, steam_appid)) if steam_appid else ("%s/grids/game/%s" % (self.base, game_id))
        data = self._req(url + q).get("data") or []
        data = [g for g in data if g.get("url") and not g.get("nsfw")]
        data.sort(key=lambda g: (-(g.get("score") or 0), g.get("id", 0)))
        return data

    def candidates(self, game):
        appid = (game.get("meta") or {}).get("appid") if game.get("platform") == "Steam" else None
        if appid:
            try:
                got = self.grids(steam_appid=appid)
                if got:
                    return got
            except ArtError as e:
                if e.fatal or e.transient:
                    raise
        gid = self.find_game_id(game["name"])
        return self.grids(game_id=gid) if gid else []

    def download(self, url, dest_base):
        data = self._req(url, binary=True, auth=False)
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg" if data[:3] == b"\xff\xd8\xff" else \
            ".webp" if data[:4] == b"RIFF" else None
        if ext is None:
            raise ArtError("not an image")
        os.makedirs(os.path.dirname(dest_base), exist_ok=True)
        path = dest_base + ext
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return path


class ArtworkService:
    """Queue of games needing art. poll() returns finished results to the UI thread."""

    def __init__(self, settings, covers_dir):
        self.settings, self.covers_dir = settings, covers_dir
        self.q = queue.Queue()
        self.results = queue.Queue()
        self.inflight = set()
        self.thread = None
        self.fatal = ""
        self.batch_total = 0

    @property
    def key(self):
        return os.environ.get("ALUNCHER_SGDB_KEY") or self.settings.get("steamgriddb_key")

    @property
    def enabled(self):
        return bool(self.key) and not self.fatal

    def needs_art(self, game, now=None):
        if game["cover"] and os.path.isfile(game["cover"]):
            return False
        tried = (game.get("meta") or {}).get("art_tried", 0)
        return (now or time.time()) - tried > RETRY_AFTER

    def request(self, game, force=False, skip=0):
        if not self.enabled or game["id"] in self.inflight:
            return False
        self.inflight.add(game["id"])
        self.batch_total += 1
        self.q.put((dict(game), force, skip))
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()
        return True

    def request_missing(self, games):
        return sum(1 for g in games if self.needs_art(g) and self.request(g))

    def poll(self):
        out = []
        while True:
            try:
                out.append(self.results.get_nowait())
            except queue.Empty:
                return out

    @property
    def busy(self):
        return bool(self.inflight)

    def _work(self):
        api = SteamGridDB(self.key)
        while True:
            try:
                game, force, skip = self.q.get(timeout=2)
            except queue.Empty:
                return
            res = {"id": game["id"], "path": None, "status": "none", "message": ""}
            try:
                cands = api.candidates(game)
                if cands:
                    pick = cands[skip % len(cands)]
                    res["path"] = api.download(pick["url"], os.path.join(self.covers_dir, game["id"] + "_sgdb"))
                    res["status"] = "ok"
                    res["count"] = len(cands)
            except ArtError as e:
                res["message"] = str(e)
                res["status"] = "fatal" if e.fatal else "transient" if e.transient else "none"
                if e.fatal:
                    self.fatal = str(e)
            except Exception as e:           # never kill the worker
                res["status"], res["message"] = "transient", str(e)[:60]
            self.inflight.discard(game["id"])
            if not self.inflight:
                self.batch_total = 0
            self.results.put(res)
            if res["status"] == "fatal":
                while not self.q.empty():
                    try:
                        g, _, _ = self.q.get_nowait()
                        self.inflight.discard(g["id"])
                    except queue.Empty:
                        break
                return
            time.sleep(0.3)      # be polite to the API
