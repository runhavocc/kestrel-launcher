"""Main window, poster grid and per-game settings dialog."""
import copy
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

import psutil
from PyQt6.QtCore import QPointF, Qt, QThread, QTimer, QPropertyAnimation, QPoint, QRect, QSize, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QRadialGradient, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import *

import config_parser
import covers
import detector
import live_bg
import ping_tool
import qol
from features import DEFAULTS, Extras
from hw_monitor import HardwareMonitor

ROOT = qol.ROOT
LIBRARY, COVERS, BACKUPS = ROOT / "library.json", ROOT / "covers", ROOT / "backups"
SKIP = re.compile(r"unins|setup|redist|crash|dxsetup|dotnet|prereq|easyanticheat|battleye|cefprocess", re.I)


class Task(QThread):
    """Run a function off the UI thread; emits (result, error)."""
    done = pyqtSignal(object, object)
    running = set()

    def __init__(self, fn, callback):
        super().__init__()
        self.fn = fn
        self.done.connect(callback)
        self.finished.connect(lambda: Task.running.discard(self))
        Task.running.add(self)
        self.start()

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except Exception as e:
            self.done.emit(None, e)


class Library:
    def __init__(self):
        self.data = {"games": [], "roots": [], "sgdb_key": "", "old_power_plan": "", "sort": "Recently Played",
                     "hidden": []}
        if LIBRARY.exists():
            try:
                self.data.update(json.loads(LIBRARY.read_text("utf-8")))
            except (ValueError, OSError):
                shutil.copy2(LIBRARY, LIBRARY.with_suffix(f".corrupt-{int(time.time())}.json"))

        for name, value in DEFAULTS.items():
            self.data.setdefault(name, copy.deepcopy(value))
        for g in self.data["games"]:
            for name, value in (("favorite", False), ("appid", ""), ("source", ""), ("tags", []), ("hero_path", ""),
                                ("launches", 0), ("last_session", 0), ("boost", False),
                                ("suspend_browsers", False)):
                g.setdefault(name, value)

    def save(self):
        tmp = LIBRARY.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), "utf-8")
        os.replace(tmp, LIBRARY)

    def add(self, exe, title=None):
        exe = os.path.normpath(exe)
        if any(g["exe"].lower() == exe.lower() for g in self.data["games"]):
            return None
        self.data["games"].append({
            "id": uuid.uuid4().hex[:10], "exe": exe, "title": title or Path(exe).stem, "cover": "",
            "playtime": 0, "last_played": 0, "api": "", "window": "", "all_cores": False, "fps": 0,
            "fps_flag": "-fps_max", "args": "", "config": "", "high_priority": False, "power_plan": False,
            "region": "NA-East", "region_arg": False, "region_rewrite": False, "region_key": "Region",
            "ip_ranges": "", "save_dir": "", "favorite": False, "appid": "", "source": "",
            "tags": [], "launches": 0, "last_session": 0, "boost": False, "suspend_browsers": False, "hero_path": ""})
        return self.data["games"][-1]


def scan(root):
    """One entry per top-level game folder (its largest exe), plus loose exes."""
    found, root = [], Path(root)
    for entry in root.iterdir():
        if entry.is_file() and entry.suffix.lower() == ".exe" and not SKIP.search(entry.name):
            found.append((str(entry), entry.stem))
        elif entry.is_dir():
            exes = []
            for folder, dirs, files in os.walk(entry):
                if len(Path(folder).relative_to(entry).parts) >= 4:
                    dirs.clear()
                exes += [Path(folder, f) for f in files if f.lower().endswith(".exe") and not SKIP.search(f)]
            if exes:
                found.append((str(max(exes, key=lambda p: p.stat().st_size)), entry.name))
    return found


def powercfg(*args):
    return subprocess.run(["powercfg", *args], capture_output=True, text=True,
                          creationflags=ping_tool.NO_WINDOW)


