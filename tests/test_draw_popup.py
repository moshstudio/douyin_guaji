"""开奖结果弹窗：位置偏了也要认出来，并且不能因此退出直播间。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji.lottery import FudaiLottery
from douyin_guaji.recognize import Layout, Sight


class FakeVision:
    def __init__(self, regions, words=None):
        self.regions = regions
        self.words = words or {}

    def list_ocr_regions(self, x0, y0, x1, y1):
        return list(self.regions)

    def analyse_pic_word(self, name="", change_color=0):
        return self.words.get(name, "")


class FakeScreen:
    def __init__(self):
        self.shots = 0
        self.cuts = []

    def get_screenshot(self, device_id):
        self.shots += 1

    def cut_pic(self, left_up, right_down, target="", name=""):
        self.cuts.append(name)


class FakeActions:
    def __init__(self):
        self.clicks = []
        self.backs = []
        self.delays = []

    def click(self, device_id, x, y):
        self.clicks.append((device_id, x, y))

    def click_back(self, device_id):
        self.backs.append(device_id)

    def delay(self, seconds):
        self.delays.append(seconds)


def box(text, cx, cy, width=420, height=70):
    return (text, cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2)


class DrawPopupRecognitionTest(unittest.TestCase):
    def make_sight(self, regions, words=None):
        screen = FakeScreen()
        vision = FakeVision(regions, words)
        sight = Sight(screen, vision, Layout())
        return sight

    def test_shifted_miss_popup_is_still_a_miss(self):
        # 旧逻辑只认 y=655–755 的标题和 y=1200–1350 的按钮。这两行都偏出那两块。
        sight = self.make_sight([
            box("没有抽中福袋", 540, 980),
            box("我知道了", 540, 1500, width=280),
        ])
        popup = sight.draw_result_popup()
        self.assertEqual(popup["kind"], "miss")
        self.assertEqual(popup["button"], ("我知道了", 540, 1500))
        self.assertEqual(sight.screen.cuts, [])
        self.assertEqual(sight.check_lucky_draw_result(), 1)

    def test_miss_phrase_is_not_treated_as_a_win(self):
        sight = self.make_sight([
            box("没有抽中福袋", 540, 700),
            box("我知道了", 540, 1270, width=280),
        ])
        self.assertEqual(sight.draw_result_popup()["kind"], "miss")
        self.assertEqual(sight.check_lucky_draw_result(), 1)

    def test_coupon_and_win_and_unknown(self):
        coupon = self.make_sight([
            box("没有抽中", 540, 700),
            box("领取并使用", 540, 1280, width=320),
        ])
        self.assertEqual(coupon.draw_result_popup()["kind"], "coupon")
        self.assertEqual(coupon.check_lucky_draw_result(), 2)

        unknown = self.make_sight([box("与福袋擦肩而过", 540, 800, width=480)])
        self.assertEqual(unknown.draw_result_popup()["kind"], "unknown")
        self.assertEqual(unknown.check_lucky_draw_result(), 3)

        win = self.make_sight([
            box("抽中福袋", 540, 700),
            box("已阅读并同意", 540, 1438, width=360),
        ])
        self.assertEqual(win.draw_result_popup()["agreement_y"], 1438)
        self.assertEqual(win.check_lucky_draw_result(), 1438)

    def test_current_miss_card_uses_the_know_button(self):
        # 2026-12-14 17:23 创威直播间实拍。识别把逗号认成了「场」。
        sight = self.make_sight([
            box("未中奖场好运在路上", 540, 528, width=640, height=80),
            box("-祝你一句祝福-", 540, 720, width=400),
            box("日进斗金", 540, 947),
            box("本轮进等1人抽中", 540, 1091, width=480),
            box("我知道了", 540, 1347, width=280, height=70),
            box("可前往「通知消息-超级福袋助手」查看全部名单", 540, 1453, width=760, height=40),
        ])
        sight.layout.resolution_ratio_y = 2340
        popup = sight.draw_result_popup()
        self.assertEqual(popup["kind"], "miss")
        self.assertEqual(popup["button"], ("我知道了", 540, 1347))
        self.assertEqual(sight.check_lucky_draw_result(), 1)

    def test_short_miss_phrase_is_not_a_win(self):
        # 「没抽中福袋」里含有「抽中福袋」，不能当成中奖。
        sight = self.make_sight([
            box("没抽中福袋送你一个好运气", 540, 700, width=640),
            box("知道了", 540, 1200, width=240),
        ])
        self.assertEqual(sight.draw_result_popup()["kind"], "miss")
        self.assertEqual(sight.check_lucky_draw_result(), 1)

    def test_winner_count_line_alone_is_not_a_popup(self):
        sight = self.make_sight([box("本轮进等1人抽中", 540, 1091, width=480)])
        self.assertIsNone(sight.draw_result_popup())

    def test_win_without_agreement_still_counts(self):
        claim = self.make_sight([
            box("恭喜你中奖", 540, 700, width=360),
            box("去领奖", 540, 1280, width=240),
        ])
        popup = claim.draw_result_popup()
        self.assertEqual(popup["kind"], "win")
        self.assertEqual(popup["button"], ("去领奖", 540, 1280))
        self.assertEqual(claim.check_lucky_draw_result(), "win")

        immediate = self.make_sight([
            box("恭喜中奖", 540, 680, width=320),
            box("立即领取", 540, 1260, width=280),
        ])
        self.assertEqual(immediate.draw_result_popup()["kind"], "win")
        self.assertEqual(immediate.check_lucky_draw_result(), "win")

    def test_left_danmaku_is_not_a_popup(self):
        sight = self.make_sight([box("没有抽中", 80, 1400, width=160, height=40)])
        self.assertIsNone(sight.draw_result_popup())

    def test_legacy_crop_still_counts_when_band_sees_nothing(self):
        sight = self.make_sight([], {
            "lucky_draw_result": "没有抽中福袋",
            "no_award_confirm": "我知道了",
        })
        popup = sight.draw_result_popup()
        self.assertEqual(popup["kind"], "miss")
        self.assertIsNone(popup["button"])
        self.assertEqual(sight.check_lucky_draw_result(), 1)


class StayInRoomTest(unittest.TestCase):
    def make_lot(self):
        lot = object.__new__(FudaiLottery)
        lot.layout = Layout()
        lot.device_id = "dev"
        lot.actions = FakeActions()
        lot.screen = FakeScreen()
        lot.sight = Sight(lot.screen, FakeVision([]), lot.layout)
        lot._closing_draw_result = False
        lot.dismiss_open_drawers = lambda **kwargs: False
        lot._remember_draw = lambda result: None
        lot.get_reward = lambda y: (_ for _ in ()).throw(AssertionError("不应领奖"))
        lot._click_fudai_icon = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应点福袋"))
        return lot

    def test_visible_room_does_not_scan_the_popup(self):
        lot = self.make_lot()
        lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: True

        def fail_scan():
            raise AssertionError("已经在直播间，不应再扫开奖卡片")

        lot.sight.draw_result_popup = fail_scan
        self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
        self.assertEqual(lot.actions.clicks, [])
        self.assertEqual(lot.actions.backs, [])

    def test_shifted_popup_stays_in_room_and_clicks_the_real_button(self):
        lot = self.make_lot()
        lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False
        lot.sight.draw_result_popup = lambda: {
            "kind": "miss",
            "button": ("我知道了", 540, 1500),
            "agreement_y": None,
        }
        # 下一轮用来决定要不要「退出当前直播间，返回首页」的就是这个判断。
        self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
        self.assertEqual(lot.actions.clicks, [("dev", 540, 1500)])
        self.assertEqual(lot.actions.backs, [])
        self.assertEqual(lot.screen.shots, 1)

    def test_coupon_popup_gets_one_back_not_the_claim_button(self):
        lot = self.make_lot()
        lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False
        lot.sight.draw_result_popup = lambda: {
            "kind": "coupon",
            "button": ("领取并使用", 540, 1280),
            "agreement_y": None,
        }
        self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
        self.assertEqual(lot.actions.clicks, [])
        self.assertEqual(lot.actions.backs, ["dev"])

    def test_win_popup_stays_without_clicking_or_backing_out(self):
        lot = self.make_lot()
        lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False
        lot.sight.draw_result_popup = lambda: {
            "kind": "win",
            "button": None,
            "agreement_y": 1438,
        }
        self.assertTrue(lot.is_in_live_room(refresh=False, check_ended=False))
        self.assertEqual(lot.actions.clicks, [])
        self.assertEqual(lot.actions.backs, [])

    def test_plain_outside_screen_is_still_outside(self):
        lot = self.make_lot()
        lot.sight.is_in_live_room = lambda refresh=True, check_ended=True: False
        lot.sight.draw_result_popup = lambda: None
        self.assertFalse(lot.is_in_live_room(refresh=False, check_ended=False))
        self.assertEqual(lot.actions.clicks, [])
        self.assertEqual(lot.actions.backs, [])

    def test_late_popup_is_closed_on_the_button_that_moved(self):
        lot = self.make_lot()
        answers = iter([False, 1, False])

        def check():
            value = next(answers)
            if value == 1:
                lot.sight._draw_popup = {
                    "kind": "miss",
                    "button": ("我知道了", 500, 1500),
                    "agreement_y": None,
                }
            else:
                lot.sight._draw_popup = None
            return value

        lot.check_lucky_draw_result = check
        self.assertTrue(lot.settle_draw_result(120))
        self.assertEqual(lot.actions.clicks, [("dev", 500, 1500)])
        self.assertEqual(lot.actions.backs, [])
        self.assertEqual(lot.actions.delays, [2, 5])

    def test_unknown_button_closes_once_and_counts_as_finished(self):
        lot = self.make_lot()

        def check():
            lot.sight._draw_popup = {"kind": "unknown", "button": None, "agreement_y": None}
            return 3

        lot.check_lucky_draw_result = check
        self.assertTrue(lot.settle_draw_result(120))
        self.assertEqual(lot.actions.backs, ["dev"])
        self.assertEqual(lot.actions.clicks, [])

    def test_no_popup_does_not_leave_by_itself(self):
        lot = self.make_lot()
        answers = iter([False, False, False, False])
        lot.check_lucky_draw_result = lambda: next(answers)
        self.assertFalse(lot.settle_draw_result(120))
        self.assertEqual(lot.actions.clicks, [])
        self.assertEqual(lot.actions.backs, [])
        self.assertEqual(lot.actions.delays, [2, 2, 2])


if __name__ == "__main__":
    unittest.main()
