"""Logical buttons, actions, default bindings and manual device profiles."""
import pygame

ACTIONS = ["up", "down", "left", "right", "confirm", "back", "start", "select",
           "x", "y", "page_prev", "page_next"]
ACTION_LABELS = {"up": "Up", "down": "Down", "left": "Left", "right": "Right",
                 "confirm": "Confirm", "back": "Back", "start": "Menu", "select": "Sort / Secondary",
                 "x": "Action X", "y": "Options (Y)", "page_prev": "Previous page",
                 "page_next": "Next page"}
NAV = ("up", "down", "left", "right")

LOGICAL = ["a", "b", "x", "y", "back", "guide", "start", "leftstick", "rightstick",
           "leftshoulder", "rightshoulder", "dpup", "dpdown", "dpleft", "dpright",
           "lefttrigger", "righttrigger"]

DEFAULT_BINDINGS = {
    "up": ["dpup"], "down": ["dpdown"], "left": ["dpleft"], "right": ["dpright"],
    "confirm": ["a"], "back": ["b"], "start": ["start"], "select": ["back"],
    "x": ["x"], "y": ["y"],
    "page_prev": ["leftshoulder", "lefttrigger"], "page_next": ["rightshoulder", "righttrigger"],
}


def _sdl_button_names():
    pairs = [("A", "a"), ("B", "b"), ("X", "x"), ("Y", "y"), ("BACK", "back"), ("GUIDE", "guide"),
             ("START", "start"), ("LEFTSTICK", "leftstick"), ("RIGHTSTICK", "rightstick"),
             ("LEFTSHOULDER", "leftshoulder"), ("RIGHTSHOULDER", "rightshoulder"),
             ("DPAD_UP", "dpup"), ("DPAD_DOWN", "dpdown"), ("DPAD_LEFT", "dpleft"),
             ("DPAD_RIGHT", "dpright")]
    out = {}
    for suffix, name in pairs:
        const = getattr(pygame, "CONTROLLER_BUTTON_" + suffix, None)
        if const is not None:
            out[const] = name
    return out


SDL_BUTTON_NAMES = _sdl_button_names()


def effective_bindings(settings):
    """Defaults + user overrides. A logical button can drive only ONE action:
    user overrides win, and are removed from every other action."""
    b = {k: list(v) for k, v in DEFAULT_BINDINGS.items()}
    if settings.get("confirm_button") == "east":          # Nintendo-style layout
        b["confirm"], b["back"] = ["b"], ["a"]
    overrides = settings.get("bindings")
    for action, buttons in overrides.items():
        if action in b and isinstance(buttons, list):
            clean = [x for x in buttons if x in LOGICAL]
            if clean:
                for other in b:
                    if other != action:
                        b[other] = [x for x in b[other] if x not in clean]
                b[action] = clean
    return b


def reverse_bindings(bindings):
    rev = {}
    for action, buttons in bindings.items():
        for btn in buttons:
            rev.setdefault(btn, []).append(action)
    return rev


# ---- non-SDL joysticks -------------------------------------------------------------
GENERIC_PROFILE = {
    "inputs": {"a": ["button", 0], "b": ["button", 1], "x": ["button", 2], "y": ["button", 3],
               "leftshoulder": ["button", 4], "rightshoulder": ["button", 5],
               "back": ["button", 6], "start": ["button", 7],
               "leftstick": ["button", 8], "rightstick": ["button", 9],
               "dpup": ["hat", 0, "up"], "dpdown": ["hat", 0, "down"],
               "dpleft": ["hat", 0, "left"], "dpright": ["hat", 0, "right"]},
    "stick": [0, 1],
}

# order used by the manual mapping wizard
WIZARD_STEPS = [("a", "Press the BOTTOM face button (A / Cross)"),
                ("b", "Press the RIGHT face button (B / Circle)"),
                ("x", "Press the LEFT face button (X / Square)"),
                ("y", "Press the TOP face button (Y / Triangle)"),
                ("leftshoulder", "Press the LEFT shoulder button (LB / L1)"),
                ("rightshoulder", "Press the RIGHT shoulder button (RB / R1)"),
                ("back", "Press BACK / SELECT"),
                ("start", "Press START"),
                ("dpup", "Press D-PAD UP"),
                ("dpdown", "Press D-PAD DOWN"),
                ("dpleft", "Press D-PAD LEFT"),
                ("dpright", "Press D-PAD RIGHT"),
                ("@stickx", "Push the LEFT STICK fully to the RIGHT"),
                ("@sticky", "Push the LEFT STICK fully DOWN")]


class JoystickProfile:
    """Raw joystick input -> logical button lookup tables."""

    def __init__(self, data):
        self.data = data
        self.by_button, self.by_hat, self.by_axis = {}, {}, {}
        for logical, spec in data.get("inputs", {}).items():
            try:
                if spec[0] == "button":
                    self.by_button[int(spec[1])] = logical
                elif spec[0] == "hat":
                    self.by_hat[(int(spec[1]), spec[2])] = logical
                elif spec[0] == "axis":
                    self.by_axis[(int(spec[1]), int(spec[2]))] = logical
            except (IndexError, ValueError, TypeError):
                continue
        stick = data.get("stick") or [0, 1]
        self.stick = (int(stick[0]), int(stick[1]))