class Sessions:
    """Launch games and track each process tree for playtime."""

    def __init__(self, library):
        self.lib, self.active = library, {}
        self.changed = lambda: None
        self.restore_power()  # in case the launcher was closed mid-game
        self.restore_boost()

    def restore_boost(self):
        if self.lib.data["suspended"]:
            qol.resume(self.lib.data["suspended"])
            self.lib.data["suspended"] = []
            self.lib.save()

    def restore_power(self):
        if self.lib.data["old_power_plan"]:
            powercfg("/setactive", self.lib.data["old_power_plan"])
            self.lib.data["old_power_plan"] = ""
            self.lib.save()

    def start(self, g):
        """Returns a list of warnings; raises if the game cannot start."""
        if g["id"] in self.active:
            raise RuntimeError("This game is already running.")
        if not os.path.isfile(g["exe"]):
            raise FileNotFoundError(f"Missing: {g['exe']}")
        warnings, region = [], ping_tool.REGIONS[g["region"]][0]
        if g["region_rewrite"]:
            if not g["config"]:
                raise ValueError("Link a config file to rewrite the region.")
            if config_parser.write_values(g["config"], {g["region_key"]: region}):
                warnings.append(f"No '{g['region_key']}' line in the config, so the region was not rewritten.")
        args = [g["api"], g["window"], "-USEALLAVAILABLECORES" if g["all_cores"] else "",
                f"{g['fps_flag']} {g['fps']}" if g["fps"] else "",
                f"-region={region}" if g["region_arg"] else "", g["args"]]
        command = " ".join([subprocess.list2cmdline([g["exe"]])] + [a for a in args if a])
        if g["boost"]:
            qol.trim_memory()
        process = psutil.Popen(command, cwd=os.path.dirname(g["exe"]))
        self.active[g["id"]] = {"procs": {process}, "last": time.time(), "game": g, "start": time.time()}
        g["launches"] += 1
        self.changed()
        if g["suspend_browsers"] and not self.lib.data["suspended"]:  # suspends stack; one resume undoes one
            self.lib.data["suspended"] = qol.suspend_browsers()
        g["last_played"] = time.time()
        if g["high_priority"]:
            try:
                process.nice(psutil.HIGH_PRIORITY_CLASS)
            except psutil.Error:
                warnings.append("Windows did not allow High priority for this game.")
        if g["power_plan"] and not self.lib.data["old_power_plan"]:
            current = re.search(r"[0-9a-f-]{36}", powercfg("/getactivescheme").stdout)
            if current and powercfg("/setactive", "SCHEME_MIN").returncode == 0:
                self.lib.data["old_power_plan"] = current.group()
            else:
                warnings.append("The High Performance power plan is not available on this PC.")
        self.lib.save()
        return warnings

    def poll(self):
        """Add elapsed time; returns True when a game has exited."""
        ended = False
        for gid, s in list(self.active.items()):
            alive = set()
            for p in s["procs"]:
                try:
                    if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                        alive.add(p)
                        alive.update(p.children(recursive=True))
                except psutil.Error:
                    pass
            if s["game"]["high_priority"]:
                for p in alive - s["procs"]:
                    try:
                        p.nice(psutil.HIGH_PRIORITY_CLASS)
                    except psutil.Error:
                        pass
            now = time.time()
            s["game"]["playtime"] += now - s["last"]
            s["procs"], s["last"] = alive, now
            if not alive:
                s["game"]["last_session"] = now - s["start"]
                del self.active[gid]
                ended = True
        if ended and not any(s["game"]["power_plan"] for s in self.active.values()):
            self.restore_power()
        if ended and not any(s["game"]["suspend_browsers"] for s in self.active.values()):
            self.restore_boost()
        if self.active or ended:
            self.lib.save()
        return ended


def button(text, slot, name=""):
    b = QPushButton(text)
    b.setObjectName(name)
    b.clicked.connect(lambda _=False: slot())
    return b


def row(*widgets):
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    for w in widgets:
        layout.addWidget(w)
    return box


def combo(options, current, editable=False):
    c = QComboBox()
    c.setEditable(editable)
    for value in options:
        c.addItem(value or "Default", value)
    if current not in options:
        c.addItem(current, current)
    c.setCurrentIndex(c.findData(current))
    return c


