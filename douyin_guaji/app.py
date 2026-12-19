"""挂机窗口：开始、暂停、继续、重新开始，显示当前直播间和参与中的奖品倒计时，并显示运行记录。

关闭窗口默认隐藏到托盘。右键可查看状态、直播间、福袋和剩余开奖时间，并从二级菜单切换直播间。彻底退出请托盘右键「退出」。
"""
import queue
import re
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageEnhance, ImageTk

from douyin_guaji import control, theme
from douyin_guaji.paths import stop_bundled_adb
from douyin_guaji.runner import run

_LOG_LINE = re.compile(r"^(\d{2}:\d{2}:\d{2}  )(调试|信息|成功|警告|错误|操作)(  .*)$")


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


def _ignore_tray_filter_denial():
    """pystray 创建托盘窗口后会放行 TaskbarCreated。

    完整性较低的进程调用 ChangeWindowMessageFilterEx 会得到拒绝访问。
    这次调用只决定资源管理器重启后图标能不能自动恢复，失败时托盘本身仍可用，
    但库把失败当成致命错误，托盘线程会直接退出。
    """
    try:
        from pystray._util import win32 as tray_win32
    except ImportError:
        return

    original = tray_win32.ChangeWindowMessageFilterEx

    def change_filter(hwnd, message, action, struct):
        try:
            return original(hwnd, message, action, struct)
        except PermissionError:
            return True

    tray_win32.ChangeWindowMessageFilterEx = change_filter


def _tray_menu_text(text, limit=40):
    """菜单上能安全显示的一行。& 会变成快捷键，过长的名字截断。"""
    cleaned = re.sub(r"[\r\n\t\x00]+", " ", str(text or "")).strip()
    if len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip() + "…"
    return cleaned.replace("&", "&&")


def _tray_status_line(state):
    if not state.get("active"):
        return "状态：未开始"
    if state.get("paused"):
        return "状态：暂停中"
    return "状态：直播中"


def _tray_room_line(state):
    text, _kind = control.room_caption(state)
    return "直播间：" + _tray_menu_text(text)


def _tray_prize_line(state):
    prize = str(state.get("prize") or "").strip()
    if not prize:
        return "福袋内容：暂无"
    return "福袋内容：" + _tray_menu_text(prize)


def _tray_remain_line(state):
    prize = str(state.get("prize") or "").strip()
    deadline = state.get("draw_at")
    if not prize or deadline is None:
        return "剩余开奖：暂无"
    clock, _hint = control.draw_clock(deadline)
    return "剩余开奖：" + clock


def _tray_selected_room(rooms, state):
    """二级菜单里打勾的那一项。正在切换时勾目标，否则勾当前直播间。"""
    from douyin_guaji.lottery import names_match

    target = str(state.get("switch_to") or "").strip()
    if target:
        return target if target in rooms else ""
    room = str(state.get("room") or "").strip()
    if not room:
        return ""
    if room in rooms:
        return room
    matched = [name for name in rooms if names_match(name, room)]
    if not matched:
        return ""
    return max(matched, key=len)


def _tray_switch_action(room):
    def choose(_icon, _item):
        control.request_switch(room)

    return choose


def _history_clock(text):
    """2026-12-14 15:40:12 显示成 12-14 15:40:12。认不出就原样显示。"""
    raw = str(text or "").strip()
    match = re.fullmatch(r"\d{4}-(\d{2}-\d{2} \d{2}:\d{2}:\d{2})", raw)
    if match:
        return match.group(1)
    return raw or "—"


def _history_day(text):
    """取出 2026-12-14。没有日期就返回空字符串。"""
    match = re.match(r"(\d{4}-\d{2}-\d{2})", str(text or "").strip())
    return match.group(1) if match else ""


def _filter_draw_history(records, *, result=None, day=None):
    """result 为 win 或 miss。miss 含未中奖和优惠券。day 为 YYYY-MM-DD。"""
    selected = []
    for item in records:
        kind = item.get("result") or "miss"
        if result == "win" and kind != "win":
            continue
        if result == "miss" and kind == "win":
            continue
        if day and _history_day(item.get("time")) != day:
            continue
        selected.append(item)
    return selected


def _history_caption(records, shown, filtering, stats=None):
    if stats is None:
        from douyin_guaji.paths import draw_stats_from_records

        stats = draw_stats_from_records(records)
    total = int(stats.get("total") or 0)
    wins = int(stats.get("win") or 0)
    missed = max(0, total - wins)
    if total <= 0 and not records:
        return "参与福袋并等到开奖后，结果会出现在这里。未中奖也会留下记录。"
    summary = f"共 {total} 场，中奖 {wins} 场，未中奖 {missed} 场。"
    if not records:
        return summary
    if not filtering:
        return summary + "最近的在最上面。"
    if not shown:
        return summary + "没有符合条件的记录。"
    return summary + f"当前显示 {len(shown)} 场。"


