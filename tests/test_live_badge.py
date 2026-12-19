"""直播页签上的「直播中」比头像胶囊宽，账号名也不贴在角标旁边。"""
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji.lottery import FudaiLottery
from douyin_guaji.recognize import Layout, Sight

REPORTS = ROOT / "test_reports"


class FrameScreen:
    def __init__(self, path):
        with Image.open(path) as image:
            self.frame = np.asarray(image.convert("RGB"))

    def get_frame(self):
        return self.frame


def sight_on(path):
    screen = FrameScreen(path)
    height, width = screen.frame.shape[:2]
    layout = Layout()
    layout.resolution_ratio_x = width
    layout.resolution_ratio_y = height
    return Sight(screen, None, layout)


def name_checker():
    lot = object.__new__(FudaiLottery)
    lot.layout = Layout()
    lot.layout.resolution_ratio_x = 1080
    lot.layout.resolution_ratio_y = 2340
    return lot


class LiveBadgeTest(unittest.TestCase):
    def test_live_tab_cover_badge_is_a_pill(self):
        # 购物车加「直播中」大约 186×60，旧上限 170 会把它丢掉，于是整页被当成没开播。
        sight = sight_on(REPORTS / "round4-live-tab.jpg")
        pills = sight._find_pink_live_pills()
        self.assertEqual(len(pills), 1)
        label, tap_x, tap_y = pills[0]
        self.assertEqual(label, "封面上的直播中")
        self.assertAlmostEqual(tap_x, 915, delta=20)
        self.assertAlmostEqual(tap_y, 678, delta=20)

    def test_shop_card_keeps_avatar_pill_and_skips_wide_red_block(self):
        sight = sight_on(REPORTS / "_screen_now.png")
        pills = sight._find_pink_live_pills()
        self.assertIn("头像上的直播中", [label for label, _x, _y in pills])
        self.assertTrue(any(abs(x - 618) < 30 and abs(y - 1074) < 30 for _label, x, y in pills))
        self.assertFalse(any(abs(x - 900) < 40 and abs(y - 722) < 40 for _label, x, y in pills))

    def test_cover_badge_matches_name_above_and_title_below(self):
        lot = name_checker()
        texts = [
            ("创威官方旗舰店", 280, 510),
            ("创威官方直播间", 400, 2080),
            ("下一位主播", 400, 2280),
        ]
        self.assertTrue(lot._badge_near_name("创威官方旗舰店", 678, texts, cover=True))
        self.assertTrue(lot._badge_near_name("创威官方直播间", 678, texts, cover=True))
        self.assertFalse(lot._badge_near_name("下一位主播", 678, texts, cover=True))
        # 头像胶囊仍只看旁边，不把封面底下的标题算进来。
        self.assertFalse(lot._badge_near_name("创威官方直播间", 678, texts, cover=False))

    def test_cover_badge_stops_at_the_next_live(self):
        lot = name_checker()
        texts = [("别人的直播间", 400, 1600)]
        self.assertFalse(
            lot._badge_near_name("别人的直播间", 678, texts, cover=True, next_cy=1500)
        )
