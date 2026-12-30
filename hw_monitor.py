"""Background polling of CPU, RAM and NVIDIA GPU stats."""
import subprocess
import threading

import psutil
from PyQt6.QtCore import QThread, pyqtSignal

from ping_tool import NO_WINDOW


def gpu_stats():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=NO_WINDOW, check=True).stdout
        load, used, total, temp = [x.strip() for x in out.splitlines()[0].split(",")]
        return [f"GPU {load}%", f"VRAM {float(used) / 1024:.1f} / {float(total) / 1024:.1f} GB",
                f"Temp {float(temp):.0f} °C"]
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return ["GPU n/a", "VRAM n/a", "Temp n/a"]


class HardwareMonitor(QThread):
    updated = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self._stop = threading.Event()

    def run(self):
        psutil.cpu_percent()
        while not self._stop.wait(2):
            ram = psutil.virtual_memory()
            self.updated.emit([f"CPU {psutil.cpu_percent():.0f}%",
                               f"RAM {ram.used / 2**30:.1f} / {ram.total / 2**30:.1f} GB", *gpu_stats()])

    def stop(self):
        self._stop.set()
        self.wait(5000)
