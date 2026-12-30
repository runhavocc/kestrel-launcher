<p align="center"><img src="logo.png" width="128" alt="Kestrel Launcher logo"></p>

<h1 align="center">Kestrel Launcher</h1>

<p align="center">
  <a href="https://github.com/runhavocc/kestrel-launcher/releases"><img src="https://img.shields.io/github/downloads/runhavocc/kestrel-launcher/total?color=22d3ee&label=Downloads" alt="Downloads"></a>
  <img src="https://img.shields.io/badge/100%25-Open%20Source-22d3ee" alt="100% Open Source">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL%20v3-blue" alt="License: GPL v3"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Platform-Windows%2011-0078d4" alt="Platform: Windows 11">
</p>

A Windows game launcher built with PyQt6. It finds your installed games, shows them as a poster grid and tracks playtime.

<p align="center"><img src="demo.gif" width="960" alt="Kestrel Launcher demo"></p>

**[Download Windows 64-bit `.exe` (No Python Required)](https://github.com/runhavocc/kestrel-launcher/releases/latest)**

Extract the zip. To link the suite apps, extract every zip into the same parent folder. The build is unsigned, so SmartScreen may warn: choose **More info**, then **Run anyway**.

![Kestrel Launcher screenshot](screenshot.png)

## 100% open source

The entire codebase is free and open source under the GNU GPL v3, and the full source code is in this repository. It has **zero telemetry** and **no launcher account**. It goes online for cover art (see [Privacy](#privacy)) and the ping tester.

## Features

- **Auto-detection** from Steam, Epic Games, the Windows registry, common game folders and shortcuts, plus folders you add yourself.
- **Cover and hero banner art** from several sources: SteamGridDB (optional API key), Steam, Wikipedia and Bing for covers, with the `.exe` icon as a last resort; Steam and Bing for wide banners.
- **Graphics config tweaker** for common settings in `.ini`, `.cfg` and `.json` files. The previous file is kept as `.bak`.
- **Server region selector and ping tester.** Pings go to nearby public cloud endpoints, so they are estimates, not the game's real servers. Optional per-program Windows Firewall blocks (asks for administrator approval).
- **Save backup and restore** as zip files.
- **Animated backgrounds** rendered with OpenGL (galaxy, ocean, forest, aurora grid), or your own MP4, WebM or GIF. Animation pauses while a launched game is running and while the launcher is minimized.
- **Themes**, poster sizes, collections, a random game picker, system tray support and desktop shortcuts.
- **Launch options:** graphics API and window arguments, FPS cap arguments, CPU priority, power plan, memory trim and pausing browsers.
- **Controller navigation** (XInput).
- **Live hardware monitor** for CPU and RAM. GPU, VRAM and temperature need an NVIDIA card (`nvidia-smi`).

## Requirements

- Windows 10 or 11
- Python 3.10 or newer

## Quick start

```
git clone https://github.com/runhavocc/kestrel-launcher.git
cd kestrel-launcher
pip install -r requirements.txt
python main.py
```

You can also double-click `launch.bat`.

The first run scans for games and downloads art. Your library is saved in `library.json` and art in `covers/`, both next to the program.

If you package the app as an `.exe`, put `styles.qss` and `launcher.ico` in the same folder as the executable.

## Privacy

Fetching art sends game names to Steam, Wikipedia, Bing and (if you add a key) SteamGridDB. A SteamGridDB key is stored as plain text in `library.json`, so do not share that file. Downloaded artwork belongs to its owners.

## Anti-cheat safety

Games protected by anti-cheat such as **Easy Anti-Cheat, BattlEye or Vanguard** may treat tampering as cheating. For those games:

- Do not edit their `.ini` or `.cfg` files with the launcher, and leave the region rewrite option off.
- Do not add firewall blocks for them.
- Be cautious with custom launch arguments, and check the game's terms of service.

The launcher does not detect anti-cheat for you. Use these features at your own risk.

## License

[GNU General Public License v3.0](LICENSE), matching the GPL licensing of PyQt6.

## FAQ

### Why does Windows SmartScreen warn on the `.exe`?

The builds are unsigned. Code-signing certificates typically cost $100-300+ a year, and this is a free open-source project. SmartScreen warns about unsigned or little-known downloads; choose **More info**, then **Run anyway**. The full Python source code is in this repository, so you can read it or run the app from source instead.

## Why This vs. Paid/Bloated Apps

| | Kestrel Launcher | Typical paid or account-based launcher |
|---|---|---|
| Price | Free | Free tier or paid |
| Account | None | Often required |
| Telemetry | None | Common |
| Source code | Public, GPL v3 | Usually closed |
| Games from several stores in one grid | Yes | Varies |
| Goes online for | Cover art and ping tests | Store, accounts, ads or analytics |

The right-hand column describes common patterns, not any particular product.

## Part of the Kestrel Suite

| App | What it does | Windows build |
|---|---|---|
| [**Kestrel Launcher**](https://github.com/runhavocc/kestrel-launcher) | Game library that finds installed games and tracks playtime | [Download](https://github.com/runhavocc/kestrel-launcher/releases/latest) |
| [**Kestrel Hub**](https://github.com/runhavocc/kestrel-hub) | One window to launch, stop and theme the suite | [Download](https://github.com/runhavocc/kestrel-hub/releases/latest) |
| [**KestrelClip**](https://github.com/runhavocc/kestrel-clip) | Instant replay with FFmpeg and NVENC | [Download](https://github.com/runhavocc/kestrel-clip/releases/latest) |
| [**KestrelBoost**](https://github.com/runhavocc/kestrel-boost) | Process priority, power plan and RAM tool for gaming | [Download](https://github.com/runhavocc/kestrel-boost/releases/latest) |
| [**KestrelCut**](https://github.com/runhavocc/kestrel-cut) | Local AI prompt video editor | [Download](https://github.com/runhavocc/kestrel-cut/releases/latest) |
