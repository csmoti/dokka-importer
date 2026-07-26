"""
Settings window for Dokka Auto-Importer.
Built with tkinter (included in Python — no extra dependency).
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Callable

from dokka_importer_graph import load_config, save_config, config_is_complete, DEFAULT_CONFIG


def _add_context_menu(entry: tk.Entry | ttk.Entry) -> None:
    """Add right-click Cut/Copy/Paste context menu to an Entry widget."""
    menu = tk.Menu(entry, tearoff=0)
    menu.add_command(label="גזור",  command=lambda: entry.event_generate("<<Cut>>"))
    menu.add_command(label="העתק", command=lambda: entry.event_generate("<<Copy>>"))
    menu.add_command(label="הדבק", command=lambda: entry.event_generate("<<Paste>>"))

    def _show(event):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    entry.bind("<Button-3>", _show)

# Human-readable labels for each config field
_LABELS = {
    "tenant_id":      "Tenant ID",
    "client_id":      "Client ID",
    "client_secret":  "Client Secret",
    "sender_mailbox": "תיבת מייל שולחת",
    "dokka_email":    "כתובת מייל Dokka",
    "watch_folder":   "תיקיית מעקב",
}

_SECTIONS = [
    ("Microsoft Entra ID (App Registration)", ["tenant_id", "client_id", "client_secret"]),
    ("Dokka",                                  ["sender_mailbox", "dokka_email"]),
    ("תיקיות",                                 ["watch_folder"]),
]

_FOLDER_FIELDS  = {"watch_folder"}
_SECRET_FIELDS  = {"client_secret"}
_TOOLTIP_TEXTS  = {
    "tenant_id":      "Entra admin center → App registrations → Overview → Directory (tenant) ID",
    "client_id":      "Entra admin center → App registrations → Overview → Application (client) ID",
    "client_secret":  "Entra → Certificates & secrets → New client secret → Value",
    "sender_mailbox": "תיבת Exchange שממנה יישלחו המיילים (חייבת להיות קיימת)",
    "dokka_email":    "Dokka → Company Settings → כתובת הייבוא של החברה",
    "watch_folder":   "התיקייה שאליה העובדים גוררים קבצים (נסרקת רקורסיבית) — קבצים שיישלחו יקבלו את הסיומת ״נשלח לדוקה״, וקבצים שנכשלו יקבלו ״נכשל״",
}


class _Tooltip:
    """Simple tooltip on hover."""
    def __init__(self, widget: tk.Widget, text: str):
        self._widget = widget
        self._text = text
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show)
        widget.bind("<Leave>", self._hide)

    def _show(self, _event=None):
        x = self._widget.winfo_rootx() + 20
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        self._tip = tk.Toplevel(self._widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        lbl = tk.Label(
            self._tip, text=self._text, justify="left",
            background="#ffffe0", relief="solid", borderwidth=1,
            font=("Segoe UI", 9), wraplength=320,
        )
        lbl.pack()

    def _hide(self, _event=None):
        if self._tip:
            self._tip.destroy()
            self._tip = None


class SettingsWindow:
    """
    Modal settings window.
    Call .show() to open it; it blocks until the user closes it.
    on_save is called (with the new cfg dict) when the user clicks Save.
    """

    def __init__(self, parent: tk.Tk | tk.Toplevel, on_save: Callable[[dict], None] | None = None):
        self._parent = parent
        self._on_save = on_save
        self._entries: dict[str, tk.StringVar] = {}
        self._secret_visible = False

    # ------------------------------------------------------------------
    def show(self) -> None:
        cfg = load_config()

        win = tk.Toplevel(self._parent)
        win.title("Dokka Auto-Importer — הגדרות")
        win.resizable(False, False)
        win.grab_set()          # modal
        win.focus_force()

        # Try to set DPI awareness so the window isn't blurry on high-DPI screens
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        style = ttk.Style(win)
        style.theme_use("vista")

        outer = ttk.Frame(win, padding=16)
        outer.pack(fill="both", expand=True)

        # ---------- build sections ----------
        for section_title, fields in _SECTIONS:
            sec_frame = ttk.LabelFrame(outer, text=section_title, padding=(12, 6))
            sec_frame.pack(fill="x", pady=(0, 10))
            sec_frame.columnconfigure(1, weight=1)

            for row_idx, field in enumerate(fields):
                label_text = _LABELS[field]
                var = tk.StringVar(value=cfg.get(field, ""))
                self._entries[field] = var

                lbl = ttk.Label(sec_frame, text=label_text + ":", width=22, anchor="e")
                lbl.grid(row=row_idx, column=0, sticky="e", padx=(0, 8), pady=4)

                if field in _FOLDER_FIELDS:
                    row_frame = ttk.Frame(sec_frame)
                    row_frame.grid(row=row_idx, column=1, sticky="ew", pady=4)
                    row_frame.columnconfigure(0, weight=1)

                    entry = ttk.Entry(row_frame, textvariable=var, width=42)
                    entry.grid(row=0, column=0, sticky="ew")
                    _add_context_menu(entry)

                    browse_btn = ttk.Button(
                        row_frame, text="📁 עיון",
                        command=lambda v=var: self._browse(v),
                        width=8,
                    )
                    browse_btn.grid(row=0, column=1, padx=(6, 0))

                elif field in _SECRET_FIELDS:
                    row_frame = ttk.Frame(sec_frame)
                    row_frame.grid(row=row_idx, column=1, sticky="ew", pady=4)
                    row_frame.columnconfigure(0, weight=1)

                    entry = ttk.Entry(row_frame, textvariable=var, width=42, show="•")
                    entry.grid(row=0, column=0, sticky="ew")
                    self._secret_entry = entry
                    _add_context_menu(entry)

                    toggle_btn = ttk.Button(
                        row_frame, text="הצג",
                        command=lambda e=entry: self._toggle_secret(e),
                        width=6,
                    )
                    toggle_btn.grid(row=0, column=1, padx=(6, 0))

                else:
                    entry = ttk.Entry(sec_frame, textvariable=var, width=48)
                    entry.grid(row=row_idx, column=1, sticky="ew", pady=4)
                    _add_context_menu(entry)

                # Tooltip on the label
                if field in _TOOLTIP_TEXTS:
                    _Tooltip(lbl, _TOOLTIP_TEXTS[field])

        # ---------- status bar ----------
        self._status_var = tk.StringVar()
        status_lbl = ttk.Label(outer, textvariable=self._status_var,
                               foreground="#666", font=("Segoe UI", 9))
        status_lbl.pack(fill="x", pady=(0, 8))

        # ---------- buttons ----------
        btn_frame = ttk.Frame(outer)
        btn_frame.pack(fill="x")

        ttk.Button(btn_frame, text="בטל", command=win.destroy, width=10).pack(side="right", padx=(6, 0))
        ttk.Button(btn_frame, text="שמור", command=lambda: self._save(win), width=12).pack(side="right")

        # Center window on screen
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")

        self._win = win

    # ------------------------------------------------------------------
    def _browse(self, var: tk.StringVar) -> None:
        path = filedialog.askdirectory(title="בחר תיקייה", initialdir=var.get() or "/")
        if path:
            # Convert forward slashes to backslashes for Windows display
            var.set(path.replace("/", "\\"))

    def _toggle_secret(self, entry: ttk.Entry) -> None:
        entry.config(show="" if entry.cget("show") == "•" else "•")

    def _save(self, win: tk.Toplevel) -> None:
        cfg = load_config()

        for field, var in self._entries.items():
            cfg[field] = var.get().strip()

        ok, missing = config_is_complete(cfg)
        if not ok:
            labels = [_LABELS.get(f, f) for f in missing]
            messagebox.showerror(
                "שדות חסרים",
                "אנא מלא את השדות הבאים:\n\n• " + "\n• ".join(labels),
                parent=win,
            )
            return

        save_config(cfg)
        self._status_var.set("✔ ההגדרות נשמרו.")

        if self._on_save:
            self._on_save(cfg)

        win.after(800, win.destroy)
