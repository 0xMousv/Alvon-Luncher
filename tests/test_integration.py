import os
import time
import unittest

from tests.harness import B, make_app, pad, tick
import pygame


class EndToEnd(unittest.TestCase):
    def test_launch_play_return_and_stats(self):
        d = __import__("tempfile").mkdtemp()
        script = os.path.join(d, "g.sh")
        with open(script, "w") as f:
            f.write("#!/bin/sh\nsleep 1.5\n")
        os.chmod(script, 0o755)
        app = make_app([{"name": "Sleepy", "path": script}])
        pad(app, B["A"])                                   # launch with controller
        from interface.dashboard import PlayingScreen
        self.assertIsInstance(app.top, PlayingScreen)
        pad(app, B["A"])                                   # extra presses during play must not relaunch
        t0 = time.time()
        while isinstance(app.top, PlayingScreen) and time.time() - t0 < 8:
            app.top.update(0.3)
            time.sleep(0.3)
        self.assertEqual(len(app.stack), 1)                # back on the launcher automatically
        g = app.games.games[0]
        self.assertEqual(g["play_count"], 1)
        self.assertGreater(g["play_time"], 0.5)
        app.draw()

    def test_failed_launch_shows_toast_and_stays(self):
        app = make_app([{"name": "Ghost", "path": "/nope/x.exe"}])
        pad(app, B["A"])
        self.assertEqual(len(app.stack), 1)
        self.assertIn("not found", app.toasts[-1]["msg"])

    def test_pin_exit_flow_with_controller(self):
        app = make_app([{"name": "G", "path": "/bin/true"}])
        pad(app, B["START"])                               # system menu
        for _ in range(4):
            pad(app, B["DPAD_DOWN"])
        pad(app, B["A"])                                   # Exit (PIN)
        from interface.pin_screen import PinScreen
        self.assertIsInstance(app.top, PinScreen)
        # wrong PIN 0000: sel starts on "5"; move to 0 (row 3 col 1): down,down
        pad(app, B["DPAD_DOWN"]); pad(app, B["DPAD_DOWN"])
        for _ in range(4):
            pad(app, B["A"])
        pad(app, B["START"])
        self.assertTrue(app.running)
        self.assertIn("Incorrect", app.top.msg)
        # cancel returns to launcher
        pad(app, B["B"])
        self.assertEqual(len(app.stack), 1)
        # correct PIN 1234 via keyboard
        app.push(__import__("interface.pin_screen", fromlist=["x"]).PinScreen(app, "exit"))
        for k in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
            app.process_events([pygame.event.Event(pygame.KEYDOWN, key=k, unicode=chr(k), mod=0)])
        app.process_events([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode="\r", mod=0)])
        self.assertFalse(app.running)

    def test_change_pin_flow(self):
        from interface.pin_screen import PinScreen
        app = make_app()
        scr = PinScreen(app, "change")
        app.push(scr)
        def typ(s):
            for ch in s:
                scr.on_key(pygame.event.Event(pygame.KEYDOWN, key=ord(ch), unicode=ch))
            scr.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode="\r"))
        typ("1234"); typ("7788"); typ("7788")
        self.assertTrue(app.exit_manager.verify("7788")[0])
        self.assertFalse(app.exit_manager.is_default)

    def test_every_screen_draws_in_all_modes(self):
        from interface.settings import open_settings, ControlsScreen
        from interface.dashboard import open_system_menu
        from interface.library import FileBrowser, open_game_options
        for low in (False, True):
            app = make_app([{"name": "A", "path": "/a"}, {"name": "B", "path": "/b"}])
            app.settings.set("low_performance", low)
            for opener in (lambda: open_settings(app), lambda: open_system_menu(app),
                           lambda: app.push(ControlsScreen(app)),
                           lambda: app.push(FileBrowser(app, "t", "file", lambda p: None, "/usr/bin")),
                           lambda: open_game_options(app, app.games.games[0])):
                opener(); tick(app, 3)
                for b in ("DPAD_DOWN", "DPAD_DOWN", "DPAD_RIGHT", "DPAD_UP"):
                    pad(app, B[b])
                tick(app, 2); app.pop()

    def test_hotplug_toast_and_idle_not_animating(self):
        app = make_app(pad=False)
        app.process_events([])
        app.settings.set("low_performance", True)
        app.toasts.clear(); app.bg.color = app.bg.target
        app.home.pos = float(app.home.sel)
        self.assertFalse(app._animating())                  # idle in low-perf = no continuous redraw


if __name__ == "__main__":
    unittest.main()
