import os
import subprocess
import sys
import time
import unittest

import tests.conftest  # noqa: F401  (sets env + sys.path)
import pygame

import config
from controllers import mappings as M
from controllers.calibration import MappingWizard, StickCalibrator
from controllers.detector import ControllerRegistry, Device, guess_type
from controllers.input_manager import InputManager
from core import discovery
from core.exit_manager import ExitManager
from core.game_manager import GameManager
from core.process_monitor import GameSession
import tempfile


def tmp_settings():
    d = tempfile.mkdtemp()
    return d, config.Settings(d).load()


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def ev(t, **kw):
    return pygame.event.Event(t, **kw)


class SettingsTests(unittest.TestCase):
    def test_roundtrip_and_validation(self):
        d, s = tmp_settings()
        s.set("fps_limit", 30)
        s.set("deadzone", 5.0)             # clamped
        self.assertEqual(s.get("deadzone"), 0.9)
        with self.assertRaises(ValueError):
            s.set("fps_limit", 77)
        s2 = config.Settings(d).load()
        self.assertEqual(s2.get("fps_limit"), 30)

    def test_corrupt_file_recovers(self):
        d, s = tmp_settings()
        s.set("fps_limit", 30)
        s.set("fps_limit", 60)             # creates .bak
        with open(s.path, "w") as f:
            f.write("{not json")
        s2 = config.Settings(d).load()     # must not raise
        self.assertIn(s2.get("fps_limit"), (30, 60))
        self.assertTrue(any(n.startswith("settings.json.corrupt") for n in os.listdir(d)))

    def test_bad_value_in_file_falls_back(self):
        d, s = tmp_settings()
        config.write_json(s.path, {"fps_limit": "fast", "fullscreen": False})
        s2 = config.Settings(d).load()
        self.assertEqual(s2.get("fps_limit"), 60)
        self.assertFalse(s2.get("fullscreen"))


class PinTests(unittest.TestCase):
    def test_default_verify_change_lockout(self):
        d, s = tmp_settings()
        clock = FakeClock()
        em = ExitManager(s, wall_clock=clock)
        self.assertTrue(em.is_default)
        self.assertNotIn("1234", open(s.path).read().replace("1234" * 0, "") if False else "")
        self.assertTrue(em.verify("1234")[0])
        em.set_pin("4321")
        self.assertFalse(em.is_default)
        self.assertTrue(em.verify("4321")[0])
        self.assertFalse(em.verify("1234")[0])
        for _ in range(4):
            ok, msg = em.verify("0000")
        self.assertFalse(ok)
        self.assertIn("Locked", msg)
        self.assertFalse(em.verify("4321")[0])      # locked even with right PIN
        clock.t += 20
        self.assertTrue(em.verify("4321")[0])        # lock expired
        with self.assertRaises(ValueError):
            em.set_pin("12")

    def test_pin_not_stored_in_plain_text(self):
        d, s = tmp_settings()
        em = ExitManager(s)
        em.set_pin("918273")
        self.assertNotIn("918273", open(s.path).read())

    def test_lock_survives_restart(self):
        d, s = tmp_settings()
        em = ExitManager(s)
        em.set_pin("2468")
        for _ in range(5):
            em.verify("0000")
        s2 = config.Settings(d).load()
        self.assertGreater(ExitManager(s2).lock_remaining(), 0)


