"""Controller discovery and hot-plug. Uses SDL GameController where a mapping
exists (the SDL database covers thousands of pads), plain joystick otherwise."""
import os

import pygame

from config import ASSETS
from controllers.mappings import GENERIC_PROFILE, JoystickProfile

try:
    from pygame._sdl2 import controller as sdl_controller
except Exception:                         # very old pygame builds
    sdl_controller = None


def configure_sdl_environment():
    """Must run BEFORE pygame.init(): extends SDL's built-in pad mappings."""
    db = os.path.join(ASSETS, "gamecontrollerdb.txt")
    if os.path.isfile(db):
        os.environ.setdefault("SDL_GAMECONTROLLERCONFIG_FILE", db)
    os.environ.setdefault("SDL_JOYSTICK_HIDAPI_PS4_RUMBLE", "1")
    os.environ.setdefault("SDL_JOYSTICK_HIDAPI_PS5_RUMBLE", "1")


def guess_type(name):
    n = (name or "").lower()
    if any(k in n for k in ("xbox", "xinput", "x-box")):
        return "xbox"
    if any(k in n for k in ("playstation", "dualshock", "dualsense", "ps4", "ps5", "ps3", "sony")):
        return "playstation"
    if any(k in n for k in ("nintendo", "switch", "joy-con", "joycon", "pro controller")):
        return "nintendo"
    return "generic"


class Device:
    def __init__(self, instance_id, name, guid, kind, handle=None, profile=None, generic=False):
        self.instance_id = instance_id
        self.name = name
        self.guid = guid
        self.kind = kind                  # "controller" | "joystick"
        self.handle = handle
        self.profile = profile
        self.generic = generic            # joystick using the unverified default layout
        self.type = guess_type(name)

    @property
    def status(self):
        if self.kind == "controller":
            return "mapped"
        return "generic layout" if self.generic else "custom mapping"

    def rumble(self, strength, ms):
        try:
            if self.kind == "controller":
                self.handle.rumble(strength, strength, ms)
            elif self.handle is not None:
                self.handle.rumble(strength, strength, ms)
        except Exception:
            pass


class ControllerRegistry:
    def __init__(self, settings):
        self.settings = settings
        self.devices = {}
        if sdl_controller is not None and not sdl_controller.get_init():
            sdl_controller.init()
        if not pygame.joystick.get_init():
            pygame.joystick.init()

    # -- lifecycle -----------------------------------------------------------
    def scan(self):
        for i in range(pygame.joystick.get_count()):
            self.add(i)

    def add(self, device_index):
        try:
            if sdl_controller is not None and sdl_controller.is_controller(device_index):
                c = sdl_controller.Controller(device_index)
                joy = c.as_joystick()
                inst = joy.get_instance_id()
                if inst in self.devices:
                    return None
                dev = Device(inst, c.name, joy.get_guid(), "controller", handle=c)
            else:
                joy = pygame.joystick.Joystick(device_index)
                inst = joy.get_instance_id()
                if inst in self.devices:
                    return None
                guid = joy.get_guid()
                custom = self.settings.get("device_maps").get(guid)
                profile = JoystickProfile(custom if custom else GENERIC_PROFILE)
                dev = Device(inst, joy.get_name(), guid, "joystick", handle=joy,
                             profile=profile, generic=not custom)
        except (pygame.error, Exception):
            return None
        self.devices[dev.instance_id] = dev
        return dev

    def remove(self, instance_id):
        return self.devices.pop(instance_id, None)

    def reload_profile(self, device):
        custom = self.settings.get("device_maps").get(device.guid)
        device.profile = JoystickProfile(custom if custom else GENERIC_PROFILE)
        device.generic = not custom

    # -- queries ----------------------------------------------------------------
    @property
    def count(self):
        return len(self.devices)

    @property
    def primary(self):
        return next(iter(self.devices.values()), None)

    def controller_type(self):
        d = self.primary
        return d.type if d else "generic"

    def rumble_all(self, strength=0.5, ms=120):
        for d in self.devices.values():
            d.rumble(strength, ms)
