# Qdek

**v 1.0** · Built by **Syed Mehsher**

Qdek turns your trackpad edges into a quick deck. Hold a key, slide an edge, done.

- **Four edge slide strips** (`Top`, `Bottom`, `Left`, `Right`): Volume, Brightness, Vertical Scroll, Horizontal Scroll, Media Scrub, Zoom, Switch Tabs, Switch Desktop, Brush Size (Photoshop/Figma), Timeline Scrub (Premiere/CapCut/DaVinci).
- **Four corner buttons** (`Top-Left`, `Top-Right`, `Bottom-Left`, `Bottom-Right`): Play/Pause, Next/Previous Track, Mute, Screenshot Snip (auto clipboard), plus Copy, Paste, Undo, Redo, New/Close/Reopen Tab, Fullscreen, Task View, Show Desktop, Clipboard History, Emoji Picker, and Lock PC.
- **1:1 live synced trackpad mirror** scaled directly from your touchpad's real physical HID dimensions in millimeters.

## Run

Double-click `launch.bat` (launches silently without a console), or run:

```powershell
python main.py
```

For Windows Startup launch in the background: toggle **Run on startup** inside **Settings**.

## Requirements

- Windows 10 / 11 with a **Precision Touchpad** (HID Usage Page `0x0D`, Usage `0x05`)
- Python 3.10+ with dependencies from `requirements.txt` (`pywebview`, `pystray`, `Pillow`, `pywin32`, `websockets`)
- Microsoft Edge WebView2 Runtime (preinstalled on Windows 11 and modern Windows 10)

## Controls & Safety

- Default hold key is **`Left Ctrl`**, suppressed while held so scrolling edges won't trigger Ctrl+scroll zoom. You can switch to **`Right Ctrl`**, **`CapsLock`** (with **`Shift + CapsLock`** to toggle CapsLock normally), **`Right Alt`**, **`F13`**, or any custom key in **Controls**.
- Optional **Pause / Resume Shortcut** (disabled by default, default combo **`Ctrl+Shift+P`**) can be enabled and customized in **Controls**.
- Press **`Esc`** while holding the activation key to force-release Control Mode.
- External USB / Bluetooth mice keep working normally while the hold key is active (toggleable in **Controls**).

## Contributing

Contributions are welcome. If you would like to improve Qdek, please open an issue to discuss your idea, or fork the repository and submit a pull request. Bug reports, feature suggestions, documentation improvements, and testing on different Windows laptops are especially appreciated. If Qdek is useful to you, please star the repository and follow the project for updates.

GitHub: https://github.com/mehsher/qdek