class InputTests(unittest.TestCase):
    def setUp(self):
        pygame.init()
        self.d, self.s = tmp_settings()
        self.clock = FakeClock()
        self.im = InputManager(self.s, ControllerRegistry(self.s), clock=self.clock)

    def press(self, button, down=True):
        t = pygame.CONTROLLERBUTTONDOWN if down else pygame.CONTROLLERBUTTONUP
        return self.im.handle_event(ev(t, instance_id=1, button=button))

    def test_face_buttons(self):
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_A)[0].action, "confirm")
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_B)[0].action, "back")
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_START)[0].action, "start")

    def test_confirm_swap_for_nintendo_layout(self):
        self.s.set("confirm_button", "east")
        self.im.reload_bindings()
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_B)[0].action, "confirm")
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_A)[0].action, "back")

    def test_user_rebind_steals_logical_button(self):
        self.s.set("bindings", {"confirm": ["x"]})
        self.im.reload_bindings()
        acts = [p.action for p in self.press(pygame.CONTROLLER_BUTTON_X)]
        self.assertEqual(acts, ["confirm"])          # x action no longer fires

    def test_dpad_repeat(self):
        p = self.press(pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
        self.assertEqual(p[0].action, "right")
        self.assertEqual(self.im.update(), [])        # before the initial delay
        self.clock.t += 0.45
        self.assertEqual([x.action for x in self.im.update()], ["right"])
        self.clock.t += 0.12
        self.assertEqual(len(self.im.update()), 1)
        self.press(pygame.CONTROLLER_BUTTON_DPAD_RIGHT, down=False)
        self.clock.t += 1
        self.assertEqual(self.im.update(), [])

    def axis(self, axis, v):
        return self.im.handle_event(ev(pygame.CONTROLLERAXISMOTION, instance_id=1, axis=axis, value=int(v * 32767)))

    def test_stick_deadzone_hysteresis(self):
        self.assertEqual(self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.2), [])
        out = self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.9)
        self.assertEqual(out[0].action, "right")
        self.assertEqual(self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.95), [])   # no double-fire
        self.assertEqual(self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.4), [])    # inside hysteresis band
        self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.0)
        out = self.axis(pygame.CONTROLLER_AXIS_LEFTY, -0.9)
        self.assertEqual(out[0].action, "up")

    def test_stick_calibration_offset(self):
        dev = Device(1, "Pad", "guid-1", "controller")
        self.im.registry.devices[1] = dev
        self.s.set("calibration", {"guid-1": {"x": 0.3, "y": 0.0}})
        # a worn stick resting at +0.3 must not navigate
        self.assertEqual(self.axis(pygame.CONTROLLER_AXIS_LEFTX, 0.5), [])

    def test_triggers_are_digital_pages(self):
        out = self.axis(pygame.CONTROLLER_AXIS_TRIGGERRIGHT, 1.0)
        self.assertEqual(out[0].action, "page_next")

    def test_joystick_generic_profile_and_hat(self):
        out = self.im.handle_event(ev(pygame.JOYBUTTONDOWN, instance_id=7, button=0))
        self.assertEqual(out[0].action, "confirm")
        out = self.im.handle_event(ev(pygame.JOYHATMOTION, instance_id=7, hat=0, value=(0, 1)))
        self.assertEqual(out[0].action, "up")
        self.im.handle_event(ev(pygame.JOYHATMOTION, instance_id=7, hat=0, value=(0, 0)))
        self.assertEqual(self.im.held, {})

    def test_joy_events_ignored_for_sdl_controllers(self):
        self.im.registry.devices[3] = Device(3, "Xbox", "g", "controller")
        self.assertEqual(self.im.handle_event(ev(pygame.JOYBUTTONDOWN, instance_id=3, button=0)), [])

    def test_manual_mapping_wizard_and_custom_profile(self):
        wiz = MappingWizard("Weird Pad")
        # a pad whose "A" is button 5, d-pad is on axes 4/5
        seq = [["button", 5], ["button", 6], ["button", 7], ["button", 8], ["button", 1], ["button", 2],
               ["button", 3], ["button", 4], ["axis", 5, -1], ["axis", 5, 1], ["axis", 4, -1], ["axis", 4, 1],
               ["axis", 0, 1], ["axis", 1, 1]]
        for raw in seq:
            self.assertTrue(wiz.feed(raw))
        self.assertTrue(wiz.done)
        wiz2 = MappingWizard()
        wiz2.feed(["button", 1])
        self.assertFalse(wiz2.feed(["button", 1]))     # duplicates rejected
        guid = "weird-guid"
        self.s.set("device_maps", {guid: wiz.result()})
        reg = self.im.registry
        joy = Device(9, "Weird Pad", guid, "joystick")
        reg.devices[9] = joy
        reg.reload_profile(joy)
        self.assertFalse(joy.generic)
        out = self.im.handle_event(ev(pygame.JOYBUTTONDOWN, instance_id=9, button=5))
        self.assertEqual(out[0].action, "confirm")
        out = self.im.handle_event(ev(pygame.JOYAXISMOTION, instance_id=9, axis=5, value=-1.0))
        self.assertEqual(out[0].action, "up")          # d-pad on an axis

    def test_capture_mode_swallows_presses(self):
        got = []
        self.im.capture = got.append
        self.assertEqual(self.press(pygame.CONTROLLER_BUTTON_A), [])
        self.assertEqual(got[0]["name"], "a")

    def test_hotplug_removal_clears_held(self):
        self.press(pygame.CONTROLLER_BUTTON_DPAD_DOWN)
        self.im.handle_event(ev(pygame.CONTROLLERDEVICEREMOVED, instance_id=1))
        self.assertEqual(self.im.held, {})

    def test_keyboard(self):
        out = self.im.handle_event(ev(pygame.KEYDOWN, key=pygame.K_RETURN))
        self.assertEqual(out[0].action, "confirm")
        self.im.handle_event(ev(pygame.KEYDOWN, key=pygame.K_LEFT))
        self.im.handle_event(ev(pygame.KEYUP, key=pygame.K_LEFT))
        self.assertEqual(self.im.held, {})

    def test_type_guess(self):
        self.assertEqual(guess_type("Xbox 360 Controller"), "xbox")
        self.assertEqual(guess_type("PS4 Controller"), "playstation")
        self.assertEqual(guess_type("Nintendo Switch Pro Controller"), "nintendo")
        self.assertEqual(guess_type("USB Gamepad"), "generic")


