"""A LUNCHER - turn your PC into a gaming console.   Entry point + CLI."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402


def parse(argv):
    p = argparse.ArgumentParser(prog="A LUNCHER", description="Console-style game launcher")
    p.add_argument("--console", action="store_true", help="Console Mode: fullscreen, used by the startup entry")
    p.add_argument("--windowed", action="store_true", help="force windowed mode (recovery / debugging)")
    p.add_argument("--disable-startup", action="store_true", help="remove the startup entry and exit")
    p.add_argument("--enable-startup", action="store_true", help="add the startup entry and exit")
    p.add_argument("--reset-pin", action="store_true", help="reset the exit PIN to 1234 and exit")
    p.add_argument("--reset-controls", action="store_true", help="reset button bindings and exit")
    p.add_argument("--allow-multiple", action="store_true", help="skip the single-instance check")
    p.add_argument("--data-dir", help="use a custom data directory")
    p.add_argument("--version", action="store_true")
    return p.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    if args.version:
        print(config.APP_NAME, config.VERSION)
        return 0
    if args.data_dir:
        os.environ["ALUNCHER_DATA"] = os.path.abspath(args.data_dir)
    from platforms import get_platform
    platform = get_platform()
    data_dir = config.resolve_data_dir()

    if args.disable_startup:
        platform.disable_startup()
        print("Startup entry removed. A LUNCHER will no longer start automatically.")
        return 0
    if args.enable_startup:
        from interface.settings import startup_command
        platform.enable_startup(startup_command())
        print("Startup entry added.")
        return 0
    if args.reset_pin or args.reset_controls:
        s = config.Settings(data_dir).load()
        if args.reset_pin:
            from core.exit_manager import DEFAULT_PIN, ExitManager
            ExitManager(s).set_pin(DEFAULT_PIN)
            print("PIN reset to %s" % DEFAULT_PIN)
        if args.reset_controls:
            s.set("bindings", {})
            s.set("confirm_button", "south")
            print("Controls reset.")
        return 0

    lock = None if args.allow_multiple else platform.single_instance(data_dir)
    if lock is None and not args.allow_multiple:
        print("A LUNCHER is already running.")
        return 0

    from core.launcher import Launcher
    app = Launcher(platform, force_windowed=args.windowed, force_console=args.console, data_dir=data_dir)
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
