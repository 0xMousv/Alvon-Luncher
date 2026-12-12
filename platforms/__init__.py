import os


def get_platform():
    if os.name == "nt":
        from .windows import WindowsPlatform
        return WindowsPlatform()
    from .linux import LinuxPlatform
    return LinuxPlatform()