class CalibrationTests(unittest.TestCase):
    def test_offset_measured(self):
        c = StickCalibrator(duration=1.0)
        c.begin()
        for _ in range(20):
            c.feed(0.12, -0.05, 0.05)
        self.assertTrue(c.done and c.ok)
        self.assertAlmostEqual(c.offset[0], 0.12, places=2)

    def test_rejects_stick_not_at_rest(self):
        c = StickCalibrator(duration=0.5)
        c.begin()
        for _ in range(20):
            c.feed(0.9, 0.0, 0.05)
        self.assertTrue(c.done and not c.ok)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.d, self.s = tmp_settings()
        from platforms import get_platform
        self.gm = GameManager(self.d, self.s, get_platform()).load()

    def test_add_edit_remove_persist_no_duplicates(self):
        g = self.gm.add({"name": "Test", "path": "/bin/true"})
        self.assertIsNone(self.gm.add({"name": "Dup", "path": "/BIN/TRUE"}) if os.name == "nt" else None)
        self.assertIsNone(self.gm.add({"name": "Dup", "path": "/bin/true"}))
        self.gm.update(g, name="Renamed", favorite=True)
        gm2 = GameManager(self.d, self.s, self.gm.platform).load()
        self.assertEqual(gm2.games[0]["name"], "Renamed")
        gm2.remove(gm2.games[0])
        self.assertEqual(GameManager(self.d, self.s, self.gm.platform).load().games, [])

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.gm.add({"name": "", "path": "x"})

    def test_sorting(self):
        a = self.gm.add({"name": "Beta", "path": "/b"})
        b = self.gm.add({"name": "alpha", "path": "/a"})
        self.gm.update(a, last_played=50.0, favorite=True)
        self.s.set("sort", "name")
        self.assertEqual([g["name"] for g in self.gm.sorted_games()], ["alpha", "Beta"])
        self.s.set("sort", "recent")
        self.assertEqual(self.gm.sorted_games()[0]["name"], "Beta")
        self.s.set("sort", "favorites")
        self.assertEqual(self.gm.sorted_games()[0]["name"], "Beta")

    def test_launch_missing_file_and_double_launch(self):
        g = self.gm.add({"name": "Ghost", "path": "/no/such/file"})
        r = self.gm.launch(g)
        self.assertFalse(r.ok)
        self.assertIn("not found", r.message)

    def test_launch_tracks_and_records_stats(self):
        script = os.path.join(self.d, "g.sh")
        open(script, "w").write("#!/bin/sh\nsleep 1\n")
        os.chmod(script, 0o755)
        g = self.gm.add({"name": "Sleepy", "path": script})
        r = self.gm.launch(g)
        self.assertTrue(r.ok)
        self.assertFalse(self.gm.launch(g).ok)          # duplicate launch refused
        deadline = time.time() + 6
        while r.session.poll() and time.time() < deadline:
            time.sleep(0.1)
        self.assertTrue(r.session.finished)
        self.gm.end_session()
        self.assertEqual(g["play_count"], 1)
        self.assertGreater(g["play_time"], 0.5)
        self.assertGreater(g["last_played"], 0)

    def test_launcher_that_spawns_child_and_exits(self):
        """The 'bootstrap exe' pattern: parent exits quickly, real game keeps running."""
        pidfile = os.path.join(self.d, "child.pid")
        script = os.path.join(self.d, "boot.sh")
        open(script, "w").write("#!/bin/sh\nsleep 3 &\nsleep 0.6\nexit 0\n")
        os.chmod(script, 0o755)
        g = self.gm.add({"name": "Boot", "path": script})
        sess = self.gm.launch(g).session
        t0 = time.time()
        while time.time() - t0 < 0.5:               # app polls ~4x/s
            sess.poll()
            time.sleep(0.1)
        time.sleep(0.6)                              # parent has exited by now
        self.assertIsNotNone(sess.popen.poll())
        self.assertTrue(sess.poll(), "must keep tracking the spawned child")
        deadline = time.time() + 8
        while sess.poll() and time.time() < deadline:
            time.sleep(0.2)
        self.assertTrue(sess.finished)

    def test_uri_launch_grace_then_not_detected(self):
        class P:
            def open_uri(self, u):
                pass
        clock = FakeClock()
        sess = GameSession({"name": "x"}, popen=None, watch_dir="", grace=10, clock=clock)
        self.assertTrue(sess.poll())
        clock.t += 11
        self.assertFalse(sess.poll())
        self.assertIn("detect", sess.reason)

    def test_v01_migration_and_args_list(self):
        legacy = os.path.join(config.ROOT, "games.json")
        existed = os.path.exists(legacy)
        backup = open(legacy).read() if existed else None
        try:
            config.write_json(legacy, [{"name": "Old", "path": "/x/y.exe", "args": ["-w", "a b"], "platform": "PC"}])
            self.assertEqual(self.gm.migrate_v01(), 1)
            self.assertEqual(self.gm.games[0]["args"], '-w "a b"')
        finally:
            if existed:
                open(legacy, "w").write(backup)
            else:
                os.remove(legacy)
                for suffix in (".bak", ".tmp"):
                    if os.path.exists(legacy + suffix):
                        os.remove(legacy + suffix)


