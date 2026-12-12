"""Headless harness: drive the real Launcher with synthetic controller events."""
import os
import tempfile

import tests.conftest  # noqa: F401
import pygame

from controllers.input_manager import Press
from core.launcher import Launcher
from platforms import get_platform


def make_app(games=(), pad=True):
    os.environ["ALUNCHER_NO_ICONIFY"] = "1"
    d = tempfile.mkdtemp()
    app = Launcher(get_platform(), force_windowed=True, data_dir=d)
    app.settings.set("window_width", 1280, save=False)
    for g in games:
        app.games.add(g)
    app.home.refresh()
    if pad:
        from controllers.detector import Device
        app.registry.devices[1] = Device(1, "Xbox Wireless Controller", "guid-x", "controller")
    return app


def pad(app, button, hold=False):
    app.process_events([pygame.event.Event(pygame.CONTROLLERBUTTONDOWN, instance_id=1, button=button)])
    if not hold:
        app.process_events([pygame.event.Event(pygame.CONTROLLERBUTTONUP, instance_id=1, button=button)])


def tick(app, n=1, dt=0.05):
    for _ in range(n):
        app.top.update(dt)
        app.bg.update(dt)
        app.covers.pump()
        app.t += dt
    app.draw()


def shot(app, path):
    tick(app, 12)
    pygame.image.save(app.screen, path)


B = {n: getattr(pygame, "CONTROLLER_BUTTON_" + n) for n in
     ("A", "B", "X", "Y", "START", "BACK", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT",
      "LEFTSHOULDER", "RIGHTSHOULDER")}
