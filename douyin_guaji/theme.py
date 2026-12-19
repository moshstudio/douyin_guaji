"""Tk 桌面界面共用的深色配色、控件与提示框。"""
import sys
import tkinter as tk
from tkinter import ttk

WINDOW = "#131821"
PANEL = "#1C2431"
WELL = "#0F141D"
LINE = "#333E50"
INK = "#F3F5FA"
MUTED = "#AAB7CA"
FAINT = "#7F8DA2"
ACCENT = "#FF7489"
LIVE = "#66DFDE"
WARNING = "#F3C77C"
SUCCESS = "#87DAAE"
STEP = "#BFB5F6"
HOVER = "#293548"
SELECTION = "#344967"

UI = ("Microsoft YaHei UI", 11)
SMALL = ("Microsoft YaHei UI", 10)
LABEL = (*UI, "bold")
HEADING = ("Microsoft YaHei UI", 17, "bold")
ROOM = ("Microsoft YaHei UI", 24, "bold")
PRIZE = ("Microsoft YaHei UI", 15, "bold")
COUNTDOWN = ("Microsoft YaHei UI", 18, "bold")
MONO = ("Consolas", 11)


def configure(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        ".", background=WINDOW, foreground=INK, font=UI,
        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, focuscolor=LIVE,
    )
    style.configure("TButton", background=PANEL, padding=(12, 6), width=-6, relief="solid")
    style.map(
        "TButton",
        foreground=[("disabled", FAINT)],
        background=[("disabled", WINDOW), ("pressed", SELECTION), ("active", HOVER)],
        bordercolor=[("focus", LIVE)],
        lightcolor=[("pressed", LINE)], darkcolor=[("pressed", LINE)],
        relief=[],
    )
    style.configure(
        "Primary.TButton", background=ACCENT, foreground="#281319", font=LABEL,
        bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", WINDOW), ("pressed", "#F9617A"), ("active", "#FF9AAC")],
        bordercolor=[("focus", LIVE), ("disabled", LINE)],
        lightcolor=[("disabled", LINE)], darkcolor=[("disabled", LINE)],
        focuscolor=[("!disabled", "#281319")],
    )
    style.configure("TNotebook", borderwidth=0, tabmargins=0)
    style.configure("TNotebook.Tab", background=WINDOW, foreground=MUTED, padding=(14, 8))
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL), ("active", HOVER)],
        foreground=[("selected", INK), ("active", INK)],
        lightcolor=[("selected", LIVE), ("!selected", LINE)],
        padding=[],
    )
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(
            name, background=PANEL, padding=(4, 5), indicatorsize=14,
            indicatormargin=(1, 0, 7, 0), indicatorbackground=WELL,
            upperbordercolor=FAINT, lowerbordercolor=FAINT,
        )
        style.map(
            name, background=[("active", HOVER)],
            indicatorbackground=[("selected", LIVE)],
            indicatorforeground=[("selected", WELL)],
        )
    style.configure(
        "TSpinbox", fieldbackground=WELL, background=PANEL, insertcolor=INK,
        arrowcolor=MUTED, selectbackground=SELECTION, selectforeground=INK,
        padding=(7, 4), arrowsize=11,
    )
    style.map("TSpinbox", bordercolor=[("focus", LIVE)], arrowcolor=[("active", INK)])
    style.layout("Vertical.TScrollbar", [
        ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"sticky": "nswe"}),
        ]}),
    ])
    style.configure(
        "Vertical.TScrollbar", background=LINE, troughcolor=WELL,
        borderwidth=0, arrowsize=10, gripcount=0, relief="flat",
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("disabled", WELL), ("active", FAINT)],
        bordercolor=[("disabled", WELL)],
        lightcolor=[("disabled", WELL)],
        darkcolor=[("disabled", WELL)],
    )
    use_dark_titlebar(root)


def use_dark_titlebar(window):
    """在支持的 Windows 版本上使用系统深色标题栏。"""
    if sys.platform != "win32":
        return

    def on_map(event):
        if event.widget != window:
            return
        import ctypes
        from ctypes import wintypes

        try:
            hwnd = int(window.wm_frame(), 16)
            enabled = wintypes.BOOL(True)
            set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
            for attribute in (20, 19):
                if set_attribute(wintypes.HWND(hwnd), attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0:
                    break
        except (AttributeError, OSError, ValueError, tk.TclError):
            pass

    window.bind("<Map>", on_map, add="+")


def button(parent, text, command, *, primary=False):
    widget = ttk.Button(
        parent, text=text, command=command, cursor="hand2",
        style="Primary.TButton" if primary else "TButton",
    )
    widget.bind("<Return>", lambda _event: widget.invoke())
    return widget


def listbox(parent, **options):
    wrap = tk.Frame(parent, bg=WELL, highlightbackground=LINE, highlightthickness=1)
    wrap.pack(fill="both", expand=True)
    listing = tk.Listbox(
        wrap, bd=0, highlightthickness=1, highlightbackground=WELL, highlightcolor=LIVE,
        activestyle="underline", font=UI, fg=INK, bg=WELL,
        selectbackground=SELECTION, selectforeground=INK, exportselection=False,
        **options,
    )
    scroll = ttk.Scrollbar(wrap, command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y", padx=(2, 4), pady=4)
    listing.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=5)
    return listing


def dialog(parent, title):
    window = tk.Toplevel(parent, bg=WINDOW)
    window.title(title)
    window.transient(parent)
    use_dark_titlebar(window)
    return window


def dialog_heading(parent, title, caption=None, *, wraplength=420):
    heading = tk.Frame(parent, bg=WINDOW)
    heading.pack(fill="x", padx=20, pady=(16, 12))
    tk.Label(heading, text=title, bg=WINDOW, fg=INK, font=HEADING).pack(anchor="w")
    detail = None
    if caption:
        detail = tk.Label(
            heading, text=caption, bg=WINDOW, fg=MUTED, font=SMALL,
            wraplength=wraplength, justify="left", anchor="w",
        )
        detail.pack(fill="x", pady=(4, 0))
        detail.bind("<Configure>", lambda event: detail.configure(wraplength=event.width))
    return detail


def center_dialog(window, parent):
    parent.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - window.winfo_width()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - window.winfo_height()) // 2
    window.geometry(f"+{x}+{y}")


def message(parent, title, text, *, confirm_text=None):
    """显示提示，关闭后恢复父对话框的焦点与模态状态。"""
    previous_grab = parent.grab_current()
    previous_focus = parent.focus_get()
    window = dialog(parent, title)
    window.resizable(False, False)
    dialog_heading(window, title)
    tk.Label(
        window, text=text, fg=INK, bg=WINDOW, font=UI,
        wraplength=360, justify="left", anchor="w",
    ).pack(fill="x", padx=20, pady=(0, 12))
    bar = tk.Frame(window, bg=WINDOW)
    bar.pack(fill="x", padx=20, pady=(0, 16))
    accepted = False

    def accept():
        nonlocal accepted
        accepted = True
        window.destroy()

    main_button = button(bar, confirm_text or "知道了", accept, primary=True)
    main_button.pack(side="right")
    focus = main_button
    if confirm_text:
        focus = button(bar, "取消", window.destroy)
        focus.pack(side="right", padx=(0, 8))
    window.bind("<Escape>", lambda _event: window.destroy())
    center_dialog(window, parent)
    window.grab_set()
    focus.focus_set()
    parent.wait_window(window)
    if previous_grab is not None and previous_grab.winfo_exists():
        previous_grab.grab_set()
    if previous_focus is not None and previous_focus.winfo_exists():
        previous_focus.focus_set()
    return accepted