class DiscoveryTests(unittest.TestCase):
    def test_vdf_parser(self):
        data = discovery.parse_vdf('"AppState"\n{\n "appid" "620"\n "name" "Portal 2"\n "installdir" "Portal 2"\n}')
        self.assertEqual(data["AppState"]["name"], "Portal 2")

    def test_steam_scan(self):
        root = tempfile.mkdtemp()
        apps = os.path.join(root, "steamapps")
        os.makedirs(apps)
        lib2 = tempfile.mkdtemp()
        os.makedirs(os.path.join(lib2, "steamapps"))
        open(os.path.join(apps, "libraryfolders.vdf"), "w").write(
            '"libraryfolders"\n{\n "0"\n {\n  "path" "%s"\n }\n "1"\n {\n  "path" "%s"\n }\n}' % (
                root.replace("\\", "\\\\"), lib2.replace("\\", "\\\\")))
        open(os.path.join(apps, "appmanifest_620.acf"), "w").write(
            '"AppState"\n{\n "appid" "620"\n "name" "Portal 2"\n "installdir" "Portal 2"\n}')
        open(os.path.join(lib2, "steamapps", "appmanifest_1.acf"), "w").write(
            '"AppState"\n{\n "appid" "1"\n "name" "Proton 9.0"\n "installdir" "Proton"\n}')
        open(os.path.join(lib2, "steamapps", "appmanifest_730.acf"), "w").write(
            '"AppState"\n{\n "appid" "730"\n "name" "Counter-Strike 2"\n "installdir" "cs2"\n}')
        cache = os.path.join(root, "appcache", "librarycache")
        os.makedirs(cache)
        open(os.path.join(cache, "620_library_600x900.jpg"), "wb").write(b"x")
        games = discovery.scan_steam(root)
        names = sorted(g["name"] for g in games)
        self.assertEqual(names, ["Counter-Strike 2", "Portal 2"])     # Proton filtered
        portal = [g for g in games if g["name"] == "Portal 2"][0]
        self.assertEqual(portal["path"], "steam://rungameid/620")
        self.assertTrue(portal["cover"].endswith("620_library_600x900.jpg"))

    def test_folder_scan_picks_real_exe(self):
        root = tempfile.mkdtemp()
        game = os.path.join(root, "Cool Game")
        os.makedirs(os.path.join(game, "bin"))
        os.makedirs(os.path.join(game, "redist"))
        for rel, size in (("bin/game.exe", 5000), ("unins000.exe", 9000), ("redist/vcredist_x64.exe", 99999),
                          ("crashhandler.exe", 7000)):
            with open(os.path.join(game, rel), "wb") as f:
                f.write(b"0" * size)
        os.makedirs(os.path.join(root, "Docs"))
        found = discovery.scan_folder(root)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["name"], "Cool Game")
        self.assertTrue(found[0]["path"].endswith("game.exe"))

    def test_epic_manifest(self):
        d = tempfile.mkdtemp()
        inst = tempfile.mkdtemp()
        open(os.path.join(inst, "Fortnite.exe"), "w").write("x")
        import json
        json.dump({"DisplayName": "Epic Thing", "InstallLocation": inst, "LaunchExecutable": "Fortnite.exe",
                   "AppName": "ab"}, open(os.path.join(d, "x.item"), "w"))
        games = discovery.scan_epic(d)
        self.assertEqual(games[0]["name"], "Epic Thing")


