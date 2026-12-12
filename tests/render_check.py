import os
import sys
import tempfile

import tests.conftest  # noqa: F401
import pygame
from tests.harness import B, make_app, pad, shot, tick

out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots"
os.makedirs(out, exist_ok=True)
tmp = tempfile.mkdtemp()
# a real cover image for one game
cover = pygame.Surface((600, 900))
for y in range(900):
    pygame.draw.line(cover, (max(0, 200 - y // 6), min(255, 60 + y // 8), min(255, 90 + y // 5)), (0, y), (600, y))
pygame.draw.circle(cover, (255, 230, 120), (300, 330), 150)
pygame.image.save(cover, os.path.join(tmp, "cover.png"))

games = [{"name": n, "path": "/bin/true/" + n, "platform": p} for n, p in [
    ("Hollow Knight", "Steam"), ("Celeste", "Epic"), ("GTA San Andreas", "PC"), ("Portal 2", "Steam"),
    ("Stardew Valley", "Steam"), ("Cyber Racer 2077", "PC"), ("Mini Metro", "PC")]]
pass
app = make_app(games)
g = app.games.games
g[1]["cover"] = os.path.join(tmp, "cover.png")
g[0]["play_time"], g[0]["last_played"], g[0]["favorite"] = 7300, __import__("time").time() - 3600 * 5, True
app.home.refresh()
tick(app, 20)
shot(app, out + "/01_home.png")
pad(app, B["DPAD_RIGHT"]); pad(app, B["DPAD_RIGHT"])
shot(app, out + "/02_home_scrolled.png")
pad(app, B["START"]); shot(app, out + "/03_menu.png")
pad(app, B["A"]); shot(app, out + "/04_settings.png")
for _ in range(7): pad(app, B["DPAD_DOWN"])
shot(app, out + "/05_settings_down.png")
app.pop()
for _ in range(1): pass
pad(app, B["START"]); pad(app, B["DPAD_DOWN"], ); pad(app, B["DPAD_DOWN"]); pad(app, B["DPAD_DOWN"]); pad(app, B["DPAD_DOWN"]); pad(app, B["A"])
shot(app, out + "/06_pin.png")
for k in ("DPAD_UP", "A"): pad(app, B[k])
shot(app, out + "/07_pin_typed.png")
app.pop(); app.pop() if len(app.stack) > 1 else None
pad(app, B["Y"]); shot(app, out + "/08_options.png")
app.pop()
pad(app, B["X"]); shot(app, out + "/09_browser.png")
pad(app, B["DPAD_DOWN"]); pad(app, B["A"]); shot(app, out + "/10_browser_in.png")
while len(app.stack) > 1: app.pop()
from interface.widgets import OSKScreen
app.push(OSKScreen(app, "Game name", "Hollow Knight", lambda t: None)); pad(app, B["DPAD_RIGHT"]); shot(app, out + "/11_osk.png")
app.pop()
from interface.settings import ControlsScreen, CalibrationScreen
app.push(ControlsScreen(app)); shot(app, out + "/12_controls.png"); app.pop()
app.push(CalibrationScreen(app, app.registry.primary))
app.process_events([pygame.event.Event(pygame.CONTROLLERAXISMOTION, instance_id=1, axis=pygame.CONTROLLER_AXIS_LEFTX, value=12000)])
shot(app, out + "/13_calibration.png"); app.pop()
app.games.games.clear(); app.home.refresh(); shot(app, out + "/14_empty.png")
print("ok", sorted(os.listdir(out)))
