<p align="center">
  <img src="ui/qdek-logo.png" alt="Qdek logo" width="120">
</p>

<h1 align="center">Qdek</h1>

<p align="center">
  <strong>v1.0 · Built by Syed Mehsher</strong>
</p>

<p align="center">
  Your trackpad edges, upgraded to a deck.<br>
  Hold a key, slide an edge, done.
</p>

Qdek turns the four edges and four corners of your Windows laptop trackpad into a quick control deck. No extra hardware, no macro pad to carry. The centre of the trackpad stays free for normal cursor work, and the physical seam between the trackpad and the laptop body tells your finger where the edge is without looking down.

## ✨ Features

- 🎚️ **Four edge slide strips** (Top, Bottom, Left, Right), each assignable to: Volume, Brightness, Vertical Scroll, Horizontal Scroll, Media Scrub, Zoom, Switch Tabs, Switch Desktop, Brush Size (Photoshop/Figma), or Timeline Scrub (Premiere/CapCut/DaVinci).
- 🔘 **Four corner buttons** (Top-Left, Top-Right, Bottom-Left, Bottom-Right), each assignable to: Play/Pause, Next/Previous Track, Mute, Screenshot Snip (auto clipboard), Copy, Paste, Undo, Redo, New/Close/Reopen Tab, Fullscreen, Task View, Show Desktop, Clipboard History, Emoji Picker, or Lock PC.
- 🪞 **1:1 live synced trackpad mirror**, scaled directly from your touchpad's real physical HID dimensions in millimeters, so what you see on screen matches your finger exactly.
- ✋ **Hold-to-activate**: controls work only while you hold the activation key. Release it and your trackpad is completely normal again.
- 🎯 **Calibration**: trace the trackpad once so Qdek learns its exact size and edges.
- 🌙 **Runs quietly in the background** with a system tray icon, optional start with Windows, and a close popup to minimise to tray or exit fully.
- 💬 **Built-in feedback**: "It worked" leads you to star the project, "Report a problem" copies a privacy-safe diagnostic report (Windows version, laptop model, touchpad and driver details) and opens a prefilled GitHub issue. No silent tracking, nothing is sent unless you submit it yourself.

## 🚀 Run

1. Install the dependencies:

```powershell
pip install -r requirements.txt
```

2. Double-click `launch.bat` (launches silently without a console), or run:

```powershell
python main.py
```

For Windows Startup launch in the background, toggle **Run on startup** inside **Settings**.

## 📋 Requirements

- Windows 10 / 11 with a **Precision Touchpad** (HID Usage Page `0x0D`, Usage `0x05`)
- Python 3.10+ with dependencies from `requirements.txt` (`pywebview`, `pystray`, `Pillow`, `pywin32`, `websockets`)
- Microsoft Edge WebView2 Runtime (preinstalled on Windows 11 and modern Windows 10)

Tested on HP Victus (ELAN Precision Touchpad). Tested Qdek on your laptop? Use "It worked" or "Report a problem" inside the app, it fills your system details for you.

## 🛡️ Controls & Safety

- Default hold key is **Left Ctrl**, suppressed while held so scrolling edges won't trigger Ctrl+scroll zoom. You can switch to **Right Ctrl**, **CapsLock** (with **Shift + CapsLock** to toggle CapsLock normally), **Right Alt**, **F13**, or any custom key in **Controls**.
- Optional **Pause / Resume Shortcut** (disabled by default, default combo **Ctrl+Shift+P**) can be enabled and customized in **Controls**.
- Press **Esc** while holding the activation key to force-release Control Mode.
- External USB / Bluetooth mice keep working normally while the hold key is active (toggleable in **Controls**).

## 🤝 Contributing

Contributions are welcome. If you would like to improve Qdek, please open an issue to discuss your idea, or fork the repository and submit a pull request. Bug reports, feature suggestions, documentation improvements, and testing on different Windows laptops are especially appreciated. If Qdek is useful to you, please star the repository and follow the project for updates.

GitHub: https://github.com/mehsher/qdek
