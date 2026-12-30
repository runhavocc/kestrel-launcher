"""MainWindow extras: settings, tags, stats, random pick, tray and controller actions."""
import os
import random

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                             QMenu, QMessageBox, QPushButton, QScrollArea, QSystemTrayIcon, QWidget)

import live_bg
import qol
import theme_manager

DEFAULTS = {"theme": "Cyber Cyan", "density": "Standard", "badges": True, "tray": False, "gamepad": False,
            "tags": ["Multiplayer", "Story / Singleplayer", "Modded", "VR", "Indie"], "suspended": [],
            "background": "Deep Space Galaxy", "wallpaper": "", "show_hero": True}


class Extras:
    def setup_extras(self):
        data = self.lib.data
        self.apply_style()  # before icons and cards
        self.bg = live_bg.LiveBackgroundWidget(self.centralWidget(),
                                               lambda text: self.statusBar().showMessage(text, 8000))
        self.bg.set_source(data["background"], data["wallpaper"])
        self.sessions.changed = self.sync_background  # pause the instant a game starts
        page = self.stack.widget(2)
        column = page.layout()
        column.addWidget(QLabel("Theme & Appearance", objectName="cardTitle"))
        form = QFormLayout()
        for label, key, options in (("Theme", "theme", qol.THEMES), ("Poster grid", "density", qol.DENSITY)):
            box = QComboBox()
            box.addItems(list(options))
            box.setCurrentText(data[key])
            box.currentTextChanged.connect(lambda v, k=key: self.set_option(k, v))
            box.setFixedWidth(230)
            form.addRow(label, box)
            setattr(self, key + "_box", box)
        self.background_box = QComboBox()
        self.background_box.addItems(live_bg.NAMES)
        self.background_box.setCurrentText(data["background"])
        self.background_box.currentTextChanged.connect(self.set_background)
        self.background_box.setFixedWidth(230)
        form.addRow("Live background", self.background_box)
        choose = QPushButton("Choose Wallpaper File")
        choose.setFixedWidth(230)
        choose.clicked.connect(lambda _=False: self.choose_wallpaper())
        form.addRow("", choose)
        self.hero_box = QCheckBox("Show Featured Hero Banner")
        self.hero_box.setChecked(data["show_hero"])
        self.hero_box.toggled.connect(self.set_banner)
        form.addRow(self.hero_box)
        for text, key in (("Show playtime badges on posters", "badges"),
                          ("Minimize to tray while a game is running", "tray"),
                          ("Controller navigation (XInput)", "gamepad")):
            box = QCheckBox(text)
            box.setChecked(data[key])
            box.toggled.connect(lambda v, k=key: self.set_option(k, v))
            form.addRow(box)
        column.addLayout(form)
        for text, slot in (("Create Desktop Shortcut", self.make_shortcut), ("Add Collection", self.add_tag),
                           ("Delete Collection", self.delete_tag)):
            button = QPushButton(text)
            button.setFixedWidth(230)
            button.clicked.connect(lambda _=False, s=slot: s())
            column.addWidget(button)
        self.stats = QLabel(objectName="stats")
        column.addWidget(self.stats)
        index = self.stack.indexOf(page)
        self.stack.removeWidget(page)
        area = QScrollArea(widgetResizable=True)
        area.setWidget(page)
        self.stack.insertWidget(index, area)

        self.dice = QPushButton("🎲  Surprise Me")
        self.dice.clicked.connect(lambda _=False: self.surprise())
        self.toolbar.layout().insertWidget(1, self.dice)

        self.tray = QSystemTrayIcon(self)
        menu = QMenu(self)
        menu.aboutToShow.connect(lambda: self.fill_tray(menu))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: why == QSystemTrayIcon.ActivationReason.Trigger and self.restore())
        self.tray_icon()
        self.tray.show()

        self.pad = qol.Gamepad(self)
        self.pad.pressed.connect(self.on_pad)
        self.pad.enable(data["gamepad"])
        self.build_filters()
        self.show_stats()
        self.suite_theme = theme_manager.Watcher(self)
        self.suite_theme.changed.connect(self.from_suite)
        self.suite_theme.check()

    def from_suite(self, shared):
        if all(self.lib.data[k] == v for k, v in shared.items()):
            return
        self.lib.data.update(shared)
        self.lib.save()
        for box, key in ((self.theme_box, "theme"), (self.background_box, "background")):
            box.blockSignals(True)
            box.setCurrentText(shared[key])
            box.blockSignals(False)
        self.apply_style()
        self.tray_icon()
        self.bg.set_source(shared["background"], shared["wallpaper"])
        self.sync_background()
        self.refresh()

    def set_option(self, key, value):
        self.lib.data[key] = value
        self.lib.save()
        if key == "theme":
            self.apply_style()
            self.tray_icon()
            theme_manager.publish(self.lib.data, library=False)
        if key == "gamepad":
            self.pad.enable(value)
        self.refresh()

    # ---- live background ----
    def apply_style(self):
        data = self.lib.data
        QApplication.instance().setStyleSheet(
            qol.stylesheet(data["theme"], data["background"] != live_bg.OFF))

    def set_background(self, name):
        if name == live_bg.CUSTOM and not os.path.isfile(self.lib.data["wallpaper"]):
            if not self.choose_wallpaper():
                self.background_box.setCurrentText(self.lib.data["background"])
            return
        self.lib.data["background"] = name
        self.lib.save()
        theme_manager.publish(self.lib.data, library=False)
        self.apply_style()
        self.bg.set_source(name, self.lib.data["wallpaper"])
        self.sync_background()
        self.refresh()

    def choose_wallpaper(self):
        path, _ = QFileDialog.getOpenFileName(self, "Wallpaper", self.lib.data["wallpaper"],
                                              "Video or GIF (*.mp4 *.webm *.gif)")
        if not path:
            return False
        self.lib.data["wallpaper"] = path
        if self.background_box.currentText() == live_bg.CUSTOM:
            self.set_background(live_bg.CUSTOM)
        else:
            self.background_box.setCurrentText(live_bg.CUSTOM)
        return True

    def sync_background(self):
        self.bg.set_paused(bool(self.sessions.active) or not self.isVisible() or self.isMinimized())

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "bg"):
            self.sync_background()

    def hideEvent(self, e):
        super().hideEvent(e)
        if hasattr(self, "bg"):
            self.sync_background()

    def set_banner(self, on):
        self.peek = False
        self.hero_box.blockSignals(True)
        self.hero_box.setChecked(on)
        self.hero_box.blockSignals(False)
        self.set_option("show_hero", on)

    def show_stats(self):
        games = self.lib.data["games"]
        top = max(games, key=lambda g: g["playtime"], default=None)
        best = f"{top['title']} ({top['playtime'] / 3600:.1f} h)" if top and top["playtime"] else "Nothing played yet"
        self.stats.setText(f"Most played: {best}\nTotal library hours: {sum(g['playtime'] for g in games) / 3600:.1f}\n"
                           f"Total games: {len(games)}")

    # ---- collections ----
    def build_filters(self):
        for old in self.filters.buttons():
            self.filters.removeButton(old)
            old.deleteLater()
        layout = self.filter_row.layout()
        while layout.count():
            layout.takeAt(0)
        names = self.FILTERS + self.lib.data["tags"]
        self.filter = min(self.filter, len(names) - 1)
        for i, name in enumerate(names):
            pill = QPushButton(name.replace("&", "&&"), objectName="filter", checkable=True,
                               checked=i == self.filter)
            self.filters.addButton(pill, i)
            layout.addWidget(pill)
        layout.addStretch()

    def add_tag(self, name=None):
        if name is None:
            name, ok = QInputDialog.getText(QApplication.activeModalWidget() or self, "Add collection",
                                            "Collection name")
            if not ok:
                return ""
        name = name.strip()
        if name and name not in self.lib.data["tags"]:
            self.lib.data["tags"].append(name)
            self.lib.save()
            self.build_filters()
        return name

    def delete_tag(self):
        if not self.lib.data["tags"]:
            return
        name, ok = QInputDialog.getItem(self, "Delete collection", "Games are kept.", self.lib.data["tags"], 0, False)
        if ok:
            self.lib.data["tags"].remove(name)
            for g in self.lib.data["games"]:
                if name in g["tags"]:
                    g["tags"].remove(name)
            self.lib.save()
            self.filter = 0
            self.build_filters()
            self.refresh()

    # ---- random pick ----
    def surprise(self):
        pool = self.visible_games()
        if not pool:
            self.statusBar().showMessage("No games in this filter.", 4000)
            return
        self.dice.setEnabled(False)
        self.peek = True  # show the pick even if the banner is hidden

        def roll(step):
            game = random.choice(pool)
            self.selected = game["id"]
            self.show_hero()
            self.scroll.verticalScrollBar().setValue(0)
            if step < 11:
                QTimer.singleShot(50 + step * 22, lambda: roll(step + 1))
            else:
                self.dice.setEnabled(True)
                self.hero.play.setFocus()
                self.statusBar().showMessage(f"Surprise: {game['title']}. Select Launch to play.", 8000)
        roll(0)

    # ---- tray and shortcuts ----
    def tray_icon(self):
        icon = QIcon(str(qol.make_icon()))
        self.tray.setIcon(icon)
        self.tray.setToolTip("Kestrel Launcher")
        self.setWindowIcon(icon)

    def fill_tray(self, menu):
        menu.clear()
        recent = sorted((g for g in self.lib.data["games"] if g["last_played"]),
                        key=lambda g: -g["last_played"])[:5]
        for game in recent:
            action = QAction(game["title"].replace("&", "&&"), menu)
            action.triggered.connect(lambda _=False, g=game: self.launch(g))
            menu.addAction(action)
        if not recent:
            menu.addAction("No recent games").setEnabled(False)
        menu.addSeparator()
        menu.addAction("Open launcher", self.restore)
        menu.addAction("Quit", self.close)

    def restore(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)  # keeps maximized
        self.show()
        self.raise_()
        self.activateWindow()

    def after_launch(self):
        if self.lib.data["tray"] and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()

    def make_shortcut(self):
        try:
            path = qol.launcher_shortcut()
        except Exception as e:
            QMessageBox.warning(self, "That did not work", str(e))
            return
        QMessageBox.information(self, "Shortcut created", path)

    def launch_by_id(self, game_id):
        game = next((g for g in self.lib.data["games"] if g["id"] == game_id), None)
        if game:
            self.launch(game)
        else:
            self.restore()
            QMessageBox.warning(self, "Shortcut", "That game is no longer in your library.")

    # ---- controller ----
    def on_pad(self, name):
        modal = QApplication.activeModalWidget()
        if modal:
            if name == "b" and modal.isActiveWindow():
                modal.reject()
            return
        if not self.isActiveWindow():
            return
        if name == "b":
            self.tabs.button(0).click()
        elif name in ("lb", "rb"):
            if self.tab == 0:
                count = len(self.filters.buttons())
                self.filters.button((self.filter + (1 if name == "rb" else -1)) % count).click()
        elif self.cards and self.tab < 3:
            focused = QApplication.focusWidget()
            index = self.cards.index(focused) if focused in self.cards else -1
            if name == "a":
                if index < 0:
                    self.with_selected(self.launch)
                elif self.selected == self.cards[index].game_id:
                    self.with_selected(self.launch)
                else:
                    self.selected = self.cards[index].game_id
                    self.show_hero()
                return
            step = {"left": -1, "right": 1, "up": -self.columns, "down": self.columns}[name]
            index = 0 if index < 0 else max(0, min(len(self.cards) - 1, index + step))
            self.cards[index].setFocus()
            self.scroll.ensureWidgetVisible(self.cards[index])
