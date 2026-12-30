"""Find installed games: Steam, Epic, registry, standard game folders and shortcuts."""
import json
import os
import re
import winreg
from pathlib import Path

SKIP_EXE = re.compile(r"unins|setup|redist|crash|dxsetup|dotnet|prereq|easyanticheat|battleye|cefprocess|"
                      r"helper|updater|gjagent|vconsole|studiomdl|^(vbsp|vrad|vvis|hlmv|hammer|7za?|oalinst)\.exe|touchup|cleanup|activation|report", re.I)
SKIP_NAME = re.compile(r"redist|anti-?cheat|unreal engine|^resources$|visual c\+\+|directx|driver|runtime|\.net |browser|chrome|firefox|"
                       r"microsoft edge|steamworks|proton|\bsdk\b|dedicated server|wallpaper engine|"
                       r"^(steam|steamvr|epic games( launcher)?|ubisoft connect|ea app|ea desktop|origin|"
                       r"gog galaxy|battle\.net|riot client|rockstar games launcher)$", re.I)
PUBLISHERS = re.compile(r"ubisoft|electronic arts|gog\.com|riot games|rockstar games|blizzard|bethesda|"
                        r"square enix|capcom|bandai|sega|cd projekt", re.I)
GAME_PATH = re.compile(r"\\(games|xboxgames|epic games|ea games|origin games|gog games|riot games|"
                       r"steamapps\\common|ubisoft game launcher\\games)\\", re.I)
FOLDERS = ["Games", "XboxGames", "Epic Games", "GOG Games", "Riot Games", r"Program Files\Epic Games",
           r"Program Files\EA Games", r"Program Files (x86)\Origin Games", r"Program Files (x86)\GOG Galaxy\Games",
           r"Program Files (x86)\Ubisoft\Ubisoft Game Launcher\games"]


def is_game_folder(folder):
    f = Path(folder)
    return bool(GAME_PATH.search(str(f) + "\\")) or (f / "UnityPlayer.dll").exists() \
        or (f / "Engine" / "Binaries").is_dir()


# games whose executable name cannot be guessed from the title
KNOWN = {"730": r"game\bin\win64\cs2.exe", "4000": "gmod.exe",
         "War Thunder Launcher 1.0.3.557": r"win64\aces.exe"}


def pick_exe(folder, title):
    """Shipping build first, then a name matching the title, then the largest exe."""
    exes = []
    for current, dirs, files in os.walk(folder):
        if len(Path(current).relative_to(folder).parts) >= 5:
            dirs.clear()
        dirs[:] = [d for d in dirs if d.lower() not in ("mods", "_commonredist")]
        exes += [Path(current, f) for f in files if f.lower().endswith(".exe") and not SKIP_EXE.search(f)]
    if not exes:
        return None
    clean = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())

    def score(p):
        name = clean(p.stem)
        return (p.stem.lower().endswith("-shipping"), "launcher" not in name, name == clean(title),
                "trial" not in name,
                len(name) > 3 and (name in clean(title) or clean(title) in name), -len(p.relative_to(folder).parts), p.stat().st_size)
    return str(max(exes, key=score))


def steam(drives):
    roots = {Path(d, "SteamLibrary") for d in drives}
    steam_dir = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam_dir = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        roots.add(steam_dir)
        vdf = (steam_dir / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "ignore")
        roots |= {Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)}
    except OSError:
        pass
    for root in roots:
        for manifest in (root / "steamapps").glob("appmanifest_*.acf"):
            data = dict(re.findall(r'"(appid|name|installdir)"\s+"([^"]*)"',
                                   manifest.read_text("utf-8", "ignore")))
            if len(data) < 3 or data["appid"] == "228980":
                continue
            cached = ""
            if steam_dir:
                art = steam_dir / "appcache" / "librarycache" / data["appid"]
                cached = str(next(art.rglob("library_600x900*.jpg"), ""))
            yield data["name"], root / "steamapps" / "common" / data["installdir"], None, "Steam", data["appid"], cached


