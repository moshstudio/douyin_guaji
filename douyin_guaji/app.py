"""挂机窗口：开始、暂停、继续、重新开始，并显示运行记录。

关闭窗口默认隐藏到托盘；彻底退出请托盘右键「退出」。
"""
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image

from douyin_guaji import control
from douyin_guaji.paths import stop_bundled_adb
from douyin_guaji.runner import run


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


class _LineQueue:
    """把 print 收成一行一行，交给窗口显示。"""

    def __init__(self, lines):
        self.lines = lines
        self._buffer = ""
        self.encoding = "utf-8"

    def write(self, data):
        if not data:
            return 0
        self._buffer += str(data).replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                self.lines.put(line)
        return len(data)

    def flush(self):
        if self._buffer.strip():
            self.lines.put(self._buffer)
            self._buffer = ""

    def isatty(self):
        return False


class _KeywordEditor(tk.Frame):
    """一条一条添加、删除，不再用多行文本。"""

    def __init__(self, parent, items, reset_items=None):
        super().__init__(parent, bg="#eef1f4")
        self._reset_items = list(reset_items) if reset_items else None
        wrap = tk.Frame(self, bg="#ffffff", highlightbackground="#d5dbe3", highlightthickness=1)
        wrap.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            wrap, bd=0, highlightthickness=0, activestyle="none",
            font=("Microsoft YaHei UI", 11), fg="#1c2430", bg="#ffffff",
            selectbackground="#1d4f91", selectforeground="#ffffff",
            selectmode="extended", exportselection=False,
        )
        scroll = ttk.Scrollbar(wrap, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)
        for item in items:
            self.listbox.insert("end", item)

        row = tk.Frame(self, bg="#eef1f4")
        row.pack(fill="x", pady=(8, 0))
        self.entry = tk.Entry(
            row, font=("Microsoft YaHei UI", 11), fg="#1c2430", bg="#ffffff",
            relief="flat", highlightthickness=1, highlightbackground="#d5dbe3",
            highlightcolor="#1d4f91",
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", self.add_text)
        tk.Button(
            row, text="添加", command=self.add_text,
            font=("Microsoft YaHei UI", 10), fg="#ffffff", bg="#1d4f91",
            activeforeground="#ffffff", activebackground="#1d4f91",
            relief="flat", padx=12, pady=4, cursor="hand2",
        ).pack(side="left", padx=(8, 0))
        tk.Button(
            row, text="删除", command=self.delete_selected,
            font=("Microsoft YaHei UI", 10), fg="#ffffff", bg="#9a3412",
            activeforeground="#ffffff", activebackground="#9a3412",
            relief="flat", padx=12, pady=4, cursor="hand2",
        ).pack(side="left", padx=(8, 0))
        if self._reset_items is not None:
            tk.Button(
                row, text="重置", command=self.reset_items,
                font=("Microsoft YaHei UI", 10), fg="#ffffff", bg="#334155",
                activeforeground="#ffffff", activebackground="#334155",
                relief="flat", padx=12, pady=4, cursor="hand2",
            ).pack(side="left", padx=(8, 0))
        self.listbox.bind("<Delete>", self.delete_selected)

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
        self._exiting = False
        self.root = tk.Tk()
        self.root.title("抖音福袋挂机")
        self.root.geometry("760x540")
        self.root.minsize(640, 420)
        self.root.configure(bg="#eef1f4")
        self._set_window_icon()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self._minimize_to_tray)
        self._setup_tray()
        self._apply_state()
        self.root.after(200, self._pump)
        control.set_device_chooser(self._choose_device)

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

        image = _load_icon_image()
        if image is None:
            image = Image.new("RGBA", (64, 64), (220, 40, 40, 255))

        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self._tray_show, default=True),
            pystray.MenuItem("退出", self._tray_quit),
        )
        self.tray = pystray.Icon("douyin_guaji", image, "抖音福袋挂机", menu)
        threading.Thread(target=self.tray.run, name="tray", daemon=True).start()

    def _build(self):
        header = tk.Frame(self.root, bg="#1f2933", padx=16, pady=14)
        header.pack(fill="x")
        tk.Label(
            header, text="抖音福袋挂机", fg="#ffffff", bg="#1f2933",
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(anchor="w")
        self.status = tk.Label(
            header, text="未开始", fg="#d7dee7", bg="#1f2933",
            font=("Microsoft YaHei UI", 11),
        )
        self.status.pack(anchor="w", pady=(4, 0))

        actions = tk.Frame(self.root, bg="#eef1f4", padx=16, pady=12)
        actions.pack(fill="x")
        self.start_button = self._button(actions, "开始", self._start, "#1f7a4d")
        self.pause_button = self._button(actions, "暂停", self._pause, "#9a6b12")
        self.resume_button = self._button(actions, "继续", self._resume, "#1d4f91")
        self.restart_button = self._button(actions, "重新开始", self._restart, "#9a3412")
        self.settings_button = self._button(actions, "设置", self._open_settings, "#334155")
        for button in (
            self.start_button, self.pause_button, self.resume_button,
            self.restart_button, self.settings_button,
        ):
            button.pack(side="left", padx=(0, 8))

        body = tk.Frame(self.root, bg="#eef1f4", padx=16, pady=0)
        body.pack(fill="both", expand=True, pady=(0, 16))
        tk.Label(
            body, text="运行记录", fg="#243040", bg="#eef1f4",
            font=("Microsoft YaHei UI", 10),
        ).pack(anchor="w", pady=(0, 6))
        log_wrap = tk.Frame(body, bg="#ffffff", highlightbackground="#d5dbe3", highlightthickness=1)
        log_wrap.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_wrap, wrap="word", bd=0, padx=10, pady=8,
            font=("Consolas", 10), fg="#1c2430", bg="#ffffff",
            state="disabled",
        )
        scroll = ttk.Scrollbar(log_wrap, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        for name, color in (
            ("调试", "#6b7280"),
            ("信息", "#1c2430"),
            ("成功", "#157347"),
            ("警告", "#9a6b12"),
            ("错误", "#b42318"),
            ("操作", "#1d4f91"),
        ):
            self.log.tag_configure(name, foreground=color)
        self._append("点击「开始」后，运行记录会显示在这里。")
        self._append("关闭窗口会最小化到托盘；彻底退出请托盘右键「退出」。")

    def _button(self, parent, text, command, color):
        return tk.Button(
            parent, text=text, command=command,
            font=("Microsoft YaHei UI", 11),
            fg="#ffffff", bg=color, activeforeground="#ffffff", activebackground=color,
            disabledforeground="#667085",
            relief="flat", padx=16, pady=8, cursor="hand2",
        )

    def _set_enabled(self, button, enabled, color):
        button.configure(state="normal" if enabled else "disabled", bg=color if enabled else "#c5ced8")

    def _apply_state(self):
        state = control.snapshot()
        active = state["active"]
        paused = state["paused"]
        if not active:
            label, color = "未开始", "#d7dee7"
        elif paused:
            label, color = "已暂停", "#f5d78e"
        else:
            label, color = "运行中", "#9ad7b4"
        self.status.configure(text=label, fg=color)
        self._set_enabled(self.start_button, not active, "#1f7a4d")
        self._set_enabled(self.pause_button, active and not paused, "#9a6b12")
        self._set_enabled(self.resume_button, active and paused, "#1d4f91")
        self._set_enabled(self.restart_button, active, "#9a3412")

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
        self._apply_state()
        self.root.after(200, self._pump)

    def _start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        self.worker = threading.Thread(target=self._run_worker, name="guaji", daemon=True)
        self.worker.start()

    def _run_worker(self):
        try:
            run()
        except Exception:
            import traceback
            traceback.print_exc()

    def _pause(self):
        control.pause()

    def _resume(self):
        control.resume()

    def _restart(self):
        control.request_restart()

    def _open_settings(self):
        """关注名单、刷视频评论、直播随机点赞和评论。"""
        from douyin_guaji.paths import DEFAULT_LIVE_COMMENTS, load_settings, save_settings

        settings = load_settings()
        dialog = tk.Toplevel(self.root)
        dialog.title("设置")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg="#eef1f4")
        dialog.geometry("620x680")
        dialog.minsize(520, 520)

        tk.Label(
            dialog, text="只要是福袋就参与。等待时按设置随机点赞、发评论。",
            bg="#eef1f4", fg="#1c2430", font=("Microsoft YaHei UI", 11, "bold"),
        ).pack(anchor="w", padx=16, pady=(16, 8))

        notebook = ttk.Notebook(dialog)
        notebook.pack(fill="both", expand=True, padx=16)

        def add_page(title, key, hint):
            page = tk.Frame(notebook, bg="#eef1f4")
            notebook.add(page, text=title)
            tk.Label(
                page, text=hint, bg="#eef1f4", fg="#526070",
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

        interact = tk.Frame(notebook, bg="#eef1f4")
        notebook.add(interact, text="直播互动")
        tk.Label(
            interact,
            text=f"在直播间等待福袋或开奖时，隔一会儿点几下赞，并随机发一条评论。评论可添加、删除；重置会恢复预置的 {len(DEFAULT_LIVE_COMMENTS)} 条。",
            bg="#eef1f4", fg="#526070",
            font=("Microsoft YaHei UI", 10), wraplength=540, justify="left",
        ).pack(anchor="w", padx=12, pady=(12, 4))
        like_var = tk.BooleanVar(value=bool(settings.get("random_like", True)))
        comment_var = tk.BooleanVar(value=bool(settings.get("random_comment", True)))
        checks = tk.Frame(interact, bg="#eef1f4")
        checks.pack(anchor="w", padx=12, pady=(0, 8))
        tk.Checkbutton(
            checks, text="随机点赞", variable=like_var,
            bg="#eef1f4", fg="#1c2430", font=("Microsoft YaHei UI", 11),
            activebackground="#eef1f4", selectcolor="#ffffff",
        ).pack(side="left", padx=(0, 16))
        tk.Checkbutton(
            checks, text="随机评论", variable=comment_var,
            bg="#eef1f4", fg="#1c2430", font=("Microsoft YaHei UI", 11),
            activebackground="#eef1f4", selectcolor="#ffffff",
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

        bar = tk.Frame(dialog, bg="#eef1f4")
        bar.pack(fill="x", padx=16, pady=16)
        tk.Button(
            bar, text="保存", command=save,
            font=("Microsoft YaHei UI", 11), fg="#ffffff", bg="#1f7a4d",
            activeforeground="#ffffff", activebackground="#1f7a4d",
            relief="flat", padx=16, pady=6, cursor="hand2",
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
            dialog.configure(bg="#eef1f4")
            tk.Label(
                dialog, text="当前连接了多台设备，选择一台后继续",
                bg="#eef1f4", fg="#1c2430", font=("Microsoft YaHei UI", 11),
            ).pack(anchor="w", padx=16, pady=(16, 8))
            selected = tk.IntVar(value=choices[0][0])
            for number, _device_id, label in choices:
                tk.Radiobutton(
                    dialog, text=label, variable=selected, value=number,
                    bg="#eef1f4", fg="#1c2430", font=("Microsoft YaHei UI", 10),
                    anchor="w",
                ).pack(fill="x", padx=16, pady=2)

            def confirm():
                picked = {number: device_id for number, device_id, _label in choices}
                holder["id"] = picked.get(selected.get(), choices[0][1])
                dialog.destroy()
                done.set()

            tk.Button(
                dialog, text="确定", command=confirm,
                font=("Microsoft YaHei UI", 11), fg="#ffffff", bg="#1f7a4d",
                relief="flat", padx=16, pady=6,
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
