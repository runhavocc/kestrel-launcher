"""Shared Kestrel themes, live background and suite-wide sync. Identical copy in every app."""
import sys
import json
import os
import re
import time
from pathlib import Path

from PyQt6.QtCore import QEvent, QFileSystemWatcher, QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                             QSplitter, QVBoxLayout, QWidget)

import live_bg

HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
OVERRIDE = os.environ.get("KESTREL_THEME")  # tests point this at a temp file
SHARED = Path(OVERRIDE) if OVERRIDE else HERE.parent / "KestrelHub" / "suite_theme.json"
if not SHARED.parent.is_dir():
    SHARED = HERE / "suite_theme.json"  # standalone install
LIBRARY = HERE.parent / "GameLauncher" / "library.json"
if not LIBRARY.parent.is_dir():
    LIBRARY = HERE.parent / "KestrelLauncher" / "library.json"
THEMES = {"Cyber Cyan": ("#161920", "#00E5FF"), "Midnight Emerald": ("#101614", "#10B981"),
          "Synthwave Violet": ("#14121E", "#A855F7"), "Crimson Obsidian": ("#141214", "#EF4444"),
          "Solar Gold": ("#181612", "#F59E0B")}
DEFAULT = {"theme": "Cyber Cyan", "background": "Deep Space Galaxy", "wallpaper": ""}
_accent = THEMES["Cyber Cyan"][1]


def accent():
    return _accent


