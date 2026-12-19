"""开奖历史要记下未中奖，并且在历史窗口里能看见。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji.paths import (
    append_draw_history,
    clear_draw_history,
    draw_stats_from_records,
    load_draw_history,
    load_draw_stats,
)


def _room():
    sys.path.insert(0, str(ROOT / "tests"))
    from test_draw_popup import StayInRoomTest

    return StayInRoomTest().make_lot()


class DrawHistoryFileTest(unittest.TestCase):
    def test_file_keeps_miss_coupon_and_win(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "draw_history.json"
            append_draw_history({
                "time": "2026-12-14 15:40:12", "room": "甲直播间", "prize": "纸巾", "result": "miss",
            }, path)
            append_draw_history({
                "time": "2026-12-14 15:50:12", "room": "乙直播间", "prize": "支付券", "result": "coupon",
            }, path)
            append_draw_history({
                "time": "2026-12-14 16:00:12", "room": "丙直播间", "prize": "保温杯", "result": "win",
            }, path)
            loaded = load_draw_history(path)
        self.assertEqual([item["result"] for item in loaded], ["miss", "coupon", "win"])
        self.assertEqual(loaded[0]["room"], "甲直播间")
        self.assertEqual(loaded[0]["prize"], "纸巾")

    def test_clear_removes_records(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "draw_history.json"
            append_draw_history({
                "time": "2026-12-14 15:40:12", "room": "甲直播间", "prize": "纸巾", "result": "miss",
            }, path)
            self.assertEqual(clear_draw_history(path), [])
            self.assertEqual(load_draw_history(path), [])
            append_draw_history({
                "time": "2026-12-14 16:00:12", "room": "丙直播间", "prize": "保温杯", "result": "win",
            }, path)
            loaded = load_draw_history(path)
            stats = load_draw_stats(path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["room"], "丙直播间")
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["win"], 1)
        self.assertEqual(stats["miss"], 1)

    def test_clear_keeps_stats_and_later_draws_add_on(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "draw_history.json"
            append_draw_history({
                "time": "2026-12-14 15:40:12", "room": "甲直播间", "prize": "纸巾", "result": "miss",
            }, path)
            append_draw_history({
                "time": "2026-12-14 15:50:12", "room": "乙直播间", "prize": "支付券", "result": "coupon",
            }, path)
            append_draw_history({
                "time": "2026-12-14 16:00:12", "room": "丙直播间", "prize": "保温杯", "result": "win",
            }, path)
            self.assertEqual(clear_draw_history(path), [])
            self.assertEqual(load_draw_history(path), [])
            stats = load_draw_stats(path)
            self.assertEqual(stats, {"total": 3, "win": 1, "miss": 1, "coupon": 1})
            append_draw_history({
                "time": "2026-12-14 16:10:12", "room": "丁直播间", "prize": "雨伞", "result": "win",
            }, path)
            loaded = load_draw_history(path)
            stats = load_draw_stats(path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["win"], 2)
        self.assertEqual(stats["miss"], 1)
        self.assertEqual(stats["coupon"], 1)

    def test_keeps_every_record_beyond_old_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "draw_history.json"
            for index in range(301):
                append_draw_history({
                    "time": f"2026-12-14 15:{index // 60:02d}:{index % 60:02d}",
                    "room": f"直播间{index:03d}",
                    "prize": f"奖品{index:03d}",
                    "result": "win" if index % 10 == 0 else "miss",
                }, path)
            loaded = load_draw_history(path)
        self.assertEqual(len(loaded), 301)
        self.assertEqual(loaded[0]["room"], "直播间000")
        self.assertEqual(loaded[-1]["room"], "直播间300")
        self.assertEqual(sum(1 for item in loaded if item["result"] == "win"), 31)


class DrawHistoryRecordTest(unittest.TestCase):
    def test_closing_miss_popup_writes_history_once(self):
        import douyin_guaji.paths as paths

        saved = []

        def fake_append(record, path=None):
            saved.append(dict(record))
            return list(saved)

        original = paths.append_draw_history
        paths.append_draw_history = fake_append
        try:
            lot = _room()
            del lot._remember_draw
            lot._fudai_content_text = "保温杯"
            lot._current_watch_name = "测试直播间"
            lot._draw_noted = False
            lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False
            lot.sight.draw_result_popup = lambda: {
                "kind": "miss",
                "button": ("我知道了", 540, 1500),
                "agreement_y": None,
            }
            self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
            self.assertEqual(saved[0]["result"], "miss")
            self.assertEqual(saved[0]["room"], "测试直播间")
            self.assertEqual(saved[0]["prize"], "保温杯")
            self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
            self.assertEqual(len(saved), 1)
        finally:
            paths.append_draw_history = original

    def test_unknown_and_coupon_and_win_are_recorded(self):
        import douyin_guaji.paths as paths

        saved = []

        def fake_append(record, path=None):
            saved.append(dict(record))
            return list(saved)

        original = paths.append_draw_history
        paths.append_draw_history = fake_append
        try:
            lot = _room()
            del lot._remember_draw
            lot._fudai_content_text = "福袋奖品"
            lot._current_watch_name = "另一间"
            lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False

            lot._draw_noted = False
            lot.sight.draw_result_popup = lambda: {
                "kind": "unknown", "button": None, "agreement_y": None,
            }
            lot.is_in_live_room(refresh=False, check_ended=False)

            lot._draw_noted = False
            lot.sight.draw_result_popup = lambda: {
                "kind": "coupon", "button": ("领取并使用", 540, 1280), "agreement_y": None,
            }
            lot.is_in_live_room(refresh=False, check_ended=False)

            lot._draw_noted = False
            lot.sight.draw_result_popup = lambda: {
                "kind": "win", "button": None, "agreement_y": 1438,
            }
            lot.is_in_live_room(refresh=False, check_ended=False)
        finally:
            paths.append_draw_history = original
        self.assertEqual([item["result"] for item in saved], ["miss", "coupon", "win"])

    def test_live_miss_card_is_written_when_settled(self):
        import douyin_guaji.paths as paths

        saved = []

        def fake_append(record, path=None):
            saved.append(dict(record))
            return list(saved)

        original = paths.append_draw_history
        paths.append_draw_history = fake_append
        try:
            lot = _room()
            del lot._remember_draw
            lot._fudai_content_text = "钓鱼伞"
            lot._current_watch_name = "创威"
            lot._draw_noted = False
            lot.sight.vision = type(lot.sight.vision)([
                ("未中奖场好运在路上", 220, 488, 860, 568),
                ("-祝你一句祝福-", 340, 685, 740, 755),
                ("我知道了", 400, 1312, 680, 1382),
            ])
            lot.sight.layout.resolution_ratio_x = 1080
            lot.sight.layout.resolution_ratio_y = 2340
            self.assertTrue(lot.settle_draw_result(80))
        finally:
            paths.append_draw_history = original
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["result"], "miss")
        self.assertEqual(saved[0]["room"], "创威")
        self.assertEqual(saved[0]["prize"], "钓鱼伞")
        self.assertEqual(lot.actions.clicks[0], ("dev", 540, 1347))


class DrawHistoryFilterTest(unittest.TestCase):
    def test_wins_misses_and_today_can_combine(self):
        from douyin_guaji.app import _filter_draw_history, _history_caption

        records = [
            {"time": "2026-12-18 09:00:00", "room": "今天未中", "prize": "纸巾", "result": "miss"},
            {"time": "2026-12-18 10:00:00", "room": "今天券", "prize": "支付券", "result": "coupon"},
            {"time": "2026-12-18 11:00:00", "room": "今天中奖", "prize": "保温杯", "result": "win"},
            {"time": "2026-12-14 16:00:12", "room": "往日中奖", "prize": "雨伞", "result": "win"},
            {"time": "看不出日期", "room": "无日期", "prize": "福袋", "result": "win"},
        ]
        wins = _filter_draw_history(records, result="win")
        self.assertEqual([item["room"] for item in wins], ["今天中奖", "往日中奖", "无日期"])
        misses = _filter_draw_history(records, result="miss")
        self.assertEqual([item["room"] for item in misses], ["今天未中", "今天券"])
        today = _filter_draw_history(records, day="2026-12-18")
        self.assertEqual([item["room"] for item in today], ["今天未中", "今天券", "今天中奖"])
        both = _filter_draw_history(records, result="win", day="2026-12-18")
        self.assertEqual([item["room"] for item in both], ["今天中奖"])
        self.assertIn("当前显示 1 场", _history_caption(records, both, True))
        self.assertIn("没有符合条件的记录", _history_caption(records, [], True))
        self.assertIn("最近的在最上面", _history_caption(records, records, False))
        kept = {"total": 5, "win": 3, "miss": 1, "coupon": 1}
        self.assertEqual(_history_caption([], [], False, kept), "共 5 场，中奖 3 场，未中奖 2 场。")


class DrawHistoryWindowTest(unittest.TestCase):
    def test_dialog_shows_miss_rows_on_screen(self):
        import tkinter as tk

        from douyin_guaji import theme
        from douyin_guaji.app import App
        import douyin_guaji.paths as paths

        records = [
            {"time": "2026-12-14 15:40:12", "room": "甲直播间", "prize": "纸巾", "result": "miss"},
            {"time": "2026-12-14 15:50:12", "room": "乙直播间", "prize": "支付券", "result": "coupon"},
            {"time": "2026-12-14 16:00:12", "room": "丙直播间", "prize": "保温杯", "result": "win"},
        ]
        original = paths.load_draw_history
        original_stats = paths.load_draw_stats
        paths.load_draw_history = lambda path=None: list(records)
        paths.load_draw_stats = lambda path=None: draw_stats_from_records(records)
        root = tk.Tk()
        try:
            root.geometry("860x620+40+40")
            theme.configure(root)
            root.update_idletasks()
            app = object.__new__(App)
            app.root = root
            app._history_dialog = None
            dialog = app._open_draw_history()
            dialog.update()
            root.update()

            texts = []

            def walk(widget):
                if isinstance(widget, tk.Label):
                    texts.append(str(widget.cget("text")))
                for child in widget.winfo_children():
                    walk(child)

            walk(dialog)
            self.assertIn("未中奖", texts)
            self.assertIn("未中奖，获得优惠券", texts)
            self.assertIn("中奖", texts)
            self.assertIn("甲直播间", texts)
            self.assertIn("纸巾", texts)
            self.assertTrue(any("未中奖 2 场" in text for text in texts))

            dialog_top = dialog.winfo_rooty()
            dialog_bottom = dialog_top + dialog.winfo_height()

            def label_named(text):
                found = []

                def search(widget):
                    if isinstance(widget, tk.Label) and str(widget.cget("text")) == text:
                        found.append(widget)
                    for child in widget.winfo_children():
                        search(child)

                search(dialog)
                self.assertTrue(found, text)
                return found[0]

            for text in ("未中奖", "未中奖，获得优惠券", "中奖", "甲直播间"):
                label = label_named(text)
                self.assertGreater(label.winfo_height(), 0, text)
                self.assertEqual(label.winfo_viewable(), 1, text)
                y = label.winfo_rooty()
                self.assertGreaterEqual(y, dialog_top, text)
                self.assertLess(y + label.winfo_height(), dialog_bottom, text)
        finally:
            paths.load_draw_history = original
            paths.load_draw_stats = original_stats
            root.destroy()


def _visible_label_texts(dialog, canvas):
    import tkinter as tk

    top = canvas.winfo_rooty()
    bottom = top + canvas.winfo_height()
    found = []

    def walk(widget):
        if isinstance(widget, tk.Label) and widget.winfo_viewable():
            y = widget.winfo_rooty()
            height = widget.winfo_height()
            if y < bottom and y + height > top:
                found.append(str(widget.cget("text")))
        for child in widget.winfo_children():
            walk(child)

    walk(dialog)
    return found


def _count_labels(widget):
    import tkinter as tk

    total = 1 if isinstance(widget, tk.Label) else 0
    for child in widget.winfo_children():
        total += _count_labels(child)
    return total


class DrawHistoryVirtualListTest(unittest.TestCase):
    def _open(self, records):
        import tkinter as tk

        from douyin_guaji import theme
        from douyin_guaji.app import App
        import douyin_guaji.paths as paths

        original = paths.load_draw_history
        original_stats = paths.load_draw_stats
        paths.load_draw_history = lambda path=None: list(records)
        paths.load_draw_stats = lambda path=None: draw_stats_from_records(records)
        root = tk.Tk()
        root.geometry("860x620+40+40")
        theme.configure(root)
        root.update_idletasks()
        app = object.__new__(App)
        app.root = root
        app._history_dialog = None
        dialog = app._open_draw_history()
        dialog.update()
        root.update()
        self.addCleanup(root.destroy)
        self.addCleanup(lambda: setattr(paths, "load_draw_history", original))
        self.addCleanup(lambda: setattr(paths, "load_draw_stats", original_stats))
        return dialog

    def test_thousands_of_rows_only_build_the_visible_ones(self):
        import time

        records = [
            {
                "time": f"2026-12-14 15:{index // 60:02d}:{index % 60:02d}",
                "room": f"直播间{index:04d}" + ("测" * (40 if index % 17 == 0 else 0)),
                "prize": f"奖品{index:04d}" + ("福" * (30 if index % 19 == 0 else 0)),
                "result": ("win", "miss", "coupon")[index % 3],
            }
            for index in range(2000)
        ]
        started = time.perf_counter()
        dialog = self._open(records)
        elapsed = time.perf_counter() - started
        labels = _count_labels(dialog)
        self.assertLess(labels, 80, labels)
        self.assertLess(elapsed, 2.0, elapsed)
        visible = _visible_label_texts(dialog, dialog.history_list.canvas)
        self.assertIn(records[-1]["room"], visible)
        self.assertNotIn(records[0]["room"], visible)

    def test_scrolling_reaches_every_row_and_the_ends(self):
        records = []
        for index in range(36):
            long_name = index % 5 == 0
            records.append({
                "time": f"2026-12-14 15:{index // 60:02d}:{index % 60:02d}",
                "room": (f"直播间{index:02d}" + "甲" * 70) if long_name else f"房间{index:02d}",
                "prize": (f"奖品{index:02d}" + "福" * 50) if index % 7 == 0 else f"礼物{index:02d}",
                "result": ("win", "miss", "coupon")[index % 3],
            })
        dialog = self._open(records)
        view = dialog.history_list
        rooms = {item["room"] for item in records}
        seen = set()

        def collect():
            for text in _visible_label_texts(dialog, view.canvas):
                if text in rooms:
                    seen.add(text)

        guard = 0
        while guard < 4000:
            guard += 1
            collect()
            if view.at_end:
                break
            previous = view.position
            view.scroll_by(18)
            dialog.update()
            if view.position == previous and not view.at_end:
                self.fail(f"滚动停住了：{previous}")
        self.assertTrue(view.at_end)
        self.assertEqual(seen, rooms)
        self.assertLess(_count_labels(dialog), 80)

        view.reveal_fraction(0)
        dialog.update()
        self.assertTrue(view.at_start)
        top = _visible_label_texts(dialog, view.canvas)
        self.assertIn(records[-1]["room"], top)
        self.assertNotIn(records[0]["room"], top)

        view.reveal_fraction(1)
        dialog.update()
        self.assertTrue(view.at_end)
        bottom = _visible_label_texts(dialog, view.canvas)
        self.assertIn(records[0]["room"], bottom)
        self.assertNotIn(records[-1]["room"], bottom)

    def test_filters_wins_today_and_clear(self):
        import time
        import tkinter as tk
        from tkinter import ttk

        from douyin_guaji import theme
        import douyin_guaji.paths as paths

        today = time.strftime("%Y-%m-%d")
        records = [
            {"time": "2020-01-01 08:00:00", "room": "往日未中", "prize": "纸巾", "result": "miss"},
            {"time": f"{today} 09:00:00", "room": "今天未中", "prize": "支付券", "result": "coupon"},
            {"time": f"{today} 11:00:00", "room": "今天中奖", "prize": "保温杯", "result": "win"},
            {"time": "2020-01-02 12:00:00", "room": "往日中奖", "prize": "雨伞", "result": "win"},
        ]
        dialog = self._open(records)

        def named(kind, text):
            found = []

            def walk(widget):
                if isinstance(widget, kind) and str(widget.cget("text")) == text:
                    found.append(widget)
                for child in widget.winfo_children():
                    walk(child)

            walk(dialog)
            self.assertTrue(found, text)
            return found[0]

        def rooms():
            return _visible_label_texts(dialog, dialog.history_list.canvas)

        def captions():
            found = []

            def walk(widget):
                if isinstance(widget, tk.Label):
                    found.append(str(widget.cget("text")))
                for child in widget.winfo_children():
                    walk(child)

            walk(dialog)
            return found

        named(ttk.Checkbutton, "只看中奖").invoke()
        dialog.update()
        shown = rooms()
        self.assertIn("今天中奖", shown)
        self.assertIn("往日中奖", shown)
        self.assertNotIn("今天未中", shown)
        self.assertNotIn("往日未中", shown)
        self.assertTrue(any("当前显示 2 场" in text for text in captions()))

        named(ttk.Checkbutton, "只看今天").invoke()
        dialog.update()
        shown = rooms()
        self.assertIn("今天中奖", shown)
        self.assertNotIn("往日中奖", shown)
        self.assertNotIn("今天未中", shown)

        named(ttk.Checkbutton, "只看中奖").invoke()
        named(ttk.Checkbutton, "只看未中奖").invoke()
        dialog.update()
        shown = rooms()
        self.assertIn("今天未中", shown)
        self.assertNotIn("今天中奖", shown)
        self.assertNotIn("往日未中", shown)

        original_message = theme.message
        theme.message = lambda *args, **kwargs: False
        self.addCleanup(lambda: setattr(theme, "message", original_message))
        named(ttk.Button, "清空").invoke()
        dialog.update()
        self.assertIn("今天未中", rooms())

        cleared = []

        def fake_clear(path=None):
            cleared.append(True)
            return []

        paths_clear = paths.clear_draw_history
        paths.clear_draw_history = fake_clear
        theme.message = lambda *args, **kwargs: True
        self.addCleanup(lambda: setattr(paths, "clear_draw_history", paths_clear))
        named(ttk.Button, "清空").invoke()
        dialog.update()
        self.assertTrue(cleared)
        shown = rooms()
        self.assertNotIn("今天中奖", shown)
        self.assertNotIn("今天未中", shown)
        self.assertNotIn("往日中奖", shown)
        self.assertNotIn("往日未中", shown)
        self.assertTrue(any("共 4 场，中奖 2 场，未中奖 2 场。" in text for text in captions()))
        self.assertTrue(any("记录已清空" in text for text in captions()))
        self.assertFalse(any("参与福袋并等到开奖后" in text for text in captions()))


if __name__ == "__main__":
    unittest.main()
