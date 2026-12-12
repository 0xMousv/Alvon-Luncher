"""Turns raw keyboard / controller / joystick events into UI actions.

Pipeline:  raw event -> logical button -> action (via bindings) -> Press
Held directions auto-repeat (like a console menu). Dead-zone, per-device stick
calibration and hot-plug are handled here and in the registry.
"""
import time
from collections import namedtuple

import pygame

from controllers import mappings as M
from controllers.detector import ControllerRegistry

Press = namedtuple("Press", "action logical source device")

INITIAL_DELAY = 0.40
REPEAT_INTERVAL = 0.11
HAT_DIRS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}
AXIS_ON, AXIS_OFF = 0.6, 0.35

KEYMAP = {
    pygame.K_UP: "up", pygame.K_DOWN: "down", pygame.K_LEFT: "left", pygame.K_RIGHT: "right",
    pygame.K_w: "up", pygame.K_s: "down", pygame.K_a: "left", pygame.K_d: "right",
    pygame.K_RETURN: "confirm", pygame.K_KP_ENTER: "confirm", pygame.K_SPACE: "confirm",
    pygame.K_ESCAPE: "back", pygame.K_BACKSPACE: "back",
    pygame.K_TAB: "start", pygame.K_F10: "start", pygame.K_m: "start",
    pygame.K_x: "x", pygame.K_y: "y", pygame.K_F2: "select",
    pygame.K_q: "page_prev", pygame.K_e: "page_next",
    pygame.K_PAGEUP: "page_prev", pygame.K_PAGEDOWN: "page_next",
}

CONTROLLER_EVENTS = {getattr(pygame, n) for n in
                     ("CONTROLLERBUTTONDOWN", "CONTROLLERBUTTONUP", "CONTROLLERAXISMOTION") if hasattr(pygame, n)}


