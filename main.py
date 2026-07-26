"""
Dokka Auto-Importer — main entry point (Windows system tray app).

Run this file (or the compiled .exe) to launch the application.
A tray icon appears in the notification area; right-click for the menu.
"""

import logging
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

from dokka_importer_graph import (
    CONFIG_FILE,
    _BASE_DIR,
    load_config,
    config_is_complete,
    setup_logging,
    Watcher,
)
from settings_gui import SettingsWindow

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tray icon image (generated programmatically — no external image file needed)
# ---------------------------------------------------------------------------

def _make_tray_icon(active: bool) -> Image.Image:
    """
    Blue circle with a white "D" shape.
    Green tint when active, grey when inactive.
    """
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    fill_color = (0, 140, 60, 255) if active else (120, 120, 120, 255)   # green / grey
    draw.ellipse([2, 2, size - 2, size - 2], fill=fill_color)

    # D-shape: vertical bar + filled half-ellipse, minus inner ellipse
    draw.rectangle([14, 14, 24, 50], fill="white")
    draw.pieslice([14, 14, 54, 50], start=-90, end=90, fill="white")
    draw.ellipse([24, 22, 46, 42], fill=fill_color)

    return img


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

class DokkaApp:
    def __init__(self):
        self._watcher = Watcher()
        self._icon: pystray.Icon | None = None
        self._root: tk.Tk | None = None
        self._settings_open = False

    # ------------------------------------------------------------------
    # Tray icon
    # ------------------------------------------------------------------

    def _build_menu(self) -> pystray.Menu:
        status_text = "● פעיל" if self._watcher.is_running else "○ לא פעיל"
        return pystray.Menu(
            pystray.MenuItem(status_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("הגדרות...", self._on_open_settings),
            pystray.MenuItem("פתח קובץ לוג", self._on_open_log),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("יציאה", self._on_quit),
        )

    def _refresh_icon(self) -> None:
        if self._icon:
            self._icon.icon = _make_tray_icon(self._watcher.is_running)
            self._icon.menu = self._build_menu()
            tooltip = (
                "Dokka Auto-Importer — פעיל"
                if self._watcher.is_running
                else "Dokka Auto-Importer — לא פעיל (פתח הגדרות)"
            )
            self._icon.title = tooltip

    # ------------------------------------------------------------------
    # Tray callbacks (run in pystray's thread — must delegate to tk)
    # ------------------------------------------------------------------

    def _on_open_settings(self, icon=None, item=None):
        if self._root:
            self._root.after(0, self._do_open_settings)

    def _on_open_log(self, icon=None, item=None):
        log_file = _BASE_DIR / "dokka_importer.log"
        if log_file.exists():
            try:
                subprocess.Popen(["notepad.exe", str(log_file)])
            except Exception as exc:
                log.error("Cannot open log: %s", exc)
        else:
            log.info("Log file does not exist yet: %s", log_file)

    def _on_quit(self, icon=None, item=None):
        log.info("Quit requested.")
        self._watcher.stop()
        if self._icon:
            self._icon.stop()
        if self._root:
            self._root.after(0, self._root.destroy)

    # ------------------------------------------------------------------
    # Settings window (always opened from tkinter main thread)
    # ------------------------------------------------------------------

    def _do_open_settings(self) -> None:
        if self._settings_open:
            return
        self._settings_open = True
        try:
            def on_save(new_cfg: dict) -> None:
                self._start_watcher(new_cfg)

            def on_close():
                self._settings_open = False

            win = SettingsWindow(self._root, on_save=on_save)
            win.show()
        except Exception as exc:
            log.error("Failed to open settings window: %s", exc)
            self._settings_open = False
        # Track when the window closes
        if hasattr(win, "_win") and win._win.winfo_exists():
            win._win.protocol("WM_DELETE_WINDOW", lambda: (on_close(), win._win.destroy()))
            win._win.bind("<Destroy>", lambda _: on_close())
        else:
            on_close()

    # ------------------------------------------------------------------
    # Watcher lifecycle
    # ------------------------------------------------------------------

    def _start_watcher(self, cfg: dict) -> None:
        try:
            self._watcher.start(cfg)
            log.info("Watcher (re)started.")
        except Exception as exc:
            log.error("Failed to start watcher: %s", exc)
        finally:
            self._refresh_icon()

    def _try_start_watcher_from_disk(self) -> None:
        try:
            cfg = load_config()
        except Exception as exc:
            log.error("Failed to load config.json: %s", exc)
            if self._root:
                self._root.after(600, self._do_open_settings)
            return
        ok, _ = config_is_complete(cfg)
        if ok:
            self._start_watcher(cfg)
        else:
            log.info("Config incomplete — open Settings to configure.")
            # Auto-open settings on first launch
            if self._root:
                self._root.after(600, self._do_open_settings)

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self) -> None:
        setup_logging()
        log.info("Dokka Auto-Importer starting ...")

        # Hidden tkinter root — provides the event loop for the settings window
        self._root = tk.Tk()
        self._root.withdraw()
        self._root.title("Dokka Auto-Importer")

        # Build tray icon (runs in a daemon thread)
        self._icon = pystray.Icon(
            "DokkaImporter",
            _make_tray_icon(active=False),
            "Dokka Auto-Importer — מאתחל...",
            menu=self._build_menu(),
        )

        tray_thread = threading.Thread(target=self._icon.run, daemon=True, name="tray")
        tray_thread.start()

        # Try to start the watcher once the tray is ready
        self._root.after(500, self._try_start_watcher_from_disk)

        # tkinter event loop — keeps the process alive and handles UI callbacks
        try:
            self._root.mainloop()
        finally:
            self._watcher.stop()
            log.info("Dokka Auto-Importer stopped.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    DokkaApp().run()