def epic(drives):
    manifests = Path(os.environ.get("ProgramData", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")
    for item in manifests.glob("*.item"):
        try:
            d = json.loads(item.read_text("utf-8-sig"))
            if "games" in d.get("AppCategories", ["games"]):
                folder = Path(d["InstallLocation"])
                yield d["DisplayName"], folder, None, "Epic", "", ""
        except (OSError, ValueError, KeyError):
            continue


def registry(drives):
    path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    hives = [(winreg.HKEY_LOCAL_MACHINE, path),
             (winreg.HKEY_LOCAL_MACHINE, path.replace("SOFTWARE", r"SOFTWARE\WOW6432Node")),
             (winreg.HKEY_CURRENT_USER, path)]
    for hive, sub in hives:
        try:
            parent = winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        except OSError:
            continue
        with parent:
            for i in range(winreg.QueryInfoKey(parent)[0]):
                values = {}
                try:
                    with winreg.OpenKey(parent, winreg.EnumKey(parent, i)) as key:
                        for n in range(winreg.QueryInfoKey(key)[1]):
                            name, value, _ = winreg.EnumValue(key, n)
                            values[name] = value
                except OSError:
                    continue
                title = str(values.get("DisplayName", ""))
                folder = str(values.get("InstallLocation", "")).strip('" ')
                if not title or len(folder) < 4 or SKIP_NAME.search(title) or not os.path.isdir(folder):
                    continue
                if PUBLISHERS.search(str(values.get("Publisher", ""))) or is_game_folder(folder):
                    yield title, Path(folder), None, "Installed", "", ""


def folders(drives):
    for drive in drives:
        for name in FOLDERS:
            root = Path(drive, name)
            try:
                children = [c for c in root.iterdir() if c.is_dir()] if root.is_dir() else []
            except OSError:
                continue
            for child in children:
                if next(child.glob("*.uproject"), None) or next(child.glob("*/*.uproject"), None):  # a development project, not an install
                    continue
                content = child / "Content"
                yield child.name, content if name == "XboxGames" and content.is_dir() else child, None, \
                    "Xbox" if name == "XboxGames" else "Folder", "", ""


def shortcuts(drives):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        places = [Path(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"), Path.home() / "Desktop",
                  Path(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
                  Path(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs")]
        for place in places:
            for link in place.rglob("*.lnk"):
                try:
                    target = Path(shell.CreateShortcut(str(link)).TargetPath)
                except pythoncom.com_error:
                    continue
                if target.suffix.lower() == ".exe" and target.is_file() and not SKIP_EXE.search(target.name) \
                        and is_game_folder(target.parent):
                    yield link.stem, target.parent, str(target), "Shortcut", "", ""
    finally:
        shell = None  # release COM before uninitializing
        pythoncom.CoUninitialize()


def detect():
    """Returns (games, warnings). Earlier sources win when two point at the same install."""
    drives = [d for d in [d for d in (c + ":\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ") if os.path.exists(d)] if os.path.isdir(d)]
    games, claimed, warnings = [], [], []
    for source in (steam, epic, registry, folders, shortcuts):
        try:
            for title, folder, exe, label, appid, cover in source(drives):
                path = os.path.normcase(os.path.normpath(folder)) + os.sep
                if SKIP_NAME.search(title) or any(path.startswith(c) or c.startswith(path) for c in claimed):
                    continue
                known = Path(folder, KNOWN.get(appid or title, ""))
                if (appid or title) in KNOWN and known.is_file():
                    exe = str(known)
                try:
                    exe = exe or pick_exe(folder, title)
                except OSError:
                    continue
                if exe:
                    claimed.append(path)
                    title = re.sub(r" Launcher [\d.]+$", "", title)
                    games.append({"title": title, "exe": os.path.normpath(exe), "source": label,
                                  "appid": appid, "cover": cover})
        except Exception as e:  # one broken source must not stop the others
            warnings.append(f"{source.__name__}: {e}")
    return games, warnings