class GameDialog(QDialog):
    def __init__(self, window, game):
        super().__init__(window)
        self.win, self.game, self.g = window, game, copy.deepcopy(game)
        self.setWindowTitle(game["title"])
        self.start_cover = game["cover"]
        self.resize(780, 640)
        layout, tabs = QVBoxLayout(self), QTabWidget()
        layout.addWidget(tabs)
        tabs.tabBar().setExpanding(False)
        g = self.g

        def page(name):
            w = QWidget()
            tabs.addTab(w, name)
            return QFormLayout(w)

        def check(text, key):
            c = QCheckBox(text)
            c.setChecked(g[key])
            c.toggled.connect(lambda v: g.__setitem__(key, v))
            return c

        def line(key):
            e = QLineEdit(g[key])
            e.textChanged.connect(lambda v: g.__setitem__(key, v.strip()))
            return e

        def choice(key, options):
            c = combo(options, g[key])
            c.currentIndexChanged.connect(lambda _: g.__setitem__(key, c.currentData()))
            return c

        f = page("Overview")
        f.addRow("Title", line("title"))
        f.addRow("Found by", QLabel(g["source"] or "Added by you"))
        f.addRow("Playtime", QLabel(f"{g['playtime'] / 3600:.1f} hours"))
        f.addRow(check("Favorite", "favorite"))
        f.addRow("Launches", QLabel(f"{g['launches']}, last session {g['last_session'] / 60:.0f} min"))
        tag_box = QWidget()
        tags = QGridLayout(tag_box)
        tags.setContentsMargins(0, 0, 0, 0)

        def toggle(name, on):
            g["tags"] = [t for t in g["tags"] if t != name] + ([name] if on else [])

        def show_tag(name):
            box = QCheckBox(name.replace("&", "&&"))
            box.setChecked(name in g["tags"])
            box.toggled.connect(lambda on: toggle(name, on))
            tags.addWidget(box, tags.count() // 3, tags.count() % 3)

        def new_tag():
            known = list(window.lib.data["tags"])
            name = window.add_tag()
            if name and name not in known:
                show_tag(name)

        for name in window.lib.data["tags"]:
            show_tag(name)
        f.addRow("Collections", tag_box)
        f.addRow(button("New collection", new_tag))
        f.addRow("Program", QLabel(g["exe"], wordWrap=True))
        f.addRow("Cover art", row(button("Choose image", self.pick_cover), button("Search Cover Online", self.search_cover)))

        f = page("Graphics && Config")
        self.config_label = QLabel(wordWrap=True)
        f.addRow(row(button("Link config file", self.link_config), button("Save to file", self.save_config)))
        f.addRow(self.config_label)
        holder = QWidget()
        self.config_form = QFormLayout(holder)
        f.addRow(holder)
        self.load_config()

        f = page("Launch && Priority")
        f.addRow("Graphics API", choice("api", ["", "-dx11", "-dx12"]))
        f.addRow("Window mode", choice("window", ["", "-fullscreen", "-windowed", "-noborder"]))
        fps = QSpinBox(minimum=0, maximum=1000, value=g["fps"], specialValueText="No cap")
        fps.valueChanged.connect(lambda v: g.__setitem__("fps", v))
        f.addRow("FPS cap", row(line("fps_flag"), fps))
        f.addRow("Custom arguments", line("args"))
        f.addRow(check("Use all CPU cores (-USEALLAVAILABLECORES)", "all_cores"))
        f.addRow(check("Run with High CPU priority", "high_priority"))
        f.addRow(check("Use the High Performance power plan while running", "power_plan"))
        f.addRow(check("Trim idle memory before launch", "boost"))
        f.addRow(check("Pause browsers while playing (resumed on exit)", "suspend_browsers"))

        f = page("Server && Ping")
        f.addRow("Region", choice("region", list(ping_tool.REGIONS)))
        self.ping_button = button("Test ping", self.test_ping)
        self.ping_label = QLabel("Measures nearby cloud endpoints, so treat results as estimates.", wordWrap=True)
        f.addRow(self.ping_button)
        f.addRow(self.ping_label)
        f.addRow(check("Add -region=… to launch arguments", "region_arg"))
        f.addRow(check("Rewrite the region line in the config before launch", "region_rewrite"))
        f.addRow("Config key", line("region_key"))
        f.addRow("IPs or CIDRs to block", line("ip_ranges"))
        f.addRow(row(button("Block for this game", self.block), button("Reset rules", self.reset, "danger")))

        f = page("Saves && Files")
        f.addRow("Save folder", row(line("save_dir"), button("Browse", self.pick_saves)))
        self.save_edit = f.itemAt(0, QFormLayout.ItemRole.FieldRole).widget().findChild(QLineEdit)
        f.addRow(row(button("Backup save", self.backup), button("Restore save", self.restore)))
        folder = Path(g["exe"]).parent
        mods = next((p for p in (folder / "mods", folder / "Mods") if p.is_dir()), None)
        f.addRow(row(button("Open game folder", lambda: self.open_folder(folder)),
                     button("Open mods folder", lambda: self.open_folder(mods or folder))))
        f.addRow(button("Send Shortcut to Desktop", self.send_shortcut))
        f.addRow(button("Remove from library", self.remove, "danger"))

        layout.addWidget(row(button("Save", self.commit), button("Play", self.play, "primary")))

    def send_shortcut(self):
        self.commit()
        path = self.guard(lambda: qol.game_shortcut(self.game))
        if path:
            QMessageBox.information(self, "Shortcut created", path)

    def guard(self, fn):
        try:
            return fn()
        except Exception as e:
            QMessageBox.warning(self, "That did not work", str(e))

    def task(self, fn, on_success):
        def finished(result, error):
            try:
                if error:
                    QMessageBox.warning(self, "That did not work", str(error))
                else:
                    on_success(result)
            except RuntimeError:  # dialog already closed
                pass
        Task(fn, finished)

    def pick_cover(self):
        path, _ = QFileDialog.getOpenFileName(self, "Cover image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            COVERS.mkdir(exist_ok=True)
            target = COVERS / f"{self.g['id']}{Path(path).suffix}"
            self.guard(lambda: shutil.copy2(path, target))
            self.g["cover"], self.g["icon_cover"] = str(target), False

    def search_cover(self):
        picker = CoverPicker(self, self.g["title"], self.win.lib.data["sgdb_key"])
        if picker.exec() and picker.image is not None:
            path = self.guard(lambda: save_cover(self.g["id"], picker.image))
            if path:
                self.g["cover"], self.g["icon_cover"] = path, False
                QMessageBox.information(self, "Cover art", "Cover selected. Select Save to keep it.")

    def link_config(self):
        path, _ = QFileDialog.getOpenFileName(self, "Game config", "", "Config (*.ini *.cfg *.json);;All files (*)")
        if path:
            self.g["config"] = path
            self.load_config()

    def load_config(self):
        while self.config_form.rowCount():
            self.config_form.removeRow(0)
        self.fields = {}
        self.config_label.setText(self.g["config"] or "No config file linked.")
        if not self.g["config"]:
            return
        settings = self.guard(lambda: config_parser.read_settings(self.g["config"])) or {}
        for label, (key, value) in settings.items():
            low = value.lower()
            if low in ("true", "false"):
                options = [v.title() if value[0].isupper() else v for v in ("true", "false")]
                widget = combo(options, value)
            elif label in ("VSync", "DLSS", "FSR") and value in ("0", "1"):
                widget = combo(["0", "1"], value)
            elif "quality" in label and value in list("01234"):
                widget = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=4, value=int(value))
            else:
                presets = {"Resolution width": ["1920", "2560", "3440", "3840"],
                           "Resolution height": ["1080", "1440", "2160"],
                           "Frame rate limit": ["60", "120", "144", "180", "240"]}.get(label, [])
                widget = combo(presets, value, editable=True)
            shown = widget
            if isinstance(widget, QSlider):
                number = QLabel(value)
                widget.valueChanged.connect(lambda v, n=number: n.setText(str(v)))
                shown = row(widget, number)
            self.fields[key] = (widget, value)
            self.config_form.addRow(label, shown)
        if not settings:
            self.config_form.addRow(QLabel("No common graphics keys were found in this file."))

    def save_config(self, quiet=False):
        """Write edited fields. Returns False if they could not be saved."""
        changes = {}
        for key, (w, old) in self.fields.items():
            new = str(w.value()) if isinstance(w, QSlider) else w.currentText().strip()
            if new != old:
                changes[key] = new
        if not changes:
            return True
        if self.win.sessions.active.get(self.g["id"]):
            QMessageBox.warning(self, "Game is running", "Close the game first, or it may overwrite your changes.")
            return False
        elif self.guard(lambda: config_parser.write_values(self.g["config"], changes)) is not None:
            self.load_config()
            if not quiet:
                QMessageBox.information(self, "Config", "Saved. The previous file is next to it as .bak.")
            return True
        return False

    def test_ping(self):
        self.ping_button.setEnabled(False)
        self.ping_label.setText("Testing…")

        def show(result):
            self.ping_button.setEnabled(True)
            self.ping_label.setText("\n".join(
                f"{name}: {f'{ms} ms' if ms is not None else 'no reply'}" for name, ms in result.items()))
        self.task(ping_tool.ping_all, show)

    def block(self):
        exe, ranges = self.g["exe"], self.g["ip_ranges"]
        self.task(lambda: ping_tool.block(exe, ranges), lambda _: QMessageBox.information(
            self, "Firewall", "Blocked. The rule stays until you select Reset rules."))

    def reset(self):
        self.task(ping_tool.reset_rules,
                  lambda _: QMessageBox.information(self, "Firewall", "Launcher rules removed."))

    def pick_saves(self):
        path = QFileDialog.getExistingDirectory(self, "Save folder")
        if path:
            self.save_edit.setText(os.path.normpath(path))

    def save_folder(self):
        folder = Path(self.g["save_dir"])
        if not self.g["save_dir"] or not folder.is_dir():
            raise ValueError("Link an existing save folder first.")
        folder = folder.resolve()
        if folder == Path(folder.anchor) or folder == Path.home():
            raise ValueError("Pick the game's own save folder, not a drive or your user folder.")
        return folder

    def zip_save(self, folder):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = BACKUPS / self.g["id"] / stamp
        target.parent.mkdir(parents=True, exist_ok=True)
        return shutil.make_archive(str(target), "zip", folder)

    def backup(self):
        def done(path):
            QMessageBox.information(self, "Backup saved", path)
        folder = self.guard(self.save_folder)
        if folder:
            self.task(lambda: self.zip_save(folder), done)

    def restore(self):
        folder = self.guard(self.save_folder)
        if not folder:
            return
        if self.g["id"] in self.win.sessions.active:
            QMessageBox.warning(self, "Game is running", "Close the game before restoring.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Backup to restore", str(BACKUPS / self.g["id"]), "Zip (*.zip)")
        if path and QMessageBox.question(
                self, "Restore save", "Overwrite saves with this backup? Your current saves are backed up first. "
                "Files that are not in the backup are left in place.") == QMessageBox.StandardButton.Yes:
            def work():
                self.zip_save(folder)
                shutil.unpack_archive(path, folder, "zip")
            self.task(work, lambda _: QMessageBox.information(self, "Restore", "Save restored."))

    def open_folder(self, path):
        self.guard(lambda: os.startfile(path))

    def remove(self):
        if QMessageBox.question(self, "Remove game", "Remove from the library? Game files are not deleted.") \
                == QMessageBox.StandardButton.Yes:
            self.win.lib.data["games"].remove(self.game)
            self.win.lib.data["hidden"].append(self.game["exe"].lower())
            self.win.lib.save()
            self.win.refresh()
            self.reject()

    def commit(self):
        keep = ["playtime", "last_played", "launches", "last_session", "hero_path"]
        if self.g["cover"] == self.start_cover:  # a background fetch may have added one
            keep += [k for k in ("cover", "icon_cover") if k in self.game]
        for key in keep:
            self.g[key] = self.game[key]
        self.g["title"] = self.g["title"] or Path(self.g["exe"]).stem
        self.game.update(self.g)
        self.start_cover = self.g["cover"]
        self.win.lib.save()
        self.win.refresh()

    def play(self):
        if not self.save_config(quiet=True):
            return
        self.commit()
        warnings = self.guard(lambda: self.win.sessions.start(self.game))
        if warnings is None:
            return
        if warnings:
            QMessageBox.information(self, "Game started", "\n".join(warnings))
        self.win.refresh()
        self.accept()
        self.win.after_launch()


class CoverJob(QThread):
    """Fetch covers one game at a time so each card updates as soon as its art arrives."""
    got = pyqtSignal(str, str, bool)
    progress = pyqtSignal(int, int)
    got_hero = pyqtSignal(str, str)

    def __init__(self, games, key):
        super().__init__()
        self.games = [(g["id"], g["title"], g.get("appid", ""), g["exe"], g["cover"], needs_cover(g),
                       not os.path.isfile(g.get("hero_path", ""))) for g in games]
        self.key, self.stop, self.found, self.banners = key, False, 0, 0

    def run(self):
        for index, (gid, title, appid, exe, current, want_cover, want_hero) in enumerate(self.games, 1):
            if self.stop:
                return
            self.progress.emit(index, len(self.games))
            try:
                image, icon = covers.find_cover(title, appid, self.key) if want_cover else None, False
                if want_cover and image is None and not current:
                    image, icon = covers.icon_cover(exe), True
                if image is not None:
                    self.found += not icon
                    self.got.emit(gid, save_cover(gid, image), icon)
                hero = covers.find_hero(title, appid) if want_hero and not self.stop else None
                if hero is not None:
                    self.banners += 1
                    self.got_hero.emit(gid, save_hero(gid, hero))
            except Exception as e:  # one bad game must not end the batch
                print(f"cover failed for {title}: {e}")


def needs_cover(g):
    return not g["cover"] or not os.path.isfile(g["cover"]) or bool(g.get("icon_cover"))


def save_hero(game_id, image):
    COVERS.mkdir(exist_ok=True)
    path = COVERS / f"{game_id}_hero.jpg"
    path.write_bytes(covers.png_bytes(image))
    return str(path)


def save_cover(game_id, image):
    COVERS.mkdir(exist_ok=True)
    path = COVERS / f"{game_id}-{time.time_ns()}.jpg"
    path.write_bytes(covers.png_bytes(image))
    return str(path)


class CoverPicker(QDialog):
    def __init__(self, parent, title, key):
        super().__init__(parent)
        self.key, self.image = key, None
        self.setWindowTitle("Search cover online")
        self.resize(560, 620)
        layout = QVBoxLayout(self)
        self.query = QLineEdit(covers.clean_title(title), objectName="search")
        self.go = button("Search", self.search, "primary")
        self.go.setAutoDefault(True)
        layout.addWidget(row(self.query, self.go))
        self.note = QLabel(objectName="muted")
        layout.addWidget(self.note)
        holder = QWidget()
        self.grid = QGridLayout(holder)
        layout.addWidget(holder, 1)
        self.search()

    def search(self):
        query = self.query.text().strip()
        if not query or not self.go.isEnabled():
            return
        self.go.setEnabled(False)
        self.note.setText("Searching…")
        while self.grid.count():
            self.grid.takeAt(0).widget().deleteLater()
        key = self.key

        def done(results, error):
            try:
                self.go.setEnabled(True)
                self.note.setText(str(error) if error else "Select the poster you want." if results
                                  else "Nothing found. Try a different name or check your connection.")
                for i, (source, image) in enumerate(results or []):
                    pick = QToolButton(objectName="pick")
                    pick.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                    pick.setIcon(QIcon(QPixmap.fromImage(image)))
                    pick.setIconSize(QSize(140, 210))
                    pick.setText(source)
                    pick.clicked.connect(lambda _=False, im=image: self.choose(im))
                    self.grid.addWidget(pick, i // 3, i % 3)
            except RuntimeError:  # picker already closed
                pass
        Task(lambda: covers.candidates(query, key), done)

    def choose(self, image):
        self.image = image
        self.accept()


class Card(QWidget):
    selected = pyqtSignal()
    configure = pyqtSignal()
    play = pyqtSignal()
    star = pyqtSignal()
    W, H = 188, 336

    def __init__(self, game, running, a=164, badges=True):
        super().__init__()
        h = a * 3 // 2
        self.W, self.H, self.game_id = a + 24, h + 90, game["id"]
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(game["title"])
        self.frame = QFrame(self, objectName="card")
        self.frame.setGeometry(4, 10, a + 16, h + 74)
        art = QLabel(self.frame)
        art.setGeometry(8, 8, a, h)
        art.setPixmap(rounded(game, a, h))
        if badges:
            played = QLabel(f"{game['playtime'] / 3600:.1f} h", self.frame, objectName="badge")
            played.move(14, h - 20)
            played.ensurePolished()
            played.adjustSize()
        for name, text, y in (("cardTitle", game["title"], h + 16),
                              ("muted", "Running" if running else game.get("source") or "Added by you", h + 42)):
            label = QLabel(self.frame, objectName=name)
            label.setGeometry(10, y, a - 4, 22)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.ensurePolished()
            label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, a - 8))

        self.overlay = QFrame(self.frame, objectName="overlay")
        self.overlay.setGeometry(8, 8, a, h)
        box = QVBoxLayout(self.overlay)
        star = button("★" if game.get("favorite") else "☆", self.star.emit, "star")
        star.setToolTip("Remove from favorites" if game.get("favorite") else "Add to favorites")
        box.addWidget(star, alignment=Qt.AlignmentFlag.AlignRight)
        box.addStretch()
        play = button("Running" if running else "▶  Play", self.play.emit, "primary")
        play.setEnabled(not running)
        box.addWidget(play, alignment=Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(button("Configure", self.configure.emit), alignment=Qt.AlignmentFlag.AlignHCenter)
        box.addStretch()
        self.overlay.hide()

        glow = qol.accent()
        glow.setAlpha(160)
        self.glow = QGraphicsDropShadowEffect(self.frame, color=glow, blurRadius=0)
        self.glow.setOffset(0, 0)
        self.frame.setGraphicsEffect(self.glow)
        self.glow.setEnabled(False)
        self.lift = QPropertyAnimation(self.frame, b"pos", self, duration=160)
        self.shine = QPropertyAnimation(self.glow, b"blurRadius", self, duration=160)

    def hover(self, on):
        self.overlay.setVisible(on)
        self.glow.setEnabled(on)
        for anim, start, end in ((self.lift, self.frame.pos(), QPoint(4, 3 if on else 10)),
                                 (self.shine, self.glow.blurRadius(), 28.0 if on else 0.0)):
            anim.stop()
            anim.setStartValue(start)
            anim.setEndValue(end)
            anim.start()

    def enterEvent(self, e):
        self.hover(True)

    def leaveEvent(self, e):
        self.hover(False)

    def focusInEvent(self, e):
        self.hover(True)

    def focusOutEvent(self, e):
        focused = QApplication.focusWidget()
        if not self.underMouse() and not (focused and self.isAncestorOf(focused)):
            self.hover(False)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.configure.emit()
        elif e.key() == Qt.Key.Key_Space:
            self.selected.emit()
        else:
            super().keyPressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.selected.emit()

    def mouseDoubleClickEvent(self, e):
        self.configure.emit()


def rounded(game, w, h):
    canvas = QPixmap(w, h)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(0, 0, w, h, 10, 10)
    painter.setClipPath(clip)
    art = QPixmap(game["cover"]) if game["cover"] else QPixmap()
    if art.isNull():
        painter.fillRect(0, 0, w, h, qol.surface())
        painter.setPen(qol.accent().lighter(150))
        painter.drawText(8, 8, w - 16, h - 16, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                         game["title"])
    else:
        art = art.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap((w - art.width()) // 2, (h - art.height()) // 2, art)
    painter.end()
    return canvas


class Hero(QFrame):
    launch = pyqtSignal()
    configure = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(232)
        self.art, self.scaled, self.key = QPixmap(), QPixmap(), None
        self.toggle = QPushButton("▴", self, objectName="heroToggle")
        self.toggle.setToolTip("Hide the banner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 17)
        layout.setSpacing(22)
        self.poster = QLabel()
        layout.addWidget(self.poster)
        column = QVBoxLayout()
        layout.addLayout(column, 1)
        column.addStretch()
        self.title = QLabel(objectName="heroTitle", wordWrap=True)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.title)
        self.source, self.time = QLabel(objectName="badge"), QLabel(objectName="badge")
        badges = row(self.source, self.time)
        badges.setObjectName("clear")
        badges.layout().addStretch()
        column.addWidget(badges)
        self.play = button("Launch", self.launch.emit, "primary")
        buttons = row(self.play, button("Configure", self.configure.emit))
        buttons.layout().addStretch()
        buttons.setObjectName("clear")
        column.addWidget(buttons)
        column.addStretch()

    def show_game(self, game, running):
        self.poster.setPixmap(rounded(game, 132, 198))
        self.title.setText(game["title"])
        self.source.setText(game.get("source") or "Added by you")
        self.time.setText(f"{game['playtime'] / 3600:.1f} h played")
        self.play.setText("Running" if running else "▶  Launch")
        self.play.setEnabled(not running)
        path = game.get("hero_path", "")
        key = (path, os.path.getmtime(path)) if os.path.isfile(path) else None
        if key != self.key:  # decode large banners only when they change
            self.key, self.art, self.scaled = key, QPixmap(path) if key else QPixmap(), QPixmap()
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.toggle.move(self.width() - 40, 10)

    def paintEvent(self, e):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, self.width(), self.height(), 18, 18)
        painter.setClipPath(clip)
        shade = QLinearGradient(0, 0, self.width(), 0)
        if self.art.isNull():  # dark glass with an accent glow
            shade.setColorAt(0, QColor(15, 18, 24, 225))
            shade.setColorAt(1, QColor(30, 36, 50, 190))
            painter.fillRect(self.rect(), shade)
            glow = QRadialGradient(self.width() * 0.82, 0, self.width() * 0.45)
            colour = qol.accent()
            colour.setAlpha(70)
            glow.setColorAt(0, colour)
            colour.setAlpha(0)
            glow.setColorAt(1, colour)
            painter.fillRect(self.rect(), glow)
            return
        ratio = self.devicePixelRatioF()
        target = QSize(round(self.width() * ratio), round(self.height() * ratio))
        fit = self.art.size().scaled(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        if self.scaled.size() != fit:
            self.scaled = self.art.scaled(fit, Qt.AspectRatioMode.IgnoreAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)
            self.scaled.setDevicePixelRatio(ratio)
        painter.drawPixmap(QPointF((target.width() - fit.width()) / 2 / ratio,
                                   (target.height() - fit.height()) / 2 / ratio), self.scaled)
        shade.setColorAt(0, QColor(15, 18, 24, 235))
        shade.setColorAt(1, QColor(15, 18, 24, 64))
        painter.fillRect(self.rect(), shade)


class MainWindow(Extras, QMainWindow):
    NAV = ["All Games", "Favorites", "Recently Played", "Auto-Detect / Scan", "Settings"]
    FILTERS = ["All", "Steam", "Installed / Folder", "Favorites"]

    def __init__(self):
        super().__init__()
        self.lib = Library()
        self.sessions = Sessions(self.lib)
        self.cards, self.columns, self.tab, self.filter = [], 0, 0, 0
        self.detecting, self.job, self.selected = False, None, ""
        self.setWindowTitle("Kestrel Launcher")
        self.resize(1280, 860)
        body = QWidget()
        self.setCentralWidget(body)
        outer = QHBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QFrame(objectName="sidebar")
        side.setFixedWidth(210)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(14, 20, 14, 14)
        nav.addWidget(QLabel("◆  Kestrel Launcher", objectName="logo"))
        nav.addSpacing(18)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(self.NAV):
            pill = QPushButton(name, objectName="nav", checkable=True, checked=i == 0)
            self.tabs.addButton(pill, i)
            nav.addWidget(pill)
        self.tabs.idClicked.connect(self.show_tab)
        nav.addStretch()
        hardware = QFrame(objectName="hardware")
        stats = QVBoxLayout(hardware)
        stats.setSpacing(4)
        self.badges = [QLabel(f"{n} …") for n in ("CPU", "RAM", "GPU", "VRAM", "Temp")]
        for badge in self.badges:
            stats.addWidget(badge)
        nav.addWidget(hardware)
        outer.addWidget(side)

        main = QWidget()
        layout = QVBoxLayout(main)
        layout.setContentsMargins(22, 18, 14, 0)
        layout.setSpacing(12)
        outer.addWidget(main, 1)
        self.search = QLineEdit(placeholderText="Search games", objectName="search", clearButtonEnabled=True)
        self.search.textChanged.connect(lambda _: self.refresh())
        self.sort = combo(["Recently Played", "Most Played", "Alphabetical"], self.lib.data["sort"])
        self.sort.currentIndexChanged.connect(self.change_sort)
        self.toolbar = row(self.search, self.sort, button("Fetch Missing Covers", self.fetch_covers))
        layout.addWidget(self.toolbar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack)
        self.scroll = QScrollArea(widgetResizable=True)
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 8, 12)
        column.setSpacing(12)
        self.hero = Hero()
        self.hero.launch.connect(lambda: self.with_selected(self.launch))
        self.hero.configure.connect(lambda: self.with_selected(self.configure))
        self.hero.toggle.clicked.connect(lambda _=False: self.set_banner(False))
        column.addWidget(self.hero)
        self.peek = False
        self.expand = button("▾  Show banner", lambda: self.set_banner(True), "heroToggleWide")
        column.addWidget(self.expand, alignment=Qt.AlignmentFlag.AlignRight)
        self.filters = QButtonGroup(self)
        pills = []
        for i, name in enumerate(self.FILTERS):
            pill = QPushButton(name, objectName="filter", checkable=True, checked=i == 0)
            self.filters.addButton(pill, i)
            pills.append(pill)
        self.filters.idClicked.connect(self.set_filter)
        self.filter_row = row(*pills)
        self.filter_row.layout().addStretch()
        column.addWidget(self.filter_row)
        holder = QWidget()
        self.grid = QGridLayout(holder)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setSpacing(14)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        column.addWidget(holder, 1)
        self.scroll.setWidget(content)
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self.page("Find games", (
            ("Auto-Detect Games", self.auto_detect, "Find Steam, Epic and other installed games."),
            ("Fetch All Missing Covers", self.fetch_covers, "Download art for games that have none."),
            ("Add Folder", self.add_root, "Scan a folder of your own."),
            ("Rescan Folders", self.rescan, "Check your added folders again."),
            ("Add Game", self.add_game, "Pick a single .exe."))))
        self.stack.addWidget(self.page("Settings", (
            ("Cover API Key", self.set_key, "Optional SteamGridDB key."),
            ("Fetch All Missing Covers", self.fetch_covers, "Download art for games that have none."),
            ("Restore Hidden Games", self.unhide, "Let detection find games you removed."),
            ("Reset Firewall Rules", self.reset_rules, "Remove every block this launcher added."))))

        self.monitor = HardwareMonitor()
        self.monitor.updated.connect(lambda values: [b.setText(v) for b, v in zip(self.badges, values)])
        self.monitor.start()
        self.timer = QTimer(self, interval=2000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.setup_extras()
        self.refresh()
        QTimer.singleShot(400, self.auto_detect if not self.lib.data["games"] else self.fetch_covers)

    def tick(self):
        if self.sessions.poll():
            if not self.sessions.active and not self.isVisible():
                self.restore()
            self.refresh()
            self.show_stats()

    def page(self, heading, actions):
        widget = QWidget(objectName="panel")
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        column = QVBoxLayout(widget)
        column.setAlignment(Qt.AlignmentFlag.AlignTop)
        column.setSpacing(12)
        column.addWidget(QLabel(heading, objectName="heroTitle"))
        for text, slot, note in actions:
            item = button(text, slot)
            item.setFixedWidth(230)
            column.addWidget(row(item, QLabel(note, objectName="muted")))
        return widget

    def show_tab(self, index):
        self.tab = index
        self.stack.setCurrentIndex(max(0, index - 2))
        self.toolbar.setVisible(index < 3)
        self.sort.setVisible(index != 2)
        self.filter_row.setVisible(index == 0)
        self.filter = 0
        self.filters.button(0).setChecked(True)
        self.show_stats()
        self.refresh()

    def set_filter(self, index):
        self.filter = index
        self.refresh()

    def visible_games(self):
        text = self.search.text().strip().lower()
        games = [g for g in self.lib.data["games"] if text in g["title"].lower()]
        if self.tab == 1 or self.filter == 3:
            games = [g for g in games if g["favorite"]]
        if self.filter >= len(self.FILTERS):
            tag = self.lib.data["tags"][self.filter - len(self.FILTERS)]
            games = [g for g in games if tag in g["tags"]]
        if self.filter in (1, 2):
            games = [g for g in games if (g.get("source") == "Steam") == (self.filter == 1)]
        order = self.lib.data["sort"]
        if self.tab == 2:
            games = [g for g in games if g["last_played"]]
            order = "Recently Played"
        key = {"Recently Played": lambda g: (-g["last_played"], g["title"].lower()),
               "Most Played": lambda g: (-g["playtime"], g["title"].lower())}.get(
                   order, lambda g: g["title"].lower())
        return sorted(games, key=key)

    def current(self):
        games = self.lib.data["games"]
        chosen = next((g for g in games if g["id"] == self.selected), None)
        return chosen or max(games, key=lambda g: g["last_played"], default=None)

    def with_selected(self, action):
        game = self.current()
        if game:
            action(game)

    def show_hero(self):
        game = self.current()
        shown = self.lib.data["show_hero"] or self.peek
        self.hero.setVisible(bool(game) and shown)
        self.expand.setVisible(bool(game) and not shown)
        if game:
            self.hero.show_game(game, game["id"] in self.sessions.active)

    def select(self, game):
        self.selected = game["id"]
        self.show_hero()
        self.scroll.verticalScrollBar().setValue(0)

    def configure(self, game):
        GameDialog(self, game).exec()

    def refresh(self):
        self.sync_background()
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.show_hero()
        self.cards = []
        for game in self.visible_games():
            card = Card(game, game["id"] in self.sessions.active, qol.DENSITY[self.lib.data["density"]],
                        self.lib.data["badges"])
            for signal, action in ((card.selected, self.select), (card.configure, self.configure),
                                   (card.play, self.launch), (card.star, self.toggle_star)):
                # deferred, because these actions can rebuild the grid that owns the card
                signal.connect(lambda a=action, g=game: QTimer.singleShot(0, lambda: a(g)))
            self.cards.append(card)
        self.columns = 0
        self.arrange()
        if not self.cards:
            self.grid.addWidget(QLabel("Looking for installed games…" if self.detecting else
                                       "No games here yet.", objectName="muted"), 0, 0)

    def arrange(self):
        columns = max(1, (self.scroll.viewport().width() - 16) // (qol.DENSITY[self.lib.data["density"]] + 38))
        if columns != self.columns:
            self.columns = columns
            for i, card in enumerate(self.cards):
                self.grid.addWidget(card, i // columns, i % columns)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.arrange)

    def showEvent(self, e):
        super().showEvent(e)
        self.sync_background()
        QTimer.singleShot(0, self.arrange)

    def launch(self, game):
        try:
            warnings = self.sessions.start(game)
        except Exception as e:
            QMessageBox.warning(self, "That did not work", str(e))
            return
        self.selected = game["id"]
        if warnings:
            QMessageBox.information(self, "Game started", "\n".join(warnings))
        self.refresh()
        self.after_launch()

    def toggle_star(self, game):
        game["favorite"] = not game["favorite"]
        self.lib.save()
        self.refresh()

    def fetch_covers(self):
        if self.job and self.job.isRunning():
            self.statusBar().showMessage("Already fetching covers.", 4000)
            return
        missing = [g for g in self.lib.data["games"]
                   if needs_cover(g) or not os.path.isfile(g.get("hero_path", ""))]
        if not missing:
            self.statusBar().showMessage("Every game has a cover and banner.", 4000)
            return
        for g in missing:
            if g["cover"] and not os.path.isfile(g["cover"]):
                g["cover"] = ""
        self.job = CoverJob(missing, self.lib.data["sgdb_key"])
        self.job.progress.connect(lambda i, n: self.statusBar().showMessage(f"Fetching covers {i} of {n}…"))
        self.job.got.connect(self.set_cover)
        self.job.got_hero.connect(self.set_hero)
        self.job.finished.connect(lambda: self.statusBar().showMessage(
            f"Added {self.job.found} covers and {self.job.banners} banners.", 8000))
        self.job.start()

    def set_cover(self, game_id, path, icon):
        for g in self.lib.data["games"]:
            if g["id"] == game_id:
                g["cover"], g["icon_cover"] = path, icon
                self.lib.save()
                self.refresh()

    def set_hero(self, game_id, path):
        for g in self.lib.data["games"]:
            if g["id"] == game_id:
                g["hero_path"] = path
                self.lib.save()
                self.show_hero()

    def auto_detect(self):
        if self.detecting:
            return
        self.detecting = True
        self.statusBar().showMessage("Looking for installed games…")
        self.refresh()

        def done(result, error):
            self.detecting = False
            if error:
                self.refresh()
                QMessageBox.warning(self, "Detection failed", str(error))
                return
            found, warnings = result
            self.statusBar().showMessage(f"Added {self.merge(found)} games."
                                         + (f" Skipped: {'; '.join(warnings)}" if warnings else ""), 8000)
            self.fetch_covers()
        Task(detector.detect, done)

    def merge(self, found):
        added = 0
        for item in found:
            if item["exe"].lower() in self.lib.data["hidden"]:
                continue
            game = self.lib.add(item["exe"], item["title"])
            if not game:
                continue
            added += 1
            game.update(source=item["source"], appid=item["appid"])
            if item["cover"]:
                try:
                    COVERS.mkdir(exist_ok=True)
                    game["cover"] = str(shutil.copy2(item["cover"], COVERS / f"{game['id']}.jpg"))
                except OSError:
                    pass
        self.lib.save()
        self.refresh()
        return added

    def change_sort(self):
        self.lib.data["sort"] = self.sort.currentData()
        self.lib.save()
        self.refresh()

    def add_game(self):
        path, _ = QFileDialog.getOpenFileName(self, "Add game", "", "Programs (*.exe)")
        if path and self.lib.add(path):
            self.lib.save()
            self.refresh()
            self.fetch_covers()

    def add_root(self):
        path = QFileDialog.getExistingDirectory(self, "Folder that holds your games")
        if path:
            if path not in self.lib.data["roots"]:
                self.lib.data["roots"].append(path)
                self.lib.save()
            self.rescan()

    def rescan(self):
        roots = [r for r in self.lib.data["roots"] if os.path.isdir(r)]
        if not roots:
            self.statusBar().showMessage("Add a folder first.", 4000)
            return
        self.statusBar().showMessage("Scanning…")

        def done(found, error):
            if error:
                QMessageBox.warning(self, "Scan failed", str(error))
                return
            added = self.merge([{"exe": os.path.normpath(e), "title": n, "source": "Folder", "appid": "",
                                 "cover": ""} for e, n in found])
            self.statusBar().showMessage(f"Added {added} games.", 5000)
            self.fetch_covers()
        Task(lambda: [item for r in roots for item in scan(r)], done)

    def unhide(self):
        self.lib.data["hidden"] = []
        self.lib.save()
        self.auto_detect()

    def reset_rules(self):
        def done(_, error):
            QMessageBox.information(self, "Firewall", str(error) if error else "Launcher rules removed.")
        Task(ping_tool.reset_rules, done)

    def set_key(self):
        text, ok = QInputDialog.getText(self, "SteamGridDB key", "Optional free API key.",
                                        QLineEdit.EchoMode.Normal, self.lib.data["sgdb_key"])
        if ok:
            self.lib.data["sgdb_key"] = text.strip()
            self.lib.save()

    def closeEvent(self, e):
        self.sessions.poll()
        if self.sessions.active and QMessageBox.question(
                self, "A game is running", "Close anyway? Playtime stops counting now.") \
                != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        self.sessions.restore_power()
        self.sessions.restore_boost()
        self.pad.enable(False)
        self.tray.hide()
        self.monitor.stop()
        self.bg.set_source(live_bg.OFF)
        if self.job:
            self.job.stop = True
        self.hide()
        if self.job:
            self.job.wait()
        for task in list(Task.running):
            task.wait()
        e.accept()
        QApplication.quit()