def _tray_room_checked(room, selected):
    def checked(_item):
        return bool(selected) and room == selected

    return checked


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
    """一条一条添加、删除；上移、下移或按住拖动可以调整顺序。"""

    def __init__(self, parent, items, reset_items=None):
        super().__init__(parent, bg=theme.PANEL)
        self._reset_items = list(reset_items) if reset_items else None
        self._drag_index = None
        self._drag_y = 0
        self._drag_job = None
        row = tk.Frame(self, bg=theme.PANEL)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        order = tk.Frame(self, bg=theme.PANEL)
        order.pack(side="bottom", fill="x", pady=(10, 0))
        theme.button(order, "上移", lambda: self.move_selected(-1)).pack(side="left")
        theme.button(order, "下移", lambda: self.move_selected(1)).pack(side="left", padx=(8, 0))
        self.listbox = theme.listbox(self, selectmode="extended", cursor="hand2")
        self.listbox.insert("end", *items)
        self.entry = tk.Entry(
            row, font=theme.UI, fg=theme.INK, bg=theme.WELL, insertbackground=theme.INK,
            selectbackground=theme.SELECTION, selectforeground=theme.INK,
            relief="flat", bd=5, highlightthickness=1, highlightbackground=theme.LINE,
            highlightcolor=theme.LIVE,
        )
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", self.add_text)
        theme.button(row, "添加", self.add_text).pack(side="left", padx=(8, 0))
        theme.button(row, "删除", self.delete_selected).pack(side="left", padx=(8, 0))
        if self._reset_items is not None:
            theme.button(row, "重置", self.reset_items).pack(side="left", padx=(8, 0))
        self.listbox.bind("<Delete>", self.delete_selected)
        self.listbox.bind("<Alt-Up>", lambda _event: self.move_selected(-1))
        self.listbox.bind("<Alt-Down>", lambda _event: self.move_selected(1))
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

    def move_selected(self, delta):
        """把选中的条目整体上移或下移一格，多选时保持彼此的相对顺序。"""
        selected = list(self.listbox.curselection())
        size = self.listbox.size()
        if not selected or size <= 1 or delta not in (-1, 1):
            return "break"
        if delta < 0 and selected[0] == 0:
            return "break"
        if delta > 0 and selected[-1] == size - 1:
            return "break"
        # 往上从最上面开始搬，往下从最下面开始搬，后面还没搬的下标才不会被挤乱。
        order = selected if delta < 0 else reversed(selected)
        for index in order:
            text = self.listbox.get(index)
            self.listbox.delete(index)
            self.listbox.insert(index + delta, text)
        moved = [index + delta for index in selected]
        self.listbox.selection_clear(0, "end")
        for index in moved:
            self.listbox.selection_set(index)
        edge = moved[0] if delta < 0 else moved[-1]
        self.listbox.activate(edge)
        self.listbox.see(edge)
        return "break"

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
        if not theme.message(
            self.winfo_toplevel(), "重置评论",
            f"恢复为预置的 {len(self._reset_items)} 条评论？点保存后才会写入。",
            confirm_text="恢复预置",
        ):
            return
        self.listbox.delete(0, "end")
        for item in self._reset_items:
            self.listbox.insert("end", item)
        self.listbox.see(0)


