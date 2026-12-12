"""Windows integration. Written against documented Win32/winreg APIs;
the pure-Python parts are unit-tested with a fake winreg, the Win32 window
calls (focus_window) require verification on real hardware."""
import os
import subprocess

from .base import Platform, _FileLock

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "ALUNCHER"


class WindowsPlatform(Platform):
    name = "windows"

    def __init__(self, winreg_module=None):
        self._winreg = winreg_module

    @property
    def winreg(self):
        if self._winreg is None:
            import winreg
            self._winreg = winreg
        return self._winreg

    # -- startup: HKCU Run key (per-user, reversible, no admin needed) -------
    def startup_enabled(self):
        try:
            with self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                self.winreg.QueryValueEx(key, RUN_VALUE)
                return True
        except OSError:
            return False

    def enable_startup(self, command):
        with self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                 self.winreg.KEY_SET_VALUE) as key:
            self.winreg.SetValueEx(key, RUN_VALUE, 0, self.winreg.REG_SZ, command)

    def disable_startup(self):
        try:
            with self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                     self.winreg.KEY_SET_VALUE) as key:
                self.winreg.DeleteValue(key, RUN_VALUE)
        except OSError:
            pass

    # -- launching -----------------------------------------------------------
    def open_uri(self, uri):
        os.startfile(uri)  # noqa: S606 (steam:// and other registered schemes)

    open_path = open_uri

    def build_command(self, path, args):
        if isinstance(args, list):
            args = subprocess.list2cmdline(args)
        line = subprocess.list2cmdline([path])
        return line + (" " + args if args else "")

    def spawn(self, path, args, cwd):
        return subprocess.Popen(self.build_command(path, args), cwd=cwd or None)

    # -- window --------------------------------------------------------------
    def focus_window(self, hwnd):
        """Restore + foreground our window. Windows blocks SetForegroundWindow
        from background processes, so a synthetic ALT key press is used as the
        well-known workaround."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            SW_RESTORE, KEYEVENTF_KEYUP, VK_MENU = 9, 2, 0x12
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
        except Exception:
            pass

    # -- system --------------------------------------------------------------
    def memory_info(self):
        try:
            import ctypes

            class MEMSTATUS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMSTATUS()
            st.dwLength = ctypes.sizeof(MEMSTATUS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullTotalPhys), int(st.dwMemoryLoad)
        except Exception:
            return None

    def list_drives(self):
        try:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            return ["%s:\\" % chr(65 + i) for i in range(26) if mask >> i & 1]
        except Exception:
            return [d + ":\\" for d in "CDEFGH" if os.path.exists(d + ":\\")]

    def single_instance(self, lock_dir):
        try:
            import ctypes
            handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ALUNCHER_SINGLE")
            if ctypes.windll.kernel32.GetLastError() == 183:   # ERROR_ALREADY_EXISTS
                return None
            return handle
        except Exception:
            return _FileLock(os.path.join(lock_dir, "aluncher.lock")).acquire()
