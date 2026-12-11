"""福袋抽奖。当前逻辑版本 V4.7。

不要直接运行本文件。入口是项目根目录的 main.py。
"""
import random
import re
import time
from PIL import Image

from douyin_guaji.device import DeviceController
from douyin_guaji.paths import PIC_DIR, PIC_SAVE_DIR, SCREENSHOT_PATH, setup_run_log

_SEARCH_HISTORY_SKIP = {
    "历史记录", "展开", "常搜", "猜你想搜", "换一换", "搜索", "抖音热榜",
    "团购榜", "品牌榜", "语音搜索", "综合", "店铺", "直播", "商品", "视频",
}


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


def pending_follow_names(names, skipped):
    """还没在本轮排除掉的关注直播间，保持原来的顺序。"""
    pending = []
    for name in names:
        if any(names_match(name, item) for item in skipped):
            continue
        pending.append(name)
    return pending


class FudaiLottery:
    """福袋抽奖：看直播间、参与福袋、等开奖、领奖。"""

    def __init__(self):
        setup_run_log()
        self.device_id = 'xxxxxxxx'
        self.y_pianyi = 0  # 应用于不同型号手机，图标相对屏幕的高度位置有偏差
        self.resolution_ratio_x = 1080
        self.resolution_ratio_y = 2400
        self.last_find_fudai_time = 0.0
        self.last_refresh_zhibo_list_time = 0.0
        self.operation = DeviceController()
        self._reload_prize_filters()
        self.device_offsets = self.operation.load_config("device_offsets") or {}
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

    def _reload_prize_filters(self):
        """刷新刷视频评论。福袋本身不再按关键词筛选。"""
        comments = self.operation.load_config("video_comment") or []
        self.video_comments = self._clean_keywords(comments)

    def followed_room_names(self):
        """设置里的关注直播间，按添加顺序。"""
        raw = self.operation.load_config("followed_lives") or []
        if not isinstance(raw, list):
            return []
        return self._clean_keywords(raw)

    def _matched_follow_name(self, text):
        for name in self.followed_room_names():
            if names_match(name, text):
                return name
        return None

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
            return matched
        cleaned = re.sub(r"\s+", "", text or "")
        return cleaned or None

    def reenter_current_live(self, stats, reason=""):
        """退出再进当前直播间，用来刷新迟迟不出现的福袋图标。"""
        name = self._resolve_current_room_name()
        if not name:
            print("无法确认当前直播间名字，跳过重进")
            return False
        if reason:
            print(reason)
        print(f"退出并重新进入直播间：{name}")
        self.leave_live_room()
        if not self.enter_named_live(name):
            print(f"重进 {name} 失败")
            return False
        self._current_watch_name = name
        self._search_room_active = False
        stats["reenter_times"] = stats.get("reenter_times", 0) + 1
        # 重进后图标常要十几秒才出来，先等一会再扫
        self._reset_room_wait(stats, reset_reenter=False)
        print("重进成功，等待福袋图标刷新")
        self.operation.delay(18)
        return True


    def deal_robot_pic_change_color(self):
        """处理人机验证的图片，转为黑白图"""
        self.cut_pic(143, 884, 936, 1380, 'save', 'robot_verification')
        pic = PIC_SAVE_DIR / 'robot_verification.png'
        img = Image.open(pic)
        img = img.convert('RGB')
        width, height = img.size
        for x in range(5, width - 40):
            for y in range(20, height - 30):
                current_color = img.getpixel((x, y))
                if current_color[0] > 240 and current_color[1] > 240 and current_color[2] > 240:
                    img.putpixel((x, y), (255, 255, 255))  # 白色
                elif current_color[0] < 35 and current_color[1] < 20 and current_color[2] < 20:
                    img.putpixel((x, y), (0, 0, 0))  # 白色
                else:
                    img.putpixel((x, y), (128, 128, 128))  # 黑色
        save_pic = PIC_SAVE_DIR / 'robot_verification_new.png'
        img.save(save_pic)

    def check_robot_pic_distance(self):
        """处理人机验证的图片"""
        self.cut_pic(143, 884, 936, 1380, '', 'robot_verification')
        pic = PIC_DIR / 'robot_verification.png'
        img = Image.open(pic)
        img = img.convert('RGB')
        width, height = img.size
        printed_first_result = False  # 用于记录第一个结果是否已经输出过
        printed_second_result = False  # 用于记录第二个结果是否已经输出过
        for y in range(20, height - 30):
            for x in range(5, width - 40):
                current_color = img.getpixel((x, y))
                if current_color[0] > 240 and current_color[1] > 240 and current_color[2] > 240:
                    if not printed_first_result:  # 确保只输出一次第一个结果
                        print(x, y)
                        printed_first_result = True
                    break
            if printed_first_result:  # 如果已经输出过第一个结果，则退出外层循环
                break
        for x1 in range(x, width - 40):
            current_color = img.getpixel((x1, y))
            if current_color[0] < 50 and current_color[1] < 55 and current_color[2] < 85 and current_color[0] + \
                    current_color[1] + current_color[2] < 150:
                if not printed_second_result:  # 确保只输出一次第二个结果
                    print(x1, y)
                    printed_second_result = True
                print("需要滑动的距离为{}".format(x1 - x))
                return x1 - x

    def deal_robot_pic(self):
        """处理人机验证的图片"""
        self.cut_pic(143, 884, 936, 1380, 'save', 'robot_verification')
        pic = PIC_SAVE_DIR / 'robot_verification.png'
        img = Image.open(pic)
        img = img.convert('RGB')
        width, height = img.size
        threshold = 90  # 阈值，用于判断颜色偏差是否较大
        for x in range(5, width - 40):
            for y in range(20, height - 30):
                # 获取当前像素点的颜色
                if x > 5 and y > 20 and x < width - 40 and y < height - 30:  # 跳过图片边沿的像素点
                    # 获取当前像素点的颜色
                    current_color = img.getpixel((x, y))
                    # if len(current_color) != 3:
                    #     raise ValueError(f"Invalid color format at ({x}, {y}): {current_color}")
                    #     # 获取周围像素点的颜色
                    num_deviant_neighbors = 0
                    for dx in range(-1, 2):
                        for dy in range(-1, 2):
                            if 0 <= x + dx < width and 0 <= y + dy < height:  # 确保不超出图像边界
                                neighbor_color = img.getpixel((x + dx, y + dy))
                                if isinstance(neighbor_color, tuple) and len(neighbor_color) == 3:  # 检查颜色格式
                                    neighbor_color = tuple(
                                        min(max(int(c), 0), 255) for c in neighbor_color)  # 确保颜色值在0到255之间
                                    channel_diffs = [abs(a - b) for a, b in zip(current_color, neighbor_color)]
                                    # 如果每个通道的偏差都大于30，则将邻居像素点计数为偏差点
                                    if all(diff > 70 for diff in channel_diffs):
                                        num_deviant_neighbors += 1
                                    # color_diff = sum(abs(a - b) for a, b in zip(current_color, neighbor_color))
                                    # if color_diff > threshold:
                                    #     num_deviant_neighbors += 1
                    # 如果偏差大于阈值的邻居数量大于4，则认为是偏差点
                    if num_deviant_neighbors > 3:
                        img.putpixel((x, y), (255, 255, 255))  # 白色
                    else:
                        img.putpixel((x, y), (0, 0, 0))  # 黑色
        save_pic = PIC_SAVE_DIR / 'robot_verification_new.png'
        img.save(save_pic)

    def _dark_row_ratio(self, pix, y, x0, x1):
        """一行里深紫底色所占比例。福袋详情是整宽色块，直播画面很少整行都是这种颜色"""
        dark = 0
        total = 0
        for x in range(x0, x1, 8):
            total += 1
            r, g, b, _ = pix[x, y]
            if r < 100 and g < 110 and b > 70 and b > r + 10:
                dark += 1
        if not total:
            return 0
        return dark / total

    def _find_dark_sheet_top(self, pix, width, height):
        """超级福袋详情是一块深紫色底，从画面中上部找它的顶边，返回参考坐标"""
        y_start = int(height * 0.38)
        y_end = int(height * 0.72)
        x0 = int(width * 0.12)
        x1 = int(width * 0.88)
        need = 20
        y = y_start
        while y < y_end:
            if self._dark_row_ratio(pix, y, x0, x1) < 0.72:
                y += 1
                continue
            above = y - 8
            # 搜索起点之上已经是同一块深色时，这是画面里的色块，不是详情顶边
            if above >= 0 and self._dark_row_ratio(pix, above, x0, x1) >= 0.72:
                y += 1
                continue
            if y + need < height and all(
                self._dark_row_ratio(pix, y + offset, x0, x1) >= 0.72 for offset in range(need)
            ):
                return y * 2400 // self.resolution_ratio_y
            y += 1
        return None

    def fudai_sheet_is_open(self):
        """整宽深紫的福袋详情。商品页上的粉色「去抢购」不是福袋。"""
        try:
            with Image.open(SCREENSHOT_PATH) as source:
                img = source.convert('RGBA')
                pix = img.load()
                width, height = img.size
                return self._find_dark_sheet_top(pix, width, height) is not None
        except OSError:
            return False

    def find_fudai_detail_top_y(self, allow_dark=True):
        """找到福袋详情顶部y轴的值"""
        y_range = (1700, 800)
        x = 30
        img = None
        img_rgba = None
        try:
            img = Image.open(SCREENSHOT_PATH)
            img_rgba = img.convert('RGBA')
            pix = img_rgba.load()
            width, height = img_rgba.size
            if allow_dark:
                sheet_top = self._find_dark_sheet_top(pix, width, height)
                if sheet_top:
                    print(f"找到最终福袋详情顶部纵坐标：{sheet_top}")
                    return sheet_top
            # 参考分辨率坐标到实际像素坐标的换算
            x_pix = x * self.resolution_ratio_x // 1080
            start_y, end_y = y_range
            step = -5 if start_y > end_y else 5
            # 初始化第一个像素作为参考
            y_prev = start_y
            y_prev_pix = y_prev * self.resolution_ratio_y // 2400
            r_prev, g_prev, b_prev, _ = pix[x_pix, y_prev_pix]
            last_match_y = y_prev
            # 从起始y向终止y遍历（不包含终止边界超出）
            y = y_prev + step
            while (step < 0 and y >= end_y) or (step > 0 and y <= end_y):
                y_pix = y * self.resolution_ratio_y // 2400
                r, g, b, _ = pix[x_pix, y_pix]

                if abs(r - r_prev) <= 5 and abs(g - g_prev) <= 5 and abs(b - b_prev) <= 5:
                    last_match_y = y
                    # 更新上一像素作为新的比较基准
                    r_prev, g_prev, b_prev = r, g, b
                    y_prev = y
                else:
                    # 第一次出现不符合条件，返回最后一个符合条件的y
                    # print(f"找到福袋详情顶部纵坐标：{last_match_y}")
                    # 二次验证last_match_y是否有效
                    while last_match_y <= start_y:
                        y_verify_pix = last_match_y * self.resolution_ratio_y // 2400
                        x_verify_pix = 90 * self.resolution_ratio_x // 1080
                        try:
                            # 重新获取当前last_match_y位置的像素RGB值
                            r_current, g_current, b_current, _ = pix[x_pix, y_verify_pix]
                            # 重新获取(90, last_match_y)位置的像素RGB值
                            r_verify, g_verify, b_verify, _ = pix[x_verify_pix, y_verify_pix]
                            if (abs(r_verify - r_current) <= 2 and 
                                abs(g_verify - g_current) <= 2 and 
                                abs(b_verify - b_current) <= 2):
                                print(f"找到最终福袋详情顶部纵坐标：{last_match_y}")
                                return last_match_y
                        except IndexError:
                            # 如果坐标超出图像范围，跳出循环
                            break
                        last_match_y += 5
                        # print(f"验证失败，调整last_match_y到：{last_match_y}")
                    return last_match_y
                y += step
            print(f"扫描完成，最终福袋详情顶部纵坐标：{last_match_y}")
            return last_match_y
        except Exception as e:
            print(e)
            return None
        finally:
            if img_rgba is not None:
                img_rgba.close()
            if img is not None:
                img.close()

    def find_y_offset(self):
        """查找设备对应的偏移值"""
        if self.device_id in self.device_offsets:
            print("已记录过该设备偏移值为{}".format(self.device_offsets[self.device_id]))
            return self.device_offsets[self.device_id]
        print("开始自动寻找合适的y轴偏移值...")
        test_offsets = range(0, 51, 2)  # 从0到50，步长为2
        self.operation.get_screenshot(self.device_id)
        matched_offsets = []  # 存储所有匹配的偏移值
        consecutive_failures = 0  # 连续失败次数
        found_first_match = False  # 是否找到第一个匹配值
        
        for offset in test_offsets:
            for test_offset in [offset, -offset]:  # 测试正负两个值
                self.cut_pic(70, 2166+test_offset, 240, 2208+test_offset, '', 'say_something')
                matched = False
                for loop in range(2):
                    for i in [0, 2]:
                        say_something = self.operation.analyse_pic_word('say_something', i)
                        if "说点" in say_something:  # 说点什么
                            matched = True
                            if test_offset == 0:
                                print("偏移值为0")
                                return 0
                            matched_offsets.append(test_offset)
                            consecutive_failures = 0  # 重置连续失败计数
                            if not found_first_match:
                                found_first_match = True
                            break
                    if matched:
                        break
                    self.operation.delay(0.1)
                
                if not matched:
                    if found_first_match:  # 只有在找到第一个匹配值后才开始计数连续失败
                        consecutive_failures += 1
                        if consecutive_failures >= 6:  # 如果连续6次都不匹配,正负各3个值
                            if matched_offsets:  # 如果有匹配的值
                                avg_offset = round(sum(matched_offsets) / len(matched_offsets))
                                print(f"找到多个可能的偏移值，取平均值：{avg_offset}")
                                return int(avg_offset)
                            else:
                                print("界面未在直播间或未找到合适的偏移值,请联系叼哥处理")
                                return 0
                            
        # 如果遍历完所有值
        if matched_offsets:
            avg_offset = round(sum(matched_offsets) / len(matched_offsets))
            print(f"找到多个可能的偏移值，取平均值：{avg_offset}")
            return int(avg_offset)
        else:
            print("界面未在直播间或未找到合适的偏移值,请联系叼哥处理")
            return 0

    def _is_fudai_purple_pixel(self, pixel):
        """旧版紫色福袋。红底横幅和橙色券的蓝色都偏低，对不上。"""
        red, green, blue = pixel[:3]
        if blue < 175 or red < 165:
            return False
        if blue < green + 40:
            return False
        if blue + 45 < red:
            return False
        if green > red + 18:
            return False
        return True

    def _is_fudai_red_pixel(self, pixel):
        """新版红色福袋（白圈「福」字）。绿色阈值卡在 80，旁边橙色券几乎为 0。"""
        red, green, blue = pixel[:3]
        if red < 210:
            return False
        if green >= 80 or blue >= 100:
            return False
        if red < green + 90:
            return False
        if red < blue + 90:
            return False
        return True

    def _is_fudai_icon_pixel(self, pixel):
        """新旧两版福袋都算命中。"""
        return self._is_fudai_purple_pixel(pixel) or self._is_fudai_red_pixel(pixel)

    def _is_fudai_white_mark(self, pixel):
        """新版福袋的白飘带、白圈「福」字。"""
        red, green, blue = pixel[:3]
        return (
            red > 220 and green > 210 and blue > 200
            and abs(red - green) < 25 and abs(green - blue) < 30
        )

    def _fudai_icon_cluster(self, pix, width, height, x_pos, y_pos, pixel_test=None):
        """匹配点周围要有成片福袋色，直播画面里的零星像素不算"""
        pixel_test = pixel_test or self._is_fudai_icon_pixel
        count = 0
        y0 = max(0, y_pos - 45)
        y1 = min(height, y_pos + 46)
        x0 = max(0, x_pos - 20)
        x1 = min(width, x_pos + 56)
        for y in range(y0, y1):
            for x in range(x0, x1):
                if pixel_test(pix[x, y]):
                    count += 1
        return count

    def _is_fudai_gold_mark(self, pixel):
        """旧版紫福袋上的黄色「福」字。"""
        red, green, blue = pixel[:3]
        return red > 190 and green > 140 and blue < 160 and red > blue + 40 and green > blue

    def _count_marked_pixels(self, pix, width, height, minx, miny, maxx, maxy, pixel_test):
        count = 0
        x0 = max(0, minx)
        x1 = min(width, maxx + 1)
        y0 = max(0, miny)
        y1 = min(height, maxy + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                if pixel_test(pix[x, y]):
                    count += 1
        return count

    def _fudai_white_mark_count(self, pix, width, height, minx, miny, maxx, maxy):
        """统计福袋外接框里的白色标记像素，用来确认福袋图标"""
        return self._count_marked_pixels(
            pix, width, height, minx, miny, maxx, maxy, self._is_fudai_white_mark)

    def _fudai_gold_mark_count(self, pix, width, height, minx, miny, maxx, maxy):
        """统计福袋外接框里的黄色「福」字像素"""
        return self._count_marked_pixels(
            pix, width, height, minx, miny, maxx, maxy, self._is_fudai_gold_mark)

    def _fudai_component(self, pix, width, height, x_pos, y_pos, gap, pixel_test=None, consumed=None):
        """从命中点扩出整颗福袋。飘带会把口袋拆成两块，gap 用来跨过这条缝。
        太大是舞台色块，返回 'too_big'；太小返回 None。
        新版红福袋还会校验框内白圈/白飘带。
        consumed 记下已经扩过的颜色点，避免同一块红底被重复扩散。
        """
        pixel_test = pixel_test or self._is_fudai_icon_pixel
        limit = 110
        seen = set()
        start = (x_pos, y_pos)
        stack = [start]
        queued = {start}
        minx = maxx = x_pos
        miny = maxy = y_pos
        count = 0
        red_hits = 0
        while stack:
            x, y = stack.pop()
            if (x, y) in seen:
                continue
            if x < x_pos - limit or x > x_pos + limit or y < y_pos - limit or y > y_pos + limit:
                continue
            if x < 0 or y < 0 or x >= width or y >= height:
                continue
            seen.add((x, y))
            pixel = pix[x, y]
            if not pixel_test(pixel):
                continue
            if consumed is not None:
                consumed.add((x, y))
            count += 1
            if self._is_fudai_red_pixel(pixel):
                red_hits += 1
            if x < minx:
                minx = x
            if x > maxx:
                maxx = x
            if y < miny:
                miny = y
            if y > maxy:
                maxy = y
            for dy in range(-gap, gap + 1):
                ny = y + dy
                for dx in range(-gap, gap + 1):
                    if not dx and not dy:
                        continue
                    nxt = (x + dx, ny)
                    if nxt in queued:
                        continue
                    queued.add(nxt)
                    stack.append(nxt)
        box_w = maxx - minx
        box_h = maxy - miny
        if box_w > 150 or box_h > 140 or count > 4000:
            return 'too_big'
        if count < 80 or box_w < 36 or box_h < 28:
            return None
        white = self._fudai_white_mark_count(pix, width, height, minx, miny, maxx, maxy)
        # 红福袋要有白圈「福」或白飘带。
        if red_hits >= max(40, count // 3):
            if white < 25:
                return None
        else:
            # 紫福袋是接近方形的小口袋，中间有黄色「福」字。
            # 左侧商品横幅又宽又扁，白字很多，鱼竿图里的金字也不是福袋。
            if box_w < 46 or box_h < 46 or box_w > 100 or box_h > 110:
                return None
            if box_w > box_h * 1.45 or box_h > box_w * 1.55:
                return None
            # 粉色福袋中间是蝴蝶结，紫色占比大约三成。横幅底只有两成不到。
            if count < box_w * box_h * 0.27:
                return None
            if self._fudai_gold_mark_count(pix, width, height, minx, miny, maxx, maxy) < 25:
                return None
        return (minx + maxx) // 2, (miny + maxy) // 2

    def _fudai_icon_center(self, pix, width, height, x_pos, y_pos, pixel_test=None, consumed=None):
        """福袋高光经常落在口袋右侧。取整颗图标的中心，避免再往右偏。"""
        for gap in (5, 8):
            center = self._fudai_component(
                pix, width, height, x_pos, y_pos, gap,
                pixel_test=pixel_test, consumed=consumed)
            if center == 'too_big':
                return None
            if center:
                return center
        return None

    def _click_fudai_icon(self, x, dx=0, dy=0):
        """点福袋图标中心。dx、dy 是相对中心的设计分辨率偏移。"""
        point = getattr(self, '_fudai_point', None)
        if point:
            self.click(point[0] + dx, point[1] + dy)
            return
        self.click(x + dx, 430 + self.y_pianyi + dy)

    def check_have_fudai(self):
        """判定直播页面福袋的小图标是否存在
        Returns:
            int or False: 如果找到福袋，返回x坐标；否则返回False
        """
        max_loops = 5  # 最大循环次数
        check_interval = 1.5  # 检查间隔时间
        for loop in range(max_loops):
            self.operation.delay(check_interval)
            print(f"第{loop+1}次判定直播间是否存在福袋，共计会判定{max_loops}次")
            self.operation.get_screenshot(self.device_id)
            if loop == 0:
                if self.dismiss_open_member_drawer(refresh=False):
                    self.operation.get_screenshot(self.device_id)
                if self.dismiss_exhibition_hall(refresh=False):
                    self.operation.get_screenshot(self.device_id)
            pic = None
            pic_new = None
            try:
                pic = Image.open(SCREENSHOT_PATH)
                pic_new = pic.convert('RGBA')
                pix = pic_new.load()
                # 直播间福袋可能偏下/偏宽；新版是红袋白圈「福」，旧版是紫袋。
                # 只扫 y=403、x=33~51 时会扫到图标上方和左缘以外，从而漏检。
                y_shifts = [0]
                if self.y_pianyi:
                    y_shifts.extend([self.y_pianyi, -self.y_pianyi])
                width, height = pic_new.size
                print("正在扫描福袋图标")
                style_tests = (
                    ('红福袋', self._is_fudai_red_pixel),
                    ('紫福袋', self._is_fudai_purple_pixel),
                )
                consumed = set()
                for base in [0, 126, 126 * 2, 126 * 3]:
                    for y_shift in y_shifts:
                        for dy in range(-80, 141, 2):
                            y_pos = (403 + y_shift + dy) * self.resolution_ratio_y // 2400
                            if y_pos < 0 or y_pos >= height:
                                continue
                            for x in range(20 + base, 110 + base):
                                x_pos = x * self.resolution_ratio_x // 1080
                                if x_pos < 0 or x_pos >= width:
                                    continue
                                if (x_pos, y_pos) in consumed:
                                    continue
                                pixel_color = pix[x_pos, y_pos]
                                for style_name, pixel_test in style_tests:
                                    if not pixel_test(pixel_color):
                                        continue
                                    if self._fudai_icon_cluster(
                                            pix, width, height, x_pos, y_pos,
                                            pixel_test=pixel_test) < 40:
                                        continue
                                    center = self._fudai_icon_center(
                                        pix, width, height, x_pos, y_pos,
                                        pixel_test=pixel_test, consumed=consumed)
                                    if not center:
                                        continue
                                    pixel_cx, pixel_cy = center
                                    design_x = pixel_cx * 1080 // self.resolution_ratio_x
                                    design_y = pixel_cy * 2400 // self.resolution_ratio_y
                                    self._fudai_point = (design_x, design_y)
                                    self.last_find_fudai_time = time.time()
                                    if dy == 0 and y_shift != 0 and y_shift != self.y_pianyi:
                                        self.y_pianyi = y_shift
                                        print(f"重新调整偏移值到{y_shift}")
                                    print(f"找到{style_name}，点击坐标：{design_x},{design_y}")
                                    if self.device_id not in self.device_offsets:
                                        self.device_offsets[self.device_id] = self.y_pianyi
                                        self.operation.update_config_with_offsets(
                                            {self.device_id: self.y_pianyi})
                                    return design_x
            except Exception as e:
                print(e)
                # 处理特殊情况
            finally:
                if pic_new is not None:
                    pic_new.close()
                if pic is not None:
                    pic.close()
            if loop < 1 and self.check_zhibo_is_closed():
                print("第1次判定，检测到直播间已关闭")
                return False
            elif loop >= 4:
                self.deal_robot_analyse()
                return False
        print(f"本轮未判定到存在福袋")
        return False

    def browse_videos(self):
        """在视频推荐首页刷视频，随机点赞留评"""
        for i in range(10):
            if not self.check_in_homepage():
                self.operation.click_back(self.device_id)
                self.operation.delay(2)
                self.swipe(760, 1600, 760, 800, 200)
                print("上划切换视频")
                self.operation.delay(2)
                self.operation.get_screenshot(self.device_id)
                continue
            if random.random() < 1 / 2:
                self.click(990, 1180)  # 点击红心
                print("点击红心")
                self.operation.delay(1)
            if random.random() < 1 / 2:
                self.click(990, 1380)  # 点击评论
                print("点击留评")
                self.operation.delay(2)
                self.operation.get_screenshot(self.device_id)
                if self.check_have_comment():
                    self.click(320, 2180)
                    self.operation.delay(2)
                    if not self.video_comments:
                        print("未配置刷视频评论，跳过输入")
                        self.operation.click_back(self.device_id)
                        self.operation.delay(1)
                    else:
                        comment = random.choice(self.video_comments)
                        print(f"输入评论内容：{comment}")
                        self.operation.input_text(self.device_id, comment)
                        self.operation.click_back(self.device_id)
                        self.operation.delay(2)
                        self.operation.get_screenshot(self.device_id)
                        if self.check_can_send_comment():
                            self.click(940, 2180)
                            print("点击发送评论")
                            self.operation.delay(2)
                            self.operation.click_back(self.device_id)
                            self.operation.delay(2)
            self.swipe(760, 1600, 760, 800, 200)
            print("上划切换视频")
            self.operation.random_delay(10, 30)

    def check_in_homepage(self):
        """判断是否在首页默认推荐页面"""
        self.cut_pic(50, 2150, 170, 2220, '', 'home_page')
        home_page = self.operation.analyse_pic_word('home_page')
        if "首页" in home_page:
            print("当前页面已在首页")
            return True
        return False

    def check_have_comment(self):
        """判断是否有留评页面"""
        self.cut_pic(66, 2150, 620, 2220, '', 'input_comment')
        input_comment = self.operation.analyse_pic_word('input_comment')
        if "恶言" in input_comment:
            print("当前可以添加评论")
            return True
        return False

    def check_can_send_comment(self):
        """判断是否有可以发送评论"""
        self.cut_pic(880, 2130, 1050, 2240, '', 'send_comment')
        send_comment = self.operation.analyse_pic_word('send_comment')
        if "发送" in send_comment:
            print("当前可以发送评论")
            return True
        return False

    def switch_to_focus_center(self):
        """初始化页面切换到直播间列表"""
        self.operation.get_screenshot(self.device_id)
        self.cut_pic(910, 2150, 1030, 2250, '', 'personal_center')
        personal_center = self.operation.analyse_pic_word('personal_center')
        if "我" in personal_center:
            self.click(970, 2200)
            print("切换页面到我的")
            self.operation.delay(2)
            self.operation.get_screenshot(self.device_id)
        self.cut_pic(380, 690, 490, 810, '', 'personal_center')
        personal_center = self.operation.analyse_pic_word('personal_center')
        if "关注" in personal_center:
            self.click(435, 750)
            print("打开关注列表")
            self.operation.delay(2)
            return True
        return False

    def deal_sign_in_gold_coins(self):
        """处理打开首页的签到领金币弹窗"""
        self.operation.get_screenshot(self.device_id)
        self.cut_pic(265, 1615, 780, 1720, '', 'sign_in')
        sign_in = self.operation.analyse_pic_word('sign_in')
        if "签到" in sign_in:
            self.click(970, 2200)
            print("点击签到领取金币")
            self.operation.delay(3)
            self.click(970, 2200)
            print("点击继续看视频")
            self.operation.delay(2)

    def cut_pic(self, x_top=1, y_top=1, x_bottom=2, y_bottom=2, target='', cut_pic_name=''):
        """裁剪图片方法"""
        self.operation.cut_pic(
            (x_top * self.resolution_ratio_x // 1080, y_top * self.resolution_ratio_y // 2400),
            (x_bottom * self.resolution_ratio_x // 1080, y_bottom * self.resolution_ratio_y // 2400),
            target,
            cut_pic_name)

    def check_have_robot_analyse(self):
        """检查是否存在人机校验"""
        self.cut_pic(130, 790, 680, 870, '', 'zhibo_yanzheng')
        result = self.operation.analyse_pic_word('zhibo_yanzheng', 1)
        if "验证" in result:
            print("存在滑动图片人机校验，需要等待完成验证.")
            return 1
        elif "形状相同" in result:
            print("存在点击图片人机校验，需要等待完成验证.")
            return 2
        self.cut_pic(340, 1415, 700, 1518, '', 'zhibo_yanzheng')
        result = self.operation.analyse_pic_word('zhibo_yanzheng')
        if "开始检测" in result:
            print("存在人脸识别人机校验，需要等待完成验证.")
            return 3
        return False

    def deal_swipe_robot_analyse(self, distance=400):
        """处理滑动图片的人机验证"""
        if distance:
            targetx = (222 + distance) * self.resolution_ratio_x // 1080
        else:
            targetx = 622 * self.resolution_ratio_x // 1080
        self.swipe(222, 1444, targetx, 1444, 300)
        print("滑轨滑动{}距离解锁人机验证".format(distance))
        self.operation.delay(1)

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
            self.operation.delay(10)
            self.operation.get_screenshot(self.device_id)
            
        def handle_click_verification():
            """处理点击图片验证"""
            print("无法处理图片验证的人机，点击关闭退出验证，等待30分钟")
            self.click(910, 800)  # 点击关闭
            self.operation.delay(wait_time)
            
        def handle_face_verification():
            """处理人脸识别验证"""
            print("无法处理人脸识别验证的人机，点击返回退出验证，等待30分钟")
            self.operation.click_back(self.device_id)
            self.operation.delay(2)
            self.operation.click_back(self.device_id)
            self.operation.delay(wait_time)
            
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
        self.operation.delay(wait_time)
        return False

    def swipe(self, left_up_x=0, left_up_y=0, right_down_x=1080, right_down_y=1500, steps=200):
        """调整比例后划动屏幕"""
        left_up_x = left_up_x * self.resolution_ratio_x // 1080
        right_down_x = right_down_x * self.resolution_ratio_x // 1080
        left_up_y = left_up_y * self.resolution_ratio_y // 2400
        right_down_y = right_down_y * self.resolution_ratio_y // 2400
        self.operation.swipe(self.device_id, left_up_x, left_up_y, right_down_x, right_down_y, steps)

    def _sheet_top_design(self):
        """当前截图里挡住上滑的半屏顶边，返回设计分辨率下的纵坐标。没有则返回 None。"""
        top = self._white_sheet_top()
        if top is not None and top >= self.resolution_ratio_y * 0.28:
            return top * 2400 // max(self.resolution_ratio_y, 1)
        try:
            with Image.open(SCREENSHOT_PATH) as source:
                img = source.convert('RGBA')
                pix = img.load()
                width, height = img.size
                return self._find_dark_sheet_top(pix, width, height)
        except OSError:
            return None

    def _dismiss_sheets_blocking_swipe(self):
        """福袋详情这类半屏会把上滑吃掉。点弹层上方的直播画面，把它收起。"""
        self.operation.get_screenshot(self.device_id)
        design_top = self._sheet_top_design()
        if not design_top:
            return False
        print("关闭半屏弹层后再上滑")
        self.click(540, max(180, design_top - 160))
        self.operation.delay(1)
        return True

    def _fling_next_live_room(self):
        """从画面正中滑过半屏。右侧商品卡和左侧评论都会抢走手势。"""
        self.swipe(540, 1760, 540, 480, 380)

    def switch_live_room(self, reason):
        """上滑切换到下一个直播间。弹层还在时先关掉，没滑走就再试一次。"""
        self._dismiss_sheets_blocking_swipe()
        self._fling_next_live_room()
        self.operation.delay(1)
        self.operation.get_screenshot(self.device_id)
        if self._sheet_top_design():
            print("上滑被弹层挡住，关闭后重试")
            self._dismiss_sheets_blocking_swipe()
            self._fling_next_live_room()
            self.operation.delay(1)
        print(reason)

    def click(self, x=500, y=500):
        """调整比例后点击坐标位置"""
        x = x * self.resolution_ratio_x // 1080
        y = y * self.resolution_ratio_y // 2400
        self.operation.click(self.device_id, x, y)

    def reflash_zhibo(self):
        """在关注列表，下拉刷新直播间"""
        current_time = time.time()
        wait_time = current_time - self.last_refresh_zhibo_list_time
        wait_time = round(wait_time, 1)
        if wait_time > 600:
            print("下划刷新直播间列表")
            self.swipe(760, 700, 760, 1500)
            self.last_refresh_zhibo_list_time = time.time()
            self.operation.delay(5)
            return True
        print("10分钟内已刷新过直播间列表，不再刷新")
        return False

    def check_in_follow_list(self):
        """判断是否界面在我的关注的列表页"""
        self.cut_pic(244, 125, 875, 220, '', 'zhibo_follow_list')
        zhibo_list_title = self.operation.analyse_pic_word('zhibo_follow_list')
        if "关注" in zhibo_list_title and "粉丝" in zhibo_list_title:
            print("当前界面在用户关注列表")
            return True
        return False

    def check_in_zhibo_list(self):
        """检查是否当前在关注的直播列表"""
        self.cut_pic(400, 125, 675, 230, '', 'zhibo_list_title')
        zhibo_list_title = self.operation.analyse_pic_word('zhibo_list_title')
        if "正在直播" in zhibo_list_title:
            print("当前界面已经在关注的直播间列表")
            return True
        self.cut_pic(80, 290, 270, 380, '', 'zhibo_list_title')
        zhibo_list_title = self.operation.analyse_pic_word('zhibo_list_title')
        if "直播中" in zhibo_list_title:
            print("当前界面已经在关注的直播间列表")
            return True
        return False

    def check_zhibo_is_closed(self):
        """检查当前直播间是否关闭（与 live_room_ended 同一套判定）"""
        if self.live_room_ended(refresh=False):
            return True
        print("当前直播间未判定到关闭")
        return False

    def check_zhibo_is_closed_guess_whatyoulike(self):
        """检查当前直播间是否关闭-判断猜你喜欢的位置"""
        return self.live_room_ended(refresh=False)

    def live_room_ended(self, refresh=True):
        """直播已结束页：标题「直播已结束/已结束」或底部「猜你喜欢」。不在结束页时不刷屏。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        # 新版结束页标题偏上居中；多裁一点并补一次二值化，避免白字漏检
        self.cut_pic(200, 60, 880, 380, '', 'zhibo_status')
        for mode in (0, 1):
            title = self.operation.analyse_pic_word('zhibo_status', mode) or ''
            if "已结束" in title or "直播结束" in title:
                print("当前直播间已关闭")
                return True
        # 带店铺商品时「猜你喜欢」可能偏低，扩大搜索带
        self.cut_pic(300, 1450, 780, 2100, '', 'zhibo_status')
        for mode in (0, 1):
            title = self.operation.analyse_pic_word('zhibo_status', mode) or ''
            if "猜你喜欢" in title:
                print("当前直播间已关闭")
                return True
        return False

    def _has_say_something(self):
        """底部评论条。商品贴纸会挡住一小段，所以整条左下区域一起认。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        found = self.operation.find_matching_keywords(
            ["说点"],
            x0=0,
            y0=int(height * 0.82),
            x1=int(width * 0.55),
            y1=int(height * 0.96),
        )
        return "说点" in found

    def _has_live_danmaku(self):
        """直播间弹幕里常见的进出提示。搜索页没有这种固定文案。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        found = self.operation.find_matching_keywords(
            ["来了", "关注了", "点赞了", "送出了"],
            x0=0,
            y0=int(height * 0.42),
            x1=int(width * 0.7),
            y1=int(height * 0.86),
        )
        return bool(found)

    def _has_live_close_button(self):
        """直播间右上角的白色关闭叉。搜索页这个角落是空的。"""
        try:
            import numpy as np
            with Image.open(SCREENSHOT_PATH) as source:
                image = np.asarray(source.convert("RGB"))
        except (OSError, ImportError):
            return False
        height, width = image.shape[:2]
        red = image[:, :, 0].astype(np.int16)
        green = image[:, :, 1].astype(np.int16)
        blue = image[:, :, 2].astype(np.int16)
        white = (red > 210) & (green > 210) & (blue > 210)
        y0 = int(height * 0.06)
        y1 = int(height * 0.15)
        x0 = width - 78
        x1 = width - 6
        spot = white[y0:y1, x0:x1]
        count = int(spot.sum())
        if count < 60:
            return False
        ys, xs = np.where(spot)
        box_w = int(xs.max() - xs.min())
        box_h = int(ys.max() - ys.min())
        return 12 <= box_w <= 56 and 12 <= box_h <= 56

    def _has_viewer_count(self):
        """关闭按钮左边的在线人数，一般是 1 到 6 位数字。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        texts = self.operation.list_ocr_texts(
            int(width * 0.55),
            int(height * 0.05),
            width - 80,
            int(height * 0.16),
        )
        for text, _cx, _cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if re.fullmatch(r"\d{1,6}", compact):
                return True
        return False

    def is_in_live_room(self, refresh=True):
        """是否在直播间。结束页不算。

        底部「说点什么」会被商品条和贴纸挡住，认不出时改看弹幕，
        以及右上角关闭按钮旁边的在线人数。
        """
        if refresh:
            self.operation.get_screenshot(self.device_id)
        if self.live_room_ended(refresh=False):
            return False
        if self._has_say_something():
            return True
        if self._has_live_danmaku():
            return True
        if self._has_live_close_button() and self._has_viewer_count():
            return True
        return False

    def is_on_search_page(self, refresh=True):
        """搜索输入页：有「历史记录」或「猜你想搜」。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        found = self.operation.find_matching_keywords(
            ["历史记录", "猜你想搜"],
            x0=0,
            y0=self.resolution_ratio_y * 0.1,
            x1=self.resolution_ratio_x,
            y1=self.resolution_ratio_y * 0.55,
        )
        return bool(found)

    def is_on_search_result_page(self, refresh=True):
        """搜索结果页：有综合/直播页签，且没有完整历史列表。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        if self.is_on_search_page(refresh=False):
            return False
        tabs = self.operation.find_matching_keywords(
            ["综合", "直播", "商品", "视频", "店铺"],
            x0=0,
            y0=self.resolution_ratio_y * 0.1,
            x1=self.resolution_ratio_x,
            y1=self.resolution_ratio_y * 0.28,
        )
        return "综合" in tabs or ("直播" in tabs and "商品" in tabs)

    def _design_to_pixel(self, x, y):
        return (
            x * self.resolution_ratio_x // 1080,
            y * self.resolution_ratio_y // 2400,
        )

    def _pixel_region(self, x0, y0, x1, y1):
        """设计分辨率区域转实际像素。"""
        return (
            x0 * self.resolution_ratio_x // 1080,
            y0 * self.resolution_ratio_y // 2400,
            x1 * self.resolution_ratio_x // 1080,
            y1 * self.resolution_ratio_y // 2400,
        )

    def leave_ended_live_room(self):
        """从直播结束页退回，最多点几次返回。"""
        for _ in range(5):
            self.operation.get_screenshot(self.device_id)
            if not self.live_room_ended(refresh=False) and not self.is_in_live_room(refresh=False):
                return True
            self.operation.click_back(self.device_id)
            print("退出已结束的直播间")
            self.operation.delay(1.5)
        return False

    def open_search_from_anywhere(self):
        """打开带历史记录的搜索页。"""
        for attempt in range(8):
            self.operation.get_screenshot(self.device_id)
            if self.is_on_search_page(refresh=False):
                print("已在搜索历史页")
                return True
            if self.is_on_search_result_page(refresh=False):
                # 点顶部搜索框回到输入/历史
                self.click(300, 200)
                print("从搜索结果回到搜索框")
                self.operation.delay(1.5)
                continue
            if self.live_room_ended(refresh=False) or self.is_in_live_room(refresh=False):
                self.operation.click_back(self.device_id)
                self.operation.delay(1.5)
                continue
            if self.check_in_homepage():
                self.click(980, 160)
                print("首页点击搜索入口")
                self.operation.delay(2)
                continue
            # 其它页面：先回退，偶发直接点顶部搜索位
            if attempt >= 3:
                self.click(980, 160)
                print("尝试点击顶部搜索入口")
                self.operation.delay(2)
            else:
                self.operation.click_back(self.device_id)
                self.operation.delay(1.2)
        print("未能打开搜索页")
        return False

    def list_search_history(self, refresh=True):
        """识别搜索历史关键词，返回 [(词, 像素x, 像素y), ...]。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        x0, y0, x1, y1 = self._pixel_region(20, 280, 1060, 780)
        texts = self.operation.list_ocr_texts(x0, y0, x1, y1)
        history = []
        seen = set()
        in_history = False
        for text, cx, cy in texts:
            compact = re.sub(r'\s+', '', text or '')
            if not compact:
                continue
            if "历史记录" in compact:
                in_history = True
                continue
            if "猜你想搜" in compact:
                break
            if not in_history:
                continue
            if compact in _SEARCH_HISTORY_SKIP or len(compact) < 2:
                continue
            if compact in seen:
                continue
            seen.add(compact)
            history.append((compact, cx, cy))
        # 未扫到「历史记录」标题时，退化为整块区域去噪
        if not history:
            for text, cx, cy in texts:
                compact = re.sub(r'\s+', '', text or '')
                if not compact or compact in _SEARCH_HISTORY_SKIP or len(compact) < 2:
                    continue
                if compact in seen:
                    continue
                seen.add(compact)
                history.append((compact, cx, cy))
        print(f"搜索历史：{'、'.join(item[0] for item in history) or '无'}")
        return history

    def pick_unused_history(self, history, used):
        """取第一个本次未用过的历史词。"""
        for word, cx, cy in history:
            if word not in used:
                return word, cx, cy
        return None

    def tap_history_keyword(self, word, cx, cy):
        """点击搜索历史词，发起搜索。"""
        print(f"点击搜索历史：{word}")
        self.operation.click(self.device_id, cx, cy)
        self._used_search_history.add(word)
        self.operation.delay(2.5)
        return True

    def switch_search_to_live_tab(self, refresh=True):
        """搜索结果切到「直播」页签，在播房间更容易找到。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        found = self.operation.find_text_center(
            ["直播"],
            x0=0,
            y0=self.resolution_ratio_y * 0.08,
            x1=self.resolution_ratio_x,
            y1=self.resolution_ratio_y * 0.28,
            prefer="top",
        )
        if not found:
            return False
        _text, cx, cy = found
        self.operation.click(self.device_id, cx, cy)
        print("切换到直播页签")
        self.operation.delay(2.2)
        return True

    def _search_live_empty(self, refresh=False):
        """直播页签是否显示暂无在播。"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        found = self.operation.find_matching_keywords(
            ["暂无直播", "没有找到", "暂无内容", "暂无相关", "没有相关"],
            x0=0,
            y0=self.resolution_ratio_y * 0.28,
            x1=self.resolution_ratio_x,
            y1=self.resolution_ratio_y * 0.75,
        )
        return bool(found)

    def _find_pink_live_pills(self):
        """按颜色找粉色「直播中」胶囊。

        综合结果里它贴在头像上沿，大约 100×40，整页 OCR 经常认不出。
        返回 [(说明, 点击x, 点击y), ...]，靠上的在前。头像胶囊的点击点在胶囊下方的头像中心。
        """
        try:
            import numpy as np
            from scipy import ndimage
            with Image.open(SCREENSHOT_PATH) as source:
                image = np.asarray(source.convert("RGB"))
        except (OSError, ImportError):
            return []
        red = image[:, :, 0].astype(np.int16)
        green = image[:, :, 1].astype(np.int16)
        blue = image[:, :, 2].astype(np.int16)
        # 实测胶囊约 (240, 40, 130)，和头像粉框、红色封面分开
        mask = (red > 200) & (green < 110) & (blue > 70) & ((red - green) > 90)
        height, width = mask.shape
        y_min = int(height * 0.26)
        y_max = int(height * 0.92)
        mask[:y_min, :] = False
        mask[y_max:, :] = False
        labels, _count = ndimage.label(mask)
        pills = []
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            pill_h = ys.stop - ys.start
            pill_w = xs.stop - xs.start
            if not (70 <= pill_w <= 170 and 28 <= pill_h <= 72):
                continue
            area = int((labels[slices] == index).sum())
            if area < pill_w * pill_h * 0.5:
                continue
            cx = (xs.start + xs.stop) // 2
            cy = (ys.start + ys.stop) // 2
            # 头像上的胶囊更窄，贴在左上头像里；封面右上角的更宽
            if pill_w <= 130 and cx < width * 0.45:
                tap_x = cx
                tap_y = min(height - 8, ys.stop + pill_h // 2)
                label = "头像上的直播中"
            else:
                tap_x = cx
                tap_y = min(height - 8, cy + pill_h // 2)
                label = "封面上的直播中"
            pills.append((tap_y, label, tap_x, tap_y))
        pills.sort()
        return [(label, tap_x, tap_y) for _sort_y, label, tap_x, tap_y in pills]

    def _find_search_live_badge(self):
        """在搜索结果内容区找在播标记。优先粉色胶囊，OCR 作为补充。"""
        pills = self._find_pink_live_pills()
        if pills:
            return pills[0]
        x0 = 0
        y0 = int(self.resolution_ratio_y * 0.28)
        x1 = self.resolution_ratio_x
        y1 = int(self.resolution_ratio_y * 0.92)
        texts = self.operation.list_ocr_texts(x0, y0, x1, y1)
        if not texts:
            return None

        strong = []
        weak = []
        for text, cx, cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if not compact:
                continue
            # 只认角标本身。「直播间同价」「加入了直播间」里虽有「直播」，但不是在播标记。
            if compact in ("直播中", "正在直播") or compact.upper() == "LIVE":
                strong.append((text, cx, cy))
                continue
            if compact in ("直播", "Live", "live"):
                weak.append((text, cx, cy))

        candidates = strong or weak
        if not candidates:
            return None
        # 取最靠上的，优先点第一个在播卡片
        candidates.sort(key=lambda item: item[2])
        return candidates[0]

    def _tap_into_live(self, cx, cy, label):
        """点击疑似在播入口，确认是否进入直播间。"""
        print(f"点击{label}进入直播")
        self.operation.click(self.device_id, cx, cy)
        self.operation.delay(3)
        self.operation.get_screenshot(self.device_id)
        if self.is_in_live_room(refresh=False):
            print("已进入直播间")
            self._search_round_failures = 0
            return True
        # 角标偏小，改点左侧封面/头像再试
        self.operation.click(self.device_id, max(40, cx - 120), cy + 40)
        self.operation.delay(3)
        if self.is_in_live_room(refresh=True):
            print("已进入直播间")
            self._search_round_failures = 0
            return True
        return False

    def enter_live_from_search_results(self, refresh=True, allow_first_card=True):
        """在搜索结果里找在播房间并进入。先切直播页签，再多次识别。

        allow_first_card：历史词随便进哪间可以开；按关注名搜索时关掉，避免进错房。
        """
        if refresh:
            self.operation.get_screenshot(self.device_id)
        if self.is_in_live_room(refresh=False):
            return True

        # 综合页头像上就有「直播中」。先看当前页，没有再切到直播页签。
        for switched in (False, True):
            if switched:
                if self.is_on_search_page(refresh=False):
                    break
                if not self.switch_search_to_live_tab(refresh=False):
                    break
            for attempt in range(2):
                self.operation.get_screenshot(self.device_id)
                if self.is_in_live_room(refresh=False):
                    print("已进入直播间")
                    self._search_round_failures = 0
                    return True
                if switched and self._search_live_empty(refresh=False):
                    print("搜索结果暂无直播")
                    return False
                found = self._find_search_live_badge()
                if found:
                    text, cx, cy = found
                    if self._tap_into_live(cx, cy, text):
                        return True
                    print("点击在播标记后未进入，继续尝试")
                if allow_first_card and switched and attempt == 1:
                    px, py = self._design_to_pixel(270, 720)
                    print("未识别到直播角标，尝试点击首个直播卡片")
                    if self._tap_into_live(px, py, "首个直播卡片"):
                        return True
                if attempt == 0:
                    self.operation.delay(1.2)

        print("搜索结果没有检测到在播直播间")
        return False

    def read_anchor_name(self):
        """读直播间左上角的名字，用来对上关注名单。"""
        self.cut_pic(120, 90, 820, 230, "", "anchor_name")
        text = re.sub(r"\s+", "", self.operation.analyse_pic_word("anchor_name") or "")
        print(f"当前直播间名称：{text or '未识别'}")
        return text

    def leave_live_room(self):
        """关掉福袋弹层并退出当前直播间。重新开始时留在当前画面。"""
        from douyin_guaji.control import checkpoint

        checkpoint()
        for _ in range(5):
            self.operation.get_screenshot(self.device_id)
            if self._sheet_top_design():
                self._dismiss_sheets_blocking_swipe()
                self.operation.get_screenshot(self.device_id)
            ended = self.live_room_ended(refresh=False)
            inside = self.is_in_live_room(refresh=False)
            if not ended and not inside:
                return True
            self.operation.click_back(self.device_id)
            print("退出当前直播间")
            self.operation.delay(1.2)
        return False

    def _search_scheme(self):
        package = self.operation.get_douyin_package_name(self.device_id) or ""
        if "lite" in package:
            return "snssdk2329"
        return "snssdk1128"

    def _open_named_search(self, name):
        """用搜索打开这个名字的结果页。"""
        import urllib.parse

        keyword = urllib.parse.quote(name)
        url = f"{self._search_scheme()}://search?keyword={keyword}"
        self.operation.open_url(self.device_id, url)
        self.operation.delay(3.5)
        self.operation.get_screenshot(self.device_id)
        if self.is_in_live_room(refresh=False):
            return True
        if self.is_on_search_result_page(refresh=False):
            return True
        # 深链偶发停在输入页或首页，再等一次结果加载
        self.operation.delay(1.5)
        self.operation.get_screenshot(self.device_id)
        if self.is_on_search_result_page(refresh=False) or self.is_in_live_room(refresh=False):
            return True
        if not self.open_search_from_anywhere():
            return False
        self.click(400, 160)
        self.operation.delay(0.4)
        self.operation.clear_focused_text(self.device_id)
        self.operation.delay(0.2)
        if not self.operation.input_unicode(self.device_id, name):
            return False
        self.operation.delay(0.3)
        self.operation.click_confirm(self.device_id)
        self.operation.delay(3)
        self.operation.get_screenshot(self.device_id)
        return True

    def enter_named_live(self, name):
        """搜索这个直播间，在播就进去。"""
        print(f"查看关注直播间是否在播：{name}")
        if not self._open_named_search(name):
            print(f"没有打开 {name} 的搜索结果")
            return False
        # 角标识别不稳时允许点直播页首卡，再用左上角名字核对，避免误判「没播」
        if self.enter_live_from_search_results(refresh=True, allow_first_card=False):
            self.operation.get_screenshot(self.device_id)
            anchor = self.read_anchor_name()
            if not anchor or names_match(name, anchor):
                print(f"已进入关注直播间：{name}")
                return True
            print(f"进入的是 {anchor}，不是 {name}，退出")
            self.leave_live_room()
            return False
        print(f"{name} 当前没有直播")
        self.operation.click_back(self.device_id)
        self.operation.delay(1.2)
        return False

    def _enter_followed_names(self, names, stats):
        for name in names:
            if self.enter_named_live(name):
                self._current_watch_name = name
                self._search_room_active = False
                self._reset_room_wait(stats)
                return True
        return False

    def rotate_followed_then_search(self, stats, reason):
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
        """用未用过的搜索历史找有直播的房间并进入。成功返回 True。"""
        used = self._used_search_history
        if not self.open_search_from_anywhere():
            return False

        for round_idx in range(2):
            history = self.list_search_history(refresh=True)
            if not history:
                print("没有可用的搜索历史")
                self._search_round_failures += 1
                return False

            unused = [item for item in history if item[0] not in used]
            if not unused:
                if round_idx == 0:
                    print("本轮历史词已用完，等待后重新扫一轮")
                    used.clear()
                    self.operation.delay(8)
                    continue
                print("搜索历史两轮都没有可用直播")
                self._search_round_failures += 1
                return False

            for word, cx, cy in unused:
                if not self.is_on_search_page(refresh=True):
                    if not self.open_search_from_anywhere():
                        return False
                    # 重新定位该词坐标
                    history = self.list_search_history(refresh=False)
                    match = next((item for item in history if item[0] == word), None)
                    if not match:
                        continue
                    word, cx, cy = match
                self.tap_history_keyword(word, cx, cy)
                self.operation.get_screenshot(self.device_id)
                if self.enter_live_from_search_results(refresh=False):
                    return True
                # 无直播：回搜索页换下一个
                self.operation.click_back(self.device_id)
                self.operation.delay(1.5)
                if self.is_on_search_result_page(refresh=True):
                    self.operation.click_back(self.device_id)
                    self.operation.delay(1.2)
                if not self.is_on_search_page(refresh=True):
                    self.open_search_from_anywhere()

            print("本轮历史词都没有直播，稍后再试")
            used.clear()
            self.operation.delay(8)

        self._search_round_failures += 1
        return False

    def back_to_zhibo_list(self):
        """功能初始化，回到直播间列表"""
        click_back_times = 0
        while click_back_times < 4:
            self.operation.get_screenshot(self.device_id)
            if self.check_in_zhibo_list():
                return False
            elif self.check_in_follow_list():
                self.click(390, 590)
                print("点击打开直播间的列表")
                self.operation.delay(2)
                return False
            self.operation.click_back(self.device_id)
            self.operation.delay(2)
            click_back_times += 1

    def into_zhibo_from_list(self):
        """从直播列表进入直播间"""
        while True:
            self.operation.get_screenshot(self.device_id)
            if self.check_in_zhibo_list():
                if self.device_id == "000002f4ad09ad6e":
                    if self.check_stop_charging():
                        self.operation.click(self.device_id, 540, 2153)
                if self.reflash_zhibo():  # 刷新直播间列表
                    if self.check_zhibo_list_have_zhibo():  # 如果存在直播间
                        self.click(290, 490)  # 点击第一个直播间
                        print("点击打开第一个直播间")
                        break
                    else:  # 如果直播列表是空的，则退出到关注列表
                        self.operation.click_back(self.device_id)
                        self.operation.delay(3)
                        print("点击退出到关注列表")
                else:
                    self.click(810, 490)  # 点击第一个直播间
                    print("点击打开第2个直播间")
                    break
            elif self.check_zhibo_have_popup():
                self.click(540, 1620)
                print("点击关闭红包弹窗")
                self.operation.click_back(self.device_id)
                self.operation.delay(3)
                print("点击退出直播间")
            elif self.check_zhibo_is_closed():
                self.operation.click_back(self.device_id)
                self.operation.delay(3)
                print("点击退出直播间")
            elif self.check_in_follow_list():
                self.click(390, 590)
                print("点击打开直播间的列表")
                self.operation.delay(2)
            else:
                if self.device_id == "000002f4ad09ad6e":
                    if self.check_stop_charging():
                        self.operation.click(self.device_id, 540, 2153)
                print("当前页面不在直播间,等待10分钟后再检查")
                self.operation.delay(600)  # 等待10分钟继续检查

    def check_zhibo_list_have_zhibo(self):
        """检查直播列表是否存在直播的内容"""
        self.operation.get_screenshot(self.device_id)
        pic = Image.open(SCREENSHOT_PATH)
        pic_new = None
        try:
            pic_new = pic.convert('RGBA')
            pix = pic_new.load()
            if pix[290 * self.resolution_ratio_x // 1080, 490 * self.resolution_ratio_y // 2400][0] == 255 and \
                    pix[290 * self.resolution_ratio_x // 1080, 490 * self.resolution_ratio_y // 2400][1] == 255 and \
                    pix[290 * self.resolution_ratio_x // 1080, 490 * self.resolution_ratio_y // 2400][2] == 255:
                print('直播间列表为空')
                return False
            print('直播间列表存在直播的内容')
            return True
        finally:
            if pic_new is not None:
                pic_new.close()
            pic.close()

    def check_zhibo_have_popup(self):
        """判断直播间是否弹出了节假日红包弹窗"""
        self.cut_pic(425, 880, 660, 960, '', 'zhibo_hongbao')
        zhibo_list_title = self.operation.analyse_pic_word('zhibo_hongbao', 1)
        if "最高金额" in zhibo_list_title:
            print("直播间有红包弹窗")
            return True
        return False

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
        text = text or ''
        matched = re.search(r'\d{1,2}\s*[:：]\s*\d{2}', text)
        if matched:
            return matched.group(0)
        matched = re.search(r'\d{1,2}\s*分\s*\d{1,2}\s*秒', text)
        if matched:
            return matched.group(0)
        compact = re.sub(r'\s+', '', text)
        digits = ''.join(char for char in compact if char.isdigit())
        if len(compact) <= 16 and len(digits) in (3, 4):
            return compact
        return ''

    def looks_like_live_room(self, text):
        """裁剪落在直播画面上时，识别结果是弹幕而不是福袋详情"""
        text = text or ''
        if any(keyword in text for keyword in (
            "后开奖", "参与任务", "参考价", "一键发表", "无门槛", "开心收下",
            "已达成", "未达成", "福袋奖品", "超级福袋", "抽奖资格",
        )):
            return False
        return any(keyword in text for keyword in (
            "说点什么", "加入了直播间", "关注了主播", "来了说", "点赞了",
        ))

    def looks_like_shopping(self, text):
        """商品卡、粉丝团弹层。弹幕里出现「福袋」两个字不算福袋详情。"""
        text = text or ''
        if any(keyword in text for keyword in (
            "后开奖", "参与任务", "参考价", "超级福袋", "福袋奖品",
            "一键发表", "等待开奖", "抽奖资格", "请勿离开",
        )):
            return False
        return any(keyword in text for keyword in (
            "去抢购", "已售", "立即购买", "加入购物车", "领消费券",
            "购物粉丝团", "粉丝团成员",
        ))

    def participation_state(self, text):
        """joined=自己已参与；pending=还有任务；unknown=看不出来。
        「103人已参与」只是人数，不能当成自己已参加。
        """
        raw = text or ''
        cleaned = re.sub(r'\d+\s*人\s*已参[与加]', '', raw)
        # 「参与任务抽奖」是标题，不是底部的参与按钮
        button_text = raw.replace("参与任务抽奖", "")
        incomplete = any(keyword in button_text for keyword in (
            "未达成", "一键发表", "去发表评论", "参与抽奖", "加入粉丝团",
        ))
        strong = any(keyword in cleaned for keyword in (
            "已成功参与", "参与成功", "已参加", "已经参加", "参加成功",
            "请勿离开", "勿离开", "等待开奖", "任务已完成", "你已参与", "您已参与",
            "已参与抽奖", "已参与福袋",
        ))
        if "未达成" in raw:
            return 'pending'
        if strong:
            return 'joined'
        if "已参与" in cleaned and not incomplete:
            return 'joined'
        if "失去抽奖" in raw and not incomplete:
            return 'joined'
        if ("离开直播" in raw or "留在直播" in raw) and not incomplete:
            return 'joined'
        if "参与任务" in raw and "已达成" in raw and "未达成" not in raw and "一键发表" not in raw:
            return 'joined'
        if incomplete:
            return 'pending'
        return 'unknown'

    def is_waiting_draw_text(self, text):
        """已经参与后，详情底部会提示留在直播间、等待开奖"""
        return self.participation_state(text) == 'joined'

    def is_coupon_popup(self, text):
        """抖音支付发券弹窗，不是福袋详情"""
        text = text or ''
        return "开心收下" in text or ("抖音支付" in text and "无门槛" in text)

    def dismiss_coupon_popup(self):
        """关掉发券弹窗。不点「开心收下」，避免进绑卡页"""
        print("关闭抖音支付优惠券弹窗")
        self.operation.click_back(self.device_id)
        self.operation.delay(1)

    def _white_sheet_top(self):
        """当前截图里大块白底抽屉的顶边。没有则返回 None"""
        try:
            with Image.open(SCREENSHOT_PATH) as source:
                img = source.convert('RGB')
                width, height = img.size
                pix = img.load()
                x0 = int(width * 0.08)
                x1 = int(width * 0.92)
                for y in range(int(height * 0.16), int(height * 0.72)):
                    white = 0
                    total = 0
                    for x in range(x0, x1, 3):
                        total += 1
                        red, green, blue = pix[x, y]
                        if red > 245 and green > 245 and blue > 245:
                            white += 1
                    if total and white / total >= 0.9:
                        return y
        except OSError as exc:
            print(exc)
        return None

    def _open_member_close_point(self, top):
        """开通会员抽屉右上角的关闭按钮，返回实际像素坐标"""
        with Image.open(SCREENSHOT_PATH) as source:
            img = source.convert('RGB')
            width, height = img.size
            pix = img.load()
            hits = []
            x0 = int(width * 0.88)
            x1 = int(width * 0.97)
            y0 = top + 40
            y1 = min(height, top + 140)
            for y in range(y0, y1):
                for x in range(x0, x1):
                    red, green, blue = pix[x, y]
                    if red < 170 and green < 170 and blue < 170 and abs(red - green) < 40 and abs(green - blue) < 40:
                        hits.append((x, y))
        if len(hits) < 40:
            return None
        xs = [point[0] for point in hits]
        ys = [point[1] for point in hits]
        box_w = max(xs) - min(xs)
        box_h = max(ys) - min(ys)
        if not (12 <= box_w <= 70 and 12 <= box_h <= 70):
            return None
        return sum(xs) // len(hits), sum(ys) // len(hits)

    def dismiss_open_member_drawer(self, refresh=True):
        """关闭自动弹出的开通会员抽屉。只点右上角关闭，不点底部开通按钮，也不按返回"""
        if refresh:
            self.operation.get_screenshot(self.device_id)
        top = self._white_sheet_top()
        if top is None:
            return False
        found = self.operation.find_text_center(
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
        self.operation.click(self.device_id, point[0], point[1])
        self.operation.delay(1)
        return True

    def _looks_like_exhibition_hall(self):
        """展馆是上深下木色的大半屏。普通直播画面很少同时有这两块。"""
        try:
            with Image.open(SCREENSHOT_PATH) as source:
                img = source.convert('RGB')
                width, height = img.size
                pix = img.load()
        except OSError:
            return False
        x0 = int(width * 0.12)
        x1 = int(width * 0.88)
        dark_rows = 0
        wood_rows = 0
        for y in range(int(height * 0.28), int(height * 0.82), 8):
            dark = 0
            wood = 0
            total = 0
            for x in range(x0, x1, 12):
                total += 1
                red, green, blue = pix[x, y]
                if red < 75 and green < 75 and blue < 100:
                    dark += 1
                elif 90 < red < 210 and 40 < green < 150 and blue < 110 and red > green + 15 and green > blue:
                    wood += 1
            if total and dark / total >= 0.72:
                dark_rows += 1
            if total and wood / total >= 0.55:
                wood_rows += 1
        return dark_rows >= 3 and wood_rows >= 4

    def dismiss_exhibition_hall(self, refresh=True):
        """关闭自动弹出的基础展馆。标题旁只有收藏和问号，按一次返回即可收起。
        必须同时看到标题和展馆里的特征词，避免把弹幕认成展馆后退出直播间。
        """
        if refresh:
            self.operation.get_screenshot(self.device_id)
        if not self._looks_like_exhibition_hall():
            return False
        found = self.operation.find_matching_keywords(
            ["基础展馆", "快速点亮", "可满贯", "主播心愿", "限时展厅", "点亮上榜"],
            y0=self.resolution_ratio_y * 0.18,
            y1=self.resolution_ratio_y * 0.88,
        )
        markers = [word for word in found if word != "基础展馆"]
        if "基础展馆" not in found or not markers:
            return False
        print(f"关闭基础展馆：{'、'.join(found)}")
        self.operation.click_back(self.device_id)
        self.operation.delay(1)
        return True

    def dismiss_member_center(self):
        """关掉会员中心、开通会员抽屉或基础展馆。会员只点关闭，不按返回"""
        self.operation.get_screenshot(self.device_id)
        if self.dismiss_open_member_drawer(refresh=False):
            return True
        if self.dismiss_exhibition_hall(refresh=False):
            return True
        found = self.operation.find_text_center(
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
        self.operation.click(self.device_id, close_x, title_y)
        self.operation.delay(1)
        return True

    def wait_for_draw(self, seconds):
        """等待开奖。期间关掉会员弹层，并检测直播是否已结束。

        Returns:
            bool: True=等到预定开奖时间；False=中途直播已结束，应立刻换房
        """
        print(f"等待{seconds}秒后开奖")
        deadline = time.time() + seconds
        next_check = time.time() + 2
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                break
            if time.time() >= next_check and remain > 8:
                self.dismiss_member_center()
                if self.live_room_ended(refresh=False):
                    print("等待开奖期间检测到直播已结束，提前结束等待")
                    return False
                print(f"等待开奖中，剩余约{int(remain)}秒")
                next_check = time.time() + 25
                continue
            self.operation.delay(min(5, remain))
        self.dismiss_member_center()
        if self.live_room_ended(refresh=False):
            print("开奖等待结束时直播已关闭")
            return False
        return True

    def _read_fudai_regions(self, top_y):
        """按详情顶边裁内容和倒计时"""
        top_y = top_y or 1000
        self.cut_pic(180, top_y + 300, 1020, top_y + 620, '', 'fudai_content')
        self.cut_pic(60, top_y + 160, 1020, top_y + 360, '', 'fudai_countdown')
        content = self.operation.analyse_pic_word('fudai_content', 1) or ''
        time_text = self.operation.analyse_pic_word('fudai_countdown', 2) or ''
        return content, time_text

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
        self._reload_prize_filters()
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
            parts.append(self.operation.analyse_pic_word(name, 0) or '')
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
        text = self.operation.analyse_pic_word('fudai_icon_time', 2)
        print(f"福袋图标倒计时：{text}")
        return text

    def _is_pink_button_pixel(self, pixel):
        """一键发表评论是整宽的粉色胶囊按钮，白字在二值化后经常识别不到"""
        red, green, blue = pixel[:3]
        return red > 220 and 30 < green < 170 and 70 < blue < 200 and red > green + 70 and red > blue

    def find_pink_comment_button(self):
        """当前截图里粉色参与按钮的中心，返回实际像素坐标。没有则返回 None"""
        try:
            with Image.open(SCREENSHOT_PATH) as source:
                img = source.convert('RGB')
                width, height = img.size
                pix = img.load()
                y0 = int(height * 0.68)
                y1 = int(height * 0.93)
                x0 = int(width * 0.06)
                x1 = int(width * 0.94)
                bands = []
                y = y0
                while y < y1:
                    xs = [x for x in range(x0, x1, 4) if self._is_pink_button_pixel(pix[x, y])]
                    span = (xs[-1] - xs[0]) if len(xs) >= 30 else 0
                    if span >= width * 0.55:
                        if bands and y - bands[-1][1] <= 6:
                            bands[-1][1] = y
                            bands[-1][2] = xs
                        else:
                            bands.append([y, y, xs])
                    y += 2
        except OSError as exc:
            print(exc)
            return None
        if not bands:
            return None
        band = max(bands, key=lambda item: item[1] - item[0])
        if band[1] - band[0] < 36:
            return None
        xs = band[2]
        return (xs[0] + xs[-1]) // 2, (band[0] + band[1]) // 2

    def _read_button_text(self, point):
        """读取粉色按钮上的文字，不做二值化，避免白字被洗掉"""
        _, cy = point
        with Image.open(SCREENSHOT_PATH) as source:
            width, height = source.size
        top = max(0, cy - 70)
        bottom = min(height, cy + 70)
        self.operation.cut_pic((int(width * 0.12), top), (int(width * 0.88), bottom), '', 'attend_button')
        return self.operation.analyse_pic_word('attend_button', 0) or ''

    def click_onekey_comment(self):
        """福袋详情里如果有「一键发表评论」，按按钮颜色或文字位置点击。
        粉丝团、会员这类同色按钮不点。
        """
        self.operation.get_screenshot(self.device_id)
        point = self.find_pink_comment_button()
        button_text = self._read_button_text(point) if point else ''
        if point and button_text:
            print(f"粉色按钮文字：{button_text}")
        comment_words = ("一键发表", "发表评论", "去发表评论", "一键评论", "参与抽奖")
        if point and any(word in button_text for word in comment_words) and "粉丝团" not in button_text:
            print("点击一键发表评论")
            self.operation.click(self.device_id, point[0], point[1])
            self.operation.delay(2)
            return True
        found = self.operation.find_text_center(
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
        self.operation.click(self.device_id, cx, cy)
        self.operation.delay(2)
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
            self.operation.delay(1)
            return True

        def close_fudai_detail():
            """关闭福袋详情"""
            self.click(500, 470)
            print("点击福袋外部，关闭福袋详情")
            self.operation.delay(1)
            
        def handle_special_buttons():
            """处理特殊按钮情况"""
            if "加入粉丝团" in attend_button_text and "钻石" in attend_button_text:
                close_fudai_detail()
                return False
            elif "活动已结束" in attend_button_text:
                close_fudai_detail()
                return False
            elif "开通店铺会员" in attend_button_text:
                self.operation.click_back(self.device_id)
                self.operation.delay(1)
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
                    self.operation.delay(2)
                return True
            elif "评论" in attend_button_text or "参与抽奖" in attend_button_text:
                self.click(500, 2060)
                print("点击参与抽奖")
                self.operation.delay(2)
                return True
            elif "开始观看" in attend_button_text:
                self.click(500, 2060)
                print("点击开始观看直播，参与抽奖")
                return True
            elif "粉丝团" in attend_button_text:
                self.click(500, 2060)
                print("点击加入粉丝团、点亮粉丝团")
                self.operation.delay(2)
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
                self.operation.get_screenshot(self.device_id)
            self.cut_pic(306, 2030, 780, 2130, '', 'attend_button')
            attend_button_text = self.operation.analyse_pic_word('attend_button', 1)
            print(f"参与抽奖按钮文字内容：{attend_button_text}")
            
            # 处理特殊按钮情况
            result = handle_special_buttons()
            if result is not None:
                return result
                
            # 处理参与按钮情况
            result = handle_participation_buttons()
            if result is not None:
                # 第一次点击参与后，立即二次判定是否出现“开始观看”等需要第二次点击的状态
                self.operation.get_screenshot(self.device_id)
                self.cut_pic(306, 2030, 780, 2130, '', 'attend_button')
                attend_button_text = self.operation.analyse_pic_word('attend_button', 1)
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
        self.operation.get_screenshot(self.device_id)
        self.cut_pic(350, 655, 740, 755, '', 'lucky_draw_result')  # 没有抽中福袋位置
        lucky_draw_result = self.operation.analyse_pic_word('lucky_draw_result')
        if "没有抽中" in lucky_draw_result:
            self.cut_pic(340, 1200, 730, 1350, '', 'no_award_confirm')  # 我知道了按钮的位置
            no_award_confirm = self.operation.analyse_pic_word('no_award_confirm')
            if "我知道了" in no_award_confirm:
                return 1
            elif "领取并使用" in no_award_confirm:
                return 2
            return 3
        elif "抽中福袋" in lucky_draw_result:
            print("恭喜中奖了！")
            y_value = [1438, 1490]
            for y in y_value:
                self.cut_pic(280, y - 30, 660, y + 30, '', 'have_read_user_agreement')  # 已经阅读并同意用户协议
                have_read_user_agreement = self.operation.analyse_pic_word('have_read_user_agreement')
                if "已阅读" in have_read_user_agreement:
                    return y
        return False

    def check_have_reward_notice_confirm(self):
        """判断是否有领奖的二次确认提醒"""
        self.operation.get_screenshot(self.device_id)
        self.cut_pic(370, 1350, 680, 1440, '', 'reward_notice_confirm')  # 提醒领取奖品的弹窗
        reward_notice_confirm = self.operation.analyse_pic_word('reward_notice_confirm', 1)
        if "我知道了" in reward_notice_confirm:
            print("存在奖品领取提醒")
            return True
        return False

    def check_in_order_confirm_page(self):
        """判断是否在中奖下单后的购买成功的页面"""
        self.operation.get_screenshot(self.device_id)
        self.cut_pic(370, 120, 700, 220, '', 'order_confirm')  # 提醒领取奖品的弹窗
        order_confirm = self.operation.analyse_pic_word('order_confirm')
        if "购买成功" in order_confirm:
            print("福袋商品下单成功！")
            return True
        return False

    def get_reward(self, reward_y=0):
        """中奖后领奖然后返回"""
        self.operation.save_reward_pic(self.device_id)
        self.click(243, reward_y)  # 勾选协议
        self.operation.delay(1)
        self.click(540, reward_y - 140)  # 点击领取
        print("勾选协议，点击领取奖品")
        self.operation.delay(5)
        self.click(886, 2170)  # 点击下单
        print("点击下单")
        self.operation.delay(10)
        while self.check_in_order_confirm_page():
            # self.click(80, 180)  # 点击回退按钮
            self.operation.click_back(self.device_id)
            print("点击回退按钮")
            self.operation.delay(4)
        print("下完单返回到直播间")
        self.operation.delay(4)
        if self.check_lucky_draw_result():
            print("领奖弹窗未关闭，点击关闭弹窗")
            self.click(540, reward_y + 180)
            print("点击坐标位置:540 {}关闭领奖弹窗".format((reward_y + 180) * self.resolution_ratio_y // 2400))
            self.operation.delay(2)
        if self.check_have_reward_notice_confirm():
            print("提醒领奖弹窗未关闭，点击我知道了，关闭弹窗")
            self.click(540, 1400)  # 点击我知道了
            self.operation.delay(2)
        self.operation.delay(30)
        print("关闭中奖提醒后等待30S")

    def deal_battery_level(self):
        """针对电量不足的情况做处理"""
        while self.operation.get_battery_level(self.device_id) < 30:
            print("设备电量较低，退出到直播列表，等待电量恢复后继续挂机")
            self.back_to_zhibo_list()
            self.operation.delay(1800)  # 挂机30分钟

    def check_stop_charging(self):
        """针对vivo设备，判断长时间连接弹出停止充电的弹窗"""
        self.cut_pic(225, 1951, 865, 2051, '', 'charging_stop_notice')
        charging_stop_notice = self.operation.analyse_pic_word('charging_stop_notice')
        if "充电" in charging_stop_notice:
            print("设备弹出停止充电提醒！")
            return True
        return False

    def restart_and_reset(self):
        """重启抖音并页面复位到直播间"""
        self.operation.start_douyin_app(self.device_id)
        self.operation.delay(6)  # 开屏5秒广告
        self.deal_sign_in_gold_coins()
        self.browse_videos()
        if self.switch_to_focus_center():
            self.back_to_zhibo_list()
            self.into_zhibo_from_list()
        else:
            self.operation.stop_douyin_app(self.device_id)
            self.restart_and_reset()

    def fudai_choujiang(self, device_id="", needswitch=False, wait_minutes=15):
        """福袋抽奖主逻辑，默认不切换直播间"""
        def initialize():
            """初始化参数"""
            self.device_id = device_id
            self.resolution_ratio_x, self.resolution_ratio_y = self.operation.get_device_resolution(self.device_id)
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
                self.operation.save_reward_pic(self.device_id)
                if self.followed_room_names():
                    self.rotate_followed_then_search(stats, "长时间无福袋，按关注名单换房")
                else:
                    print("长时间无福袋，搜索历史寻找新直播")
                    self.operation.click_back(self.device_id)
                    self.operation.delay(1.5)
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
                self._click_fudai_icon(x)
                print("点击打开福袋详情")
                opened = False
                for _ in range(8):
                    self.operation.delay(0.8)
                    self.operation.get_screenshot(self.device_id)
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
                    self.operation.delay(2)
                return False
            return False

        def handle_switch_live_room(stats):
            """处理切换直播间的情况"""
            if stats['swipe_times'] < 10:
                self.switch_live_room("上划切换直播间")
                stats['swipe_times'] += 1
            else:
                print("已切换10个直播间，改为搜索历史进房")
                self.operation.click_back(self.device_id)
                self.operation.delay(2)
                self.search_next_live()
                stats['swipe_times'] = 0
            self.operation.delay(5)
            return True

        def handle_closed_live_room(stats):
            """直播结束：有关注名单就按名单换，否则搜索历史进房。"""
            if self.live_room_ended(refresh=True):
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
                    self.operation.delay(15)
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
            # 守房时多等几轮再换；无名单时仍较快上滑
            wait_limit = 3 if lives else 4
            reenter_limit = 3
            reenter_times = stats.get('reenter_times', 0)

            # 等过一轮仍无福袋 → 优先退出再进当前房（抖音常要这样才刷出图标）
            if stats['wait_times'] >= 1 and reenter_times < reenter_limit:
                if self.reenter_current_live(
                        stats, "暂无福袋，退出再进当前直播间刷新图标"):
                    return True
                # 名字认不出或重进失败，落到下面的换房逻辑

            if stats['wait_times'] >= wait_limit or reenter_times >= reenter_limit:
                if lives:
                    self.rotate_followed_then_search(
                        stats, "当前直播间多次重进仍无福袋，按关注名单换房")
                elif stats['swipe_times'] < 10:
                    self.switch_live_room("直播间等待无福袋，上划切换直播间")
                    stats['swipe_times'] += 1
                else:
                    print("直播间等待无福袋，改为搜索历史进房")
                    self.operation.click_back(self.device_id)
                    self.operation.delay(2)
                    self.search_next_live()
                    stats['swipe_times'] = 0
                stats['wait_times'] = 0
                stats['reenter_times'] = 0
                self.operation.delay(2)
                return True
            return False

        def get_fudai_info():
            """获取福袋信息。没有紫色福袋面板时不把商品文案和弹幕当成福袋。"""
            self._panel_text = None
            self.operation.get_screenshot(self.device_id)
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
            self.operation.delay(1)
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
                result = self.operation.check_countdown(clock, quiet=True) if clock else False
                if state == 'joined':
                    stats['fudai_not_open_times'] = 0
                    if not result:
                        icon_clock = self._find_clock(self.read_icon_countdown())
                        result = self.operation.check_countdown(icon_clock, quiet=True) if icon_clock else False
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
                    self.operation.delay(2)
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
                result = self.operation.check_countdown(clock, quiet=True) if clock else False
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
                self.operation.delay(1800)
            self.operation.delay(2)
            return None

        def handle_lucky_draw(x):
            """处理抽奖结果"""
            # 检查抽奖结果
            result = self.check_lucky_draw_result()
            if result:
                if result == 1:
                    self.click(540, 1270)
                    print("没有抽中，点击：我知道了，关闭弹窗")
                    self.operation.delay(5)
                    # 二次检验：5秒后再次判断弹窗是否仍存在，若存在则再次点击关闭
                    second_check = self.check_lucky_draw_result()
                    if second_check:
                        self.click(540, 1270)
                        print("二次点击：我知道了，关闭弹窗")
                        self.operation.delay(2)
                    return True
                elif result == 2:
                    self.click(540, 1270)
                    print("没有抽中但获得优惠券，点击：领取并使用，关闭弹窗")
                    self.operation.delay(2)
                    self._click_fudai_icon(x, dy=-60)
                    print("点击小福袋偏上的位置，关闭店铺商品列表")
                    self.operation.delay(1)
                    return True
                elif result == 3:  # 其他情况
                    print("没有抽中但交互按钮未知，等待5秒后继续")
                    self.operation.delay(5)
                    return False
                else:  # 中奖了
                    print(f"抽中奖品，开始领取，奖品确认按钮y坐标为：{result}")
                    self.get_reward(result)
                    return True
            return False

        def handle_countdown_check(x, stats, lastsecond, needswitch, wait_minutes):
            """处理倒计时检查"""
            if lastsecond < 15 and needswitch:
                self._click_fudai_icon(x)
                print("点击小福袋位置，关闭福袋详情")
                self.operation.delay(1)
                if needswitch:
                    self.switch_live_room("抽奖倒计时时间小于15秒，不参与，上划切换直播间")
                    stats['swipe_times'] += 1
                self.operation.delay(5)
                return True
                
            if needswitch and lastsecond >= 60 * wait_minutes:
                self._click_fudai_icon(x)
                print(f"点击小福袋位置，关闭福袋详情")
                self.operation.delay(1)
                self.switch_live_room(f"抽奖倒计时时间大于{wait_minutes}分钟，暂不参与，上划切换直播间")
                stats['swipe_times'] += 1
                self.operation.delay(5)
                return True
            return False

        def handle_failed_participation(stats):
            """处理参与失败的情况"""
            self.switch_live_room("参与抽奖失败，上划切换直播间")
            stats['swipe_times'] += 1
            self.operation.delay(5)

        def handle_after_draw(x, stats, needswitch):
            """处理抽奖后的情况"""
            have_clicked_no_award = handle_lucky_draw(x)
            if have_clicked_no_award:
                if not needswitch:
                    # 下一轮常要重进才刷出图标；先短等，有福袋就留下，没有再重进
                    print("本轮开奖结束，短等后检查新福袋")
                    self.operation.random_delay(25, 45)
                    stats['reenter_times'] = 0
                    if self.check_have_fudai():
                        print("开奖后已出现新福袋，无需重进")
                        stats['wait_times'] = 0
                        return False
                    if self.reenter_current_live(stats, "开奖后未刷出新福袋，重进刷新"):
                        return True
                    return False
                else:
                    self.switch_live_room("完成本次抽奖，上划切换直播间")
                    stats['swipe_times'] += 1
                    self.operation.delay(5)
                    return True
            return False

        # 主循环：不在直播间则等待；进房后抽福袋；结束后搜索历史进房
        from douyin_guaji.control import RestartRequested, checkpoint

        stats = initialize()
        started_here = False
        while True:
            checkpoint()
            if not started_here:
                started_here = True
                self.operation.get_screenshot(self.device_id)
                if self.is_in_live_room(refresh=False) and not self.live_room_ended(refresh=False):
                    anchor = self.read_anchor_name()
                    matched = self._matched_follow_name(anchor)
                    self._current_watch_name = matched or None
                    self._search_room_active = False
                    self._reset_room_wait(stats)
                    print(f"当前已在直播间，先看本场福袋：{anchor or '未识别'}")
            try:
                self._choujiang_round(
                    stats, needswitch, wait_minutes,
                    handle_closed_live_room, handle_live_room_list,
                    handle_no_fudai_time, handle_fudai_click, get_fudai_info,
                    handle_fudai_content, handle_switch_live_room, handle_wait_time,
                    handle_countdown, handle_countdown_check,
                    handle_failed_participation, handle_after_draw,
                )
            except RestartRequested:
                # 用户点了重新开始：交给 runner 重建挂机，不要当成本轮异常
                raise
            except Exception as exc:
                print(f"本轮出错：{exc}")
                self.operation.delay(3)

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

        # 直播结束 → 搜索历史进房
        if handle_closed_live_room(stats):
            return

        # 不在直播间：有关注名单就按名单找；否则仍走搜索或等待
        if not self.is_in_live_room(refresh=False):
            if self.followed_room_names():
                entered = self.rotate_followed_then_search(stats, "未在直播间，按关注名单查找")
                if not entered:
                    self.operation.delay(15)
                return
            if handle_live_room_list(stats):
                return
            if self.is_on_search_page(refresh=False) or self.is_on_search_result_page(refresh=False):
                print("当前在搜索页，尝试搜索进房")
                if self.search_next_live():
                    return
            print("未在直播间，等待中（不进行福袋操作）")
            self.operation.delay(20)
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
            if self.dismiss_member_center():
                return
            # 首轮稍短：进房/重进后图标常 10–20 秒才出来；之后再等一轮才触发重进
            wait_sec = 20 if stats['wait_times'] == 0 else 35
            print(f"直播间暂无福袋，等待{wait_sec}S")
            stats['wait_times'] += 1
            self.operation.delay(wait_sec)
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
        still_in_room = self.wait_for_draw(lastsecond + 5)
        if not still_in_room:
            handle_closed_live_room(stats)
            return

        # 处理开奖结果和后续操作
        if handle_after_draw(x, stats, needswitch):
            return
        if handle_closed_live_room(stats):
            return
        handle_live_room_list(stats)