class _DrawHistoryList(tk.Frame):
    """开奖历史只摆屏幕上的几行，滚到哪再填哪，上千条也不会把窗口撑满。"""

    def __init__(self, parent, records):
        super().__init__(parent, bg=theme.WELL)
        self.records = list(records)
        self._result_text = {"win": "中奖", "coupon": "未中奖，获得优惠券", "miss": "未中奖"}
        self._result_color = {"win": theme.SUCCESS, "coupon": theme.WARNING, "miss": theme.MUTED}
        self._top_index = 0
        self._top_pixel = 0
        self._content_width = 0
        self._heights = {}
        self._pool = []
        self._shown = None
        self._min_height = 0
        self._busy = False
        self._slack = 0
        self._empty = None
        self._empty_text = "还没有开奖记录"
        self.at_end = False
        self.at_start = True
        self.canvas = tk.Canvas(self, bg=theme.WELL, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, command=self._on_scrollbar)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y", padx=(0, 4), pady=4)
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<MouseWheel>", self._on_wheel)

    def refresh(self):
        if self._busy:
            return
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        self._busy = True
        try:
            self._apply_width(width)
            self._render()
        finally:
            self._busy = False

    def set_records(self, records, empty_text="还没有开奖记录"):
        """换成另一批记录，并从第一条重新看。筛选和清空都走这里。"""
        self.records = list(records)
        self._empty_text = empty_text
        self._top_index = 0
        self._top_pixel = 0
        self._heights.clear()
        self._shown = None
        for row in self._pool:
            row.index = None
        self.refresh()

    def scroll_by(self, pixels):
        if not self.records or self._busy:
            return
        pixels = int(round(pixels))
        if pixels == 0:
            return
        if pixels > 0 and self.at_end:
            return
        if pixels < 0 and self.at_start:
            return
        self._busy = True
        try:
            self._top_pixel += pixels
            self._render()
        finally:
            self._busy = False

    def reveal_fraction(self, fraction):
        if not self.records or self._busy:
            return
        fraction = max(0.0, min(1.0, float(fraction)))
        if fraction <= 0:
            self._top_index = 0
        elif fraction >= 1:
            self._top_index = len(self.records) - 1
        else:
            self._top_index = min(len(self.records) - 1, int(fraction * len(self.records)))
        self._top_pixel = 0
        self._shown = None
        self._busy = True
        try:
            self._render()
        finally:
            self._busy = False

    @property
    def position(self):
        return (self._top_index, self._top_pixel)

    def _on_configure(self, event):
        if self._busy or event.widget is not self.canvas:
            return
        if event.width <= 1 or event.height <= 1:
            return
        self._busy = True
        try:
            self._apply_width(event.width)
            self._render()
        finally:
            self._busy = False

    def _on_wheel(self, event):
        view = max(self.canvas.winfo_height(), 1)
        step = max(int(view * 0.1), 24)
        self.scroll_by(-step if event.delta > 0 else step)
        return "break"

    def _on_scrollbar(self, *args):
        if not args or not self.records:
            return
        if args[0] == "moveto":
            self.reveal_fraction(float(args[1]))
            return
        if args[0] == "scroll":
            view = max(self.canvas.winfo_height(), 1)
            step = view * (0.9 if len(args) > 2 and args[2] == "pages" else 0.1)
            self.scroll_by(int(float(args[1]) * step))

    def _apply_width(self, canvas_width):
        content = max(int(canvas_width) - 28, 1)
        if content == self._content_width:
            return
        self._content_width = content
        self._heights.clear()
        self._shown = None
        self._min_height = 0
        for row in self._pool:
            row.room.configure(wraplength=content)
            row.prize.configure(wraplength=content)
            row.index = None

    def _render(self):
        if not self.records:
            for row in self._pool:
                self.canvas.itemconfigure(row.window_id, state="hidden")
            self.scrollbar.set(0, 1)
            self.at_end = True
            self.at_start = True
            self._show_empty()
            return
        self._hide_empty()
        if self.canvas.winfo_width() <= 1 or self.canvas.winfo_height() <= 1:
            return
        self._apply_width(self.canvas.winfo_width())
        indices = []
        for _ in range(4):
            self._normalize()
            indices = self._visible_indices()
            self._fill_indices(indices)
            self._place(indices)
            self._update_bounds(indices)
            if self._slack >= -1 or (self._top_index <= 0 and self._top_pixel <= 0):
                break
            self._top_pixel += int(self._slack)
            self._shown = None
        self._sync_scrollbar(indices)

    def _visible_indices(self):
        count = len(self.records)
        if self._top_index < 0:
            self._top_index = 0
        if self._top_index >= count:
            self._top_index = count - 1
        view = max(self.canvas.winfo_height(), 1)
        need = min(count - self._top_index, max(1, view // self._minimum_height() + 3), 40)
        return list(range(self._top_index, self._top_index + need))

    def _minimum_height(self):
        if self._min_height:
            return self._min_height
        self._ensure_pool(1)
        row = self._pool[0]
        row.when.configure(text="12-14 00:00:00")
        row.status.configure(text="中奖", fg=theme.SUCCESS)
        row.room.configure(text="间", wraplength=max(self._content_width, 1))
        row.prize.configure(text="奖", wraplength=max(self._content_width, 1))
        if row.sep.winfo_manager():
            row.sep.pack_forget()
        row.index = None
        row.update_idletasks()
        self._min_height = max(row.winfo_reqheight(), 1)
        return self._min_height

    def _fill_indices(self, indices):
        width = max(self._content_width, 1)
        key = (tuple(indices), width)
        if key == self._shown:
            return
        self._ensure_pool(len(indices))
        for slot, index in enumerate(indices):
            row = self._pool[slot]
            self._fill(row, index)
            self.canvas.itemconfigure(row.window_id, width=self.canvas.winfo_width())
        if any(index not in self._heights for index in indices):
            self.update_idletasks()
            for slot, index in enumerate(indices):
                if index not in self._heights:
                    self._heights[index] = max(self._pool[slot].winfo_reqheight(), 1)
        self._shown = key

    def _place(self, indices):
        y = -self._top_pixel
        canvas_width = self.canvas.winfo_width()
        for slot, index in enumerate(indices):
            row = self._pool[slot]
            self.canvas.coords(row.window_id, 0, y)
            self.canvas.itemconfigure(row.window_id, state="normal", width=canvas_width)
            y += self._heights.get(index, self._minimum_height())
        for row in self._pool[len(indices):]:
            self.canvas.itemconfigure(row.window_id, state="hidden")

    def _update_bounds(self, indices):
        view = max(self.canvas.winfo_height(), 1)
        total = sum(self._heights.get(index, self._minimum_height()) for index in indices)
        last = len(self.records) - 1
        last_in = bool(indices) and indices[-1] == last
        self._slack = total - self._top_pixel - view
        self.at_start = self._top_index <= 0 and self._top_pixel <= 0
        self.at_end = last_in and self._slack <= 1

    def _normalize(self):
        count = len(self.records)
        if not count:
            return
        for _ in range(count + 1):
            if self._top_index < 0:
                self._top_index = 0
            if self._top_index >= count:
                self._top_index = count - 1
                self._top_pixel = 0
                return
            if self._top_pixel < 0:
                if self._top_index == 0:
                    self._top_pixel = 0
                    return
                previous = self._top_index - 1
                self._top_index = previous
                self._top_pixel += self._height_of(previous)
                continue
            height = self._heights.get(self._top_index)
            if height is None:
                if self._top_pixel <= 0:
                    self._top_pixel = 0
                    return
                height = self._height_of(self._top_index)
            if self._top_pixel >= height and self._top_index < count - 1:
                self._top_pixel -= height
                self._top_index += 1
                continue
            if self._top_pixel >= height:
                self._top_pixel = max(0, height - 1)
            return

    def _height_of(self, index):
        cached = self._heights.get(index)
        if cached:
            return cached
        self._ensure_pool(1)
        row = self._pool[0]
        self._fill(row, index)
        self.canvas.itemconfigure(row.window_id, width=max(self.canvas.winfo_width(), 1))
        row.update_idletasks()
        height = max(row.winfo_reqheight(), 1)
        self._heights[index] = height
        self._shown = None
        return height

    def _sync_scrollbar(self, indices):
        count = len(self.records)
        if count <= 0:
            self.scrollbar.set(0, 1)
            return
        height = max(self._heights.get(self._top_index, 1), 1)
        pos = self._top_index + min(max(self._top_pixel, 0), height - 1) / height
        first = min(max(pos / count, 0.0), 1.0)
        shown = max(len(indices), 1)
        last = min(1.0, (self._top_index + shown) / count)
        if self.at_end:
            last = 1.0
            first = min(first, max(0.0, 1.0 - shown / count))
        if last <= first:
            last = min(1.0, first + 1.0 / count)
        self.scrollbar.set(first, last)

    def _show_empty(self):
        if self._empty is None:
            self._empty = tk.Label(
                self.canvas, text="", bg=theme.WELL, fg=theme.MUTED,
                font=theme.UI, pady=28,
            )
        self._empty.configure(text=self._empty_text)
        self._empty.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._empty.lift()

    def _hide_empty(self):
        if self._empty is not None:
            self._empty.place_forget()

    def _ensure_pool(self, count):
        while len(self._pool) < count:
            self._pool.append(self._make_row())

    def _make_row(self):
        holder = tk.Frame(self.canvas, bg=theme.WELL)
        body = tk.Frame(holder, bg=theme.WELL)
        body.pack(fill="x", padx=14, pady=10)
        top = tk.Frame(body, bg=theme.WELL)
        top.pack(fill="x")
        when = tk.Label(top, text="", bg=theme.WELL, fg=theme.FAINT, font=theme.MONO)
        when.pack(side="left")
        status = tk.Label(top, text="", bg=theme.WELL, fg=theme.MUTED, font=theme.LABEL)
        status.pack(side="right")
        room = tk.Label(
            body, text="", bg=theme.WELL, fg=theme.INK, font=theme.UI,
            anchor="w", justify="left", wraplength=max(self._content_width, 1),
        )
        room.pack(fill="x", pady=(4, 0))
        prize = tk.Label(
            body, text="", bg=theme.WELL, fg=theme.MUTED, font=theme.SMALL,
            anchor="w", justify="left", wraplength=max(self._content_width, 1),
        )
        prize.pack(fill="x", pady=(2, 0))
        sep = tk.Frame(holder, bg=theme.LINE, height=1)
        window_id = self.canvas.create_window((0, 0), window=holder, anchor="nw", state="hidden")
        holder.when = when
        holder.status = status
        holder.room = room
        holder.prize = prize
        holder.sep = sep
        holder.window_id = window_id
        holder.index = None
        self._bind_wheel(holder)
        return holder

    def _fill(self, row, index):
        item = self.records[index]
        kind = item.get("result") or "miss"
        width = max(self._content_width, 1)
        if row.index != index:
            row.when.configure(text=_history_clock(item.get("time") or ""))
            row.status.configure(
                text=self._result_text.get(kind, "已开奖"),
                fg=self._result_color.get(kind, theme.MUTED),
            )
            row.room.configure(text=item.get("room") or "未识别直播间", wraplength=width)
            row.prize.configure(text=item.get("prize") or "福袋", wraplength=width)
            row.index = index
        else:
            row.room.configure(wraplength=width)
            row.prize.configure(wraplength=width)
        if index >= len(self.records) - 1:
            if row.sep.winfo_manager():
                row.sep.pack_forget()
        elif not row.sep.winfo_manager():
            row.sep.pack(fill="x", padx=14)

    def _bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self._on_wheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)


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
        self.root.geometry("860x620")
        self.root.minsize(680, 480)
        self.root.configure(bg=theme.WINDOW)
        theme.configure(self.root)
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

        _ignore_tray_filter_denial()
        self._tray_icons = _tray_icon_images()
        self._tray_lit = False

        menu = pystray.Menu(
            pystray.MenuItem(lambda _item: _tray_status_line(control.snapshot()), None, enabled=False),
            pystray.MenuItem(lambda _item: _tray_room_line(control.snapshot()), None, enabled=False),
            pystray.MenuItem(lambda _item: _tray_prize_line(control.snapshot()), None, enabled=False),
            pystray.MenuItem(lambda _item: _tray_remain_line(control.snapshot()), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("切换直播间", pystray.Menu(self._tray_room_items)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("显示窗口", self._tray_show, default=True),
            pystray.MenuItem("退出", self._tray_quit),
        )
        self.tray = pystray.Icon("douyin_guaji", self._tray_icons[1], "抖音福袋挂机", menu)
        self._refresh_tray_before_popup()
        threading.Thread(target=self.tray.run, name="tray", daemon=True).start()

    def _refresh_tray_before_popup(self):
        """Windows 会提前生成菜单。右键弹出前再读一次，时间和直播间才是当前的。"""
        try:
            from pystray._util import win32 as tray_win32
        except ImportError:
            return
        icon = self.tray
        previous = icon._message_handlers.get(tray_win32.WM_NOTIFY)

        def on_notify(wparam, lparam):
            if lparam == tray_win32.WM_RBUTTONUP:
                try:
                    icon.update_menu()
                except Exception:
                    pass
            if previous is None:
                return 0
            return previous(wparam, lparam)

        icon._message_handlers[tray_win32.WM_NOTIFY] = on_notify

    def _tray_room_items(self):
        import pystray

        rooms = self._followed_rooms()
        if not rooms:
            return (pystray.MenuItem("还没有关注直播间", None, enabled=False),)
        selected = _tray_selected_room(rooms, control.snapshot())
        return tuple(
            pystray.MenuItem(
                _tray_menu_text(name),
                _tray_switch_action(name),
                checked=_tray_room_checked(name, selected),
                radio=True,
            )
            for name in rooms
        )

    def _build(self):
        header = tk.Frame(self.root, bg=theme.WINDOW)
        header.pack(fill="x", padx=24, pady=(16, 14))
        brand = tk.Label(header, text="福袋挂机", fg=theme.INK, bg=theme.WINDOW, font=theme.LABEL)
        brand.pack(side="left")
        source = _load_icon_image()
        if source is not None:
            with source:
                image = source.convert("RGBA")
                image.thumbnail((24, 24), Image.Resampling.LANCZOS)
            self._brand_photo = ImageTk.PhotoImage(image, master=self.root)
            brand.configure(image=self._brand_photo, compound="left", padx=2)
        theme.button(header, "设置", self._open_settings).pack(side="right")
        theme.button(header, "开奖历史", self._open_draw_history).pack(side="right", padx=(0, 8))
        self._history_dialog = None

        room = tk.Frame(self.root, bg=theme.PANEL, highlightbackground=theme.LINE, highlightthickness=1)
        room.pack(fill="x", padx=24)

        self.prize_box = tk.Frame(room, bg=theme.PANEL)
        self.prize_box.columnconfigure(0, weight=1)
        tk.Label(
            self.prize_box, text="当前奖品", bg=theme.PANEL, fg=theme.MUTED, font=theme.SMALL,
        ).grid(row=0, column=0, sticky="w", padx=(18, 16), pady=(13, 0))
        self.prize_label = tk.Label(
            self.prize_box, bg=theme.PANEL, fg=theme.INK, font=theme.PRIZE,
            anchor="w", justify="left", wraplength=180,
        )
        self.prize_label.grid(row=1, column=0, sticky="ew", padx=(18, 16), pady=(2, 0))
        clock_row = tk.Frame(self.prize_box, bg=theme.PANEL)
        clock_row.grid(row=2, column=0, sticky="w", padx=(18, 16), pady=(2, 14))
        self.countdown_label = tk.Label(
            clock_row, bg=theme.PANEL, fg=theme.WARNING, font=theme.COUNTDOWN, anchor="w",
        )
        self.countdown_label.pack(side="left")
        self.countdown_hint = tk.Label(
            clock_row, bg=theme.PANEL, fg=theme.MUTED, font=theme.SMALL, anchor="w",
        )
        self.countdown_hint.pack(side="left", padx=(8, 0), pady=(4, 0))
        self.prize_rule = tk.Frame(room, bg=theme.LINE, width=1)
        self.prize_rule.pack_propagate(False)
        self._draw_shown = False

        info = tk.Frame(room, bg=theme.PANEL)
        info.pack(side="left", fill="both", expand=True)
        self.room_info = info
        info.columnconfigure(0, weight=1)
        tk.Label(info, text="当前直播间", bg=theme.PANEL, fg=theme.MUTED, font=theme.SMALL).grid(
            row=0, column=0, sticky="w", padx=18, pady=(13, 0),
        )
        self.status = tk.Label(info, bg=theme.WELL, fg=theme.MUTED, font=theme.SMALL, padx=10, pady=3)
        self.status.grid(row=0, column=1, sticky="e", padx=18, pady=(13, 0))
        self.room_label = tk.Label(
            info, bg=theme.PANEL, fg=theme.INK, font=theme.ROOM,
            width=1, anchor="w", justify="left",
        )
        self.room_label.grid(row=1, column=0, sticky="ew", padx=(18, 12), pady=(2, 15))
        self.room_label.bind("<Configure>", lambda event: self.room_label.configure(wraplength=event.width))
        theme.button(info, "切换直播间", self._open_room_switch).grid(
            row=1, column=1, sticky="e", padx=(0, 18), pady=(6, 15),
        )
        self._switch_dialog = None

        actions = tk.Frame(self.root, bg=theme.WINDOW)
        actions.pack(fill="x", padx=24, pady=(12, 20))
        self.start_button = theme.button(actions, "开始", self._start, primary=True)
        self.pause_button = theme.button(actions, "暂停", self._pause)
        self.resume_button = theme.button(actions, "继续", self._resume)
        self.restart_button = theme.button(actions, "重新开始", self._restart)
        for button in (self.start_button, self.pause_button, self.resume_button, self.restart_button):
            button.pack(side="left", padx=(0, 8))

        self._schedule_text = "23:30"
        self._schedule_dialog = None
        self._schedule_view = None
        self.schedule_slot = tk.Frame(actions, bg=theme.WINDOW)
        self.schedule_slot.pack(side="right")
        self.schedule_button = theme.button(self.schedule_slot, "定时关闭", self._open_schedule)
        self.schedule_remove = theme.button(self.schedule_slot, "取消", self._cancel_schedule)
        self.schedule_label = tk.Label(self.schedule_slot, fg=theme.MUTED, bg=theme.WINDOW, font=theme.LABEL)
        self._show_schedule_view("button")

        log_panel = tk.Frame(self.root, bg=theme.PANEL, highlightbackground=theme.LINE, highlightthickness=1)
        log_panel.pack(fill="both", expand=True, padx=24, pady=(0, 22))
        tk.Label(log_panel, text="运行记录", fg=theme.INK, bg=theme.PANEL, font=theme.LABEL).pack(
            anchor="w", padx=16, pady=8,
        )
        tk.Frame(log_panel, bg=theme.LINE, height=1).pack(fill="x")
        log_wrap = tk.Frame(log_panel, bg=theme.WELL)
        log_wrap.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_wrap, wrap="word", bd=0, padx=14, pady=10,
            font=theme.UI, fg=theme.INK, bg=theme.WELL,
            selectbackground=theme.SELECTION, selectforeground=theme.INK,
            highlightthickness=1, highlightbackground=theme.WELL, highlightcolor=theme.LIVE,
            spacing3=5, state="disabled",
        )
        self._log_scroll = ttk.Scrollbar(log_wrap, command=self.log.yview)
        self.log.configure(yscrollcommand=self._log_scroll.set)
        self._log_scroll.pack(side="right", fill="y", padx=(0, 6), pady=6)
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("时间", foreground=theme.FAINT, font=theme.MONO)
        self.log.tag_configure("提示", foreground=theme.MUTED)
        for name, color in (
            ("调试", theme.FAINT), ("信息", theme.MUTED), ("成功", theme.SUCCESS),
            ("警告", theme.WARNING), ("错误", theme.ACCENT), ("操作", theme.STEP),
        ):
            self.log.tag_configure(name, foreground=color)
        self._log_placeholder = True
        self._log_follow = True
        self._log_stick_token = 0
        self._log_writing = False
        self._log_sticking = False
        self._log_scrollbar_drag = False
        self._log_user_job = None
        self._log_size = (0, 0)
        self.log.bind("<MouseWheel>", self._note_user_scroll, add="+")
        self.log.bind("<Button-4>", self._note_user_scroll, add="+")
        self.log.bind("<Button-5>", self._note_user_scroll, add="+")
        self._log_scroll.bind("<ButtonPress-1>", self._on_log_scrollbar_press, add="+")
        self._log_scroll.bind("<ButtonRelease-1>", self._on_log_scrollbar_release, add="+")
        self._log_scroll.bind("<MouseWheel>", self._on_log_scrollbar_wheel)
        self.log.bind("<Configure>", self._on_log_configure)
        self.log.configure(state="normal")
        self.log.insert("end", "点击「开始」后，运行记录会显示在这里。\n", "提示")
        self.log.configure(state="disabled")
        self._restore_schedule()

    def _apply_state(self):
        state = control.snapshot()
        active = state["active"]
        paused = state["paused"]
        if not active:
            label, color = "○  未开始", theme.MUTED
        elif paused:
            label, color = "●  已暂停", theme.WARNING
        else:
            label, color = "●  运行中", theme.LIVE
        self.status.configure(text=label, fg=color)
        room_text, room_kind = control.room_caption(state)
        room_colors = {"room": theme.INK, "pending": theme.WARNING, "muted": theme.MUTED}
        self.room_label.configure(text=room_text, fg=room_colors[room_kind])
        self._sync_draw(state)
        for button, enabled in (
            (self.start_button, not active), (self.pause_button, active and not paused),
            (self.resume_button, active and paused), (self.restart_button, active),
        ):
            button.state(["!disabled" if enabled else "disabled"])
        self.resume_button.configure(style="Primary.TButton" if paused else "TButton")
        self._sync_tray_icon(active and not paused)

    def _sync_draw(self, state):
        """参与福袋时，在当前直播间左边显示奖品和开奖倒计时。"""
        prize = str(state.get("prize") or "").strip()
        deadline = state.get("draw_at")
        if not prize or deadline is None:
            if self._draw_shown:
                self.prize_box.pack_forget()
                self.prize_rule.pack_forget()
                self._draw_shown = False
            return
        clock, hint = control.draw_clock(deadline)
        if self.prize_label.cget("text") != prize:
            self.prize_label.configure(text=prize)
        if self.countdown_label.cget("text") != clock:
            self.countdown_label.configure(text=clock, fg=theme.LIVE if not hint else theme.WARNING)
        if self.countdown_hint.cget("text") != hint:
            self.countdown_hint.configure(text=hint)
        if not self._draw_shown:
            self.prize_box.pack(side="left", fill="y", before=self.room_info)
            self.prize_rule.pack(side="left", fill="y", pady=14, before=self.room_info)
            self._draw_shown = True

    def _sync_tray_icon(self, running):
        """运行中原色，未开始或已暂停用暗色。图标没变就不动托盘。"""
        if self.tray is None or not self._tray_icons or self._tray_lit == running:
            return
        self._tray_lit = running
        try:
            self.tray.icon = self._tray_icons[0 if running else 1]
        except Exception:
            self._tray_lit = None

    def _note_user_scroll(self, _event=None):
        """只有人自己滚动才离开底部。插入日志时视口比例会变，不能拿来判断。"""
        if self._log_writing or self._log_sticking or self._exiting:
            return
        self._log_follow = False
        if self._log_scrollbar_drag or self._log_user_job is not None:
            return
        self._log_user_job = self.root.after_idle(self._apply_user_scroll)

    def _on_log_scrollbar_press(self, _event=None):
        self._log_scrollbar_drag = True
        self._note_user_scroll()

    def _on_log_scrollbar_release(self, _event=None):
        self._log_scrollbar_drag = False
        self._note_user_scroll()

    def _on_log_scrollbar_wheel(self, event):
        step = int(-event.delta / 120) if event.delta else 0
        if step == 0:
            step = -1 if event.delta > 0 else 1
        self.log.yview_scroll(step, "units")
        self._note_user_scroll()
        return "break"

    def _apply_user_scroll(self):
        self._log_user_job = None
        if self._exiting or self._log_scrollbar_drag:
            return
        if self._log_writing or self._log_sticking:
            self._log_user_job = self.root.after_idle(self._apply_user_scroll)
            return
        self._log_follow = self._log_is_at_bottom()
        if self._log_follow:
            self._schedule_log_stick()
        else:
            self._log_stick_token += 1

    def _log_is_at_bottom(self):
        try:
            _first, last = self.log.yview()
        except tk.TclError:
            return True
        if last >= 0.999:
            return True
        return last >= 0.99 and self.log.bbox("end-1c") is not None

    def _on_log_configure(self, event):
        size = (event.width, event.height)
        if size == self._log_size:
            return
        self._log_size = size
        if self._log_follow and not self._log_writing:
            self._schedule_log_stick()

    def _insert_log_line(self, line):
        match = _LOG_LINE.match(line)
        if match and match[2] == "调试" and getattr(sys, "frozen", False):
            return
        if self._log_placeholder:
            self.log.delete("1.0", "end")
            self._log_placeholder = False
        if match:
            stamp, level, detail = match.groups()
            detail_tags = (level,) if level in ("调试", "错误", "警告") else ()
            self.log.insert("end", stamp, ("时间",), level, (level,), detail + "\n", detail_tags)
        else:
            self.log.insert("end", line + "\n", ())

    def _trim_log(self):
        row_count = int(self.log.index("end-1c").split(".")[0])
        if row_count > 401:
            self.log.delete("1.0", f"{row_count - 400}.0")

    def _schedule_log_stick(self):
        """大批量插入后行高要等排版才准，排完再贴一次底部。"""
        if not self._log_follow:
            return
        self._log_stick_token += 1
        token = self._log_stick_token
        self.root.after_idle(lambda token=token: self._stick_log_bottom(token))
        self.root.after(30, lambda token=token: self._stick_log_bottom(token))

    def _stick_log_now(self):
        self._log_sticking = True
        try:
            try:
                self.log.count("1.0", "end", "ypixels")
                self.log.see("end-1c")
                self.log.yview_moveto(1.0)
            except tk.TclError:
                return
        finally:
            self._log_sticking = False

    def _stick_log_bottom(self, token):
        if self._exiting or token != self._log_stick_token or not self._log_follow:
            return
        self._stick_log_now()

    def _write_logs(self, lines):
        """一次写入多行。人没往上翻时，写完再贴底，避免插入过程中把视口误判成已离开底部。"""
        if not lines:
            return
        follow = self._log_follow
        self._log_writing = True
        self.log.configure(state="normal")
        try:
            for line in lines:
                self._insert_log_line(line)
            self._trim_log()
            if follow:
                self._stick_log_now()
                self._schedule_log_stick()
            else:
                self._log_stick_token += 1
        finally:
            self.log.configure(state="disabled")
            self._log_writing = False

    def _append(self, line):
        self._write_logs([line])

    def _pump(self):
        if self._exiting:
            return
        batch = []
        while True:
            try:
                batch.append(self.lines.get_nowait())
            except queue.Empty:
                break
        self._write_logs(batch)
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
            self.schedule_label.configure(text=text, fg=theme.WARNING)
            self.schedule_label.pack(side="left", padx=(0, 8))
            self.schedule_remove.pack(side="left")
            return
        if mode == "status":
            self.schedule_label.configure(text=text, fg=theme.ACCENT)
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

        dialog = theme.dialog(self.root, "定时关闭")
        self._schedule_dialog = dialog
        dialog.resizable(False, False)
        theme.dialog_heading(dialog, "定时关闭", "选择一段时长，或指定关闭时间。")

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

        def section(title, choices):
            panel = tk.Frame(dialog, bg=theme.PANEL, padx=14, pady=12)
            panel.pack(fill="x", padx=20, pady=(0, 8))
            tk.Label(panel, text=title, bg=theme.PANEL, fg=theme.INK, font=theme.LABEL).pack(anchor="w")
            presets = tk.Frame(panel, bg=theme.PANEL)
            presets.pack(fill="x", pady=(8, 0))
            for label, text in choices:
                theme.button(presets, label, lambda value=text: use(value)).pack(side="left", padx=(0, 6))
            form = tk.Frame(panel, bg=theme.PANEL)
            form.pack(fill="x", pady=(10, 0))
            return form

        later = section("按时长", (("30 分钟", "30"), ("1 小时", "60"), ("2 小时", "120"), ("3 小时", "180")))
        count_box = ttk.Spinbox(later, from_=1, to=1440, increment=5, width=5, font=theme.MONO, justify="center")
        count_box.pack(side="left")
        count_box.set(str(minutes))
        tk.Label(later, text="分钟后", bg=theme.PANEL, fg=theme.MUTED, font=theme.UI).pack(side="left", padx=8)

        def confirm_minutes():
            raw = count_box.get().strip()
            if not raw.isdigit() or int(raw) < 1:
                theme.message(dialog, "填写分钟数", "请输入大于 0 的整数。")
                return
            use(raw)

        theme.button(later, "设定时长", confirm_minutes).pack(side="right")
        count_box.bind("<Return>", lambda _event: confirm_minutes())

        custom = section("按时间", (("22:00", "22:00"), ("23:00", "23:00"), ("00:00", "00:00")))
        hour_box = ttk.Spinbox(
            custom, from_=0, to=23, wrap=True, width=3, format="%02.0f", font=theme.MONO, justify="center",
        )
        hour_box.pack(side="left")
        tk.Label(custom, text=":", bg=theme.PANEL, fg=theme.MUTED, font=theme.MONO).pack(side="left", padx=4)
        minute_box = ttk.Spinbox(
            custom, from_=0, to=59, wrap=True, width=3, format="%02.0f", font=theme.MONO, justify="center",
        )
        minute_box.pack(side="left")
        hour_box.set(f"{hour:02d}")
        minute_box.set(f"{minute:02d}")

        def confirm_clock():
            try:
                text = f"{int(hour_box.get()):02d}:{int(minute_box.get()):02d}"
            except ValueError:
                theme.message(dialog, "填写关闭时间", "请选择小时和分钟。")
                return
            use(text)

        theme.button(custom, "设定时间", confirm_clock).pack(side="right")
        for box in (hour_box, minute_box):
            box.bind("<Return>", lambda _event: confirm_clock())

        dialog.bind("<Escape>", lambda _event: close())
        dialog.protocol("WM_DELETE_WINDOW", close)
        bar = tk.Frame(dialog, bg=theme.WINDOW)
        bar.pack(fill="x", padx=20, pady=(4, 16))
        theme.button(bar, "取消", close).pack(side="right")
        theme.center_dialog(dialog, self.root)
        dialog.grab_set()
        count_box.focus_set()

    def _apply_schedule(self, text, parent=None):
        text = str(text or "").strip()
        try:
            deadline, label = control.parse_shutdown_text(text)
        except ValueError as exc:
            theme.message(parent or self.root, "检查关闭时间", str(exc))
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
            theme.message(
                self.root, "还没有关注直播间",
                "在「设置」的「关注直播间」中添加直播间，保存后即可切换。",
            )
            return

        dialog = theme.dialog(self.root, "切换直播间")
        self._switch_dialog = dialog
        dialog.geometry("460x390")
        dialog.minsize(380, 300)
        theme.dialog_heading(
            dialog, "切换直播间",
            "挂机时会切换到所选直播间。未开始或已暂停时，开始或继续挂机后再切换。",
        )
        list_area = tk.Frame(dialog, bg=theme.WINDOW)
        listing = theme.listbox(list_area)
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
                theme.message(dialog, "选择直播间", "选中列表中的一个直播间后再切换。")
                return
            name = rooms[picked[0]]
            control.request_switch(name)
            close()

        listing.bind("<Double-Button-1>", confirm)
        listing.bind("<Return>", confirm)
        dialog.bind("<Escape>", lambda _event: close())
        dialog.protocol("WM_DELETE_WINDOW", close)

        bar = tk.Frame(dialog, bg=theme.WINDOW)
        theme.button(bar, "切换到这里", confirm, primary=True).pack(side="right")
        theme.button(bar, "取消", close).pack(side="right", padx=(0, 8))
        bar.pack(side="bottom", fill="x", padx=20, pady=16)
        list_area.pack(fill="both", expand=True, padx=20)
        theme.center_dialog(dialog, self.root)
        dialog.grab_set()
        listing.focus_set()

    def _open_draw_history(self):
        """打开已开奖的记录。关闭后再打开，会读到最新一场。"""
        existing = self._history_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.destroy()
            except tk.TclError:
                pass
            self._history_dialog = None

        from douyin_guaji.paths import load_draw_history, load_draw_stats

        source = list(reversed(load_draw_history()))
        stats = load_draw_stats()
        dialog = theme.dialog(self.root, "开奖历史")
        self._history_dialog = dialog
        dialog.geometry("560x600")
        dialog.minsize(480, 400)
        caption_label = theme.dialog_heading(
            dialog, "开奖历史", _history_caption(source, source, False, stats), wraplength=500,
        )

        win_var = tk.BooleanVar(value=False)
        miss_var = tk.BooleanVar(value=False)
        today_var = tk.BooleanVar(value=False)
        panel = tk.Frame(dialog, bg=theme.WELL, highlightbackground=theme.LINE, highlightthickness=1)
        history = _DrawHistoryList(panel, source)
        history.pack(fill="both", expand=True)
        dialog.history_list = history

        def apply_filter():
            result = "win" if win_var.get() else "miss" if miss_var.get() else None
            day = time.strftime("%Y-%m-%d") if today_var.get() else None
            shown = _filter_draw_history(source, result=result, day=day)
            filtering = result is not None or day is not None
            caption_label.configure(text=_history_caption(source, shown, filtering, stats))
            if not source:
                empty = "记录已清空" if int(stats.get("total") or 0) > 0 else "还没有开奖记录"
            else:
                empty = "没有符合条件的记录"
            history.set_records(shown, empty_text=empty)

        def select_wins():
            if win_var.get():
                miss_var.set(False)
            apply_filter()

        def select_misses():
            if miss_var.get():
                win_var.set(False)
            apply_filter()

        def clear_history():
            if not source:
                return
            if not theme.message(
                dialog, "清空开奖历史",
                f"清空全部 {len(source)} 场记录？统计会保留，记录清空后不能恢复。",
                confirm_text="清空",
            ):
                return
            from douyin_guaji.paths import clear_draw_history, load_draw_stats

            clear_draw_history()
            source.clear()
            stats.clear()
            stats.update(load_draw_stats())
            win_var.set(False)
            miss_var.set(False)
            today_var.set(False)
            apply_filter()

        filters = tk.Frame(dialog, bg=theme.PANEL)
        ttk.Checkbutton(filters, text="只看中奖", variable=win_var, command=select_wins).pack(side="left")
        ttk.Checkbutton(filters, text="只看未中奖", variable=miss_var, command=select_misses).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(filters, text="只看今天", variable=today_var, command=apply_filter).pack(side="left", padx=(12, 0))
        theme.button(filters, "清空", clear_history).pack(side="right")

        def close():
            self._history_dialog = None
            dialog.destroy()

        dialog.bind("<Escape>", lambda _event: close())
        dialog.protocol("WM_DELETE_WINDOW", close)
        bar = tk.Frame(dialog, bg=theme.WINDOW)
        close_button = theme.button(bar, "关闭", close, primary=True)
        close_button.pack(side="right")
        bar.pack(side="bottom", fill="x", padx=20, pady=16)
        filters.pack(fill="x", padx=20, pady=(0, 10))
        panel.pack(fill="both", expand=True, padx=20)
        dialog.update_idletasks()
        history.refresh()
        theme.center_dialog(dialog, self.root)
        dialog.grab_set()
        close_button.focus_set()
        return dialog

    def _open_settings(self):
        """关注名单、直播随机点赞和评论。"""
        from douyin_guaji.paths import DEFAULT_LIVE_COMMENTS, load_settings, save_settings

        settings = load_settings()
        dialog = theme.dialog(self.root, "设置")
        dialog.geometry("620x540")
        dialog.minsize(480, 400)
        theme.dialog_heading(dialog, "挂机设置")

        notebook = ttk.Notebook(dialog)
        notebook.enable_traversal()

        def show_hint(page, text):
            hint = tk.Label(
                page, text=text, bg=theme.PANEL, fg=theme.MUTED,
                font=theme.SMALL, wraplength=440, justify="left", anchor="w",
            )
            hint.pack(fill="x", padx=14, pady=(12, 8))
            hint.bind("<Configure>", lambda event: hint.configure(wraplength=event.width))

        def add_page(title, key, hint):
            page = tk.Frame(notebook, bg=theme.PANEL)
            notebook.add(page, text=title)
            show_hint(page, hint)
            value = settings.get(key) or []
            items = [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []
            editor = _KeywordEditor(page, items)
            editor.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            return editor

        follow_editor = add_page(
            "关注直播间",
            "followed_lives",
            "当前这场停播，或 2 分钟没有福袋，就关掉并按这个顺序看下一家。上移、下移或按住拖动可调整顺序。都看过就去搜索；搜索的也不行，再从名单重新看。",
        )

        interact = tk.Frame(notebook, bg=theme.PANEL)
        notebook.add(interact, text="直播互动")
        show_hint(interact, f"等待福袋或开奖时，按下方选项随机点赞或评论。重置会恢复预置的 {len(DEFAULT_LIVE_COMMENTS)} 条评论。")
        like_var = tk.BooleanVar(value=bool(settings.get("random_like", True)))
        comment_var = tk.BooleanVar(value=bool(settings.get("random_comment", True)))
        checks = tk.Frame(interact, bg=theme.PANEL)
        checks.pack(anchor="w", padx=14, pady=(0, 8))
        ttk.Checkbutton(checks, text="随机点赞", variable=like_var).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(checks, text="随机评论", variable=comment_var).pack(side="left")
        live_value = settings.get("live_comments") or []
        live_items = [str(item).strip() for item in live_value if str(item).strip()] if isinstance(live_value, list) else []
        live_editor = _KeywordEditor(interact, live_items, reset_items=DEFAULT_LIVE_COMMENTS)
        live_editor.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        def save():
            settings["followed_lives"] = follow_editor.items()
            settings["live_comments"] = live_editor.items()
            settings["random_like"] = bool(like_var.get())
            settings["random_comment"] = bool(comment_var.get())
            path = save_settings(settings)
            self._append(f"设置已保存：{path}")
            dialog.destroy()

        bar = tk.Frame(dialog, bg=theme.WINDOW)
        theme.button(bar, "保存设置", save, primary=True).pack(side="right")
        theme.button(bar, "取消", dialog.destroy).pack(side="right", padx=(0, 8))
        bar.pack(side="bottom", fill="x", padx=20, pady=16)
        notebook.pack(fill="both", expand=True, padx=20)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        theme.center_dialog(dialog, self.root)
        dialog.grab_set()
        notebook.focus_set()

    def _choose_device(self, choices):
        done = threading.Event()
        holder = {"id": choices[0][1]}

        def ask():
            self._show_window()
            dialog = theme.dialog(self.root, "选择设备")
            theme.dialog_heading(dialog, "选择设备", "当前连接了多台设备。选择一台后继续。")
            panel = tk.Frame(dialog, bg=theme.PANEL, padx=10, pady=6)
            panel.pack(fill="x", padx=20)
            selected = tk.IntVar(value=choices[0][0])
            for number, _device_id, label in choices:
                ttk.Radiobutton(panel, text=label, variable=selected, value=number).pack(fill="x")

            def confirm():
                picked = {number: device_id for number, device_id, _label in choices}
                holder["id"] = picked.get(selected.get(), choices[0][1])
                dialog.destroy()
                done.set()

            confirm_button = theme.button(dialog, "使用此设备", confirm, primary=True)
            confirm_button.pack(anchor="e", padx=20, pady=16)
            dialog.protocol("WM_DELETE_WINDOW", confirm)
            theme.center_dialog(dialog, self.root)
            dialog.grab_set()
            confirm_button.focus_set()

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
