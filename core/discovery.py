"""Automatic game discovery: Steam, Epic (manifests), and plain folders."""
import glob
import json
import os
import re

JUNK_EXE = re.compile(
    r"(unins|uninstall|setup|install|redist|vcredist|vc_redist|dxsetup|dotnet|crash|"
    r"report|updater|update|launcherhelper|helper|cefsharp|webhelper|ue4prereq|prereq|"
    r"notification|bootstrap|config|settings|benchmark)", re.I)
JUNK_DIRS = {"_commonredist", "redist", "redistributables", "directx", "__installer",
             "installer", "support", "crashreport", "crashpad", "engine", "prerequisites",
             "vcredist", "dotnet", "_redist"}
SKIP_STEAM = ("Steam Linux Runtime", "Proton", "Steamworks Common", "Steam Controller Configs")


# ---- Steam ------------------------------------------------------------------
def parse_vdf(text):
    """Minimal Valve KeyValues parser -> nested dict."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    pos = 0

    def parse_block():
        nonlocal pos
        out = {}
        while pos < len(tokens):
            s, brace = tokens[pos]
            pos += 1
            if brace == "}":
                return out
            key = s
            if pos >= len(tokens):
                break
            s2, brace2 = tokens[pos]
            pos += 1
            if brace2 == "{":
                out[key] = parse_block()
            else:
                out[key] = s2.replace("\\\\", "\\")
        return out
    return parse_block()


def steam_root(winreg_module=None):
    candidates = []
    if os.name == "nt":
        try:
            wr = winreg_module or __import__("winreg")
            with wr.OpenKey(wr.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                candidates.append(wr.QueryValueEx(k, "SteamPath")[0])
        except OSError:
            pass
        for env in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
            if os.environ.get(env):
                candidates.append(os.path.join(os.environ[env], "Steam"))
    else:
        home = os.path.expanduser("~")
        candidates += [home + "/.steam/steam", home + "/.local/share/Steam",
                       home + "/.var/app/com.valvesoftware.Steam/.local/share/Steam"]
    for c in candidates:
        if c and os.path.isdir(os.path.join(c, "steamapps")):
            return os.path.normpath(c)
    return None


def steam_cover(root, appid):
    base = os.path.join(root, "appcache", "librarycache")
    for pattern in (os.path.join(base, "%s_library_600x900.jpg" % appid),
                    os.path.join(base, str(appid), "library_600x900.jpg"),
                    os.path.join(base, str(appid), "*", "library_600x900.jpg"),
                    os.path.join(base, "%s_header.jpg" % appid),
                    os.path.join(base, str(appid), "header.jpg")):
        hits = glob.glob(pattern)
        if hits:
            return hits[0]
    return ""


def scan_steam(root=None):
    root = root or steam_root()
    if not root:
        return []
    libs = [root]
    vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
    try:
        with open(vdf, encoding="utf-8", errors="replace") as f:
            data = parse_vdf(f.read()).get("libraryfolders", {})
        for entry in data.values():
            if isinstance(entry, dict) and entry.get("path"):
                libs.append(entry["path"])
            elif isinstance(entry, str):
                libs.append(entry)
    except OSError:
        pass
    seen, games = set(), []
    for lib in libs:
        apps = os.path.join(lib, "steamapps")
        for manifest in sorted(glob.glob(os.path.join(apps, "appmanifest_*.acf"))):
            try:
                with open(manifest, encoding="utf-8", errors="replace") as f:
                    st = parse_vdf(f.read()).get("AppState", {})
            except OSError:
                continue
            appid, name, inst = st.get("appid"), st.get("name"), st.get("installdir")
            if not (appid and name) or appid in seen or name.startswith(SKIP_STEAM):
                continue
            seen.add(appid)
            games.append({
                "name": name, "kind": "uri", "path": "steam://rungameid/%s" % appid,
                "platform": "Steam", "install_dir": os.path.join(apps, "common", inst or ""),
                "cover": steam_cover(root, appid), "meta": {"appid": appid}})
    return games


# ---- Epic -------------------------------------------------------------------
def scan_epic(manifest_dir=None):
    manifest_dir = manifest_dir or os.path.join(
        os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")
    games = []
    for item in sorted(glob.glob(os.path.join(manifest_dir, "*.item"))):
        try:
            with open(item, encoding="utf-8") as f:
                m = json.load(f)
            exe = os.path.join(m["InstallLocation"], m["LaunchExecutable"])
            if m.get("DisplayName") and os.path.isfile(exe):
                games.append({"name": m["DisplayName"], "path": exe, "kind": "exe",
                              "platform": "Epic", "install_dir": m["InstallLocation"],
                              "args": m.get("LaunchCommand", ""), "meta": {"app": m.get("AppName", "")}})
        except (OSError, ValueError, KeyError):
            continue
    return games


# ---- plain folders ----------------------------------------------------------
def _exes(folder, max_depth=3):
    found = []
    base_depth = folder.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, files in os.walk(folder):
        if dirpath.count(os.sep) - base_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d.lower() not in JUNK_DIRS]
        for fn in files:
            if fn.lower().endswith(".exe") and not JUNK_EXE.search(fn):
                full = os.path.join(dirpath, fn)
                try:
                    found.append((os.path.getsize(full), full))
                except OSError:
                    pass
    return found


def scan_folder(root):
    """Each sub-folder of `root` is treated as one game; best exe = the largest
    one that is not an installer/helper. If root itself holds an exe, it is one game."""
    games = []
    if not os.path.isdir(root):
        return games
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return games
    for entry in entries:
        sub = os.path.join(root, entry)
        if os.path.isdir(sub) and entry.lower() not in JUNK_DIRS:
            exes = _exes(sub)
            if exes:
                best = max(exes)[1]
                games.append({"name": entry, "path": best, "kind": "exe", "platform": "PC",
                              "install_dir": sub})
    if not games:
        exes = _exes(root, max_depth=1)
        if exes:
            best = max(exes)[1]
            games.append({"name": os.path.basename(root.rstrip(os.sep)) or "Game", "path": best,
                          "kind": "exe", "platform": "PC", "install_dir": root})
    return games
