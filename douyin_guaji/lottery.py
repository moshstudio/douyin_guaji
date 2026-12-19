"""福袋抽奖流程。当前逻辑版本 V4.8。

截屏、点击和文字识别分开。看到了什么由 recognize.Sight 回答，
本文件决定下一步点哪里、滑不滑、等不等。

不要直接运行本文件。入口是项目根目录的 main.py。
"""
import random
import re
import time

from douyin_guaji.actions import Actions
from douyin_guaji.paths import load_setting, remember_device_offsets, setup_run_log
from douyin_guaji.recognize import Layout, Sight
from douyin_guaji.screen import Screen
from douyin_guaji.vision import Vision

def names_match(left, right):
    """两个直播间名字是否指同一个。完全相同，或至少两个字互相包含。"""
    left_text = re.sub(r"\s+", "", left or "")
    right_text = re.sub(r"\s+", "", right or "")
    if not left_text or not right_text:
        return False
    if left_text == right_text:
        return True
    if len(left_text) < 2 or len(right_text) < 2:
        return False
    return left_text in right_text or right_text in left_text


def classify_draw_result(result):
    """开奖弹窗的返回值。1 和 3 是未中，2 是优惠券，其余有结果就是中奖。"""
    if result in (1, 3):
        return "miss"
    if result == 2:
        return "coupon"
    if result:
        return "win"
    return None


def pending_follow_names(names, skipped):
    """还没在本轮排除掉的关注直播间，保持原来的顺序。

    排除名单里存的是设置中的原名。不能用互相包含来跳过，
    否则看过「富源百川」会把「富源百川马西峰」也跳掉。
    """
    skipped_names = set(skipped or [])
    return [name for name in names if name not in skipped_names]


_EMOJI_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\u200d"
    "\ufe0f"
    "\u20e3"
    "]+"
)
_KEYBOARD_KEYS = ("符号", "123", "ABC", "abc")


def comment_core(text):
    """去掉空白和表情。输入框里的字经常认不出表情。"""
    compact = re.sub(r"\s+", "", text or "")
    return _EMOJI_RE.sub("", compact)


def comment_text_matches(seen, comment):
    """识别结果是不是这条评论。少认一两个字、或把表情丢掉，都算对上。"""
    core = comment_core(comment)
    folded = comment_core(seen)
    if not core or not folded:
        return False
    if core in folded:
        return True
    return folded in core and len(folded) >= 2 and len(folded) * 2 >= len(core)


def _send_click_x(compact, left, right, width):
    """「发送」两个字的点击位置。字和按钮被认成一块时，点这块的右缘。"""
    if "评论" in compact:
        return None
    if compact == "发送":
        center = (left + right) / 2
        if center < width * 0.58:
            return None
        return center
    if compact.endswith("发送") and right > width * 0.75 and (right - left) > width * 0.18:
        return right - 70
    return None


def _comment_hits(regions, comment, width, height):
    """拆出键盘行、输入框旁的发送、评论文字、还有「说点什么」。"""
    keyboard_y = None
    sends = []
    text_ys = []
    placeholders = []
    parsed = []
    for text, left, top, right, bottom in regions:
        compact = re.sub(r"\s+", "", text or "")
        if not compact:
            continue
        cy = (float(top) + float(bottom)) / 2
        parsed.append((compact, float(left), float(right), cy))
        if cy > height * 0.75 and compact in _KEYBOARD_KEYS:
            if keyboard_y is None or cy < keyboard_y:
                keyboard_y = cy
        elif (
            cy > height * 0.78
            and compact == "符"
            and (float(right) - float(left)) < width * 0.22
        ):
            if keyboard_y is None or cy < keyboard_y:
                keyboard_y = cy
    for compact, left, right, cy in parsed:
        if "说点" in compact:
            placeholders.append(cy)
        if comment_text_matches(compact, comment):
            text_ys.append(cy)
        send_x = _send_click_x(compact, left, right, width)
        # 输入框贴在键盘上方，大约在屏幕八成五的位置。只丢掉最底一行按键。
        if send_x is None or cy > height * 0.93:
            continue
        if keyboard_y is not None and cy > keyboard_y - 70:
            continue
        sends.append((send_x, cy))
    return keyboard_y, sends, text_ys, placeholders


def pick_comment_send(regions, comment, width, height):
    """输入框右侧的发送。

    弹幕里常有同一句话，不能拿那一行去对按钮。
    键盘最底行也有一颗「发送」，点了不会把评论发出去。
    """
    _keyboard_y, sends, text_ys, placeholders = _comment_hits(regions, comment, width, height)
    if sends and text_ys:
        best = None
        best_gap = None
        for sx, sy in sends:
            gap = min(abs(sy - ty) for ty in text_ys)
            if gap > 140:
                continue
            if best is None or gap < best_gap:
                best = (sx, sy)
                best_gap = gap
        if best is not None:
            return best
    if comment_core(comment) or not sends:
        return None
    sx, sy = max(sends, key=lambda item: item[1])
    if any(abs(py - sy) < 100 for py in placeholders):
        return None
    return sx, sy


def comment_input_row(regions, comment, width, height):
    """评论写在键盘上方那一行时，返回这一行的纵坐标。更高处的弹幕不算。"""
    if not comment_core(comment):
        return None
    keyboard_y, _sends, text_ys, _placeholders = _comment_hits(regions, comment, width, height)
    # 输入框在键盘上方，这台手机上大约在屏幕八成五的高度，不在画面中部。
    near = [y for y in text_ys if height * 0.40 < y < height * 0.93]
    if keyboard_y is not None:
        near = [y for y in near if y < keyboard_y - 70]
    if not near:
        return None
    return max(near)


