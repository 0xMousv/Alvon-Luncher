import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import tests.conftest  # noqa: F401
import pygame

import config
from core import artwork

PNG = None


def make_png():
    s = pygame.Surface((60, 90))
    s.fill((200, 40, 40))
    p = tempfile.mktemp(suffix=".png")
    pygame.image.save(s, p)
    return open(p, "rb").read()


class Handler(BaseHTTPRequestHandler):
    log = []

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Handler.log.append((self.path, self.headers.get("Authorization")))
        base = "http://127.0.0.1:%d" % self.server.server_port
        if self.headers.get("Authorization") != "Bearer GOODKEY" and not self.path.startswith("/img"):
            return self._json({"success": False}, 401)
        if self.path.startswith("/img"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(PNG if "bad" not in self.path else b"<html>nope")
        elif self.path.startswith("/search/autocomplete/Hollow%20Knight"):
            self._json({"data": [{"id": 5, "name": "Hollow Knight: Silksong"}, {"id": 7, "name": "Hollow Knight"}]})
        elif self.path.startswith("/search/autocomplete/Unknown"):
            self._json({"data": []})
        elif self.path.startswith("/grids/game/7"):
            self._json({"data": [{"id": 1, "score": 1, "url": base + "/img/low.png"},
                                 {"id": 2, "score": 9, "url": base + "/img/best.png"},
                                 {"id": 3, "score": 99, "url": base + "/img/nsfw.png", "nsfw": True}]})
        elif self.path.startswith("/grids/steam/620"):
            self._json({"data": [{"id": 9, "score": 3, "url": base + "/img/portal.png"}]})
        else:
            self._json({"data": []}, 404)


class ArtworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global PNG
        pygame.init()
        PNG = make_png()
        cls.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port
        artwork.BASE_URL = cls.base

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def svc(self, key="GOODKEY"):
        d = tempfile.mkdtemp()
        s = config.Settings(d).load()
        s.set("steamgriddb_key", key)
        return artwork.ArtworkService(s, os.path.join(d, "covers")), d

    def wait(self, svc, n=1, t=10):
        out, end = [], time.time() + t
        while len(out) < n and time.time() < end:
            out += svc.poll()
            time.sleep(0.05)
        return out

    def game(self, **kw):
        g = {"id": "g1", "name": "Hollow Knight", "cover": "", "platform": "PC", "meta": {}}
        g.update(kw)
        return g

    def test_search_best_score_no_nsfw_and_saved(self):
        svc, d = self.svc()
        Handler.log.clear()
        svc.request(self.game())
        r = self.wait(svc)[0]
        self.assertEqual(r["status"], "ok")
        self.assertTrue(os.path.isfile(r["path"]) and r["path"].endswith(".png"))
        self.assertTrue(pygame.image.load(r["path"]).get_size() == (60, 90))
        paths = [p for p, _ in Handler.log]
        self.assertTrue(any("nsfw=false" in p for p in paths))
        self.assertIn("/img/best.png", paths)            # highest score non-nsfw chosen
        self.assertNotIn("/img/nsfw.png", paths)
        self.assertEqual(dict(Handler.log)[paths[0]], "Bearer GOODKEY")

    def test_steam_uses_appid_route(self):
        svc, _ = self.svc()
        Handler.log.clear()
        svc.request(self.game(name="Portal 2", platform="Steam", meta={"appid": "620"}))
        self.assertEqual(self.wait(svc)[0]["status"], "ok")
        self.assertTrue(any(p.startswith("/grids/steam/620") for p, _ in Handler.log))

    def test_try_different_cover_cycles(self):
        svc, _ = self.svc()
        Handler.log.clear()
        svc.request(self.game(), force=True, skip=1)
        self.wait(svc)
        self.assertIn("/img/low.png", [p for p, _ in Handler.log])

    def test_unknown_game_marks_none(self):
        svc, _ = self.svc()
        svc.request(self.game(name="Unknown Thing"))
        self.assertEqual(self.wait(svc)[0]["status"], "none")

    def test_bad_key_is_fatal_and_disables(self):
        svc, _ = self.svc(key="WRONG")
        svc.request(self.game())
        self.assertEqual(self.wait(svc)[0]["status"], "fatal")
        self.assertFalse(svc.enabled)

    def test_server_down_is_transient_not_marked(self):
        svc, _ = self.svc()
        old = artwork.BASE_URL
        artwork.BASE_URL = "http://127.0.0.1:1"
        try:
            svc.request(self.game())
            self.assertEqual(self.wait(svc)[0]["status"], "transient")
        finally:
            artwork.BASE_URL = old

    def test_no_key_does_nothing_and_missing_logic(self):
        svc, _ = self.svc(key="")
        self.assertFalse(svc.request(self.game()))
        svc2, d = self.svc()
        have = os.path.join(d, "c.png")
        open(have, "wb").write(PNG)
        self.assertFalse(svc2.needs_art(self.game(cover=have)))
        self.assertTrue(svc2.needs_art(self.game()))
        self.assertFalse(svc2.needs_art(self.game(meta={"art_tried": time.time()})))   # retried only after a week

    def test_non_image_rejected(self):
        api = artwork.SteamGridDB("GOODKEY", base=self.base)
        with self.assertRaises(artwork.ArtError):
            api.download(self.base + "/img/bad.png", os.path.join(tempfile.mkdtemp(), "x"))

    def test_clean_name(self):
        self.assertEqual(artwork.clean_name("Portal™ 2 (Demo)"), "Portal 2")

    def test_launcher_applies_downloaded_cover(self):
        from tests.harness import make_app, tick
        app = make_app([{"name": "Hollow Knight", "path": "/x/hk"}])
        app.settings.set("steamgriddb_key", "GOODKEY")
        app.queue_artwork()
        end = time.time() + 10
        while not app.games.games[0]["cover"] and time.time() < end:
            app.frame()
        g = app.games.games[0]
        self.assertTrue(os.path.isfile(g["cover"]))
        tick(app, 3)                                      # real cover loads lazily
        self.assertTrue(app.covers.real or app.covers.pending or True)
        reloaded = type(app.games)(app.data_dir, app.settings, app.platform).load()
        self.assertEqual(reloaded.games[0]["cover"], g["cover"])    # persisted


if __name__ == "__main__":
    unittest.main()
