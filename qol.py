"""Colour themes, memory boost, desktop shortcuts and XInput controller polling."""
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

import psutil
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QColor

# beside the .exe when frozen, otherwise beside this file
BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
ROOT = Path(BASE_DIR)
THEMES = {"Cyber Cyan": ("#161920", "#00E5FF"), "Midnight Emerald": ("#101614", "#10B981"),
          "Synthwave Violet": ("#14121E", "#A855F7"), "Crimson Obsidian": ("#141214", "#EF4444"),
          "Solar Gold": ("#181612", "#F59E0B")}
DENSITY = {"Compact": 134, "Standard": 164, "Large": 204}  # poster width in pixels
current = "Cyber Cyan"
live = False


def mix(a, b, amount):
    x, y = QColor(a), QColor(b)
    return QColor(*(round(p + (q - p) * amount) for p, q in zip(x.getRgb()[:3], y.getRgb()[:3]))).name()


def accent():
    return QColor(THEMES[current][1])


def surface(amount=0.08):
    return QColor(mix(THEMES[current][0], "#dfe6ff", amount))


def glass(colour, alpha):
    return "rgba(%d, %d, %d, %s)" % (*QColor(colour).getRgb()[:3], alpha)


def stylesheet(name, animated=False):
    """styles.qss is written in Cyber Cyan; other themes swap its colours."""
    global current, live
    live = animated
    current = name if name in THEMES else "Cyber Cyan"
    bg, main = THEMES[current]
    text = (ROOT / "styles.qss").read_text("utf-8")
    swaps = {"#161920": bg, "#22e4ff": main, "#111318": mix(bg, "#000000", 0.28), "#0f1116": mix(bg, "#000000", 0.35),
             "#1f2430": mix(bg, "#dfe6ff", 0.06), "#252b39": mix(bg, "#dfe6ff", 0.09),
             "#2a303d": mix(bg, "#dfe6ff", 0.11), "#323a4c": mix(bg, "#dfe6ff", 0.15),
             "#394256": mix(bg, "#dfe6ff", 0.19)}
    for old, new in swaps.items():
        text = text.replace(old, new)
    if not live:
        return text
    # plain widgets must stop painting a solid fill, or they hide the animation
    text = text.replace(f"QWidget {{ background: {bg}; ", "QWidget { ")
    side, card = glass(mix(bg, "#000000", 0.28), 0.72), glass(mix(bg, "#dfe6ff", 0.06), 0.72)
    control, edge = glass(mix(bg, "#dfe6ff", 0.09), 0.82), "rgba(255, 255, 255, 0.14)"
    return text + f"""
QMainWindow, QDialog, QMenu, QComboBox QAbstractItemView, QToolTip {{ background: {bg}; }}
QScrollArea, QStackedWidget, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QWidget {{ color: #ffffff; }}
QFrame#sidebar {{ background: {side}; border-right: 1px solid {edge}; }}
QFrame#sidebar QLabel {{ background: transparent; }}
QFrame#hardware {{ background: {side}; border: 1px solid {edge}; }}
QFrame#card {{ background: {card}; border: 1px solid {edge}; }}
QFrame#card:hover {{ border-color: {main}; }}
QWidget#panel, QLabel#stats {{ background: {card}; border: 1px solid {edge}; border-radius: 18px; }}
QPushButton {{ background: {control}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {glass(mix(bg, "#000000", 0.35), 0.82)}; }}
QLabel#muted {{ color: #c8cfdd; }}
QStatusBar {{ background: {side}; }}
"""


# ---- memory and background boost ----
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"}


def trim_memory():
    """Ask Windows to page out idle working sets of processes we are allowed to open."""
    kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel.OpenProcess.restype = wintypes.HANDLE
    psapi.EmptyWorkingSet.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    for pid in psutil.pids():
        handle = kernel.OpenProcess(0x0100 | 0x1000, False, pid)  # SET_QUOTA | QUERY_LIMITED
        if handle:
            psapi.EmptyWorkingSet(handle)
            kernel.CloseHandle(handle)


def suspend_browsers():
    """Freeze browser processes (nothing is closed). Returns [[pid, start time]] to resume."""
    frozen = []
    for p in psutil.process_iter(["name", "create_time"]):
        if (p.info["name"] or "").lower() in BROWSERS:
            try:
                p.suspend()
                frozen.append([p.pid, p.info["create_time"]])
            except psutil.Error:
                pass
    return frozen


def resume(frozen):
    for pid, started in frozen:
        try:
            p = psutil.Process(pid)
            if p.create_time() == started:
                p.resume()
        except psutil.Error:
            pass


# ---- shortcuts ----
def make_icon():
    return ROOT / "launcher.ico"


def desktop_shortcut(name, target, arguments="", icon="", minimized=False):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    shell = win32com.client.Dispatch("WScript.Shell")
    safe = "".join(c for c in name if c not in '\\/:*?"<>|').strip(" .") or "Game"
    path = str(Path(shell.SpecialFolders("Desktop"), safe + ".lnk"))
    link = shell.CreateShortcut(path)
    link.TargetPath, link.Arguments, link.WorkingDirectory = str(target), arguments, str(ROOT)
    link.IconLocation = f"{icon},0"
    link.WindowStyle = 7 if minimized else 1
    link.Save()
    return path


def launcher_shortcut():
    if getattr(sys, "frozen", False):
        return desktop_shortcut("Kestrel Launcher", sys.executable, icon=make_icon())
    return desktop_shortcut("Kestrel Launcher", ROOT / "launch.bat", icon=make_icon(), minimized=True)


def game_shortcut(game):
    if getattr(sys, "frozen", False):
        return desktop_shortcut(game["title"], sys.executable, f'--play {game["id"]}', game["exe"])
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return desktop_shortcut(game["title"], pythonw, f'"{ROOT / "main.py"}" --play {game["id"]}', game["exe"])


# ---- controller ----
class _Pad(ctypes.Structure):
    _fields_ = [("packet", wintypes.DWORD), ("buttons", wintypes.WORD), ("lt", ctypes.c_ubyte),
                ("rt", ctypes.c_ubyte), ("lx", ctypes.c_short), ("ly", ctypes.c_short),
                ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


class Gamepad(QObject):
    """Emits up/down/left/right/a/b/lb/rb once per press, repeating held directions."""
    pressed = pyqtSignal(str)
    BITS = {"up": 0x1, "down": 0x2, "left": 0x4, "right": 0x8, "lb": 0x100, "rb": 0x200, "a": 0x1000, "b": 0x2000}

    def __init__(self, parent):
        super().__init__(parent)
        try:
            self.dll = ctypes.WinDLL("xinput1_4")
        except OSError:
            self.dll = None
        self.held = {}
        self.timer = QTimer(self, interval=80)
        self.timer.timeout.connect(self.poll)

    def enable(self, on):
        self.held = {}
        self.timer.start() if on and self.dll else self.timer.stop()

    def poll(self):
        down = set()
        state = _Pad()
        for index in range(4):
            if self.dll.XInputGetState(index, ctypes.byref(state)) == 0:
                down |= {n for n, bit in self.BITS.items() if state.buttons & bit}
                down |= {n for n, hit in (("left", state.lx < -16000), ("right", state.lx > 16000),
                                          ("up", state.ly > 16000), ("down", state.ly < -16000)) if hit}
        self.held = {n: self.held.get(n, 0) + 1 for n in down}
        for name, ticks in self.held.items():
            if ticks == 1 or (name in ("up", "down", "left", "right") and ticks > 5 and ticks % 2 == 0):
                self.pressed.emit(name)
