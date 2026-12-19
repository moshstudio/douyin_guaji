"""换直播间走关注名单或搜索，不再上滑切到下一场。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji.lottery import FudaiLottery


class FakeActions:
    def __init__(self):
        self.swipes = []
        self.delays = []

    def swipe(self, *args, **kwargs):
        self.swipes.append((args, kwargs))

    def delay(self, seconds):
        self.delays.append(seconds)


class ChangeLiveRoomTest(unittest.TestCase):
    def make_lot(self, follows=None):
        lot = object.__new__(FudaiLottery)
        lot.actions = FakeActions()
        lot.followed_room_names = lambda: list(follows or [])
        lot.calls = []

        def rotate(stats, reason, already_outside=False):
            lot.calls.append(("rotate", reason, already_outside))
            return True

        def leave():
            lot.calls.append(("leave",))
            return True

        def search():
            lot.calls.append(("search",))
            return True

        lot.rotate_followed_then_search = rotate
        lot.leave_live_room = leave
        lot.search_next_live = search
        lot.is_in_live_room = lambda refresh=True, check_ended=True: True
        lot.live_room_ended = lambda refresh=True: False
        return lot

    def test_swipe_switch_is_removed(self):
        self.assertFalse(hasattr(FudaiLottery, "switch_live_room"))
        self.assertFalse(hasattr(FudaiLottery, "_fling_next_live_room"))

    def test_follow_list_rotates_instead_of_swiping(self):
        lot = self.make_lot(["甲直播间", "乙直播间"])
        stats = {"wait_times": 4, "reenter_times": 3, "swipe_times": 2}
        self.assertTrue(lot.change_live_room(stats, "直播间等待无福袋"))
        self.assertEqual(lot.calls, [("rotate", "直播间等待无福袋", False)])
        self.assertEqual(lot.actions.swipes, [])
        self.assertEqual(stats["wait_times"], 0)
        self.assertEqual(stats["reenter_times"], 0)

    def test_without_follow_list_leaves_and_searches(self):
        lot = self.make_lot()
        stats = {"wait_times": 4, "reenter_times": 3, "swipe_times": 9}
        self.assertTrue(lot.change_live_room(stats, "参与抽奖失败，换到下一场"))
        self.assertEqual(lot.calls, [("leave",), ("search",)])
        self.assertEqual(lot.actions.swipes, [])
        self.assertEqual(stats["swipe_times"], 0)
