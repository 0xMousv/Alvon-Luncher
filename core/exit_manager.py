"""PIN-gated exit. The PIN is an application-level gate, not an OS boundary."""
import hashlib
import hmac
import os
import time

DEFAULT_PIN = "1234"
MIN_LEN, MAX_LEN = 4, 8
ITERATIONS = 50_000          # modest on purpose: must stay fast on old CPUs
MAX_FAILURES_BEFORE_LOCK = 5


def _hash(pin, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)


def valid_pin(pin):
    return isinstance(pin, str) and pin.isdigit() and MIN_LEN <= len(pin) <= MAX_LEN


class ExitManager:
    def __init__(self, settings, wall_clock=time.time):
        self.settings = settings
        self.now = wall_clock
        if not self.settings.get("pin"):
            self._store(DEFAULT_PIN, is_default=True)

    # -- storage -----------------------------------------------------------
    def _store(self, pin, is_default=False):
        salt = os.urandom(16)
        record = {"salt": salt.hex(), "iterations": ITERATIONS,
                  "hash": _hash(pin, salt, ITERATIONS).hex()}
        self.settings.set("pin", record, save=False)
        self.settings.set("pin_is_default", is_default, save=False)
        self.settings.set("pin_failures", 0, save=False)
        self.settings.set("pin_lock_until", 0.0, save=False)
        self.settings.save()

    def migrate_plain_pin(self, plain):
        """v0.1 kept the PIN as plain text in config.json."""
        if valid_pin(str(plain)):
            self._store(str(plain), is_default=(str(plain) == DEFAULT_PIN))

    # -- public API --------------------------------------------------------
    @property
    def is_default(self):
        return self.settings.get("pin_is_default")

    def lock_remaining(self):
        return max(0.0, self.settings.get("pin_lock_until") - self.now())

    def verify(self, pin):
        """Returns (ok, message). Applies escalating lockout on repeated failure."""
        remaining = self.lock_remaining()
        if remaining > 0:
            return False, "Locked. Try again in %ds" % (int(remaining) + 1)
        rec = self.settings.get("pin")
        try:
            expected = bytes.fromhex(rec["hash"])
            got = _hash(pin, bytes.fromhex(rec["salt"]), int(rec["iterations"]))
        except (KeyError, ValueError, TypeError):
            self._store(DEFAULT_PIN, is_default=True)   # damaged record: reset
            return False, "PIN reset to default"
        if hmac.compare_digest(expected, got):
            self.settings.set("pin_failures", 0)
            return True, "OK"
        fails = self.settings.get("pin_failures") + 1
        self.settings.set("pin_failures", fails, save=False)
        if fails >= MAX_FAILURES_BEFORE_LOCK:
            wait = min(300, 15 * 2 ** (fails - MAX_FAILURES_BEFORE_LOCK))
            self.settings.set("pin_lock_until", self.now() + wait, save=False)
            self.settings.save()
            return False, "Too many attempts. Locked for %ds" % wait
        self.settings.save()
        return False, "Incorrect PIN (%d left)" % (MAX_FAILURES_BEFORE_LOCK - fails)

    def set_pin(self, new_pin):
        if not valid_pin(new_pin):
            raise ValueError("PIN must be %d-%d digits" % (MIN_LEN, MAX_LEN))
        self._store(new_pin, is_default=(new_pin == DEFAULT_PIN))