class InputManager:
    def __init__(self, settings, registry=None, clock=time.monotonic):
        self.settings = settings
        self.registry = registry or ControllerRegistry(settings)
        self.clock = clock
        self.capture = None            # callable(dict) -> bool; used by mapping screens
        self.held = {}                 # (device, token) -> [action, next_time, logical, source]
        self.axes = {}                 # (device, "x"/"y"/"lt"/"rt") -> float
        self.stick_dir = {}
        self._digital_axes = {}
        self._hat_state = {}
        self.notices = []              # human-readable hot-plug messages for the UI
        self.reload_bindings()

    # -- configuration --------------------------------------------------------
    def reload_bindings(self):
        self.bindings = M.effective_bindings(self.settings)
        self.reverse = M.reverse_bindings(self.bindings)

    # -- helpers -------------------------------------------------------------------
    def _dev(self, instance_id):
        return self.registry.devices.get(instance_id)

    def _offset(self, device, axis):
        dev = self._dev(device)
        if dev is None:
            return 0.0
        return float(self.settings.get("calibration").get(dev.guid, {}).get(axis, 0.0))

    def stick_values(self, device):
        """-> (raw_x, raw_y, calibrated_x, calibrated_y)"""
        rx, ry = self.axes.get((device, "x"), 0.0), self.axes.get((device, "y"), 0.0)
        return rx, ry, rx - self._offset(device, "x"), ry - self._offset(device, "y")

    def _emit(self, device, logical, down, source="controller"):
        if self.capture is not None:
            if down:
                self.capture({"kind": "logical", "name": logical, "device": device})
            return []
        out = []
        for action in self.reverse.get(logical, ()):
            token = (device, logical)
            if down:
                out.append(Press(action, logical, source, device))
                if action in M.NAV:
                    self.held[token] = [action, self.clock() + INITIAL_DELAY, logical, source]
            else:
                self.held.pop(token, None)
        return out

    # -- event entry point ---------------------------------------------------------
    def handle_event(self, e):
        t = e.type
        if t == pygame.KEYDOWN or t == pygame.KEYUP:
            return self._key(e, t == pygame.KEYDOWN)
        if t == getattr(pygame, "CONTROLLERBUTTONDOWN", -1) or t == getattr(pygame, "CONTROLLERBUTTONUP", -1):
            name = M.SDL_BUTTON_NAMES.get(e.button)
            if name:
                return self._emit(e.instance_id, name, t == pygame.CONTROLLERBUTTONDOWN)
            return []
        if t == getattr(pygame, "CONTROLLERAXISMOTION", -1):
            return self._controller_axis(e)
        if t == getattr(pygame, "CONTROLLERDEVICEADDED", -1):
            dev = self.registry.add(e.device_index)
            if dev:
                self.notices.append("Controller connected: " + dev.name)
            return []
        if t == getattr(pygame, "CONTROLLERDEVICEREMOVED", -1):
            self._forget(e.instance_id)
            return []
        if t == pygame.JOYDEVICEADDED:
            from controllers.detector import sdl_controller
            if sdl_controller is None or not sdl_controller.is_controller(e.device_index):
                dev = self.registry.add(e.device_index)
                if dev:
                    self.notices.append("Controller connected: %s (%s)" % (dev.name, dev.status))
            return []
        if t == pygame.JOYDEVICEREMOVED:
            self._forget(e.instance_id)
            return []
        if t in (pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP, pygame.JOYHATMOTION, pygame.JOYAXISMOTION):
            return self._joystick(e)
        return []

    def _forget(self, instance_id):
        dev = self.registry.remove(instance_id)
        if dev:
            self.notices.append("Controller disconnected: " + dev.name)
        for k in [k for k in self.held if k[0] == instance_id]:
            del self.held[k]
        self.stick_dir.pop(instance_id, None)

    # -- keyboard ----------------------------------------------------------------------
    def _key(self, e, down):
        action = KEYMAP.get(e.key)
        if not action:
            return []
        token = ("kb", e.key)
        if not down:
            self.held.pop(token, None)
            return []
        if self.capture is not None:
            return []
        if action in M.NAV:
            self.held[token] = [action, self.clock() + INITIAL_DELAY, "kb", "keyboard"]
        return [Press(action, "kb", "keyboard", "kb")]

    # -- SDL game controllers ------------------------------------------------------------
    def _controller_axis(self, e):
        dev = e.instance_id
        v = e.value / 32768.0
        ax = e.axis
        if ax == pygame.CONTROLLER_AXIS_LEFTX:
            self.axes[(dev, "x")] = v
            return self._update_stick(dev)
        if ax == pygame.CONTROLLER_AXIS_LEFTY:
            self.axes[(dev, "y")] = v
            return self._update_stick(dev)
        if ax == pygame.CONTROLLER_AXIS_TRIGGERLEFT:
            return self._digital_axis(dev, "lefttrigger", v)
        if ax == pygame.CONTROLLER_AXIS_TRIGGERRIGHT:
            return self._digital_axis(dev, "righttrigger", v)
        return []

    def _digital_axis(self, dev, logical, v):
        key = (dev, logical)
        on = self._digital_axes.get(key, False)
        if not on and v > AXIS_ON:
            self._digital_axes[key] = True
            return self._emit(dev, logical, True)
        if on and v < AXIS_OFF:
            self._digital_axes[key] = False
            return self._emit(dev, logical, False)
        return []

    def _update_stick(self, dev):
        _, _, x, y = self.stick_values(dev)
        dz = self.settings.get("deadzone")
        cur = self.stick_dir.get(dev)
        mag = max(abs(x), abs(y))
        token = (dev, "@stick")
        if mag < (dz * 0.7 if cur else dz):
            if cur:
                self.stick_dir[dev] = None
                self.held.pop(token, None)
            return []
        new = ("right" if x > 0 else "left") if abs(x) >= abs(y) else ("down" if y > 0 else "up")
        if new == cur:
            return []
        if cur and mag < dz:
            return []
        self.stick_dir[dev] = new
        if self.capture is not None:
            self.capture({"kind": "logical", "name": "dp" + new, "device": dev})
            return []
        self.held[token] = [new, self.clock() + INITIAL_DELAY, "stick", "controller"]
        return [Press(new, "stick", "controller", dev)]

    # -- plain joysticks (no SDL mapping) -------------------------------------------------------
    def _joystick(self, e):
        dev_id = getattr(e, "instance_id", getattr(e, "joy", 0))
        dev = self._dev(dev_id)
        if dev is not None and dev.kind == "controller":
            return []                       # already handled via GameController events
        from controllers.mappings import GENERIC_PROFILE, JoystickProfile
        profile = dev.profile if dev else JoystickProfile(GENERIC_PROFILE)
        t = e.type
        if t in (pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP):
            down = t == pygame.JOYBUTTONDOWN
            if self.capture is not None and down:
                self.capture({"kind": "raw", "input": ["button", e.button], "device": dev_id})
                return []
            name = profile.by_button.get(e.button)
            return self._emit(dev_id, name, down) if name else []
        if t == pygame.JOYHATMOTION:
            return self._hat(dev_id, profile, e)
        if t == pygame.JOYAXISMOTION:
            return self._joy_axis(dev_id, profile, e)
        return []

    def _hat(self, dev_id, profile, e):
        prev = self._hat_state.get((dev_id, e.hat), (0, 0))
        self._hat_state[(dev_id, e.hat)] = tuple(e.value)
        out = []
        for name, vec in HAT_DIRS.items():
            was = (vec[0] and prev[0] == vec[0]) or (vec[1] and prev[1] == vec[1])
            now = (vec[0] and e.value[0] == vec[0]) or (vec[1] and e.value[1] == vec[1])
            if was == now:
                continue
            if self.capture is not None:
                if now:
                    self.capture({"kind": "raw", "input": ["hat", e.hat, name], "device": dev_id})
                continue
            logical = profile.by_hat.get((e.hat, name))
            if logical:
                out += self._emit(dev_id, logical, bool(now))
        return out

    def _joy_axis(self, dev_id, profile, e):
        v = float(e.value)
        sx, sy = profile.stick
        if self.capture is not None:
            if abs(v) > 0.75:
                self.capture({"kind": "raw", "input": ["axis", e.axis, 1 if v > 0 else -1],
                              "device": dev_id})
            return []
        out = []
        if e.axis == sx:
            self.axes[(dev_id, "x")] = v
            out += self._update_stick(dev_id)
        elif e.axis == sy:
            self.axes[(dev_id, "y")] = v
            out += self._update_stick(dev_id)
        for sign in (1, -1):
            logical = profile.by_axis.get((e.axis, sign))
            if logical:
                out += self._digital_axis(dev_id, logical, v * sign)
        return out

    # -- repeats -----------------------------------------------------------------------------------
    def update(self):
        """Auto-repeat for held directions. Call once per frame."""
        if self.capture is not None or not self.held:
            return []
        now = self.clock()
        out = []
        for token, item in list(self.held.items()):
            action, nxt, logical, source = item
            if now >= nxt:
                out.append(Press(action, logical, source, token[0]))
                item[1] = now + REPEAT_INTERVAL
        return out

    def release_all(self):
        self.held.clear()
        self.stick_dir.clear()

    # -- feedback ------------------------------------------------------------------------------------
    def vibrate(self, strength=0.35, ms=60):
        if self.settings.get("vibration"):
            self.registry.rumble_all(strength, ms)