class FudaiLottery:
    """福袋抽奖：看直播间、参与福袋、等开奖、领奖。"""

    @property
    def device_id(self):
        return self.layout.device_id

    @device_id.setter
    def device_id(self, value):
        self.layout.device_id = value

    @property
    def resolution_ratio_x(self):
        return self.layout.resolution_ratio_x

    @resolution_ratio_x.setter
    def resolution_ratio_x(self, value):
        self.layout.resolution_ratio_x = value

    @property
    def resolution_ratio_y(self):
        return self.layout.resolution_ratio_y

    @resolution_ratio_y.setter
    def resolution_ratio_y(self, value):
        self.layout.resolution_ratio_y = value

    @property
    def y_pianyi(self):
        return self.layout.y_pianyi

    @y_pianyi.setter
    def y_pianyi(self, value):
        self.layout.y_pianyi = value

    def __init__(self):
        setup_run_log()
        self.layout = Layout()
        self.screen = Screen()
        self.actions = Actions()
        self.vision = Vision(self.screen)
        self.sight = Sight(self.screen, self.vision, self.layout)
        self.device_id = 'xxxxxxxx'
        self.y_pianyi = 0  # 应用于不同型号手机，图标相对屏幕的高度位置有偏差
        self.resolution_ratio_x = 1080
        self.resolution_ratio_y = 2400
        self.last_find_fudai_time = 0.0
        self.last_refresh_zhibo_list_time = 0.0
        self.device_offsets = load_setting("device_offsets") or {}
        self.current_page_type = 1
        self.page_name = {1: "直播间页", 2: "关注的正在直播列表页", 3: "个人中心关注页", 4: "订单支付完成页",
                          5: "首页-个人中心", 6: "首页-内容推荐", 7: "下单页"}
        # 本次挂机已点过的搜索历史词，重启后清空
        self._used_search_history = set()
        self._search_round_failures = 0
        # 关注名单里当前这场；空表示还没由名单进入
        self._current_watch_name = None
        # 本轮已经停播或两分钟没福袋、先不再进的名字
        self._skip_names = set()
        # 当前是搜索进来的直播，结束后要先回到关注名单
        self._search_room_active = False
        now = time.time()
        self._next_like_at = now + random.uniform(18, 40)
        self._next_comment_at = now + random.uniform(45, 100)

    def close(self):
        """关掉文字识别进程，并丢掉当前画面。"""
        self.vision.close()
        self.screen.close()

    @staticmethod
    def _clean_keywords(words):
        """去掉空行和占位提示。"""
        cleaned = []
        for word in words or []:
            text = str(word).strip()
            if not text or "写这里" in text:
                continue
            cleaned.append(text)
        return cleaned

    def followed_room_names(self):
        """设置里的关注直播间，按添加顺序。"""
        raw = load_setting("followed_lives") or []
        if not isinstance(raw, list):
            return []
        return self._clean_keywords(raw)

    def _matched_follow_name(self, text):
        """对上关注名单。多个名字都能套上时，取最长的那个。"""
        found = [name for name in self.followed_room_names() if names_match(name, text)]
        if not found:
            return None
        found.sort(key=len, reverse=True)
        return found[0]

    def _reset_room_wait(self, stats, reset_reenter=True):
        stats["wait_times"] = 0
        stats["swipe_times"] = 0
        if reset_reenter:
            stats["reenter_times"] = 0
        self.last_find_fudai_time = time.time()

    def _resolve_current_room_name(self):
        """当前要守的直播间名字：关注名单优先，其次左上角识别。"""
        if self._current_watch_name:
            return self._current_watch_name
        text = self.read_anchor_name()
        matched = self._matched_follow_name(text)
        if matched:
            self._current_watch_name = matched
            self._show_room(matched)
            return matched
        cleaned = re.sub(r"\s+", "", text or "")
        if cleaned:
            self._show_room(cleaned)
        return cleaned or None

    def _show_room(self, name):
        """把当前直播间名字交给界面。空字符串表示还没认出。"""
        from douyin_guaji.control import set_current_room

        set_current_room(re.sub(r"\s+", "", name or ""))

    def _announce_draw(self, content, deadline):
        """参与成功后，把奖品和开奖时间交给界面。"""
        from douyin_guaji.control import prize_caption, set_draw

        name = prize_caption(content)
        set_draw(name, deadline)
        self._draw_noted = False
        print(f"当前奖品：{name}")

    def _clear_draw(self):
        """开奖结束或离开这场时，收起界面上的奖品。"""
        from douyin_guaji.control import clear_draw

        clear_draw()

    def _remember_popup(self, popup):
        """开奖卡片已经出现，就记入历史。未中奖、优惠券、中奖都记。"""
        if not popup:
            return
        kind = popup.get("kind")
        if kind == "miss":
            result = 1
        elif kind == "coupon":
            result = 2
        elif kind == "unknown":
            result = 3
        elif kind == "win":
            result = popup.get("agreement_y") or True
        else:
            return
        self._remember_draw(result)

    def _remember_draw(self, result):
        """把这一场开奖写入历史。未中奖也记。认不出结果时不记，同一场只记一次。"""
        from datetime import datetime

        from douyin_guaji.control import prize_caption, snapshot
        from douyin_guaji.paths import append_draw_history

        if getattr(self, "_draw_noted", False):
            return
        kind = classify_draw_result(result)
        if kind is None:
            return
        prize = prize_caption(getattr(self, "_fudai_content_text", ""))
        room = str(self._current_watch_name or "").strip()
        if not room:
            room = str(snapshot().get("room") or "").strip()
        labels = {"win": "中奖", "coupon": "未中奖，获得优惠券", "miss": "未中奖"}
        try:
            append_draw_history({
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "room": room,
                "prize": prize,
                "result": kind,
            })
        except OSError as exc:
            print(f"记录开奖历史失败：{exc}")
            return
        self._draw_noted = True
        where = room or "未识别直播间"
        print(f"已记入开奖历史：{labels[kind]}，{prize}，{where}")

    def _remember_open_room(self):
        """读左上角名字并显示。对上关注名单时记下这场。"""
        self.screen.get_screenshot(self.device_id)
        if not self.is_in_live_room(refresh=False, check_ended=False):
            self._current_watch_name = None
            self._show_room("")
            return ""
        anchor = self.read_anchor_name()
        matched = self._matched_follow_name(anchor)
        self._current_watch_name = matched
        self._show_room(matched or anchor)
        return matched or anchor

    def _apply_room_switch(self, name, stats):
        """离开当前画面，进入设置里指定的直播间。"""
        from douyin_guaji.control import begin_switch, end_switch, pending_switch

        target = pending_switch() or name
        begin_switch()
        self._clear_draw()
        try:
            if not self._current_watch_name:
                self._remember_open_room()
            if self._current_watch_name == target:
                self.screen.get_screenshot(self.device_id)
                if self.is_in_live_room(refresh=False, check_ended=True):
                    print(f"已经在直播间：{target}")
                    self._show_room(target)
                    self._search_room_active = False
                    self._skip_names.discard(target)
                    self._reset_room_wait(stats)
                    return True
            print(f"切换到直播间：{target}")
            self.leave_live_room()
            if self.enter_named_live(target):
                self._current_watch_name = target
                self._search_room_active = False
                self._skip_names.discard(target)
                self._reset_room_wait(stats)
                self._show_room(target)
                print(f"已切换到直播间：{target}")
                return True
            print(f"没能进入 {target}")
            self._current_watch_name = None
            self._skip_names.add(target)
            self._show_room("")
            return False
        finally:
            end_switch(target)

    def reenter_current_live(self, stats, reason=""):
        """退出再进当前直播间，用来刷新迟迟不出现的福袋图标。停在上一页，不退回首页。"""
        name = self._resolve_current_room_name()
        if not name:
            print("无法确认当前直播间名字，跳过重进")
            return False
        if reason:
            print(reason)
        print(f"退出并重新进入直播间：{name}")
        self._exit_live_room()
        if not self.enter_named_live(name, return_home=False):
            print(f"重进 {name} 失败")
            return False
        self._current_watch_name = name
        self._search_room_active = False
        stats["reenter_times"] = stats.get("reenter_times", 0) + 1
        # 重进后图标常要十几秒才出来，先等一会再扫
        self._reset_room_wait(stats, reset_reenter=False)
        print("重进成功，等待福袋图标刷新")
        self.actions.delay(18)
        return True


    def deal_robot_pic_change_color(self):
        """处理人机验证的图片，转为黑白图"""
        return self.sight.deal_robot_pic_change_color()

    def check_robot_pic_distance(self):
        """处理人机验证的图片"""
        return self.sight.check_robot_pic_distance()

    def deal_robot_pic(self):
        """处理人机验证的图片"""
        return self.sight.deal_robot_pic()

    def _dark_row_ratio(self, pix, y, x0, x1):
        """一行里深紫底色所占比例。福袋详情是整宽色块，直播画面很少整行都是这种颜色"""
        return self.sight._dark_row_ratio(pix, y, x0, x1)

    def _find_dark_sheet_top(self, pix, width, height):
        """超级福袋详情是一块深紫色底，从画面中上部找它的顶边，返回参考坐标"""
        return self.sight._find_dark_sheet_top(pix, width, height)

    def fudai_sheet_is_open(self):
        """整宽深紫的福袋详情。商品页上的粉色「去抢购」不是福袋。"""
        return self.sight.fudai_sheet_is_open()

    def _dark_sheet_top_from_frame(self):
        """用缓存帧找深紫福袋详情顶边，返回设计分辨率 y；没有则 None。"""
        return self.sight._dark_sheet_top_from_frame()

    def find_fudai_detail_top_y(self, allow_dark=True):
        """找到福袋详情顶部y轴的值"""
        return self.sight.find_fudai_detail_top_y(allow_dark)

    def find_y_offset(self):
        """查找设备对应的偏移值。底栏只识别一次，用「说点」的纵坐标换算偏移。"""
        if self.device_id in self.device_offsets:
            print("已记录过该设备偏移值为{}".format(self.device_offsets[self.device_id]))
            return self.device_offsets[self.device_id]
        print("开始自动寻找合适的y轴偏移值...")
        self.screen.get_screenshot(self.device_id)
        nominal_center = (2166 + 2208) // 2
        texts = self.vision.list_ocr_texts(
            20 * self.resolution_ratio_x // 1080,
            2080 * self.resolution_ratio_y // 2400,
            520 * self.resolution_ratio_x // 1080,
            2320 * self.resolution_ratio_y // 2400,
        )
        best = None
        for text, _cx, cy in texts:
            if "说点" not in re.sub(r"\s+", "", text or ""):
                continue
            design_y = cy * 2400 // max(self.resolution_ratio_y, 1)
            offset = int(round(design_y - nominal_center))
            if best is None or abs(offset) < abs(best):
                best = offset
        if best is None:
            print("界面未在直播间或未找到合适的偏移值,请联系叼哥处理")
            return 0
        best = max(-50, min(50, best))
        print(f"偏移值为{best}")
        return int(best)

    def _click_fudai_icon(self, x, dx=0, dy=0):
        """点福袋图标中心。dx、dy 是相对中心的设计分辨率偏移。"""
        point = getattr(self, '_fudai_point', None)
        if point:
            self.click(point[0] + dx, point[1] + dy)
            return
        self.click(x + dx, 430 + self.y_pianyi + dy)

    def _scan_fudai_fast(self, image):
        """在图标带里一次算出福袋色块。逐点扩散会把没福袋的画面扫到一秒以上。"""
        return self.sight._scan_fudai_fast(image)

    def check_have_fudai(self):
        """判定直播页面福袋的小图标是否存在
        Returns:
            int or False: 如果找到福袋，返回x坐标；否则返回False
        """
        max_loops = 3  # 3 次足够；以前 5 次空转会多截 2 张图、多扫两轮
        check_interval = 1.5  # 检查间隔时间
        for loop in range(max_loops):
            self.actions.delay(check_interval)
            print(f"第{loop+1}次判定直播间是否存在福袋，共计会判定{max_loops}次")
            self.screen.get_screenshot(self.device_id)
            self.dismiss_open_drawers(refresh=False, keep_fudai=True)
            try:
                print("正在扫描福袋图标")
                found = self._scan_fudai_fast(self.screen.get_frame())
                if found:
                    found_style, design_x, design_y = found
                    self._fudai_point = (design_x, design_y)
                    self._last_fudai_style = found_style
                    self.last_find_fudai_time = time.time()
                    print(f"找到{found_style}，点击坐标：{design_x},{design_y}")
                    if self.device_id not in self.device_offsets:
                        self.device_offsets[self.device_id] = self.y_pianyi
                        remember_device_offsets(
                            {self.device_id: self.y_pianyi})
                    return design_x
            except Exception as e:
                print(e)
            if loop < 1 and self.check_zhibo_is_closed():
                print("第1次判定，检测到直播间已关闭")
                return False
            elif loop >= max_loops - 1:
                self.deal_robot_analyse()
                return False
        print(f"本轮未判定到存在福袋")
        return False

    def browse_videos(self):
        """在视频推荐首页刷视频，随机点赞"""
        for i in range(10):
            if not self.check_in_homepage():
                self.back_to_homepage()
                continue
            if random.random() < 1 / 2:
                self.click(990, 1180)  # 点击红心
                print("点击红心")
                self.actions.delay(1)
            self.swipe(760, 1600, 760, 800, 200)
            print("上划切换视频")
            self.actions.random_delay(10, 30)

    def check_in_homepage(self):
        """判断是否在首页默认推荐页面"""
        return self.sight.check_in_homepage()

    def switch_to_focus_center(self):
        """初始化页面切换到直播间列表"""
        self.screen.get_screenshot(self.device_id)
        self.cut_pic(910, 2150, 1030, 2250, '', 'personal_center')
        personal_center = self.vision.analyse_pic_word('personal_center')
        if "我" in personal_center:
            self.click(970, 2200)
            print("切换页面到我的")
            self.actions.delay(2)
            self.screen.get_screenshot(self.device_id)
        self.cut_pic(380, 690, 490, 810, '', 'personal_center')
        personal_center = self.vision.analyse_pic_word('personal_center')
        if "关注" in personal_center:
            self.click(435, 750)
            print("打开关注列表")
            self.actions.delay(2)
            return True
        return False

    def deal_sign_in_gold_coins(self):
        """处理打开首页的签到领金币弹窗"""
        self.screen.get_screenshot(self.device_id)
        self.cut_pic(265, 1615, 780, 1720, '', 'sign_in')
        sign_in = self.vision.analyse_pic_word('sign_in')
        if "签到" in sign_in:
            self.click(970, 2200)
            print("点击签到领取金币")
            self.actions.delay(3)
            self.click(970, 2200)
            print("点击继续看视频")
            self.actions.delay(2)

    def cut_pic(self, x_top=1, y_top=1, x_bottom=2, y_bottom=2, target='', cut_pic_name=''):
        """裁剪图片方法"""
        return self.sight.cut_pic(x_top, y_top, x_bottom, y_bottom, target, cut_pic_name)

    def _light_fraction(self, x_top, y_top, x_bottom, y_bottom):
        """区域内接近白色的像素比例。读不到画面时返回 1，让后面的识别照旧进行。"""
        return self.sight._light_fraction(x_top, y_top, x_bottom, y_bottom)

    def check_have_robot_analyse(self):
        """检查是否存在人机校验。验证弹层是浅色卡片，暗画面先跳过文字识别。"""
        return self.sight.check_have_robot_analyse()

    def deal_swipe_robot_analyse(self, distance=400):
        """处理滑动图片的人机验证"""
        if distance:
            targetx = (222 + distance) * self.resolution_ratio_x // 1080
        else:
            targetx = 622 * self.resolution_ratio_x // 1080
        self.swipe(222, 1444, targetx, 1444, 300)
        print("滑轨滑动{}距离解锁人机验证".format(distance))
        self.actions.delay(1)

    def deal_robot_analyse(self):
        """处理人机校验，包含各种情况
        
        处理三种类型的人机验证：
        1. 滑动图片验证
        2. 点击图片验证
        3. 人脸识别验证
        
        Returns:
            bool: 是否成功处理了人机验证
        """
        max_swipe_times = 10
        wait_time = 1800  # 30分钟等待时间
        
        def handle_slide_verification():
            """处理滑动图片验证"""
            distance = self.check_robot_pic_distance()
            self.deal_swipe_robot_analyse(distance)
            self.actions.delay(10)
            self.screen.get_screenshot(self.device_id)
            
        def handle_click_verification():
            """处理点击图片验证"""
            print("无法处理图片验证的人机，点击关闭退出验证，等待30分钟")
            self.click(910, 800)  # 点击关闭
            self.actions.delay(wait_time)
            
        def handle_face_verification():
            """处理人脸识别验证"""
            print("无法处理人脸识别验证的人机，点击返回退出验证，等待30分钟")
            self.actions.click_back(self.device_id)
            self.actions.delay(2)
            self.actions.click_back(self.device_id)
            self.actions.delay(wait_time)
            
        # 验证处理映射
        verification_handlers = {
            1: handle_slide_verification,
            2: handle_click_verification,
            3: handle_face_verification
        }
        
        for swipe_times in range(max_swipe_times):
            robot_result = self.check_have_robot_analyse()
            
            # 如果没有验证，直接返回
            if not robot_result:
                return True
                
            # 获取对应的处理函数并执行
            handler = verification_handlers.get(robot_result)
            if handler:
                handler()
                if robot_result in (2, 3):  # 如果是无法处理的验证类型，直接退出
                    return False
            else:
                return False
                
        # 如果超过最大尝试次数，按点击验证处理
        print("无法处理图片验证的人机，点击关闭退出验证，等待30分钟")
        self.click(910, 800)
        self.actions.delay(wait_time)
        return False

    def swipe(self, left_up_x=0, left_up_y=0, right_down_x=1080, right_down_y=1500, steps=200):
        """调整比例后划动屏幕"""
        left_up_x = left_up_x * self.resolution_ratio_x // 1080
        right_down_x = right_down_x * self.resolution_ratio_x // 1080
        left_up_y = left_up_y * self.resolution_ratio_y // 2400
        right_down_y = right_down_y * self.resolution_ratio_y // 2400
        self.actions.swipe(self.device_id, left_up_x, left_up_y, right_down_x, right_down_y, steps)

    def _sheet_top_design(self):
        """当前截图里挡住操作的半屏顶边，返回设计分辨率下的纵坐标。没有则返回 None。"""
        return self.sight._sheet_top_design()

    def _dismiss_sheets_blocking_swipe(self):
        """福袋详情这类半屏会挡住后续操作。点弹层上方的直播画面，把它收起。"""
        self.screen.get_screenshot(self.device_id)
        design_top = self._sheet_top_design()
        if not design_top:
            return False
        print("关闭半屏弹层")
        self.click(540, max(180, design_top - 160))
        self.actions.delay(1)
        return True

    def change_live_room(self, stats, reason):
        """离开当前直播间，按关注名单或搜索进入下一场。"""
        if self.followed_room_names():
            entered = self.rotate_followed_then_search(stats, reason)
        else:
            print(reason)
            in_room = self.is_in_live_room(refresh=True, check_ended=False)
            ended = False if in_room else self.live_room_ended(refresh=False)
            if in_room or ended:
                self.leave_live_room()
            entered = self.search_next_live()
        if isinstance(stats, dict):
            stats["wait_times"] = 0
            stats["reenter_times"] = 0
            stats["swipe_times"] = 0
        if not entered:
            print("暂时没有可进的直播间，稍后重试")
            self.actions.delay(15)
        return bool(entered)

    def click(self, x=500, y=500):
        """调整比例后点击坐标位置"""
        x = x * self.resolution_ratio_x // 1080
        y = y * self.resolution_ratio_y // 2400
        self.actions.click(self.device_id, x, y)

    def reflash_zhibo(self):
        """在关注列表，下拉刷新直播间"""
        current_time = time.time()
        wait_time = current_time - self.last_refresh_zhibo_list_time
        wait_time = round(wait_time, 1)
        if wait_time > 600:
            print("下划刷新直播间列表")
            self.swipe(760, 700, 760, 1500)
            self.last_refresh_zhibo_list_time = time.time()
            self.actions.delay(5)
            return True
        print("10分钟内已刷新过直播间列表，不再刷新")
        return False

    def check_in_follow_list(self):
        """判断是否界面在我的关注的列表页"""
        return self.sight.check_in_follow_list()

    def check_in_zhibo_list(self):
        """检查是否当前在关注的直播列表"""
        return self.sight.check_in_zhibo_list()

    def check_zhibo_is_closed(self):
        """检查当前直播间是否关闭（与 live_room_ended 同一套判定）"""
        return self.sight.check_zhibo_is_closed()

    def check_zhibo_is_closed_guess_whatyoulike(self):
        """检查当前直播间是否关闭-判断猜你喜欢的位置"""
        return self.sight.check_zhibo_is_closed_guess_whatyoulike()

    def live_room_ended(self, refresh=True):
        """直播已结束页：标题「直播已结束/已结束」或底部「猜你喜欢」。不在结束页时不刷屏。
        
        以前每种区域跑 2 种二值化，共 4 次 OCR；现在各区域一次识别即可。"""
        return self.sight.live_room_ended(refresh)

    def _has_say_something(self):
        """底部评论条。商品贴纸会挡住一小段，所以整条左下区域一起认。"""
        return self.sight._has_say_something()

    def _has_live_danmaku(self):
        """直播间弹幕里常见的进出提示。搜索页没有这种固定文案。"""
        return self.sight._has_live_danmaku()

    def _has_live_close_button(self):
        """直播间右上角的白色关闭叉。搜索页这个角落是空的。
        
        叉下面经常还有别的白字。不能把这一带所有白点收成一个大框，
        否则叉本身只有三十来像素，整框却被拉高，直播间会被当成不在房里。"""
        return self.sight._has_live_close_button()

    def _has_viewer_count(self):
        """关闭按钮左边的在线人数，一般是 1 到 6 位数字。"""
        return self.sight._has_viewer_count()

    def _click_draw_result_button(self):
        """点开奖卡片上的按钮。认到了按钮中心就点中心，否则点原来的固定位置。"""
        popup = getattr(self.sight, "_draw_popup", None) or {}
        button = popup.get("button") if isinstance(popup, dict) else None
        if button:
            _text, cx, cy = button
            self.actions.click(self.device_id, int(cx), int(cy))
            return
        self.click(540, 1270)

    def dismiss_draw_result_popup(self, refresh=False, popup=None):
        """关掉还盖在直播间上的未中奖卡片。中奖领奖按钮不点。

        「我知道了」点按钮本身。「领取并使用」和未知按钮只按一次返回，
        避免领券进店铺，也避免连按返回把直播间退出去。
        """
        if refresh:
            self.screen.get_screenshot(self.device_id)
        if popup is None:
            popup = self.sight.draw_result_popup()
        if not popup or popup.get("kind") == "win":
            return False
        button = popup.get("button")
        if popup.get("kind") == "miss" and button:
            text, cx, cy = button
            print(f"关闭开奖结果弹窗：{text}")
            self.actions.click(self.device_id, int(cx), int(cy))
            self.actions.delay(1.2)
            return True
        print("关闭开奖结果弹窗")
        self.actions.click_back(self.device_id)
        self.actions.delay(1.2)
        return True

    def is_in_live_room(self, refresh=True, check_ended=True):
        """是否在直播间。结束页不算。

        先收起挡住画面的抽屉，再看右上角关闭叉。商品条挡住「说点什么」、
        在线人数带「万」时，也不能把正在看的直播间判成不在房里。搜索结果页不算。
        开奖结果卡片会挡住关闭叉和底部评论，先关掉未中奖卡片再判断。
        中奖卡片不点领奖，只当作人还在直播间，避免一路返回退出。
        check_ended=False：外层刚判定过未结束时跳过，避免重复 OCR。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        self.dismiss_open_drawers(refresh=False, keep_fudai=True)
        if self.sight.is_in_live_room(False, check_ended):
            return True
        if getattr(self, "_closing_draw_result", False):
            return False
        popup = self.sight.draw_result_popup()
        if not popup:
            return False
        self._remember_popup(popup)
        if popup.get("kind") == "win":
            print("开奖结果弹窗还在，仍在直播间")
            return True
        self._closing_draw_result = True
        try:
            self.dismiss_draw_result_popup(refresh=False, popup=popup)
            self.screen.get_screenshot(self.device_id)
            return True
        finally:
            self._closing_draw_result = False

    def is_on_search_page(self, refresh=True):
        """搜索输入页：有「历史记录」或「猜你想搜」。"""
        return self.sight.is_on_search_page(refresh)

    def _search_tab_box(self):
        """搜索结果顶部页签那一条。和点「直播」用同一块，同一张图只识别一次。"""
        return self.sight._search_tab_box()

    def _search_tab_keywords(self):
        return self.sight._search_tab_keywords()

    def is_on_search_result_page(self, refresh=True):
        """搜索结果页：顶部页签里有「综合」，或同时有「直播」和「商品」。"""
        return self.sight.is_on_search_result_page(refresh)

    def _design_to_pixel(self, x, y):
        return self.sight._design_to_pixel(x, y)

    def _pixel_region(self, x0, y0, x1, y1):
        """设计分辨率区域转实际像素。"""
        return self.sight._pixel_region(x0, y0, x1, y1)

    def leave_ended_live_room(self):
        """从直播结束页一直返回到首页，用来重置后再搜索。"""
        print("退出已结束的直播间，返回首页")
        return self.back_to_homepage()

    def back_to_homepage(self, max_times=12):
        """一直按返回，直到首页。已经在首页就停住，避免再按一次把抖音退出。"""
        from douyin_guaji.control import checkpoint

        announced = False
        for _ in range(max_times):
            checkpoint()
            self.screen.get_screenshot(self.device_id)
            if self.check_in_homepage():
                return True
            if not announced:
                print("一直返回，直到首页")
                announced = True
            self.actions.click_back(self.device_id)
            self.actions.delay(1.4)
        self.screen.get_screenshot(self.device_id)
        if self.check_in_homepage():
            return True
        print("多次返回后仍未回到首页")
        return False

    def _enter_search_from_homepage(self):
        """首页底部点一次「首页」，再点右上角搜索，打开带历史记录的搜索页。"""
        self.click(110, 2185)
        print("点击首页")
        self.actions.delay(1.2)
        for _ in range(3):
            self.click(980, 160)
            print("首页点击搜索入口")
            self.actions.delay(2)
            self.screen.get_screenshot(self.device_id)
            on_result = self.is_on_search_result_page(refresh=False)
            if self.is_on_search_page(refresh=False) and not on_result:
                print("已进入搜索页")
                return True
            if on_result:
                self.click(300, 200)
                print("从搜索结果回到搜索框")
                self.actions.delay(1.5)
                self.screen.get_screenshot(self.device_id)
                if self.is_on_search_page(refresh=False) and not self.is_on_search_result_page(refresh=False):
                    print("已进入搜索页")
                    return True
            if self.check_in_homepage():
                continue
            if not self.back_to_homepage(max_times=6):
                return False
            self.click(110, 2185)
            print("点击首页")
            self.actions.delay(1.0)
        print("未能打开搜索页")
        return False

    def open_search_from_anywhere(self):
        """重置时先一直返回到首页，再进入搜索页。搜索结果和搜索历史都不中途停下。"""
        if not self.back_to_homepage():
            return False
        return self._enter_search_from_homepage()

    def list_search_history(self, refresh=True):
        """识别搜索历史关键词，返回 [(词, 像素x, 像素y), ...]。"""
        return self.sight.list_search_history(refresh)

    def _live_tab_point(self):
        """直播页签的点击位置。
        
        页签常被粘成「综合视频直播」一整条。点整段中心会落在「视频」上，
        所以只认单独的「直播」，否则按这两个字在整段里的位置来点。"""
        return self.sight._live_tab_point()

    def switch_search_to_live_tab(self, refresh=True):
        """切到直播页签。点的是「直播」这两个字，不是整条页签的中心。"""
        deadline = time.monotonic() + 2.5
        shoot = refresh
        while True:
            if shoot:
                self.screen.get_screenshot(self.device_id)
            shoot = True
            found = self._live_tab_point()
            if found:
                cx, cy = found
                self.actions.click(self.device_id, cx, cy)
                print("切换到直播页签")
                self.actions.delay(0.4)
                return True
            if time.monotonic() >= deadline:
                print("直播页签还没加载出来")
                return False
            self.actions.delay(0.4)

    def _search_content_texts(self):
        """搜索结果内容区的文字。空状态和在播角标共用这一次识别。"""
        return self.sight._search_content_texts()

    def _content_says_no_live(self, texts):
        return self.sight._content_says_no_live(texts)

    def _search_live_empty(self, refresh=False):
        """直播页签是否显示暂无在播。"""
        return self.sight._search_live_empty(refresh)

    def _find_pink_live_pills(self):
        """按颜色找粉色「直播中」胶囊。
        
        综合结果里它贴在头像上沿，大约 100×40，整页 OCR 经常认不出。
        返回 [(说明, 点击x, 点击y), ...]，靠上的在前。头像胶囊的点击点在胶囊下方的头像中心。"""
        return self.sight._find_pink_live_pills()

    def _badge_from_texts(self, texts):
        """从已经识别好的内容区文字里挑在播角标。"""
        return self.sight._badge_from_texts(texts)

    def _find_search_live_badge(self, match_name=None):
        """在搜索结果内容区找在播标记。指定名字时，不点旁边别人的直播。"""
        if not match_name:
            return self.sight._find_search_live_badge()
        texts = self._search_content_texts()
        candidates = self.sight.live_badge_candidates()
        for index, (label, cx, cy) in enumerate(candidates):
            next_cy = None
            for _label, _cx, later in candidates[index + 1:]:
                if later > cy + 30:
                    next_cy = later
                    break
            if self._badge_near_name(match_name, cy, texts, cover="封面" in (label or ""), next_cy=next_cy):
                return label, cx, cy
        return None

    def _badge_near_name(self, name, cy, texts, cover=False, next_cy=None):
        """角标同一张卡片上有没有这个名字。

        头像上的小胶囊，名字就在旁边。直播页签的大封面把账号名放在封面上方，
        直播间名放在封面下方，中间隔着整块画面，不能只用角标周围一小条。
        往下不超过下一个在播角标，避免点进别人的直播。
        """
        height = self.resolution_ratio_y
        up = height * 0.18
        down = height * (0.62 if cover else 0.16)
        if cover and next_cy is not None:
            down = min(down, max(height * 0.16, next_cy - cy - height * 0.03))
        bits = []
        for text, _cx, ty in texts:
            if cy - up <= ty <= cy + down:
                bits.append(re.sub(r"\s+", "", text or ""))
        blob = "".join(bits)
        target = re.sub(r"\s+", "", name or "")
        if target and target in blob:
            return True
        return self._matched_follow_name(blob) == name

    def _account_not_live(self, name):
        """这个账号写着没开播。去预约、暂未开播都不是正在播。旁边没有直播中才算。"""
        if not name:
            return False
        if self._find_pink_live_pills():
            return False
        texts = self._search_content_texts()
        blob = "".join(re.sub(r"\s+", "", text or "") for text, _cx, _cy in texts)
        if "直播中" in blob or "正在直播" in blob:
            return False
        return "暂未开播" in blob or "去预约" in blob or "暂时没有更多了" in blob

    def _top_signature(self):
        """顶部一条的粗略亮度。直播间和搜索页差得很远，用来判断画面有没有换掉。"""
        return self.sight._top_signature()

    def _signature_changed(self, before, after):
        """两张画面顶部亮度差得够大，就认为已经换页。"""
        return self.sight._signature_changed(before, after)

    def _room_opened(self):
        """右上角出现直播间的关闭叉，并且当前不是搜索结果页。"""
        if not self._has_live_close_button():
            return False
        if self.is_on_search_result_page(refresh=False):
            return False
        if not self.is_in_live_room(refresh=False, check_ended=False):
            return False
        print("已进入直播间")
        self._search_round_failures = 0
        return True

    def _wait_room_opened(self, timeout):
        """进房画面一出来就返回，不再固定干等。"""
        deadline = time.monotonic() + timeout
        self.actions.delay(0.45)
        while True:
            self.screen.get_screenshot(self.device_id)
            if self._room_opened():
                return True
            if time.monotonic() >= deadline:
                return False
            self.actions.delay(0.35)

    def _tap_into_live(self, cx, cy, label):
        """点击疑似在播入口，确认是否进入直播间。"""
        print(f"点击{label}进入直播")
        self.actions.click(self.device_id, cx, cy)
        if self._wait_room_opened(3.2):
            return True
        # 角标偏小，改点左侧封面/头像再试。不往下偏，往下会点到封面上的促销，打开旁边商品。
        self.actions.click(self.device_id, max(40, cx - 120), cy)
        return self._wait_room_opened(2.4)

    def _watch_live_tab(self, allow_first_card, match_name=None):
        """直播页签点开后，列表或「暂无」出来再判断。转圈时不判没播。"""
        deadline = time.monotonic() + 6.0
        while True:
            self.screen.get_screenshot(self.device_id)
            if self._room_opened():
                return True
            if match_name and self._account_not_live(match_name):
                print("搜索结果暂无直播")
                return False
            if self._search_live_empty(refresh=False):
                print("搜索结果暂无直播")
                return False
            found = self._find_search_live_badge(match_name)
            if found:
                text, cx, cy = found
                if self._tap_into_live(cx, cy, text):
                    return True
                print("点击在播标记后未进入，继续尝试")
            elif self._search_content_texts():
                if allow_first_card:
                    px, py = self._design_to_pixel(270, 720)
                    print("未识别到直播角标，尝试点击首个直播卡片")
                    if self._tap_into_live(px, py, "首个直播卡片"):
                        return True
                print("搜索结果没有检测到在播直播间")
                return False
            if time.monotonic() >= deadline:
                print("直播列表还没加载完，先不判断有没有在播")
                return False
            self.actions.delay(0.6)

    def enter_live_from_search_results(self, refresh=True, allow_first_card=True, match_name=None):
        """在搜索结果里找在播房间并进入。

        先看当前页的粉色「直播中」，没有再切到直播页签，页签内容出来后再看两眼。
        空白画面不判成没播。allow_first_card 为真时，角标没认到就点第一张卡片。
        match_name 有值时只进这个名字的房间，去预约和暂未开播直接算没播。
        """
        if refresh:
            self.screen.get_screenshot(self.device_id)
        if self._room_opened():
            return True

        for switched in (False, True):
            if switched:
                if self.is_on_search_page(refresh=False):
                    break
                if match_name and self._account_not_live(match_name):
                    print("搜索结果暂无直播")
                    return False
                if not self.switch_search_to_live_tab(refresh=False):
                    break
                if self._watch_live_tab(allow_first_card, match_name):
                    return True
                return self._confirm_entered()
            for attempt in range(2):
                self.screen.get_screenshot(self.device_id)
                if self._room_opened():
                    return True
                if match_name and self._account_not_live(match_name):
                    print("搜索结果暂无直播")
                    return False
                found = self._find_search_live_badge(match_name)
                if found:
                    text, cx, cy = found
                    if self._tap_into_live(cx, cy, text):
                        return True
                    print("点击在播标记后未进入，继续尝试")
                if attempt == 0:
                    self.actions.delay(1.0)

        if self._confirm_entered():
            return True
        print("搜索结果没有检测到在播直播间")
        return False

    def _confirm_entered(self):
        """点过之后再看一眼。进房动画慢时，不能把已经进了的房间判成没播。"""
        self.screen.get_screenshot(self.device_id)
        if self._room_opened() or self.is_in_live_room(refresh=False, check_ended=False):
            print("已进入直播间")
            self._search_round_failures = 0
            return True
        return False

    def _stay_in_entered_room(self, stats):
        """从当前页面进了房，就守这一场，不要再从关注名单第一家重新搜。"""
        self.screen.get_screenshot(self.device_id)
        anchor = self.read_anchor_name()
        matched = self._matched_follow_name(anchor)
        self._current_watch_name = matched
        self._search_room_active = matched is None
        self._reset_room_wait(stats)
        self._show_room(matched or anchor)
        print(f"已从当前页面进入直播间：{anchor or '未识别'}")

    def read_anchor_name(self):
        """读直播间左上角的名字，用来对上关注名单。"""
        return self.sight.read_anchor_name()

    def _exit_live_room(self):
        """离开当前直播间，停在上一页。已经在首页就不再按返回。"""
        from douyin_guaji.control import checkpoint

        checkpoint()
        for _ in range(4):
            self.screen.get_screenshot(self.device_id)
            if self._sheet_top_design():
                self._dismiss_sheets_blocking_swipe()
                continue
            in_room = self.is_in_live_room(refresh=False, check_ended=False)
            ended = self.live_room_ended(refresh=False)
            on_home = self.check_in_homepage()
            if on_home and not in_room and not ended:
                return True
            if not in_room and not ended:
                print("已退出直播间")
                return True
            print("退出当前直播间")
            self.actions.click_back(self.device_id)
            self.actions.delay(1.2)
        self.screen.get_screenshot(self.device_id)
        left = (
            not self.is_in_live_room(refresh=False, check_ended=False)
            and not self.live_room_ended(refresh=False)
        )
        if left:
            print("已退出直播间")
        return left

    def leave_live_room(self):
        """关掉福袋弹层，退出直播间，并一直返回到首页。"""
        from douyin_guaji.control import checkpoint

        checkpoint()
        print("退出当前直播间，返回首页")
        self.screen.get_screenshot(self.device_id)
        if self._sheet_top_design():
            self._dismiss_sheets_blocking_swipe()
        return self.back_to_homepage()

    def _search_scheme(self):
        package = self.actions.get_douyin_package_name(self.device_id) or ""
        if "lite" in package:
            return "snssdk2329"
        return "snssdk1128"

    def _search_field_text(self):
        return self.sight.search_field_text()

    def _query_is(self, name, field=None):
        """搜索框里是不是这个词。更长的关注词不能算成较短的那个。"""
        if field is None:
            field = self._search_field_text()
        compact = re.sub(r"\s+", "", field or "")
        target = re.sub(r"\s+", "", name or "")
        if not compact or not target:
            return False
        # 框里必须出现完整的词。「富源百川」不能当成「富源百川马西峰」。
        if target not in compact:
            return False
        for other in self.followed_room_names():
            other_text = re.sub(r"\s+", "", other)
            if other_text != target and len(other_text) > len(target) and other_text in compact:
                return False
        return True

    def _search_body_ready(self):
        """结果内容已经出来。转圈时这块是空的，不能拿来判断在不在播。"""
        if self._find_pink_live_pills():
            return True
        return bool(self._search_content_texts())

    def _settled_named_results(self, name):
        """当前就是这个词的搜索结果，而且列表已经加载出来。"""
        if not self.is_on_search_result_page(refresh=False):
            return False
        if not self._query_is(name):
            return False
        return self._search_body_ready()

    def _wait_named_search_ready(self, name, before=None):
        """等这个词的搜索结果或新的直播间真正换上来。

        搜索页和直播间顶部都是深色，亮度差经常到不了阈值。
        搜索框里已经是这个词，并且内容区不是转圈，就认为打开了。
        深链刚发出时，旧直播间上没有这个搜索框，不会被当成新结果。
        """
        deadline = time.monotonic() + 12.0
        started_on_result = self.is_on_search_result_page(refresh=False)
        saw_blank = False
        self.actions.delay(0.4)
        while True:
            self.screen.get_screenshot(self.device_id)
            changed = self._signature_changed(before, self._top_signature())
            on_result = self.is_on_search_result_page(refresh=False)
            field = self._search_field_text() if on_result else ""
            query_ok = on_result and self._query_is(name, field)
            body_ready = self._search_body_ready() if on_result else False
            if on_result and query_ok and not body_ready:
                saw_blank = True
            if query_ok and body_ready and (saw_blank or changed or not started_on_result):
                return True
            # 从别的页面跳过来，搜索框没认出字，但结果内容已经换上了
            if on_result and body_ready and changed and not field and not started_on_result:
                return True
            if changed and self._room_opened():
                return True
            if time.monotonic() >= deadline:
                # 词已经对上就留在结果页，不要再点回搜索框
                return bool(query_ok)
            self.actions.delay(0.35)

    def _open_named_search(self, name):
        """用搜索链接打开这个名字的结果。"""
        import urllib.parse

        self.screen.get_screenshot(self.device_id)
        if self._settled_named_results(name):
            print(f"已在 {name} 的搜索结果")
            return True
        before = self._top_signature()
        keyword = urllib.parse.quote(name)
        url = f"{self._search_scheme()}://search?keyword={keyword}"
        print(f"打开搜索链接：{name}")
        self.actions.open_url(self.device_id, url)
        if self._wait_named_search_ready(name, before):
            return True
        self.screen.get_screenshot(self.device_id)
        if self.is_on_search_result_page(refresh=False) and self._query_is(name):
            print(f"搜索结果已打开：{name}")
            return True
        return False

    def enter_named_live(self, name, return_home=True):
        """用搜索链接打开这个直播间，在播就进去。"""
        print(f"查看关注直播间是否在播：{name}")
        if not self._open_named_search(name):
            print(f"没有打开 {name} 的搜索结果")
            return False
        # 只进这个名字的房间。旁边推荐的别人直播、去预约，都不算在播。
        if self.enter_live_from_search_results(refresh=False, allow_first_card=False, match_name=name):
            self.screen.get_screenshot(self.device_id)
            if self.is_on_search_result_page(refresh=False):
                print("还在搜索结果页，不算进入直播间")
                return False
            anchor = self.read_anchor_name()
            matched = self._matched_follow_name(anchor)
            if not anchor or matched == name or (matched is None and names_match(name, anchor)):
                print(f"已进入关注直播间：{name}")
                self._show_room(name)
                return True
            print(f"进入的是 {anchor}，不是 {name}，退出")
            if return_home:
                self.leave_live_room()
            else:
                self._exit_live_room()
            return False
        print(f"{name} 当前没有直播")
        if return_home:
            self.back_to_homepage()
        return False

    def _enter_followed_names(self, names, stats):
        for name in names:
            if self.enter_named_live(name):
                self._current_watch_name = name
                self._search_room_active = False
                self._reset_room_wait(stats)
                return True
        return False

    def rotate_followed_then_search(self, stats, reason, already_outside=False):
        """当前这场不能再看：先按名单换下一家，都没有再搜索；搜索的也不行就回到名单。"""
        names = self.followed_room_names()
        print(reason)
        if self._search_room_active:
            print("搜索中的直播停播或没有福袋，回到关注直播间")
            self._skip_names.clear()
            self._search_room_active = False
            self._current_watch_name = None
            self.leave_live_room()
            if self._enter_followed_names(names, stats):
                return True
            print("关注直播间都没有在播，继续搜索")
            self._search_room_active = True
            return self.search_next_live()

        if already_outside:
            self._current_watch_name = None
            self.back_to_homepage()
        else:
            if self._current_watch_name:
                self._skip_names.add(self._current_watch_name)
            elif self.is_in_live_room(refresh=False) or self.live_room_ended(refresh=False):
                matched = self._matched_follow_name(self.read_anchor_name())
                if matched:
                    self._skip_names.add(matched)
            self._current_watch_name = None
            self.leave_live_room()
        pending = pending_follow_names(names, self._skip_names)
        if pending:
            print(f"依次查看关注直播间：{'、'.join(pending)}")
        if self._enter_followed_names(pending, stats):
            return True
        print("关注直播间都没有在播，去搜索")
        self._search_room_active = True
        return self.search_next_live()

    def search_next_live(self):
        """用未用过的搜索历史找有直播的房间并进入。

        先打开搜索页读出历史词，再用搜索链接打开每个词。成功返回 True。
        """
        used = self._used_search_history
        if not self.is_on_search_page(refresh=True):
            if not self.open_search_from_anywhere():
                return False

        for round_idx in range(2):
            if not self.is_on_search_page(refresh=True):
                if not self.open_search_from_anywhere():
                    return False
            history = self.list_search_history(refresh=False)
            if not history:
                print("没有可用的搜索历史")
                self._search_round_failures += 1
                return False

            unused = [item for item in history if item[0] not in used]
            if not unused:
                if round_idx == 0:
                    print("本轮历史词已用完，等待后重新扫一轮")
                    used.clear()
                    self.actions.delay(8)
                    continue
                print("搜索历史两轮都没有可用直播")
                self._search_round_failures += 1
                return False

            for word, _cx, _cy in unused:
                used.add(word)
                print(f"搜索历史：{word}")
                if not self._open_named_search(word):
                    print(f"没有打开 {word} 的搜索结果")
                    continue
                if self.enter_live_from_search_results(refresh=False):
                    self._remember_open_room()
                    return True

            print("本轮历史词都没有直播，稍后再试")
            used.clear()
            self.actions.delay(8)

        self._search_round_failures += 1
        return False

    def back_to_zhibo_list(self):
        """回到直播间列表。沿途没找到列表时，继续返回到首页，不停在中间页。"""
        for _ in range(4):
            self.screen.get_screenshot(self.device_id)
            if self.check_in_zhibo_list():
                return False
            if self.check_in_follow_list():
                self.click(390, 590)
                print("点击打开直播间的列表")
                self.actions.delay(2)
                return False
            if self.check_in_homepage():
                return True
            self.actions.click_back(self.device_id)
            self.actions.delay(1.4)
        return self.back_to_homepage()

    def into_zhibo_from_list(self):
        """从直播列表进入直播间"""
        while True:
            self.screen.get_screenshot(self.device_id)
            if self.check_in_zhibo_list():
                if self.device_id == "000002f4ad09ad6e":
                    if self.check_stop_charging():
                        self.actions.click(self.device_id, 540, 2153)
                if self.reflash_zhibo():  # 刷新直播间列表
                    if self.check_zhibo_list_have_zhibo():  # 如果存在直播间
                        self.click(290, 490)  # 点击第一个直播间
                        print("点击打开第一个直播间")
                        break
                    else:  # 直播列表是空的，返回首页重置
                        self.back_to_homepage()
                        print("直播列表为空，返回首页")
                else:
                    self.click(810, 490)  # 点击第一个直播间
                    print("点击打开第2个直播间")
                    break
            elif self.check_zhibo_have_popup():
                self.click(540, 1620)
                print("点击关闭红包弹窗")
                self.back_to_homepage()
                print("退出直播间，返回首页")
            elif self.check_zhibo_is_closed():
                self.back_to_homepage()
                print("退出直播间，返回首页")
            elif self.check_in_follow_list():
                self.click(390, 590)
                print("点击打开直播间的列表")
                self.actions.delay(2)
            else:
                if self.device_id == "000002f4ad09ad6e":
                    if self.check_stop_charging():
                        self.actions.click(self.device_id, 540, 2153)
                print("当前页面不在直播间,等待10分钟后再检查")
                self.actions.delay(600)  # 等待10分钟继续检查

    def check_zhibo_list_have_zhibo(self):
        """检查直播列表是否存在直播的内容"""
        return self.sight.check_zhibo_list_have_zhibo()

    def check_zhibo_have_popup(self):
        """判断直播间是否弹出了节假日红包弹窗"""
        return self.sight.check_zhibo_have_popup()

    def check_no_fudai_time(self):
        """无福袋等待时间检查"""
        if self.last_find_fudai_time == 0.00 or self.last_find_fudai_time == 0:
            self.last_find_fudai_time = time.time()
        if self.last_find_fudai_time > 0:
            current_time = time.time()
            wait_time = current_time - self.last_find_fudai_time
            wait_time = round(wait_time, 1)
            if wait_time > 18000:
                self.last_find_fudai_time = 0.00  # 重置找到福袋的时间
                wait_time = 0
            if wait_time > 1:
                print("距离上一次识别到福袋已经过去{}秒".format(wait_time))
            return wait_time
        return 0

    def _find_clock(self, text):
        """从一段文字里抽出倒计时。弹幕里夹杂的数字不算"""
        return self.sight._find_clock(text)

    def looks_like_live_room(self, text):
        """裁剪落在直播画面上时，识别结果是弹幕而不是福袋详情"""
        return self.sight.looks_like_live_room(text)

    def looks_like_shopping(self, text):
        """商品卡、粉丝团弹层。弹幕里出现「福袋」两个字不算福袋详情。"""
        return self.sight.looks_like_shopping(text)

    def participation_state(self, text):
        """joined=自己已参与；pending=还有任务；unknown=看不出来。
        「103人已参与」只是人数，不能当成自己已参加。"""
        return self.sight.participation_state(text)

    def is_waiting_draw_text(self, text):
        """已经参与后，详情底部会提示留在直播间、等待开奖"""
        return self.sight.is_waiting_draw_text(text)

    def is_coupon_popup(self, text):
        """抖音支付发券弹窗，不是福袋详情"""
        return self.sight.is_coupon_popup(text)

    def dismiss_coupon_popup(self):
        """关掉发券弹窗。不点「开心收下」，避免进绑卡页"""
        print("关闭抖音支付优惠券弹窗")
        self.actions.click_back(self.device_id)
        self.actions.delay(1)

    def _white_sheet_top(self):
        """当前截图里大块白底抽屉的顶边。没有则返回 None"""
        return self.sight._white_sheet_top()

    def dismiss_gift_sheet(self, refresh=False):
        """礼物列表盖住底部的评论和爱心。点列表上方的直播画面把它收起，不点赠送。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        top = self.sight._gift_sheet_top()
        if top is None:
            return False
        print("关闭礼物列表")
        self._tap_live_blank(high=True)
        self.actions.delay(0.7)
        return True

    def dismiss_recharge_sheet(self, refresh=False):
        """钻石或宝石不足的充值页。只点上方直播画面关掉，不点充值、不点赠送。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        if not self.sight.recharge_sheet_open():
            return False
        print("关闭充值页")
        self._tap_live_blank(high=True)
        self.actions.delay(0.7)
        return True

    def _tap_live_blank(self, high=False):
        """点直播画面里没有按钮的位置。高一点用来关弹层，低一点用来点赞。"""
        width = self.resolution_ratio_x
        height = self.resolution_ratio_y
        if high:
            x = int(width * 0.50)
            y = int(height * 0.22)
        else:
            x = int(width * 0.46)
            y = int(height * 0.40)
        self.actions.click(self.device_id, x, y)

    def _open_member_close_point(self, top):
        """开通会员抽屉右上角的关闭按钮，返回实际像素坐标"""
        return self.sight._open_member_close_point(top)

    def dismiss_open_member_drawer(self, refresh=True):
        """关闭自动弹出的开通会员抽屉。只点右上角关闭，不点底部开通按钮，也不按返回"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        top = self._white_sheet_top()
        if top is None:
            return False
        found = self.vision.find_text_center(
            ["开通会员", "入会享", "获取验证码", "请输入验证码", "手机号码", "会员授权协议", "11位手机"],
            y0=top,
            y1=self.resolution_ratio_y * 0.96,
        )
        if not found:
            return False
        point = self._open_member_close_point(top)
        if not point:
            print(f"识别到开通会员抽屉（{found[0]}），但没找到关闭按钮")
            return False
        print(f"关闭开通会员抽屉：{found[0]}")
        self.actions.click(self.device_id, point[0], point[1])
        self.actions.delay(1)
        return True

    def _looks_like_exhibition_hall(self):
        """展馆是上深下木色的大半屏。普通直播画面很少同时有这两块。"""
        return self.sight._looks_like_exhibition_hall()

    def dismiss_exhibition_hall(self, refresh=True):
        """关闭自动弹出的基础展馆。标题旁只有收藏和问号，按一次返回即可收起。
        必须同时看到标题和展馆里的特征词，避免把弹幕认成展馆后退出直播间。
        """
        if refresh:
            self.screen.get_screenshot(self.device_id)
        if not self._looks_like_exhibition_hall():
            return False
        found = self.vision.find_matching_keywords(
            ["基础展馆", "快速点亮", "可满贯", "主播心愿", "限时展厅", "点亮上榜"],
            y0=self.resolution_ratio_y * 0.18,
            y1=self.resolution_ratio_y * 0.88,
        )
        markers = [word for word in found if word != "基础展馆"]
        if "基础展馆" not in found or not markers:
            return False
        print(f"关闭基础展馆：{'、'.join(found)}")
        self.actions.click_back(self.device_id)
        self.actions.delay(1)
        return True

    def _dismiss_member_center_title(self):
        """会员中心标题旁的关闭。只点关闭，不按返回。"""
        found = self.vision.find_text_center(
            ["会员中心"],
            x0=0,
            y0=self.resolution_ratio_y * 0.12,
            x1=self.resolution_ratio_x * 0.55,
            y1=self.resolution_ratio_y * 0.5,
        )
        if not found:
            return False
        _, _, title_y = found
        close_x = int(self.resolution_ratio_x * 1004 / 1080)
        print("关闭会员中心")
        self.actions.click(self.device_id, close_x, title_y)
        self.actions.delay(1)
        return True

    def _generic_white_sheet_blocking(self, top):
        """面板从直播画面上盖下来，且右上角仍是直播间关闭叉。"""
        if top is None or top < self.resolution_ratio_y * 0.20:
            return False
        return self._has_live_close_button()

    def _close_generic_white_sheet(self, top, tapped_outside):
        """有叉就点叉，没有就点抽屉上方的空白。返回 (是否已点, 是否点过外部)。"""
        point = self._open_member_close_point(top)
        if point:
            print("点击关闭叉，关闭抽屉")
            self.actions.click(self.device_id, point[0], point[1])
            self.actions.delay(0.8)
            return True, tapped_outside
        if tapped_outside:
            return False, tapped_outside
        blank_x, blank_y = self.sight._blank_above_sheet(top)
        print(f"点击抽屉上方空白，关闭抽屉：{blank_x},{blank_y}")
        self.actions.click(self.device_id, blank_x, blank_y)
        self.actions.delay(0.8)
        return True, True

    def _close_comment_drawer_if_open(self):
        """评论键盘还盖着时按返回收起。白底抽屉和福袋详情不走返回，避免退出直播间。"""
        if self._white_sheet_top() is not None or self.fudai_sheet_is_open():
            return False
        if not self._comment_panel_open():
            return False
        print("关闭评论抽屉")
        self.actions.click_back(self.device_id)
        self.actions.delay(0.6)
        return True

    def dismiss_open_drawers(self, refresh=True, keep_fudai=True, allow_ocr=True, close_comment=False):
        """点福袋、判断在不在直播间、点赞评论之前，先收起挡住画面的抽屉。

        没有抽屉时不做文字识别。会员只点关闭，不按返回。福袋详情先留着。
        """
        if getattr(self, "_closing_drawers", False):
            return False
        self._closing_drawers = True
        try:
            if refresh:
                self.screen.get_screenshot(self.device_id)
            closed = False
            tapped_outside = False
            for _ in range(3):
                if self.dismiss_recharge_sheet(refresh=False):
                    closed = True
                    self.screen.get_screenshot(self.device_id)
                    continue
                if self.dismiss_gift_sheet(refresh=False):
                    closed = True
                    self.screen.get_screenshot(self.device_id)
                    continue
                white = self._white_sheet_top()
                exhibition = self._looks_like_exhibition_hall()
                fudai_open = (not keep_fudai) and self.fudai_sheet_is_open()
                if white is None and not exhibition and not fudai_open and not (close_comment and allow_ocr):
                    break
                acted = False
                if exhibition and allow_ocr and self.dismiss_exhibition_hall(refresh=False):
                    acted = True
                elif white is not None and allow_ocr and self.dismiss_open_member_drawer(refresh=False):
                    acted = True
                elif white is not None and allow_ocr and self._dismiss_member_center_title():
                    acted = True
                elif (
                    white is not None
                    and self._generic_white_sheet_blocking(white)
                    and not (keep_fudai and self.fudai_sheet_is_open())
                ):
                    acted, tapped_outside = self._close_generic_white_sheet(white, tapped_outside)
                elif fudai_open:
                    acted = self._dismiss_sheets_blocking_swipe()
                elif (
                    close_comment and allow_ocr and white is None and not exhibition
                    and self._close_comment_drawer_if_open()
                ):
                    acted = True
                if not acted:
                    break
                closed = True
                self.screen.get_screenshot(self.device_id)
            return closed
        finally:
            self._closing_drawers = False

    def dismiss_member_center(self, refresh=True, allow_ocr=True):
        """关掉会员中心、开通会员抽屉、基础展馆，以及其它挡住直播间的抽屉。

        allow_ocr=False 时只做像素层关闭，等待开奖巡检里优先走这条，少打 OCR。
        """
        return self.dismiss_open_drawers(
            refresh=refresh, keep_fudai=True, allow_ocr=allow_ocr,
        )

    def wait_for_draw(self, seconds):
        """等待开奖。期间关掉会员弹层，并检测直播是否已结束。

        Returns:
            bool: True=等到预定开奖时间；False=中途直播已结束，应立刻换房
        """
        print(f"等待{seconds}秒后开奖")
        deadline = time.time() + seconds
        next_check = time.time() + 5
        # 以前约 25 秒一轮、每轮约 5 次 OCR；拉长间隔并多数时候只做像素巡检
        check_interval = 70
        ocr_every = 2
        check_count = 0
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                break
            if time.time() >= next_check and remain > 8:
                check_count += 1
                use_ocr = (check_count % ocr_every == 0)
                self.dismiss_open_drawers(
                    refresh=True, keep_fudai=True, allow_ocr=use_ocr, close_comment=use_ocr,
                )
                if use_ocr and self.live_room_ended(refresh=False):
                    print("等待开奖期间检测到直播已结束，提前结束等待")
                    return False
                print(f"等待开奖中，剩余约{int(remain)}秒")
                next_check = time.time() + check_interval
                continue
            if remain > 25:
                self._live_interact_tick(allow_comment=remain > 50)
            self.actions.delay(min(5, remain))
        # 未中奖卡片大约十几秒会自己关掉。先认字并记历史，再收抽屉，避免把卡片点掉却没记下。
        self.screen.get_screenshot(self.device_id)
        popup = self.sight.draw_result_popup()
        if popup:
            self.sight._draw_popup = popup
            self._remember_popup(popup)
        else:
            self.dismiss_open_drawers(
                refresh=False, keep_fudai=True, allow_ocr=True, close_comment=True,
            )
        if self.live_room_ended(refresh=False):
            print("开奖等待结束时直播已关闭")
            return False
        return True

    def _read_fudai_regions(self, top_y):
        """按详情顶边裁内容和倒计时"""
        return self.sight._read_fudai_regions(top_y)

    def get_fudai_contain_and_countdown(self, top_y=1000):
        """截取福袋的内容和倒计时，并识别内容"""
        content, time_text = self._read_fudai_regions(top_y)
        if self.looks_like_live_room(content) or self.looks_like_live_room(time_text):
            print("福袋详情区域识别到直播画面，改用边缘定位")
            y2 = self.find_fudai_detail_top_y(allow_dark=False)
            if y2 and abs(y2 - (top_y or 0)) > 40:
                self._panel_text = None
                content, time_text = self._read_fudai_regions(y2)
        if self.looks_like_live_room(time_text):
            time_text = ''
        clock = self._find_clock(time_text)
        if not clock:
            panel = self.read_open_fudai_panel()
            clock = self._find_clock(panel)
            if not clock and self.participation_state(f"{content}\n{panel}") == 'joined':
                clock = self._find_clock(self.read_icon_countdown())
            if panel and (not content or self.looks_like_live_room(content)):
                content = panel
        time_text = clock or time_text
        if self.looks_like_shopping(f"{content}{time_text}"):
            print("识别到的是商品或粉丝团页面，不是福袋详情")
            return '', ''
        self._fudai_content_text = content
        print(f"福袋内容：{content}")
        print(f"倒计时时间：{time_text}")
        return content, time_text

    def check_contain(self, contains='', current_hour=None):
        """只要是福袋就参与。True=跳过，False=可参与。"""
        print("只要是福袋就参与")
        return False

    def read_open_fudai_panel(self):
        """分三段识别福袋详情。整图一次识别时，小字状态容易被缩掉"""
        cached = getattr(self, '_panel_text', None)
        if cached is not None:
            return cached
        parts = []
        for name, y0, y1 in (
            ('fudai_panel_top', 900, 1550),
            ('fudai_panel', 1480, 1980),
            ('fudai_status', 1900, 2240),
        ):
            self.cut_pic(40, y0, 1040, y1, '', name)
            parts.append(self.vision.analyse_pic_word(name, 0) or '')
        text = ''.join(parts)
        self._panel_text = text
        return text

    def bottom_shows_waiting_draw(self):
        """识别福袋详情里的等待开奖提示。截图需已是当前画面"""
        text = self.read_open_fudai_panel()
        if self.is_waiting_draw_text(text):
            print(f"识别到等待开奖提示：{text}")
            return text
        return ''

    def read_icon_countdown(self):
        """福袋详情内容区对不上时，改读图标上的倒计时"""
        point = getattr(self, '_fudai_point', None)
        if point:
            x0 = max(0, point[0] - 70)
            x1 = point[0] + 90
            y0 = max(0, point[1] - 40)
            y1 = point[1] + 110
        else:
            x0, x1 = 10, 200
            y0 = 420 + self.y_pianyi
            y1 = y0 + 150
        self.cut_pic(x0, y0, x1, y1, '', 'fudai_icon_time')
        text = self.vision.analyse_pic_word('fudai_icon_time', 2)
        print(f"福袋图标倒计时：{text}")
        return text

    def find_pink_comment_button(self):
        """当前截图里粉色参与按钮的中心，返回实际像素坐标。没有则返回 None"""
        return self.sight.find_pink_comment_button()

    def _read_button_text(self, point):
        """读取粉色按钮上的文字，不做二值化，避免白字被洗掉"""
        return self.sight._read_button_text(point)

    def click_onekey_comment(self):
        """福袋详情里如果有「一键发表评论」，按按钮颜色或文字位置点击。
        粉丝团、会员这类同色按钮不点。
        """
        self.screen.get_screenshot(self.device_id)
        point = self.find_pink_comment_button()
        button_text = self._read_button_text(point) if point else ''
        if point and button_text:
            print(f"粉色按钮文字：{button_text}")
        comment_words = ("一键发表", "发表评论", "去发表评论", "一键评论", "参与抽奖")
        if point and any(word in button_text for word in comment_words) and "粉丝团" not in button_text:
            print("点击一键发表评论")
            self.actions.click(self.device_id, point[0], point[1])
            self.actions.delay(2)
            return True
        found = self.vision.find_text_center(
            ["一键发表评论", "去发表评论", "一键评论"],
            x0=self.resolution_ratio_x * 0.08,
            y0=self.resolution_ratio_y * 0.55,
            x1=self.resolution_ratio_x * 0.92,
            y1=self.resolution_ratio_y * 0.97,
        )
        if not found:
            return False
        text, cx, cy = found
        if point and "粉丝团" not in text:
            cx, cy = point
        print(f"点击{text}")
        self.actions.click(self.device_id, cx, cy)
        self.actions.delay(2)
        return True

    def attend_choujiang(self):
        """点击参与抽奖
        Returns:
            bool: 是否成功参与抽奖
        """
        if getattr(self, '_joined_waiting_draw', False):
            self._joined_waiting_draw = False
            print("已经参与，等待开奖")
            self.click(500, 470)
            print("点击福袋外部，关闭福袋详情")
            self.actions.delay(1)
            return True

        def close_fudai_detail():
            """关闭福袋详情"""
            self.click(500, 470)
            print("点击福袋外部，关闭福袋详情")
            self.actions.delay(1)
            
        def handle_special_buttons():
            """处理特殊按钮情况"""
            if "加入粉丝团" in attend_button_text and "钻石" in attend_button_text:
                close_fudai_detail()
                return False
            elif "活动已结束" in attend_button_text:
                close_fudai_detail()
                return False
            elif "开通店铺会员" in attend_button_text:
                self.actions.click_back(self.device_id)
                self.actions.delay(1)
                close_fudai_detail()
                return False
            elif "加入粉丝团（1钻石）" in attend_button_text:
                close_fudai_detail()
                return False
            return None
            
        def handle_participation_buttons():
            """处理参与按钮情况"""
            if any(word in attend_button_text for word in ("一键发表评论", "发表评论", "去发表评论", "一键评论")):
                if not self.click_onekey_comment():
                    self.click(500, 2060)
                    print("点击一键发表评论")
                    self.actions.delay(2)
                return True
            elif "评论" in attend_button_text or "参与抽奖" in attend_button_text:
                self.click(500, 2060)
                print("点击参与抽奖")
                self.actions.delay(2)
                return True
            elif "开始观看" in attend_button_text:
                self.click(500, 2060)
                print("点击开始观看直播，参与抽奖")
                return True
            elif "粉丝团" in attend_button_text:
                self.click(500, 2060)
                print("点击加入粉丝团、点亮粉丝团")
                self.actions.delay(2)
                close_fudai_detail()
                return False
            return None
            
        def handle_status_buttons():
            """处理状态按钮情况"""
            if self.is_waiting_draw_text(attend_button_text):
                print("已经参与，等待开奖")
                close_fudai_detail()
                return True
            elif "还需看播" in attend_button_text:
                print("已经参与，等待看播时间凑齐开奖")
                close_fudai_detail()
                return True
            elif "无法参与" in attend_button_text:
                print("条件不满足，无法参与抽奖")
                close_fudai_detail()
                return False
            elif "时长不足" in attend_button_text:
                print("看播时长不够了，无法参与抽奖")
                close_fudai_detail()
                return False
            elif "不满足参与条件" in attend_button_text:
                print("不满足参与条件，无法参与抽奖")
                close_fudai_detail()
                return False
            return None

        click_times = 0
        clicked_onekey_comment = False
        while click_times < 2:
            # 评论任务的按钮不一定落在底部固定裁剪区，先按文字位置点「一键发表评论」
            if not clicked_onekey_comment and self.click_onekey_comment():
                clicked_onekey_comment = True
                self.screen.get_screenshot(self.device_id)
            self.cut_pic(306, 2030, 780, 2130, '', 'attend_button')
            attend_button_text = self.vision.analyse_pic_word('attend_button', 1)
            print(f"参与抽奖按钮文字内容：{attend_button_text}")
            
            # 处理特殊按钮情况
            result = handle_special_buttons()
            if result is not None:
                return result
                
            # 处理参与按钮情况
            result = handle_participation_buttons()
            if result is not None:
                # 第一次点击参与后，立即二次判定是否出现“开始观看”等需要第二次点击的状态
                self.screen.get_screenshot(self.device_id)
                self.cut_pic(306, 2030, 780, 2130, '', 'attend_button')
                attend_button_text = self.vision.analyse_pic_word('attend_button', 1)
                print(f"二次判定参与抽奖按钮文字内容：{attend_button_text}")
                result_second = handle_participation_buttons()
                if result_second is not None:
                    return result_second
                status = handle_status_buttons()
                if status is not None:
                    return status
                return result
                
            # 处理状态按钮情况
            result = handle_status_buttons()
            if result is not None:
                return result
                
            # 未匹配到任何情况。白字粉钮经常裁剪识别为空，有粉色按钮就直接点
            print("参与抽奖按钮文字没匹配上")
            if self.bottom_shows_waiting_draw():
                close_fudai_detail()
                print("已经参与，等待开奖")
                return True
            if clicked_onekey_comment:
                if self.find_pink_comment_button():
                    print("一键发表评论还在，再点一次")
                    self.click_onekey_comment()
                close_fudai_detail()
                print("已点击一键发表评论，等待开奖")
                return True
            if self.click_onekey_comment():
                clicked_onekey_comment = True
                click_times += 1
                continue
            click_times += 1
            
        print("参与抽奖多次点击失败")
        close_fudai_detail()
        return False

    def check_lucky_draw_result(self):
        """判定福袋抽奖的结果"""
        return self.sight.check_lucky_draw_result()

    def settle_draw_result(self, x):
        """处理开奖结果。卡片晚一点弹出，或标题不在固定小框里时，关掉并留在直播间。

        未中奖卡片会自己消失，所以开奖后多看几次，不要只看一两秒。
        """
        result = False
        for attempt in range(4):
            result = self.check_lucky_draw_result()
            if result:
                break
            if attempt < 3:
                self.actions.delay(2)
        if not result:
            return False
        self._remember_draw(result)
        if result == 1:
            self._click_draw_result_button()
            print("没有抽中，点击：我知道了，关闭弹窗")
            self.actions.delay(5)
            second_check = self.check_lucky_draw_result()
            if second_check:
                self._click_draw_result_button()
                print("二次点击：我知道了，关闭弹窗")
                self.actions.delay(2)
            return True
        if result == 2:
            self._click_draw_result_button()
            print("没有抽中但获得优惠券，点击：领取并使用，关闭弹窗")
            self.actions.delay(2)
            self._click_fudai_icon(x, dy=-60)
            print("点击小福袋偏上的位置，关闭店铺商品列表")
            self.actions.delay(1)
            return True
        if result == 3:
            print("没有抽中但交互按钮未知，关闭弹窗后继续")
            self.dismiss_draw_result_popup(
                refresh=False, popup=getattr(self.sight, "_draw_popup", None),
            )
            return True
        if result == "win":
            popup = getattr(self.sight, "_draw_popup", None) or {}
            if isinstance(popup, dict) and popup.get("button"):
                self._click_draw_result_button()
                print("抽中奖品，点击领奖")
            else:
                print("抽中奖品，已记入开奖历史")
            return True
        print(f"抽中奖品，开始领取，奖品确认按钮y坐标为：{result}")
        self.get_reward(result)
        return True

    def check_have_reward_notice_confirm(self):
        """判断是否有领奖的二次确认提醒"""
        return self.sight.check_have_reward_notice_confirm()

    def check_in_order_confirm_page(self):
        """判断是否在中奖下单后的购买成功的页面"""
        return self.sight.check_in_order_confirm_page()

    def get_reward(self, reward_y=0):
        """中奖后领奖然后返回"""
        self.screen.save_reward_pic(self.device_id)
        self.click(243, reward_y)  # 勾选协议
        self.actions.delay(1)
        self.click(540, reward_y - 140)  # 点击领取
        print("勾选协议，点击领取奖品")
        self.actions.delay(5)
        self.click(886, 2170)  # 点击下单
        print("点击下单")
        self.actions.delay(10)
        while self.check_in_order_confirm_page():
            # self.click(80, 180)  # 点击回退按钮
            self.actions.click_back(self.device_id)
            print("点击回退按钮")
            self.actions.delay(4)
        print("下完单返回到直播间")
        self.actions.delay(4)
        if self.check_lucky_draw_result():
            print("领奖弹窗未关闭，点击关闭弹窗")
            self.click(540, reward_y + 180)
            print("点击坐标位置:540 {}关闭领奖弹窗".format((reward_y + 180) * self.resolution_ratio_y // 2400))
            self.actions.delay(2)
        if self.check_have_reward_notice_confirm():
            print("提醒领奖弹窗未关闭，点击我知道了，关闭弹窗")
            self.click(540, 1400)  # 点击我知道了
            self.actions.delay(2)
        self.actions.delay(30)
        print("关闭中奖提醒后等待30S")

    def deal_battery_level(self):
        """针对电量不足的情况做处理"""
        while self.actions.get_battery_level(self.device_id) < 30:
            print("设备电量较低，返回首页，等待电量恢复后继续挂机")
            self.back_to_homepage()
            self.actions.delay(1800)  # 挂机30分钟

    def check_stop_charging(self):
        """针对vivo设备，判断长时间连接弹出停止充电的弹窗"""
        return self.sight.check_stop_charging()

    def restart_and_reset(self):
        """重启抖音并页面复位到直播间"""
        self.actions.start_douyin_app(self.device_id)
        self.actions.delay(6)  # 开屏5秒广告
        self.deal_sign_in_gold_coins()
        self.browse_videos()
        if self.switch_to_focus_center():
            self.back_to_zhibo_list()
            self.into_zhibo_from_list()
        else:
            self.actions.stop_douyin_app(self.device_id)
            self.restart_and_reset()

    def _interaction_settings(self):
        """每次现读设置，改完不用重启挂机。"""
        from douyin_guaji.paths import load_settings

        settings = load_settings()
        like_on = bool(settings.get("random_like", True))
        comment_on = bool(settings.get("random_comment", True))
        comments = self._clean_keywords(settings.get("live_comments") or [])
        return like_on, comment_on, comments

    def _find_live_like_button(self):
        """底部工具条上的粉色爱心。购物车更扁，不点。"""
        return self.sight._find_live_like_button()

    def _tap_live_like(self):
        """连点直播画面空白处。底部粉色图标是礼物，点开就是钻石不足。"""
        if self.sight.recharge_sheet_open() or self.sight._gift_sheet_top() is not None:
            print("充值页或礼物列表还开着，跳过点赞")
            return False
        times = random.randint(2, 5)
        print(f"随机点赞 {times} 下")
        width = self.resolution_ratio_x
        height = self.resolution_ratio_y
        # 画面中部空白。左右躲开商品条和挂件，下方躲开礼物和商品卡。每次落点隔开。
        x0, x1 = int(width * 0.30), int(width * 0.68)
        y0, y1 = int(height * 0.26), int(height * 0.55)
        last = None
        for _ in range(times):
            x = random.randint(x0, x1)
            y = random.randint(y0, y1)
            if last is not None and abs(x - last[0]) + abs(y - last[1]) < 120:
                x = x1 - (x - x0)
                y = y1 - (y - y0)
            last = (x, y)
            self.actions.click(self.device_id, x, y)
            self.actions.delay(random.uniform(0.12, 0.55))
        return True

    def _comment_panel_open(self):
        """评论列表或键盘还盖在直播间上。单凭「发送」两个字不够，避免误按返回退出直播。"""
        return self.sight._comment_panel_open()

    def _close_comment_composer(self):
        self.screen.get_screenshot(self.device_id)
        if not self._comment_panel_open():
            return
        print("关闭评论输入")
        self.actions.click_back(self.device_id)
        self.actions.delay(0.6)

    def _comment_send_point(self, comment):
        """输入框右侧的发送。弹幕里的同一句话、键盘底行的发送都不点。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        regions = self.vision.list_ocr_regions(0, int(height * 0.32), width, int(height * 0.98))
        point = pick_comment_send(regions, comment, width, height)
        if point is not None:
            return point
        row = comment_input_row(regions, comment, width, height)
        if row is None:
            return None
        return self.sight.find_pink_send_pill(row - 90, row + 90)

    def _send_live_comment(self, comments):
        """点开「说点什么」，写入一条预置评论，再点输入框旁边的发送。

        底部输入法弹出来之后，字写不进输入框。输入期间先不让它弹出。
        """
        previous = self.actions.show_ime_with_hardware_keyboard(self.device_id)
        self.actions.show_ime_with_hardware_keyboard(self.device_id, False)
        try:
            return self._type_and_send_comment(comments)
        finally:
            self.actions.show_ime_with_hardware_keyboard(self.device_id, previous != "0")

    def _type_and_send_comment(self, comments):
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        point = self.vision.find_text_center(
            ["说点什么", "说点"],
            x0=0,
            y0=int(height * 0.75),
            x1=int(width * 0.72),
            y1=int(height * 0.98),
            prefer="bottom",
        )
        if not point:
            heart = self._find_live_like_button()
            if heart and self.sight._gift_sheet_top() is None:
                # 角标盖住「说点什么」的左半边，点角标右边的评论条。
                cx = int(width * 0.28)
                cy = heart[1]
                print("评论文字被角标挡住，改点底部左侧评论位")
                point = ("说点什么", cx, cy)
            else:
                print("没找到评论入口，跳过评论")
                return False
        else:
            _text, cx, cy = point
        print("打开评论输入")
        self.actions.click(self.device_id, cx, cy)
        self.actions.delay(1.2)
        comment = random.choice(comments)
        print(f"输入评论：{comment}")
        typed = self.actions.input_unicode(self.device_id, comment)
        self.actions.delay(0.6)
        self.screen.get_screenshot(self.device_id)
        send = self._comment_send_point(comment) if typed else None
        if not send:
            print("评论没有写进输入框" if not typed else "没找到发送按钮")
            self._close_comment_composer()
            return False
        sx, sy = send
        print("点击发送评论")
        self.actions.click(self.device_id, int(sx), int(sy))
        self.actions.delay(0.9)
        self.screen.get_screenshot(self.device_id)
        if self._comment_send_point(comment):
            print("发送后评论还在输入框")
            self._close_comment_composer()
            return False
        return True

    def _live_interact_tick(self, allow_comment=True):
        """到点就点赞或评论。先收起挡住画面的抽屉；福袋详情还开着时先不点。"""
        now = time.time()
        like_due = now >= self._next_like_at
        comment_due = allow_comment and now >= self._next_comment_at
        if not like_due and not comment_due:
            return
        like_on, comment_on, comments = self._interaction_settings()
        if like_due and not like_on:
            self._next_like_at = now + random.uniform(40, 80)
            like_due = False
        if comment_due and (not comment_on or not comments):
            if comment_due and comment_on and not comments:
                print("没有配置直播评论，跳过")
            self._next_comment_at = now + random.uniform(120, 200)
            comment_due = False
        if not like_due and not comment_due:
            return
        self.dismiss_open_drawers(refresh=True, keep_fudai=True, close_comment=True)
        if self.fudai_sheet_is_open():
            self._next_like_at = max(self._next_like_at, now + 20)
            self._next_comment_at = max(self._next_comment_at, now + 20)
            return
        if like_due:
            if self._tap_live_like():
                self._next_like_at = time.time() + random.uniform(22, 50)
            else:
                self._next_like_at = time.time() + random.uniform(15, 30)
        if comment_due:
            if self._send_live_comment(comments):
                self._next_comment_at = time.time() + random.uniform(100, 200)
            else:
                self._next_comment_at = time.time() + random.uniform(45, 90)

    def _idle_in_room(self, seconds):
        """等待福袋出现的这段时间里，顺手点赞、评论。"""
        from douyin_guaji.control import checkpoint

        deadline = time.time() + seconds
        while True:
            checkpoint()
            remain = deadline - time.time()
            if remain <= 0.3:
                break
            self._live_interact_tick()
            remain = deadline - time.time()
            if remain <= 0.3:
                break
            self.actions.delay(min(6, remain))

    def _adopt_starting_page(self, stats):
        """启动时认当前画面。第一眼没认出直播间就再截一张，不要直接从头搜。"""
        for attempt in (1, 2):
            self.screen.get_screenshot(self.device_id)
            if self.is_in_live_room(refresh=False) and not self.live_room_ended(refresh=False):
                anchor = self.read_anchor_name()
                matched = self._matched_follow_name(anchor)
                self._current_watch_name = matched or None
                self._search_room_active = False
                self._reset_room_wait(stats)
                self._known_outside = False
                self._show_room(matched or anchor)
                print(f"当前已在直播间，先看本场福袋：{anchor or '未识别'}")
                return
            if self.is_on_search_result_page(refresh=False):
                # 交给本轮从这一页进入，不要打开关注名单第一个搜索
                self._known_outside = True
                return
            if attempt == 1:
                print("当前画面还没认出是直播间，再看一眼")
                self.actions.delay(0.8)
        self._known_outside = True

    def fudai_choujiang(self, device_id="", needswitch=False, wait_minutes=15):
        """福袋抽奖主逻辑，默认不切换直播间"""
        def initialize():
            """初始化参数"""
            self.device_id = device_id
            self.resolution_ratio_x, self.resolution_ratio_y = self.actions.get_device_resolution(self.device_id)
            self.y_pianyi = self.find_y_offset()
            return {
                'wait_times': 0,  # 当前直播间的等待次数
                'swipe_times': 0,  # 向上滑动的次数
                'reenter_times': 0,  # 同房退出再进的次数
                'fudai_not_open_times': 0  # 无法打开福袋的次数
            }

        def handle_no_fudai_time():
            """处理长时间无福袋的情况：有关注名单就按名单换，否则搜索历史。"""
            if self.check_no_fudai_time() > 1800:  # 如果30分钟都没有福袋
                self.screen.save_reward_pic(self.device_id)
                if self.followed_room_names():
                    self.rotate_followed_then_search(stats, "长时间无福袋，按关注名单换房")
                else:
                    print("长时间无福袋，搜索历史寻找新直播")
                    self.search_next_live()
                return True
            return False

        def handle_fudai_click(x, stats):
            """处理福袋点击。详情已经打开时再点图标会把面板关掉。
            商品页的粉色「去抢购」不是福袋详情。
            """
            if x:
                stats['wait_times'] = 0
                stats['reenter_times'] = 0
                if self.fudai_sheet_is_open():
                    print("福袋详情已打开，直接查看")
                    return True
                self.dismiss_open_drawers(refresh=False, keep_fudai=True, close_comment=True)
                if self.fudai_sheet_is_open():
                    print("福袋详情已打开，直接查看")
                    return True
                self._click_fudai_icon(x)
                print("点击打开福袋详情")
                opened = False
                for _ in range(8):
                    self.actions.delay(0.8)
                    self.screen.get_screenshot(self.device_id)
                    if self.fudai_sheet_is_open():
                        print("福袋详情已打开")
                        opened = True
                        break
                if opened:
                    return True
                print("点击后没有出现福袋详情")
                if self._white_sheet_top() is not None:
                    self._dismiss_sheets_blocking_swipe()
                else:
                    self.actions.delay(2)
                return False
            return False

        def handle_switch_live_room(stats):
            """离开当前直播间，按关注名单或搜索进入下一场。"""
            self.change_live_room(stats, "当前直播间不再停留，换到下一场")
            self.actions.delay(5)
            return True

        def handle_closed_live_room(stats, refresh=True):
            """直播结束：有关注名单就按名单换，否则搜索历史进房。"""
            if self.live_room_ended(refresh=refresh):
                if self.followed_room_names():
                    entered = self.rotate_followed_then_search(stats, "当前直播已结束，按关注名单换房")
                else:
                    print("检测到直播已结束，开始搜索进房")
                    self.leave_ended_live_room()
                    entered = self.search_next_live()
                stats['swipe_times'] = 0
                stats['wait_times'] = 0
                if not entered:
                    print("暂时没有可进的直播间，稍后重试")
                    self.actions.delay(15)
                return True
            return False

        def handle_live_room_list(stats):
            """仍在关注直播列表时，改走搜索进房"""
            if self.check_in_zhibo_list():
                print("当前在直播列表，改用搜索历史进房")
                self.search_next_live()
                stats['swipe_times'] = 0
                return True
            return False

        def handle_wait_time(stats):
            """没有福袋时：先同房重进刷新图标，多次仍无再换房。"""
            lives = self.followed_room_names()
            # 守房时多等几轮再换；无名单时也先等几轮再搜索换房
            wait_limit = 3 if lives else 4
            reenter_limit = 3
            reenter_times = stats.get('reenter_times', 0)

            # 等过一轮仍无福袋 → 优先退出再进当前房（抖音常要这样才刷出图标）
            if stats['wait_times'] >= 1 and reenter_times < reenter_limit:
                if self.reenter_current_live(
                        stats, "暂无福袋，退出再进当前直播间刷新图标"):
                    return True
                # 已经离开直播间时结束本轮，下一轮再找；还在房里则继续换房判断
                if not self.is_in_live_room(refresh=True, check_ended=False):
                    return True

            if stats['wait_times'] >= wait_limit or reenter_times >= reenter_limit:
                self.change_live_room(
                    stats,
                    "当前直播间多次重进仍无福袋，按关注名单换房"
                    if lives else "直播间等待无福袋，搜索进入其他直播间",
                )
                self.actions.delay(2)
                return True
            return False

        def get_fudai_info():
            """获取福袋信息。没有紫色福袋面板时不把商品文案和弹幕当成福袋。"""
            self._panel_text = None
            self.screen.get_screenshot(self.device_id)
            if not self.fudai_sheet_is_open():
                print("当前画面不是福袋详情")
                return '', ''
            y_top = self.find_fudai_detail_top_y()
            return self.get_fudai_contain_and_countdown(y_top)

        def handle_fudai_content(x, stats, fudai_content_text):
            """福袋都参与，不再因奖品内容换房。"""
            panel = getattr(self, '_panel_text', None) or ''
            blob = f"{fudai_content_text or ''}\n{panel}"
            if not self.check_contain(blob):
                return False
            self._click_fudai_icon(x)
            print("点击小福袋位置，关闭福袋详情")
            self.actions.delay(1)
            print("直播间福袋内容不理想")
            handle_switch_live_room(stats)
            return True

        def handle_countdown(x, stats, time_text):
            """处理倒计时。已参与时先确认状态，不再把详情当成打开失败"""
            self._joined_waiting_draw = False

            def classify(current_time):
                panel = getattr(self, '_panel_text', None)
                content = getattr(self, '_fudai_content_text', '') or ''
                if panel is None and not self._find_clock(current_time):
                    panel = self.read_open_fudai_panel()
                panel = panel or ''
                blob = f"{content}\n{current_time or ''}\n{panel}"
                return self.participation_state(blob), blob

            for attempt in (1, 2):
                state, blob = classify(time_text)
                if self.is_coupon_popup(blob):
                    self.dismiss_coupon_popup()
                    print("关闭优惠券弹窗后重新查看福袋")
                    return None
                clock = self._find_clock(time_text) or self._find_clock(blob)
                result = self.vision.check_countdown(clock, quiet=True) if clock else False
                if state == 'joined':
                    stats['fudai_not_open_times'] = 0
                    if not result:
                        icon_clock = self._find_clock(self.read_icon_countdown())
                        result = self.vision.check_countdown(icon_clock, quiet=True) if icon_clock else False
                    self._joined_waiting_draw = True
                    if result:
                        print("确认福袋已参与，等待开奖")
                        return result
                    print("确认福袋已参与，未识别到倒计时，60秒后再查看")
                    return 60, time.time() + 60
                if result:
                    stats['fudai_not_open_times'] = 0
                    return result
                if attempt == 1:
                    self.actions.delay(2)
                    _, time_text = get_fudai_info()
            if not self.fudai_sheet_is_open():
                print("当前不是福袋详情，不点击图标")
                if self._white_sheet_top() is not None:
                    self._dismiss_sheets_blocking_swipe()
                return None
            if self.find_pink_comment_button():
                print("福袋详情已打开，继续参与评论")
                stats['fudai_not_open_times'] = 0
                self._panel_text = None
                panel = self.read_open_fudai_panel()
                clock = (
                    self._find_clock(time_text)
                    or self._find_clock(panel)
                    or self._find_clock(getattr(self, '_fudai_content_text', ''))
                )
                result = self.vision.check_countdown(clock, quiet=True) if clock else False
                if result:
                    return result
                print("详情已打开但没识别到倒计时，先参与，60秒后再查看")
                return 60, time.time() + 60
            print("时间格式异常")
            stats['fudai_not_open_times'] += 1
            self._click_fudai_icon(x)
            print(f"第{stats['fudai_not_open_times']}次打开福袋异常，点击小福袋，关闭福袋详情")
            if stats['fudai_not_open_times'] > 10:
                print("超过10次点击福袋无法打开详情，等待30分钟")
                self.actions.delay(1800)
            self.actions.delay(2)
            return None

        def handle_lucky_draw(x):
            """处理抽奖结果"""
            return self.settle_draw_result(x)

        def handle_countdown_check(x, stats, lastsecond, needswitch, wait_minutes):
            """处理倒计时检查"""
            if lastsecond < 15 and needswitch:
                self._click_fudai_icon(x)
                print("点击小福袋位置，关闭福袋详情")
                self.actions.delay(1)
                self.change_live_room(stats, "抽奖倒计时时间小于15秒，不参与，换到下一场")
                self.actions.delay(5)
                return True

            if needswitch and lastsecond >= 60 * wait_minutes:
                self._click_fudai_icon(x)
                print("点击小福袋位置，关闭福袋详情")
                self.actions.delay(1)
                self.change_live_room(
                    stats, f"抽奖倒计时时间大于{wait_minutes}分钟，暂不参与，换到下一场")
                self.actions.delay(5)
                return True
            return False

        def handle_failed_participation(stats):
            """处理参与失败的情况"""
            self.change_live_room(stats, "参与抽奖失败，换到下一场")
            self.actions.delay(5)

        def handle_after_draw(x, stats, needswitch):
            """处理抽奖后的情况"""
            have_clicked_no_award = handle_lucky_draw(x)
            if have_clicked_no_award:
                if not needswitch:
                    # 下一轮常要重进才刷出图标；先短等，有福袋就留下，没有再重进
                    print("本轮开奖结束，短等后检查新福袋")
                    self.actions.random_delay(25, 45)
                    stats['reenter_times'] = 0
                    if self.check_have_fudai():
                        print("开奖后已出现新福袋，无需重进")
                        stats['wait_times'] = 0
                        return False
                    if self.reenter_current_live(stats, "开奖后未刷出新福袋，重进刷新"):
                        return True
                    return False
                else:
                    self.change_live_room(stats, "完成本次抽奖，换到下一场")
                    self.actions.delay(5)
                    return True
            return False

        # 主循环：不在直播间则等待；进房后抽福袋；结束后搜索历史进房
        from douyin_guaji.control import (
            RestartRequested, SwitchRequested, arm_room_switch, checkpoint,
        )

        self._show_room("")
        self._clear_draw()
        stats = initialize()
        started_here = False
        arm_room_switch(True)
        try:
            while True:
                try:
                    checkpoint()
                    if not started_here:
                        started_here = True
                        self._adopt_starting_page(stats)
                    self._choujiang_round(
                        stats, needswitch, wait_minutes,
                        handle_closed_live_room, handle_live_room_list,
                        handle_no_fudai_time, handle_fudai_click, get_fudai_info,
                        handle_fudai_content, handle_switch_live_room, handle_wait_time,
                        handle_countdown, handle_countdown_check,
                        handle_failed_participation, handle_after_draw,
                    )
                except SwitchRequested as requested:
                    started_here = True
                    try:
                        self._apply_room_switch(requested.name, stats)
                    except RestartRequested:
                        raise
                    except Exception as exc:
                        print(f"切换直播间出错：{exc}")
                        self.actions.delay(3)
                except RestartRequested:
                    # 用户点了重新开始：交给 runner 重建挂机，不要当成本轮异常
                    raise
                except Exception as exc:
                    print(f"本轮出错：{exc}")
                    self.actions.delay(3)
        finally:
            arm_room_switch(False)

    def _choujiang_round(
        self, stats, needswitch, wait_minutes,
        handle_closed_live_room, handle_live_room_list,
        handle_no_fudai_time, handle_fudai_click, get_fudai_info,
        handle_fudai_content, handle_switch_live_room, handle_wait_time,
        handle_countdown, handle_countdown_check,
        handle_failed_participation, handle_after_draw,
    ):
        """跑一轮。直播结束去搜索，不在直播间就等待，异常交给外层。"""
        self.deal_battery_level()

        known_outside = getattr(self, "_known_outside", False)
        self._known_outside = False

        # 直播结束 → 搜索历史进房。先收起抽屉，避免半屏把结束页和直播间认错。
        if not known_outside:
            self.dismiss_open_drawers(refresh=True, keep_fudai=True)
            if handle_closed_live_room(stats, refresh=False):
                return

        # 不在直播间：有关注名单就按名单找；否则仍走搜索或等待
        # 上方刚判定过未结束，这里跳过结束页 OCR，避免每轮重复打满
        if known_outside or not self.is_in_live_room(refresh=False, check_ended=False):
            if self.is_on_search_result_page(refresh=False):
                print("当前已在搜索结果页，先从这一页进入直播")
                if self.enter_live_from_search_results(refresh=False, allow_first_card=True):
                    self._stay_in_entered_room(stats)
                    return
            if self.followed_room_names():
                entered = self.rotate_followed_then_search(
                    stats, "未在直播间，按关注名单查找", already_outside=known_outside,
                )
                if not entered:
                    self.actions.delay(15)
                return
            if handle_live_room_list(stats):
                return
            if self.is_on_search_page(refresh=False) or self.is_on_search_result_page(refresh=False):
                print("当前在搜索页，尝试搜索进房")
                if self.search_next_live():
                    return
            print("未在直播间，等待中（不进行福袋操作）")
            self.actions.delay(20)
            return

        x = self.check_have_fudai()
        if handle_no_fudai_time():
            return
        # 处理福袋点击。点开后不是福袋详情就结束本轮，不再把商品页当福袋读
        if handle_fudai_click(x, stats):
            fudai_content_text, time_text = get_fudai_info()
        elif x:
            return
        elif needswitch:
            handle_switch_live_room(stats)
            return
        elif handle_wait_time(stats):
            return
        else:
            if self.dismiss_open_drawers(refresh=True, keep_fudai=True):
                return
            # 首轮稍短：进房/重进后图标常 10–20 秒才出来；之后再等一轮才触发重进
            wait_sec = 20 if stats['wait_times'] == 0 else 35
            print(f"直播间暂无福袋，等待{wait_sec}S")
            stats['wait_times'] += 1
            self._idle_in_room(wait_sec)
            return

        if handle_fudai_content(x, stats, fudai_content_text):
            return

        # 处理倒计时
        countdown_result = handle_countdown(x, stats, time_text)
        if countdown_result is None:
            return

        lastsecond, future_timestamp = countdown_result

        # 检查倒计时时间
        if handle_countdown_check(x, stats, lastsecond, needswitch, wait_minutes):
            return

        # 参与抽奖
        if not self.attend_choujiang():
            handle_failed_participation(stats)
            return

        # 等待开奖，并关掉参与成功后弹出的会员中心；直播中途结束则立刻换房
        prize_text = getattr(self, "_fudai_content_text", "") or fudai_content_text
        try:
            self._announce_draw(prize_text, future_timestamp)
            still_in_room = self.wait_for_draw(lastsecond + 5)
        finally:
            self._clear_draw()
        if not still_in_room:
            handle_closed_live_room(stats)
            return

        # 处理开奖结果和后续操作
        if handle_after_draw(x, stats, needswitch):
            return
        if handle_closed_live_room(stats):
            return
        handle_live_room_list(stats)




