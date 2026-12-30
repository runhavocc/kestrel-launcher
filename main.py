"""Entry point. --play <id> launches one game; --smoke opens the window, then closes it."""
import ctypes
import sys
import tempfile
import traceback
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMessageBox

import qol
import ui_main

NAME = "KestrelLauncher-instance"


def report(kind, value, trace):
    text = "".join(traceback.format_exception(kind, value, trace))
    (qol.ROOT / "error.log").write_text(text, "utf-8")
    if sys.stderr:
        print(text, file=sys.stderr)
    if "--smoke" not in sys.argv:
        QMessageBox.critical(None, "Kestrel Launcher error", f"{value}\n\nDetails are in error.log.")


def main():
    # own taskbar identity, so Windows shows our icon instead of Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KestrelLauncher")
    app = QApplication(sys.argv)
    app.setApplicationName("Kestrel Launcher")
    app.setWindowIcon(QIcon(str(qol.make_icon())))
    app.setQuitOnLastWindowClosed(False)  # the window may be hidden in the tray
    sys.excepthook = report
    smoke = "--smoke" in sys.argv
    play = sys.argv[sys.argv.index("--play") + 1] if "--play" in sys.argv[:-1] else ""
    server = None
    if not smoke:  # one instance only, so two copies never overwrite library.json
        socket = QLocalSocket()
        socket.connectToServer(NAME)
        if socket.waitForConnected(400):
            socket.write((play or "show").encode())
            socket.waitForBytesWritten(1000)
            return 0
        server = QLocalServer()
        server.listen(NAME)
    else:
        temp = Path(tempfile.mkdtemp())
        ui_main.LIBRARY, ui_main.COVERS = temp / "library.json", temp / "covers"
    window = ui_main.MainWindow()
    window.show()

    def incoming():
        connection = server.nextPendingConnection()

        def read():
            message = bytes(connection.readAll()).decode(errors="ignore")
            window.restore() if message == "show" else window.launch_by_id(message)
        connection.readyRead.connect(read)
        if connection.bytesAvailable():
            read()

    if server:
        server.newConnection.connect(incoming)
    if play:
        QTimer.singleShot(0, lambda: window.launch_by_id(play))
    if smoke:
        def check():
            print("window visible:", window.isVisible(), "|", "|".join(b.text() for b in window.badges))
            print("detected:", [(g["title"], g["source"], g["exe"], bool(g["cover"])) for g in window.lib.data["games"]])
            window.close()
        QTimer.singleShot(25000, check)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
