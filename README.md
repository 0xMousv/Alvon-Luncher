# A LUNCHER v0.2 - turn your PC into a gaming console

Python + pygame-ce. Fullscreen, controller-first launcher for Windows (Linux platform module included).

## Run
1. Install Python 3.9+ (tick "Add to PATH"), then run `install_requirements.bat`.
2. `run.bat` (add `--windowed` while testing).

## Using it
- D-pad / left stick: move   A: play   Y: game options   X: add game   VIEW: sort   MENU: system menu
- Keyboard works too: arrows/WASD, Enter, Esc, Tab (menu), X, Y, F2, Q/E.
- MENU -> Scan for games (Steam, Epic, your own folders), Add game (controller-driven file browser + on-screen keyboard), Settings, Exit.
- **Exit PIN**: MENU -> Exit to desktop. Default PIN **1234** - change it in Settings. Stored hashed (PBKDF2); 5 wrong tries = escalating lockout.
- **Console Mode**: Settings -> Console Mode adds a per-user startup entry (HKCU Run key). It does NOT replace the Windows shell.
- Game closes -> launcher returns automatically; play time is tracked.

## Recovery (important)
- `disable_startup.bat` or `python main.py --disable-startup` removes the startup entry.
- `python main.py --reset-pin` -> PIN 1234.  `--reset-controls` -> default buttons.  `--windowed` -> normal window.
- Alt+F4 always closes the window (the PIN is an app-level gate, not OS security).
- Data lives in `database/` (games.json, settings.json, launcher.log). Corrupt files are moved aside automatically.

## Artwork (SteamGridDB)
Covers download automatically (background thread) for every game without art and are saved in `database/covers/`.
Steam games use their AppID, others are matched by name; safe-for-work static 600x900 covers only, highest score first.
Game options -> "Try a different cover" cycles through alternatives. API key: Settings -> Artwork (a key is pre-filled
in `database/settings.json`; delete it before sharing the zip). Without internet it just retries later.

## Controllers
SDL GameController + bundled SDL_GameControllerDB (thousands of pads), hot-plug, multiple pads, triggers, dead zone,
stick calibration, per-button remapping, rumble, Xbox/PlayStation/Nintendo glyphs, and a manual mapping wizard
for pads SDL does not recognise (Settings -> Map an unsupported controller).

## Tests
`python -m unittest discover -s tests -t .`  (55 headless tests: input, PIN, library, discovery, process tracking, startup, UI flows)
`python -m tests.render_check /tmp/shots` renders screenshots of every screen.

## Honest status
Verified here (Linux, headless): all logic and UI flows above. NOT verified on real Windows or real controllers:
window restore after a game (platform/windows.py focus_window), HKCU startup against the real registry (tested with a fake),
rumble, the bundled controller DB being picked up by SDL, Steam/Epic detection on a real install, exclusive-fullscreen games.
Please report anything odd with `database/launcher.log`. Arabic text is not shaped by pygame (no RTL support yet).
See LEGACY.md for Phase 7 (not started).


## Export to Windows EXE
1. Install the project dependencies with `install_requirements.bat`.
2. Run `build_exe.bat` from the project folder.
3. The one-file executable will be created at `dist\Alvon Launcher.exe`.

The export uses the bundled `assets/` directory and includes pygame-ce and psutil.
Persistent library/settings/artwork data is stored in `database/` beside the EXE when
that location is writable; otherwise it falls back to `%APPDATA%\ALUNCHER`.
Do not copy the temporary PyInstaller `_MEI...` resource folder or the `build/` folder.
