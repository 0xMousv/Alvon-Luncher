"""Pure logic for stick calibration and the manual mapping wizard."""
from controllers.mappings import WIZARD_STEPS


class StickCalibrator:
    """Average the stick position while it rests -> centre offsets."""

    def __init__(self, duration=1.5, max_offset=0.35):
        self.duration, self.max_offset = duration, max_offset
        self.reset()

    def reset(self):
        self.t = 0.0
        self.n = 0
        self.sx = self.sy = 0.0
        self.running = False
        self.done = False
        self.ok = False
        self.offset = (0.0, 0.0)

    def begin(self):
        self.reset()
        self.running = True

    def feed(self, x, y, dt):
        if not self.running:
            return
        self.sx += x
        self.sy += y
        self.n += 1
        self.t += dt
        if self.t >= self.duration:
            self.running, self.done = False, True
            ox, oy = self.sx / self.n, self.sy / self.n
            self.ok = abs(ox) <= self.max_offset and abs(oy) <= self.max_offset
            self.offset = (round(ox, 4), round(oy, 4)) if self.ok else (0.0, 0.0)

    @property
    def progress(self):
        return min(1.0, self.t / self.duration)


class MappingWizard:
    """Walks WIZARD_STEPS, accepting one raw input per step."""

    def __init__(self, name=""):
        self.name = name
        self.i = 0
        self.inputs = {}
        self.stick = [0, 1]
        self.used = set()
        self.message = ""

    @property
    def done(self):
        return self.i >= len(WIZARD_STEPS)

    @property
    def current(self):
        return None if self.done else WIZARD_STEPS[self.i]

    def feed(self, raw):
        """raw = ["button", n] | ["hat", idx, dir] | ["axis", idx, sign]. -> accepted?"""
        if self.done:
            return False
        key = tuple(raw)
        logical = self.current[0]
        if logical in ("@stickx", "@sticky"):
            if raw[0] != "axis":
                self.message = "Move the stick, not a button"
                return False
            self.stick[0 if logical == "@stickx" else 1] = raw[1]
        else:
            if key in self.used:
                self.message = "That input is already used - press a different one"
                return False
            self.inputs[logical] = list(raw)
            self.used.add(key)
        self.message = ""
        self.i += 1
        return True

    def skip(self):
        if not self.done:
            self.i += 1

    def result(self):
        return {"name": self.name, "inputs": self.inputs, "stick": self.stick}
