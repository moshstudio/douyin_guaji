"""挂机窗口：开始、暂停、继续、重新开始，显示当前直播间，并显示运行记录。

关闭窗口默认隐藏到托盘；彻底退出请托盘右键「退出」。
"""
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageEnhance

from douyin_guaji import control
from douyin_guaji.paths import stop_bundled_adb
from douyin_guaji.runner import run

# 夜里看直播的控制台：黑台面，页面是一点冷紫的纸。只有「开始」用抖音红，运行中用青色。
_STAGE = "#121014"
_PAPER = "#F4F1F6"
_CARD = "#FFFFFF"
_LINE = "#E3DCE8"
_INK = "#1C1722"
_MUTED = "#8A8194"
_FAINT = "#C4BCCE"
_ACCENT = "#FE2C55"
_LIVE = "#3EE0EA"


def _resource_path(*parts):
    """源码与打包后都能找到 assets。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS"))
    else:
        base = Path(__file__).resolve().parent.parent
    return base.joinpath(*parts)


def _load_icon_image():
    for name in ("fudai_icon.png", "fudai.ico"):
        path = _resource_path("assets", name)
        if path.is_file():
            return Image.open(path)
    return None


def _dim_icon(image):
    """同一张图标压暗，透明处保持不动。"""
    image = image.convert("RGBA")
    red, green, blue, alpha = image.split()
    rgb = Image.merge("RGB", (red, green, blue))
    rgb = ImageEnhance.Brightness(rgb).enhance(0.42)
    red, green, blue = rgb.split()
    return Image.merge("RGBA", (red, green, blue, alpha))


def _tray_icon_images():
    """运行中用原色，没在跑用暗色。"""
    source = _load_icon_image()
    if source is None:
        source = Image.new("RGBA", (64, 64), (254, 44, 85, 255))
    original = source.convert("RGBA")
    return original, _dim_icon(original)


class _LineQueue:
    """把 print 收成一行一行，交给窗口显示。"""

    def __init__(self, lines):
        self.lines = lines
        self._buffer = ""
        self.encoding = "utf-8"
        self._write_lock = threading.Lock()

    def write(self, data):
        if not data:
            return 0
        with self._write_lock:
            self._buffer += str(data).replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                if line.strip():
                    self.lines.put(line)
            return len(data)

    def flush(self):
        with self._write_lock:
            if self._buffer.strip():
                self.lines.put(self._buffer)
                self._buffer = ""

    def isatty(self):
        return False


class _KeywordEditor(tk.Frame):
    """一条一条添加、删除；按住某一条拖动可以调整顺序。"""

    def __init__(self, parent, items, reset_items=None):
        super().__init__(parent, bg=_PAPER)
        self._reset_items = list(reset_items) if reset_items else None
        self._drag_index = None
        self._drag_y = 0
        self._drag_job = None
        wrap = tk.Frame(self, bg=_CARD, highlightbackground=_LINE, highlightthickness=1)
        wrap.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            wrap, bd=0, highlightthickness=0, activestyle="none",
            font=("Microsoft YaHei UI", 11), fg=_INK, bg=_CARD,
            selectbackground=_STAGE, selectforeground="#ffffff",
            selectmode="extended", exportselection=False, cursor="hand2",
        )
        scroll = ttk.Scrollbar(wrap, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)
        for item in items:
            self.listbox.insert("end", item)

        row = tk.Frame(self, bg=_PAPER)
        row.pack(fill="x", pady=(8, 0))
        self.entry = tk.Entry(
            row, font=("Microsoft YaHei UI", 11), fg=_INK, bg=_CARD,
            relief="flat", highlightthickness=1, highlightbackground=_LINE,
            highlightcolor=_ACCENT,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", self.add_text)
        tk.Button(
            row, text="添加", command=self.add_text,
            font=("Microsoft YaHei UI", 10), fg="#ffffff", bg=_ACCENT,
            activeforeground="#ffffff", activebackground=_ACCENT,
            relief="flat", padx=12, pady=4, cursor="hand2",
        ).pack(side="left", padx=(8, 0))
        tk.Button(
            row, text="删除", command=self.delete_selected,
            font=("Microsoft YaHei UI", 10), fg=_INK, bg=_CARD,
            activeforeground=_INK, activebackground=_LINE,
            relief="flat", highlightthickness=1, highlightbackground=_LINE,
            padx=12, pady=4, cursor="hand2",
        ).pack(side="left", padx=(8, 0))
        if self._reset_items is not None:
            tk.Button(
                row, text="重置", command=self.reset_items,
                font=("Microsoft YaHei UI", 10), fg=_INK, bg=_CARD,
                activeforeground=_INK, activebackground=_LINE,
                relief="flat", highlightthickness=1, highlightbackground=_LINE,
                padx=12, pady=4, cursor="hand2",
            ).pack(side="left", padx=(8, 0))
        self.listbox.bind("<Delete>", self.delete_selected)
        self.listbox.bind("<ButtonPress-1>", self._drag_start)
        self.listbox.bind("<B1-Motion>", self._drag_motion)
        self.listbox.bind("<ButtonRelease-1>", self._drag_stop)

    def _drag_start(self, event):
        # 按住 Shift / Ctrl 仍是多选，不改顺序。
        if event.state & 0x0005:
            self._drag_index = None
            return
        size = self.listbox.size()
        index = self.listbox.nearest(event.y) if size else None
        bbox = self.listbox.bbox(index) if index is not None else None
        if bbox is None or not (bbox[1] <= event.y <= bbox[1] + bbox[3]):
            self._drag_index = None
            return
        self._drag_index = index
        self._drag_y = event.y
        self.listbox.focus_set()
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.activate(index)
        self.listbox.selection_anchor(index)
        self._schedule_drag_scroll()
        return "break"

    def _drag_motion(self, event):
        if self._drag_index is None:
            return
        self._drag_y = event.y
        self._place_drag(self.listbox.nearest(event.y))
        return "break"

    def _drag_stop(self, _event):
        self._drag_index = None
        if self._drag_job is not None:
            self.after_cancel(self._drag_job)
            self._drag_job = None

    def _schedule_drag_scroll(self):
        if self._drag_job is not None:
            self.after_cancel(self._drag_job)
        self._drag_job = self.after(50, self._drag_scroll)

    def _drag_scroll(self):
        self._drag_job = None
        if self._drag_index is None:
            return
        height = self.listbox.winfo_height()
        y = self._drag_y
        if y < 18:
            self.listbox.yview_scroll(-1, "units")
            self._place_drag(self.listbox.nearest(max(y, 0)))
        elif y > height - 18:
            self.listbox.yview_scroll(1, "units")
            self._place_drag(self.listbox.nearest(min(max(y, 0), height - 1)))
        self._schedule_drag_scroll()

    def _place_drag(self, target):
        source = self._drag_index
        size = self.listbox.size()
        if source is None or size <= 1:
            return
        target = max(0, min(size - 1, int(target)))
        if target == source:
            return
        text = self.listbox.get(source)
        self.listbox.delete(source)
        self.listbox.insert(target, text)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(target)
        self.listbox.activate(target)
        self.listbox.selection_anchor(target)
        self.listbox.see(target)
        self._drag_index = target

    def items(self):
        return [str(item).strip() for item in self.listbox.get(0, "end") if str(item).strip()]

    def add_text(self, _event=None):
        text = self.entry.get().strip()
        if not text:
            return "break"
        existing = self.items()
        if text in existing:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(existing.index(text))
            self.listbox.see(existing.index(text))
            self.entry.delete(0, "end")
            return "break"
        self.listbox.insert("end", text)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set("end")
        self.listbox.see("end")
        self.entry.delete(0, "end")
        return "break"

    def delete_selected(self, _event=None):
        selected = list(self.listbox.curselection())
        if not selected:
            return "break"
        for index in reversed(selected):
            self.listbox.delete(index)
        return "break"

    def reset_items(self):
        if not self._reset_items:
            return
        if not messagebox.askyesno(
            "重置评论",
            f"恢复为预置的 {len(self._reset_items)} 条评论？点保存后才会写入。",
            parent=self.winfo_toplevel(),
        ):
            return
        self.listbox.delete(0, "end")
        for item in self._reset_items:
            self.listbox.insert("end", item)
        self.listbox.see(0)


class App:
    def __init__(self):
        self.lines = queue.Queue()
        self.worker = None
        self.tray = None
        self._tray_icons = None
        self._tray_lit = None
        self._exiting = False
        self._shutdown_watch = False
        self._shutdown_watch_gen = 0
        self.root = tk.Tk()
        self.root.title("抖音福袋挂机")
        self.root.geometry("820x640")
        self.root.minsize(760, 520)
        self.root.configure(bg=_PAPER)
        self._style_widgets()
        self._set_window_icon()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self._minimize_to_tray)
        self._setup_tray()
        self._apply_state()
        self.root.after(200, self._pump)
        control.set_device_chooser(self._choose_device)

    def _style_widgets(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            return
        style.configure("TNotebook", background=_PAPER, borderwidth=0)
        style.configure(
            "TNotebook.Tab", background=_CARD, foreground=_MUTED,
            padding=(14, 7), font=("Microsoft YaHei UI", 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", _CARD)],
            foreground=[("selected", _ACCENT)],
        )
        style.configure(
            "Vertical.TScrollbar", background=_LINE, troughcolor=_PAPER,
            borderwidth=0, arrowsize=12,
        )

    def _set_window_icon(self):
        ico = _resource_path("assets", "fudai.ico")
        if ico.is_file():
            try:
                self.root.iconbitmap(default=str(ico))
            except tk.TclError:
                pass
        png = _resource_path("assets", "fudai_icon.png")
        if png.is_file():
            try:
                self._icon_photo = tk.PhotoImage(file=str(png))
                self.root.iconphoto(True, self._icon_photo)
            except tk.TclError:
                pass

    def _setup_tray(self):
        try:
            import pystray
        except ImportError:
            print("未安装 pystray，关闭窗口将直接退出")
            self.root.protocol("WM_DELETE_WINDOW", self._quit_app)
            return

        self._tray_icons = _tray_icon_images()
        self._tray_lit = False

        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self._tray_show, default=True),
            pystray.MenuItem("退出", self._tray_quit),
        )
        self.tray = pystray.Icon("douyin_guaji", self._tray_icons[1], "抖音福袋挂机", menu)
        threading.Thread(target=self.tray.run, name="tray", daemon=True).start()

    def _build(self):
        header = tk.Frame(self.root, bg=_STAGE, padx=22, pady=18)
        header.pack(fill="x")
        top = tk.Frame(header, bg=_STAGE)
        top.pack(fill="x")
        tk.Label(
            top, text="福袋挂机", fg=_MUTED, bg=_STAGE,
            font=("Microsoft YaHei UI", 11),
        ).pack(side="left")
        self.status = tk.Label(
            top, text="未开始", fg=_MUTED, bg=_STAGE,
            font=("Microsoft YaHei UI", 11),
        )
        self.status.pack(side="right")

        room_row = tk.Frame(header, bg=_STAGE)
        room_row.pack(fill="x", pady=(12, 0))
        self.switch_button = tk.Button(
            room_row, text="切换直播间", command=self._open_room_switch,
            font=("Microsoft YaHei UI", 10),
            fg="#ffffff", bg="#2A2430", activeforeground="#ffffff", activebackground="#3A3342",
            relief="flat", padx=12, pady=5, cursor="hand2",
            highlightthickness=0, bd=0,
        )
        self.switch_button.pack(side="right")
        self.room_label = tk.Label(
            room_row, text="未在直播间", fg="#ffffff", bg=_STAGE,
            font=("Microsoft YaHei UI", 18, "bold"), anchor="w",
        )
        self.room_label.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._switch_dialog = None

        tk.Frame(self.root, bg=_ACCENT, height=3).pack(fill="x")

        actions = tk.Frame(self.root, bg=_PAPER, padx=22, pady=16)
        actions.pack(fill="x")
        self.start_button = self._button(actions, "开始", self._start, "primary")
        self.pause_button = self._button(actions, "暂停", self._pause)
        self.resume_button = self._button(actions, "继续", self._resume)
        self.restart_button = self._button(actions, "重新开始", self._restart)
        self.settings_button = self._button(actions, "设置", self._open_settings)
        for button in (
            self.start_button, self.pause_button, self.resume_button,
            self.restart_button, self.settings_button,
        ):
            button.pack(side="left", padx=(0, 8))

        self._schedule_text = "23:30"
        self._schedule_dialog = None
        self._schedule_view = None
        self.schedule_slot = tk.Frame(actions, bg=_PAPER)
        self.schedule_slot.pack(side="right")
        self.schedule_button = self._button(self.schedule_slot, "定时关闭", self._open_schedule)
        self.schedule_remove = self._button(self.schedule_slot, "取消", self._cancel_schedule)
        self.schedule_label = tk.Label(
            self.schedule_slot, text="", fg=_INK, bg=_PAPER,
            font=("Microsoft YaHei UI", 12, "bold"),
        )
        self._show_schedule_view("button")

        body = tk.Frame(self.root, bg=_PAPER, padx=22, pady=0)
        body.pack(fill="both", expand=True, pady=(0, 18))
        tk.Label(
            body, text="运行记录", fg=_MUTED, bg=_PAPER,
            font=("Microsoft YaHei UI", 10),
        ).pack(anchor="w", pady=(0, 8))
        log_wrap = tk.Frame(body, bg=_CARD, highlightbackground=_LINE, highlightthickness=1)
        log_wrap.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_wrap, wrap="word", bd=0, padx=14, pady=12,
            font=("Consolas", 10), fg=_INK, bg=_CARD,
            selectbackground=_STAGE, selectforeground="#ffffff",
            spacing1=1, spacing3=2,
            state="disabled",
        )
        scroll = ttk.Scrollbar(log_wrap, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        for name, color in (
            ("调试", _MUTED),
            ("信息", _INK),
            ("成功", "#1F8A5B"),
            ("警告", "#A16207"),
            ("错误", "#E11D48"),
            ("操作", "#6D28A8"),
        ):
            self.log.tag_configure(name, foreground=color)
        self._append("点击「开始」后，运行记录会显示在这里。")
        self._append("当前直播间显示在上方；点「切换直播间」可换到设置里填写的直播间。")
        self._append("关闭窗口会最小化到托盘；彻底退出请托盘右键「退出」。")
        self._restore_schedule()

    def _button(self, parent, text, command, kind="quiet"):
        filled = kind == "primary"
        button = tk.Button(
            parent, text=text, command=command,
            font=("Microsoft YaHei UI", 11),
            fg="#ffffff" if filled else _INK,
            bg=_ACCENT if filled else _CARD,
            activeforeground="#ffffff" if filled else _INK,
            activebackground=_ACCENT if filled else _LINE,
            disabledforeground=_FAINT,
            relief="flat", padx=14, pady=7, cursor="hand2",
            highlightthickness=1,
            highlightbackground=_ACCENT if filled else _LINE,
            highlightcolor=_ACCENT if filled else _LINE,
            bd=0,
        )
        button._kind = kind
        return button

    def _set_enabled(self, button, enabled):
        filled = getattr(button, "_kind", "quiet") == "primary"
        if enabled:
            button.configure(
                state="normal",
                bg=_ACCENT if filled else _CARD,
                fg="#ffffff" if filled else _INK,
                highlightbackground=_ACCENT if filled else _LINE,
            )
        else:
            button.configure(
                state="disabled",
                bg=_CARD,
                fg=_FAINT,
                highlightbackground=_LINE,
            )

    def _apply_state(self):
        state = control.snapshot()
        active = state["active"]
        paused = state["paused"]
        if not active:
            label, color = "未开始", _MUTED
        elif paused:
            label, color = "已暂停", "#F0C36A"
        else:
            label, color = "● 运行中", _LIVE
        self.status.configure(text=label, fg=color)
        room_text, room_kind = control.room_caption(state)
        room_colors = {"room": "#ffffff", "pending": "#F0C36A", "muted": "#A89BB0"}
        self.room_label.configure(text=room_text, fg=room_colors.get(room_kind, "#ffffff"))
        self._set_enabled(self.start_button, not active)
        self._set_enabled(self.pause_button, active and not paused)
        self._set_enabled(self.resume_button, active and paused)
        self._set_enabled(self.restart_button, active)
        self._sync_tray_icon(active and not paused)

    def _sync_tray_icon(self, running):
        """运行中原色，未开始或已暂停用暗色。图标没变就不动托盘。"""
        if self.tray is None or not self._tray_icons or self._tray_lit == running:
            return
        self._tray_lit = running
        try:
            self.tray.icon = self._tray_icons[0 if running else 1]
        except Exception:
            self._tray_lit = None

    def _append(self, line):
        tag = None
        for name in ("错误", "警告", "成功", "操作", "调试", "信息"):
            if f"  {name}  " in line:
                tag = name
                break
        # 打包后界面不显示调试日志
        if tag == "调试" and getattr(sys, "frozen", False):
            return
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n", tag)
        row_count = int(self.log.index("end-1c").split(".")[0])
        if row_count > 400:
            self.log.delete("1.0", f"{row_count - 400}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _pump(self):
        if self._exiting:
            return
        while True:
            try:
                line = self.lines.get_nowait()
            except queue.Empty:
                break
            self._append(line)
        if self.worker is not None and not self.worker.is_alive():
            control.mark_active(False)
            self.worker = None
        self._sync_schedule_label()
        self._start_watch_if_due()
        self._apply_state()
        self.root.after(200, self._pump)

    def _start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        if control.shutdown_status()["stop"]:
            return
        control.clear_finished_shutdown()
        self._sync_schedule_label()
        self.worker = threading.Thread(target=self._run_worker, name="guaji", daemon=True)
        self.worker.start()

    def _run_worker(self):
        try:
            run()
        except control.ShutdownRequested:
            return
        except Exception:
            import traceback
            traceback.print_exc()

    def _pause(self):
        control.pause()

    def _resume(self):
        control.resume()

    def _restart(self):
        control.request_restart()

    def _show_schedule_view(self, mode, text=""):
        """button：只有「定时关闭」。armed：关闭时间加「取消」。status：一行状态。"""
        view = (mode, text)
        if self._schedule_view == view:
            return
        self._schedule_view = view
        for child in self.schedule_slot.pack_slaves():
            child.pack_forget()
        if mode == "armed":
            self.schedule_label.configure(text=text, fg=_INK)
            self.schedule_label.pack(side="left", padx=(0, 8))
            self.schedule_remove.pack(side="left")
            return
        if mode == "status":
            self.schedule_label.configure(text=text, fg=_ACCENT)
            self.schedule_label.pack(side="left")
            return
        self.schedule_button.pack(side="left")

    def _sync_schedule_label(self):
        info = control.shutdown_status()
        now = time.time()
        deadline = info["deadline"]
        if info["stop"] or (deadline and now >= deadline):
            self._show_schedule_view("status", "正在关闭")
            return
        if deadline:
            when = control.format_shutdown_clock(deadline)
            self._show_schedule_view("armed", f"{when} 关闭")
            return
        if info["done"]:
            control.clear_finished_shutdown()
        self._show_schedule_view("button")

    def _remember_schedule_form(self, deadline, label, text):
        from douyin_guaji.paths import load_settings, save_settings

        settings = load_settings()
        typed = str(text or "").strip().replace("：", ":")
        if any(mark in typed for mark in (":", ".")):
            settings["shutdown_mode"] = "clock"
            settings["shutdown_clock"] = typed
        elif typed.isdigit():
            settings["shutdown_mode"] = "after"
            settings["shutdown_minutes"] = int(typed)
        settings["shutdown_deadline"] = deadline
        settings["shutdown_label"] = label or ""
        save_settings(settings)

    def _clear_saved_deadline(self, gen):
        if control.generation() != gen:
            return
        from douyin_guaji.paths import load_settings, save_settings

        settings = load_settings()
        if settings.get("shutdown_deadline") is None and not settings.get("shutdown_label"):
            return
        settings["shutdown_deadline"] = None
        settings["shutdown_label"] = ""
        save_settings(settings)

    def _restore_schedule(self):
        from douyin_guaji.paths import load_settings, save_settings

        settings = load_settings()
        mode = settings.get("shutdown_mode") or "clock"
        if mode == "after":
            self._schedule_text = str(settings.get("shutdown_minutes") or 60)
        else:
            self._schedule_text = str(settings.get("shutdown_clock") or "23:30")
        deadline = settings.get("shutdown_deadline")
        label = str(settings.get("shutdown_label") or "")
        if "退出" in label or "锁屏" in label:
            label = ""
        if isinstance(deadline, (int, float)) and not isinstance(deadline, bool) and float(deadline) > time.time() + 1:
            control.schedule_shutdown(float(deadline), label, quiet=True)
        elif isinstance(deadline, (int, float)) and not isinstance(deadline, bool):
            settings["shutdown_deadline"] = None
            settings["shutdown_label"] = ""
            save_settings(settings)
        self._sync_schedule_label()

    def _open_schedule(self):
        """点「定时关闭」后弹出选择。常用时长一点即设，到点用小时和分钟。"""
        existing = self._schedule_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass

        dialog = tk.Toplevel(self.root)
        self._schedule_dialog = dialog
        dialog.title("定时关闭")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=_PAPER)
        dialog.resizable(False, False)

        saved = str(self._schedule_text or "23:30").strip().replace("：", ":")
        hour, minute, minutes = 23, 30, 60
        if ":" in saved:
            parts = saved.split(":", 1)
            if parts[0].isdigit() and parts[1].isdigit():
                hour = min(23, int(parts[0]))
                minute = min(59, int(parts[1]))
        elif saved.isdigit():
            minutes = min(1440, max(1, int(saved)))

        def close():
            self._schedule_dialog = None
            dialog.destroy()

        def use(text):
            if self._apply_schedule(text, parent=dialog):
                close()

        def chip(parent, text, command, filled=False):
            bg = _ACCENT if filled else _CARD
            fg = "#ffffff" if filled else _INK
            return tk.Button(
                parent, text=text, command=command,
                font=("Microsoft YaHei UI", 11),
                fg=fg, bg=bg, activeforeground=fg,
                activebackground=_ACCENT if filled else _LINE,
                relief="flat", padx=12, pady=8, cursor="hand2",
                highlightthickness=1,
                highlightbackground=_ACCENT if filled else _LINE,
                bd=0,
            )

        def heading(text):
            tk.Label(
                dialog, text=text, bg=_PAPER, fg=_INK,
                font=("Microsoft YaHei UI", 11, "bold"),
            ).pack(anchor="w", padx=16, pady=(14, 6))

        heading("多久后关闭")
        quick = tk.Frame(dialog, bg=_PAPER)
        quick.pack(fill="x", padx=16)
        for label, text in (("30分钟", "30"), ("1小时", "60"), ("2小时", "120"), ("3小时", "180")):
            chip(quick, label, lambda value=text: use(value)).pack(side="left", padx=(0, 8))

        later = tk.Frame(dialog, bg=_PAPER)
        later.pack(fill="x", padx=16, pady=(10, 0))
        count_box = tk.Spinbox(
            later, from_=1, to=1440, increment=5, width=5,
            font=("Microsoft YaHei UI", 14), justify="center", buttoncursor="hand2",
            bg=_CARD, fg=_INK, buttonbackground=_CARD, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=_LINE, highlightcolor=_ACCENT,
        )
        count_box.pack(side="left")
        count_box.delete(0, "end")
        count_box.insert(0, str(minutes))
        tk.Label(
            later, text="分钟后", bg=_PAPER, fg=_INK,
            font=("Microsoft YaHei UI", 11),
        ).pack(side="left", padx=(8, 0))

        def confirm_minutes():
            raw = count_box.get().strip()
            if not raw.isdigit() or int(raw) < 1:
                messagebox.showinfo("定时关闭", "请填写分钟数", parent=dialog)
                return
            use(raw)

        chip(later, "确定", confirm_minutes, filled=True).pack(side="left", padx=(12, 0))

        heading("到几点关闭")
        clocks = tk.Frame(dialog, bg=_PAPER)
        clocks.pack(fill="x", padx=16)
        for label in ("22:00", "23:00", "00:00"):
            chip(clocks, label, lambda value=label: use(value)).pack(side="left", padx=(0, 8))

        custom = tk.Frame(dialog, bg=_PAPER)
        custom.pack(fill="x", padx=16, pady=(10, 0))
        hour_box = tk.Spinbox(
            custom, from_=0, to=23, wrap=True, width=3, format="%02.0f",
            font=("Microsoft YaHei UI", 14), justify="center", buttoncursor="hand2",
            bg=_CARD, fg=_INK, buttonbackground=_CARD, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=_LINE, highlightcolor=_ACCENT,
        )
        hour_box.pack(side="left")
        tk.Label(
            custom, text=":", bg=_PAPER, fg=_INK,
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(side="left", padx=4)
        minute_box = tk.Spinbox(
            custom, from_=0, to=59, wrap=True, width=3, format="%02.0f",
            font=("Microsoft YaHei UI", 14), justify="center", buttoncursor="hand2",
            bg=_CARD, fg=_INK, buttonbackground=_CARD, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=_LINE, highlightcolor=_ACCENT,
        )
        minute_box.pack(side="left")
        for box, value in ((hour_box, hour), (minute_box, minute)):
            box.delete(0, "end")
            box.insert(0, f"{value:02d}")

        def confirm_clock():
            try:
                text = f"{int(hour_box.get()):02d}:{int(minute_box.get()):02d}"
            except ValueError:
                messagebox.showinfo("定时关闭", "请选择小时和分钟", parent=dialog)
                return
            use(text)

        chip(custom, "确定", confirm_clock, filled=True).pack(side="left", padx=(12, 0))

        dialog.bind("<Escape>", lambda _event: close())
        dialog.protocol("WM_DELETE_WINDOW", close)
        bar = tk.Frame(dialog, bg=_PAPER)
        bar.pack(fill="x", padx=16, pady=16)
        tk.Button(
            bar, text="取消", command=close,
            font=("Microsoft YaHei UI", 11), fg=_INK, bg=_CARD,
            activeforeground=_INK, activebackground=_LINE,
            relief="flat", padx=16, pady=6, cursor="hand2",
            highlightthickness=1, highlightbackground=_LINE, bd=0,
        ).pack(side="right")
        dialog.update_idletasks()
        dialog.geometry(f"+{self.root.winfo_rootx() + 48}+{self.root.winfo_rooty() + 64}")

    def _apply_schedule(self, text, parent=None):
        text = str(text or "").strip()
        try:
            deadline, label = control.parse_shutdown_text(text)
        except ValueError as exc:
            messagebox.showinfo("定时关闭", str(exc), parent=parent or self.root)
            return False
        self._schedule_text = text
        control.schedule_shutdown(deadline, label, quiet=True)
        print(f"定时：{text}")
        self._remember_schedule_form(deadline, label, text)
        self._sync_schedule_label()
        return True

    def _cancel_schedule(self):
        control.cancel_shutdown()
        self._remember_schedule_form(None, "", self._schedule_text)
        self._sync_schedule_label()

    def _start_watch_if_due(self):
        if self._shutdown_watch or self._exiting:
            return
        if not control.shutdown_due():
            return
        gen = control.generation()
        self._shutdown_watch = True
        self._shutdown_watch_gen = gen
        threading.Thread(
            target=self._watch_shutdown, args=(gen,), name="shutdown", daemon=True,
        ).start()

    def _clear_watch_flag(self, gen):
        if self._shutdown_watch_gen == gen:
            self._shutdown_watch = False

    def _watch_shutdown(self, gen):
        try:
            worker = self.worker
            if worker is not None and worker.is_alive():
                limit = time.time() + 30
                while worker.is_alive() and time.time() < limit:
                    if control.generation() != gen:
                        return
                    time.sleep(0.2)
            if control.generation() != gen or not control.begin_cleanup(gen):
                return
            try:
                self._shutdown_phone()
            except Exception as exc:
                print(f"定时关闭时出错：{exc}")
                control.note_shutdown_result("关闭失败")
            self._clear_saved_deadline(gen)
            worker = self.worker
            if worker is None or not worker.is_alive():
                control.release_shutdown_stop()
            if control.generation() != gen:
                return
            print("退出软件")
            self.root.after(0, self._quit_app)
        finally:
            try:
                self.root.after(0, lambda: self._clear_watch_flag(gen))
            except tk.TclError:
                pass

    def _shutdown_phone(self):
        from douyin_guaji.actions import Actions

        message = "关闭失败"
        try:
            actions = Actions()
            device_id = actions.device_for_shutdown()
            if not device_id:
                message = "没连上手机"
                print(message)
                return
            print("正在关闭")
            message = actions.exit_douyin_and_lock(device_id)
        except Exception as exc:
            print(f"定时关闭时出错：{exc}")
            message = "关闭失败"
        finally:
            control.note_shutdown_result(message)

    def _followed_rooms(self):
        """设置里保存的关注直播间，按添加顺序。"""
        from douyin_guaji.paths import load_setting

        raw = load_setting("followed_lives") or []
        if not isinstance(raw, list):
            return []
        rooms = []
        for item in raw:
            text = str(item).strip()
            if text and "写这里" not in text:
                rooms.append(text)
        return rooms

    def _open_room_switch(self):
        """从设置里的关注直播间里选一个，挂机中会马上过去。"""
        existing = self._switch_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass

        rooms = self._followed_rooms()
        if not rooms:
            messagebox.showinfo(
                "切换直播间",
                "请先在设置的「关注直播间」里填写要去的直播间，保存后再切换。",
                parent=self.root,
            )
            return

        dialog = tk.Toplevel(self.root)
        self._switch_dialog = dialog
        dialog.title("切换直播间")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=_PAPER)
        dialog.geometry("460x420")
        dialog.minsize(400, 320)
        tk.Label(
            dialog,
            text="选择设置里填写的直播间。正在挂机时会马上过去；还没开始的话，点「开始」后进入。",
            bg=_PAPER, fg=_MUTED,
            font=("Microsoft YaHei UI", 10), wraplength=410, justify="left",
        ).pack(anchor="w", padx=16, pady=(16, 8))

        wrap = tk.Frame(dialog, bg="#ffffff", highlightbackground=_LINE, highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=16)
        listing = tk.Listbox(
            wrap, bd=0, highlightthickness=0, activestyle="none",
            font=("Microsoft YaHei UI", 12), fg=_INK, bg="#ffffff",
            selectbackground=_STAGE, selectforeground="#ffffff",
            exportselection=False, height=min(10, max(4, len(rooms))),
        )
        scroll = ttk.Scrollbar(wrap, command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        listing.pack(side="left", fill="both", expand=True)
        state = control.snapshot()
        current = (state.get("switch_to") or state.get("room") or "").strip()
        selected_index = None
        for index, name in enumerate(rooms):
            listing.insert("end", name)
            if selected_index is None and name == current:
                selected_index = index
        if selected_index is not None:
            listing.selection_set(selected_index)
            listing.see(selected_index)
            listing.activate(selected_index)

        def close():
            self._switch_dialog = None
            dialog.destroy()

        def confirm(_event=None):
            picked = listing.curselection()
            if not picked:
                messagebox.showinfo("切换直播间", "请先选择一个直播间。", parent=dialog)
                return
            name = rooms[picked[0]]
            control.request_switch(name)
            close()

        listing.bind("<Double-Button-1>", confirm)
        listing.bind("<Return>", confirm)
        dialog.bind("<Escape>", lambda _event: close())
        dialog.protocol("WM_DELETE_WINDOW", close)

        bar = tk.Frame(dialog, bg=_PAPER)
        bar.pack(fill="x", padx=16, pady=16)
        tk.Button(
            bar, text="取消", command=close,
            font=("Microsoft YaHei UI", 11), fg=_INK, bg=_CARD,
            activeforeground=_INK, activebackground=_LINE,
            relief="flat", padx=16, pady=6, cursor="hand2",
            highlightthickness=1, highlightbackground=_LINE, bd=0,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            bar, text="切换到这里", command=confirm,
            font=("Microsoft YaHei UI", 11), fg="#ffffff", bg=_ACCENT,
            activeforeground="#ffffff", activebackground=_ACCENT,
            relief="flat", padx=16, pady=6, cursor="hand2",
            highlightthickness=0, bd=0,
        ).pack(side="right")
        dialog.update_idletasks()
        dialog.geometry(f"+{self.root.winfo_rootx() + 48}+{self.root.winfo_rooty() + 72}")
        listing.focus_set()

    def _open_settings(self):
        """关注名单、刷视频评论、直播随机点赞和评论。"""
        from douyin_guaji.paths import DEFAULT_LIVE_COMMENTS, load_settings, save_settings

        settings = load_settings()
        dialog = tk.Toplevel(self.root)
        dialog.title("设置")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=_PAPER)
        dialog.geometry("620x680")
        dialog.minsize(520, 520)

        tk.Label(
            dialog, text="只要是福袋就参与。等待时按设置随机点赞、发评论。",
            bg=_PAPER, fg=_INK, font=("Microsoft YaHei UI", 11, "bold"),
        ).pack(anchor="w", padx=16, pady=(16, 8))

        notebook = ttk.Notebook(dialog)
        notebook.pack(fill="both", expand=True, padx=16)

        def add_page(title, key, hint):
            page = tk.Frame(notebook, bg=_PAPER)
            notebook.add(page, text=title)
            tk.Label(
                page, text=hint, bg=_PAPER, fg=_MUTED,
                font=("Microsoft YaHei UI", 10), wraplength=480, justify="left",
            ).pack(anchor="w", padx=12, pady=(12, 8))
            value = settings.get(key) or []
            items = [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []
            editor = _KeywordEditor(page, items)
            editor.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            return editor

        follow_editor = add_page(
            "关注直播间",
            "followed_lives",
            "当前这场停播，或 2 分钟没有福袋，就关掉并按顺序看下一家。都没有就去搜索；搜索的也不行，再从名单重新看。",
        )
        comment_editor = add_page(
            "刷视频评论",
            "video_comment",
            "刷视频时随机发一条。输入后点「添加」，选中后点「删除」。",
        )

        interact = tk.Frame(notebook, bg=_PAPER)
        notebook.add(interact, text="直播互动")
        tk.Label(
            interact,
            text=f"在直播间等待福袋或开奖时，隔一会儿点几下赞，并随机发一条评论。评论可添加、删除；重置会恢复预置的 {len(DEFAULT_LIVE_COMMENTS)} 条。",
            bg=_PAPER, fg=_MUTED,
            font=("Microsoft YaHei UI", 10), wraplength=540, justify="left",
        ).pack(anchor="w", padx=12, pady=(12, 4))
        like_var = tk.BooleanVar(value=bool(settings.get("random_like", True)))
        comment_var = tk.BooleanVar(value=bool(settings.get("random_comment", True)))
        checks = tk.Frame(interact, bg=_PAPER)
        checks.pack(anchor="w", padx=12, pady=(0, 8))
        tk.Checkbutton(
            checks, text="随机点赞", variable=like_var,
            bg=_PAPER, fg=_INK, font=("Microsoft YaHei UI", 11),
            activebackground=_PAPER, selectcolor="#ffffff",
        ).pack(side="left", padx=(0, 16))
        tk.Checkbutton(
            checks, text="随机评论", variable=comment_var,
            bg=_PAPER, fg=_INK, font=("Microsoft YaHei UI", 11),
            activebackground=_PAPER, selectcolor="#ffffff",
        ).pack(side="left")
        live_value = settings.get("live_comments") or []
        live_items = [str(item).strip() for item in live_value if str(item).strip()] if isinstance(live_value, list) else []
        live_editor = _KeywordEditor(interact, live_items, reset_items=DEFAULT_LIVE_COMMENTS)
        live_editor.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        def save():
            settings["followed_lives"] = follow_editor.items()
            settings["video_comment"] = comment_editor.items()
            settings["live_comments"] = live_editor.items()
            settings["random_like"] = bool(like_var.get())
            settings["random_comment"] = bool(comment_var.get())
            path = save_settings(settings)
            self._append(f"设置已保存：{path}")
            dialog.destroy()

        bar = tk.Frame(dialog, bg=_PAPER)
        bar.pack(fill="x", padx=16, pady=16)
        tk.Button(
            bar, text="保存", command=save,
            font=("Microsoft YaHei UI", 11), fg="#ffffff", bg=_ACCENT,
            activeforeground="#ffffff", activebackground=_ACCENT,
            relief="flat", padx=16, pady=6, cursor="hand2",
            highlightthickness=0, bd=0,
        ).pack(side="right")

    def _choose_device(self, choices):
        done = threading.Event()
        holder = {"id": choices[0][1]}

        def ask():
            self._show_window()
            dialog = tk.Toplevel(self.root)
            dialog.title("选择设备")
            dialog.transient(self.root)
            dialog.grab_set()
            dialog.configure(bg=_PAPER)
            tk.Label(
                dialog, text="当前连接了多台设备，选择一台后继续",
                bg=_PAPER, fg=_INK, font=("Microsoft YaHei UI", 11),
            ).pack(anchor="w", padx=16, pady=(16, 8))
            selected = tk.IntVar(value=choices[0][0])
            for number, _device_id, label in choices:
                tk.Radiobutton(
                    dialog, text=label, variable=selected, value=number,
                    bg=_PAPER, fg=_INK, font=("Microsoft YaHei UI", 10),
                    activebackground=_PAPER, selectcolor=_CARD, anchor="w",
                ).pack(fill="x", padx=16, pady=2)

            def confirm():
                picked = {number: device_id for number, device_id, _label in choices}
                holder["id"] = picked.get(selected.get(), choices[0][1])
                dialog.destroy()
                done.set()

            tk.Button(
                dialog, text="确定", command=confirm,
                font=("Microsoft YaHei UI", 11), fg="#ffffff", bg=_ACCENT,
                activeforeground="#ffffff", activebackground=_ACCENT,
                relief="flat", padx=16, pady=6, cursor="hand2",
                highlightthickness=0, bd=0,
            ).pack(anchor="e", padx=16, pady=16)
            dialog.protocol("WM_DELETE_WINDOW", confirm)
            dialog.update_idletasks()
            dialog.geometry(f"+{self.root.winfo_rootx() + 40}+{self.root.winfo_rooty() + 80}")

        self.root.after(0, ask)
        done.wait()
        return holder["id"]

    def _minimize_to_tray(self):
        """点关闭：隐藏到托盘，不退出。"""
        if self.tray is None:
            self._quit_app()
            return
        self.root.withdraw()

    def _show_window(self, _icon=None, _item=None):
        def show():
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        if threading.current_thread() is threading.main_thread():
            show()
        else:
            self.root.after(0, show)

    def _tray_show(self, icon=None, item=None):
        self._show_window(icon, item)

    def _tray_quit(self, icon=None, item=None):
        self.root.after(0, self._quit_app)

    def _quit_app(self):
        """托盘右键退出：彻底关闭。"""
        if self._exiting:
            return
        self._exiting = True
        tray = self.tray
        self.tray = None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        stop_bundled_adb()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def mainloop(self):
        self.root.mainloop()


def main():
    try:
        app = App()
        sys.stdout = _LineQueue(app.lines)
        sys.stderr = sys.stdout
        app.mainloop()
    except Exception:
        import traceback
        from tkinter import messagebox

        messagebox.showerror("抖音福袋挂机", traceback.format_exc())
