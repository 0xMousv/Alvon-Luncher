"""Controller-friendly PIN keypad (exit gate and PIN change)."""
import math
import time

import pygame

from core.exit_manager import MAX_LEN, MIN_LEN, valid_pin
from interface import theme as T
from interface.widgets import Screen, _shade

KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "DEL", "0", "OK"]


class PinScreen(Screen):
    """purposes:
         exit    - verify PIN, then call app.exit_to_desktop()
         change  - verify current PIN, enter new PIN twice, store it
    """

    def __init__(self, app, purpose="exit", on_success=None):
        super().__init__(app)
        self.purpose = purpose
        self.on_success = on_success
        self.stage = "verify"            # verify -> new -> confirm
        self.buf = ""
        self.new_pin = ""
        self.sel = 4                     # start on "5" (centre of pad)
        self.msg = ""
        self.msg_col = T.MUTED
        self.shake = 0.0
        self.overlay = True

    # -- text for each stage ---------------------------------------------------------------
    @property
    def title(self):
        return {"verify": "Enter PIN" if self.purpose == "exit" else "Enter current PIN",
                "new": "Choose a new PIN", "confirm": "Repeat the new PIN"}[self.stage]

    @property
    def subtitle(self):
        if self.purpose == "exit":
            return "Console Mode exit"
        return "%d-%d digits" % (MIN_LEN, MAX_LEN)

    # -- input ----------------------------------------------------------------------------------
    def on_key(self, event):
        if pygame.K_0 <= event.key <= pygame.K_9 or pygame.K_KP0 <= event.key <= pygame.K_KP9:
            self._digit(event.unicode if event.unicode.isdigit() else str(event.key - pygame.K_KP0))
            return True
        if event.key == pygame.K_BACKSPACE:
            self.buf = self.buf[:-1]
            return True
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._submit()
            return True
        return False

    def _digit(self, d):
        if len(self.buf) < MAX_LEN:
            self.buf += d

    def handle(self, press):
        a = press.action
        if a == "left":
            self.sel = self.sel - 1 if self.sel % 3 else self.sel + 2
        elif a == "right":
            self.sel = self.sel + 1 if self.sel % 3 != 2 else self.sel - 2
        elif a == "up":
            self.sel = (self.sel - 3) % 12
        elif a == "down":
            self.sel = (self.sel + 3) % 12
        elif a == "confirm":
            key = KEYS[self.sel]
            if key == "DEL":
                self.buf = self.buf[:-1]
            elif key == "OK":
                self._submit()
            else:
                self._digit(key)
                self.app.input.vibrate(0.1, 20)
        elif a == "back":
            if self.buf:
                self.buf = self.buf[:-1]
            else:
                self.app.pop()
        elif a == "x":
            self.buf = self.buf[:-1]
        elif a == "start":
            self._submit()

    def _fail(self, msg):
        self.msg, self.msg_col = msg, T.BAD
        self.buf = ""
        self.shake = 0.5
        self.app.input.vibrate(0.6, 160)

    def _submit(self):
        em = self.app.exit_manager
        if self.stage == "verify":
            if not self.buf:
                return
            ok, msg = em.verify(self.buf)
            if not ok:
                return self._fail(msg)
            if self.purpose == "exit":
                self.app.pop()
                return self.app.exit_to_desktop()
            self.stage, self.buf, self.msg = "new", "", ""
        elif self.stage == "new":
            if not valid_pin(self.buf):
                return self._fail("PIN must be %d-%d digits" % (MIN_LEN, MAX_LEN))
            self.new_pin, self.buf, self.stage, self.msg = self.buf, "", "confirm", ""
        else:
            if self.buf != self.new_pin:
                self.stage, self.new_pin = "new", ""
                return self._fail("PINs did not match - start again")
            em.set_pin(self.new_pin)
            self.app.pop()
            self.app.toast("PIN changed", "good")
            if self.on_success:
                self.on_success()

    def hints(self):
        return [("confirm", "Press key"), ("back", "Delete / Cancel"), ("start", "Confirm")]

    def update(self, dt):
        if self.shake > 0:
            self.shake = max(0.0, self.shake - dt)
        em = self.app.exit_manager
        if em.lock_remaining() > 0 and self.stage == "verify":
            self.msg, self.msg_col = "Locked - try again in %ds" % (int(em.lock_remaining()) + 1), T.WARN

    def animating(self):
        return self.shake > 0 or self.app.exit_manager.lock_remaining() > 0

    # -- drawing ------------------------------------------------------------------------------------
    def draw(self, surf):
        ui = self.app.ui
        w, h = surf.get_size()
        surf.blit(ui.static(("shade", w, h), lambda: _shade(w, h)), (0, 0))
        pw, ph = ui.px(460), ui.px(590)
        ox = int(math.sin(self.shake * 50) * ui.px(10) * (self.shake / 0.5)) if self.shake else 0
        panel = pygame.Rect((w - pw) // 2 + ox, (h - ph) // 2 - ui.px(10), pw, ph)
        T.rrect(surf, T.PANEL, panel, ui.px(24))
        T.rrect(surf, T.BAD if self.shake else T.ACCENT, panel, ui.px(24), 2)
        ui.draw_text(surf, self.title, (panel.centerx, panel.y + ui.px(44)), 26, T.TEXT, True, "center")
        ui.draw_text(surf, self.subtitle, (panel.centerx, panel.y + ui.px(76)), 14, T.MUTED, False, "center")
        # hidden digits
        slots = max(MIN_LEN, len(self.buf))
        gap = ui.px(34)
        x0 = panel.centerx - (slots - 1) * gap // 2
        for i in range(slots):
            c = (x0 + i * gap, panel.y + ui.px(130))
            if i < len(self.buf):
                pygame.draw.circle(surf, T.ACCENT, c, ui.px(10))
            else:
                pygame.draw.circle(surf, T.PANEL_LINE, c, ui.px(10), 2)
        ui.draw_text(surf, self.msg, (panel.centerx, panel.y + ui.px(172)), 15, self.msg_col, False, "center",
                     max_w=pw - 40)
        if self.purpose == "exit" and self.app.exit_manager.is_default:
            ui.draw_text(surf, "Default PIN is in use - change it in Settings", (panel.centerx, panel.bottom - ui.px(28)),
                         12, T.WARN, False, "center", max_w=pw - 30)
        kw, kh = ui.px(112), ui.px(70)
        gx = panel.centerx - (3 * kw + 2 * ui.px(10)) // 2
        gy = panel.y + ui.px(204)
        for i, k in enumerate(KEYS):
            r = pygame.Rect(gx + (i % 3) * (kw + ui.px(10)), gy + (i // 3) * (kh + ui.px(10)), kw, kh)
            sel = i == self.sel
            T.rrect(surf, T.ACCENT if sel else T.PANEL_HI, r, ui.px(16))
            label = {"DEL": "DEL", "OK": "OK"}.get(k, k)
            col = (8, 12, 22) if sel else (T.GOOD if k == "OK" else T.TEXT)
            ui.draw_text(surf, label, r.center, 28 if k.isdigit() else 18, col, True, "center")