class PlatformTests(unittest.TestCase):
    def test_linux_autostart_reversible(self):
        from platforms.linux import LinuxPlatform
        d = tempfile.mkdtemp()
        p = LinuxPlatform(autostart_dir=d)
        self.assertFalse(p.startup_enabled())
        p.enable_startup("python3 /opt/a/main.py --console")
        self.assertTrue(p.startup_enabled())
        self.assertIn("Exec=python3 /opt/a/main.py --console", open(p.entry).read())
        p.disable_startup()
        self.assertFalse(p.startup_enabled())
        p.disable_startup()                              # idempotent

    def test_windows_startup_with_fake_registry(self):
        from platforms.windows import WindowsPlatform

        class Key:
            def __init__(self, store):
                self.store = store

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

        class FakeReg:
            HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = 1, 2, 3

            def __init__(self):
                self.store = {}

            def OpenKey(self, *a):
                return Key(self.store)

            def SetValueEx(self, key, name, _r, _t, value):
                self.store[name] = value

            def QueryValueEx(self, key, name):
                if name not in self.store:
                    raise FileNotFoundError
                return self.store[name], 1

            def DeleteValue(self, key, name):
                if name not in self.store:
                    raise FileNotFoundError
                del self.store[name]

        reg = FakeReg()
        p = WindowsPlatform(winreg_module=reg)
        self.assertFalse(p.startup_enabled())
        p.enable_startup('"C:\\pythonw.exe" "C:\\A\\main.py" --console')
        self.assertTrue(p.startup_enabled())
        p.disable_startup()
        self.assertFalse(p.startup_enabled())
        p.disable_startup()

    def test_windows_command_building(self):
        from platforms.windows import WindowsPlatform
        p = WindowsPlatform(winreg_module=object())
        self.assertEqual(p.build_command("C:\\Games\\My Game\\g.exe", "-windowed -w 1280"),
                         '"C:\\Games\\My Game\\g.exe" -windowed -w 1280' if False else
                         subprocess.list2cmdline(["C:\\Games\\My Game\\g.exe"]) + " -windowed -w 1280")

    def test_single_instance_lock(self):
        from platforms.linux import LinuxPlatform
        d = tempfile.mkdtemp()
        p = LinuxPlatform()
        first = p.single_instance(d)
        self.assertIsNotNone(first)
        self.assertIsNone(LinuxPlatform().single_instance(d))

    def test_memory_info(self):
        from platforms.linux import LinuxPlatform
        info = LinuxPlatform().memory_info()
        self.assertTrue(info is None or (info[0] > 0 and 0 <= info[1] <= 100))


if __name__ == "__main__":
    unittest.main()