def _json(path):
    try:
        data = json.loads(Path(path).read_text("utf-8-sig"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _clean(data):
    out = {k: str(data.get(k, v)) for k, v in DEFAULT.items()}
    if out["theme"] not in THEMES:
        out["theme"] = DEFAULT["theme"]
    if out["background"] not in live_bg.NAMES:
        out["background"] = live_bg.OFF
    return out


def read():
    return _clean(_json(SHARED) or _json(LIBRARY) or {})


def _write(path, data):
    tmp = path.with_name(path.name + ".theme-tmp")
    tmp.write_text(json.dumps(data, indent=2), "utf-8")
    for attempt in range(5):
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def publish(data, library=True):
    """Write the shared file (and Kestrel Launcher's library). Returns an error text or ''."""
    data = _clean(data)
    try:
        _write(SHARED, data)
        if library and not OVERRIDE and LIBRARY.is_file():
            current = _json(LIBRARY)
            if current is not None:  # never overwrite a library we could not read
                current.update(data)
                _write(LIBRARY, current)
    except OSError as e:
        return f"Could not save the theme: {e}"
    return ""


class Watcher(QObject):
    changed = pyqtSignal(dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.files = QFileSystemWatcher(self)
        self.delay = QTimer(self, singleShot=True, interval=150)
        self.delay.timeout.connect(self.check)
        self.files.fileChanged.connect(lambda _: self.delay.start())
        self.files.directoryChanged.connect(lambda _: self.delay.start())
        self.files.addPath(str(SHARED.parent))
        self.last = None

    def check(self):
        if SHARED.is_file() and str(SHARED) not in self.files.files():
            self.files.addPath(str(SHARED))  # atomic replace drops the watch
        data = _json(SHARED)
        if data is not None and _clean(data) != self.last:
            self.last = _clean(data)
            self.changed.emit(self.last)


def mix(a, b, amount):
    x, y = QColor(a).getRgb()[:3], QColor(b).getRgb()[:3]
    return QColor(*(round(p + (q - p) * amount) for p, q in zip(x, y))).name()


def glass(colour, alpha):
    return "rgba(%d, %d, %d, %d)" % (*QColor(colour).getRgb()[:3], round(alpha * 255))


def stylesheet(text, theme, live):
    """Each app's styles.qss was written in dark slate / cyan: swap those colours."""
    bg, main = THEMES[theme]
    lift = lambda n: mix(bg, "#dfe6ff", n)
    swaps = {"#161920": bg, "#0d1117": bg, "#22e4ff": main, "#111318": mix(bg, "#000000", 0.28),
             "#0f1116": mix(bg, "#000000", 0.35), "#1f2430": lift(0.06), "#151b27": lift(0.06),
             "#252b39": lift(0.09), "#1a2130": lift(0.09), "#2a303d": lift(0.11), "#323a4c": lift(0.15),
             "#394256": lift(0.19), "#24505c": mix(bg, main, 0.35), "#1a8ea3": mix(main, "#000000", 0.3)}
    text = re.sub("|".join(swaps), lambda m: swaps[m[0]], text)
    text = text.replace("rgba(34, 228, 255,", "rgba(%d, %d, %d," % QColor(main).getRgb()[:3])
    text = text.replace("rgba(30,41,59,170)", glass(lift(0.09), 0.67))
    if not live:
        return text
    text = text.replace(f"QWidget {{ background: {bg}; ", "QWidget { ")
    card, edge = glass(lift(0.06), 0.72), "rgba(255, 255, 255, 36)"
    return text + f"""
QMainWindow, QDialog, QMenu, QComboBox QAbstractItemView, QToolTip {{ background: {bg}; }}
QScrollArea, QStackedWidget, QScrollArea > QWidget > QWidget, QSplitter::handle {{ background: transparent; }}
QFrame#card, QFrame#sidebar, QLabel#hardware, QTabWidget QStackedWidget > QWidget {{ background: {card}; border: 1px solid {edge}; border-radius: 16px; }}
QFrame#card:hover {{ border-color: {main}; }}
QTreeWidget, QListWidget, QPlainTextEdit {{ background: {glass(mix(bg, "#000000", 0.28), 0.7)}; }}
QPushButton, QComboBox, QLineEdit {{ background: {glass(lift(0.09), 0.85)}; }}
QPushButton#primary {{ background: {main}; }}
"""


class Theme(QObject):
    """Attach to a QMainWindow after its central widget is built."""
    applied = pyqtSignal(dict)

    def __init__(self, window, root):
        super().__init__(window)
        self.window, self.qss = window, Path(root) / "styles.qss"
        host = window.centralWidget()
        if isinstance(host, QSplitter):  # a child of a splitter would become a pane
            split, host = window.takeCentralWidget(), QWidget()
            QVBoxLayout(host).addWidget(split)
            window.setCentralWidget(host)
        self.bg = live_bg.LiveBackgroundWidget(host, lambda t: window.statusBar().showMessage(t, 8000))
        self.data = None
        window.installEventFilter(self)
        self.watcher = Watcher(self)
        self.watcher.changed.connect(self.apply)
        self.apply(read())
        self.watcher.check()

    def apply(self, data):
        global _accent
        data = _clean(data)
        if data == self.data:
            return
        self.data, _accent = data, THEMES[data["theme"]][1]
        QApplication.instance().setStyleSheet(
            stylesheet(self.qss.read_text("utf-8"), data["theme"], data["background"] != live_bg.OFF))
        self.bg.set_source(data["background"], data["wallpaper"])
        self.sync()
        self.window.update()
        self.applied.emit(data)

    def sync(self):
        self.bg.set_paused(not self.window.isVisible() or self.window.isMinimized())

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowStateChange):
            QTimer.singleShot(0, self.sync)
        return False


class ThemeBar(QFrame):
    """The suite-wide selector shown in Kestrel Hub."""

    def __init__(self, theme):
        super().__init__(objectName="card")
        self.theme = theme
        row = QHBoxLayout(self)
        self.colour, self.scene = QComboBox(), QComboBox()
        self.colour.addItems(list(THEMES))
        self.scene.addItems(live_bg.NAMES)
        for text, box in (("Theme", self.colour), ("Live background", self.scene)):
            row.addWidget(QLabel(text))
            row.addWidget(box)
        choose = QPushButton("Choose Video / GIF")
        choose.clicked.connect(lambda _=False: self.choose())
        row.addWidget(choose)
        row.addStretch()
        self.show_data(theme.data)
        theme.applied.connect(self.show_data)
        self.colour.textActivated.connect(lambda v: self.save(theme=v))
        self.scene.textActivated.connect(self.pick_scene)

    def show_data(self, data):
        self.colour.setCurrentText(data["theme"])
        self.scene.setCurrentText(data["background"])

    def pick_scene(self, name):
        if name == live_bg.CUSTOM and not os.path.isfile(self.theme.data["wallpaper"]):
            return self.choose()
        self.save(background=name)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Wallpaper", self.theme.data["wallpaper"],
                                              "Video or GIF (*.mp4 *.webm *.gif)")
        if path:
            self.save(background=live_bg.CUSTOM, wallpaper=path)
        else:
            self.show_data(self.theme.data)

    def save(self, **change):
        data = {**self.theme.data, **change}
        error = publish(data)
        if error:
            self.theme.window.statusBar().showMessage(error, 8000)
        self.theme.apply(data)
