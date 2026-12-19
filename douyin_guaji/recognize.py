"""画面判定。

只根据当前截图回答「看到了什么」：福袋图标、弹层、页面类型、按钮文字。
截屏在 screen，点击滑动在 actions，文字识别在 vision。这里不点击。
"""
import re

import numpy as np
from PIL import Image

from douyin_guaji.paths import PIC_DIR, PIC_SAVE_DIR

_SEARCH_HISTORY_SKIP = {
    "历史记录", "展开", "常搜", "猜你想搜", "换一换", "搜索", "抖音热榜",
    "团购榜", "品牌榜", "语音搜索", "综合", "店铺", "直播", "商品", "视频",
}


class Layout:
    """分辨率和偏移。抽奖流程和画面判定共用这一份，改一处两边都看得到。"""

    def __init__(self):
        self.device_id = "xxxxxxxx"
        self.resolution_ratio_x = 1080
        self.resolution_ratio_y = 2400
        self.y_pianyi = 0


class Sight:
    """看当前画面。screen 负责像素从哪来，vision 负责读字。"""

    def __init__(self, screen, vision, layout):
        self.screen = screen
        self.vision = vision
        self.layout = layout

    @property
    def device_id(self):
        return self.layout.device_id

    @property
    def resolution_ratio_x(self):
        return self.layout.resolution_ratio_x

    @property
    def resolution_ratio_y(self):
        return self.layout.resolution_ratio_y

    @property
    def y_pianyi(self):
        return self.layout.y_pianyi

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
        with Image.open(pic) as source:
            arr = np.asarray(source.convert('RGB'))
        height, width = arr.shape[:2]
        sub = arr[20:height - 30, 5:width - 40]
        if sub.size == 0:
            return None
        white = (sub[:, :, 0] > 240) & (sub[:, :, 1] > 240) & (sub[:, :, 2] > 240)
        ys, xs = np.where(white)
        if ys.size == 0:
            return None
        y = int(ys[0]) + 20
        x = int(xs[0]) + 5
        print(x, y)
        row = arr[y, x:width - 40].astype(np.int16)
        dark = (
            (row[:, 0] < 50) & (row[:, 1] < 55) & (row[:, 2] < 85)
            & (row[:, 0] + row[:, 1] + row[:, 2] < 150)
        )
        found = np.flatnonzero(dark)
        if found.size == 0:
            return None
        x1 = x + int(found[0])
        print(x1, y)
        print("需要滑动的距离为{}".format(x1 - x))
        return int(x1 - x)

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
        return self._dark_sheet_top_from_frame() is not None

    def _dark_sheet_top_from_frame(self):
        """用缓存帧找深紫福袋详情顶边，返回设计分辨率 y；没有则 None。"""
        try:
            import numpy as np
            frame = self.screen.get_frame()
        except (OSError, ValueError, ImportError):
            return None
        height, width = frame.shape[:2]
        y_start = int(height * 0.38)
        y_end = int(height * 0.72)
        x0 = int(width * 0.12)
        x1 = int(width * 0.88)
        band = frame[y_start:y_end, x0:x1:8]
        red = band[:, :, 0]
        green = band[:, :, 1]
        blue = band[:, :, 2]
        dark = (red < 100) & (green < 110) & (blue > 70) & (blue > red + 10)
        ratios = dark.mean(axis=1)
        need = 20
        for index, ratio in enumerate(ratios):
            if ratio < 0.72:
                continue
            if index > 0 and ratios[max(0, index - 8)] >= 0.72:
                continue
            if index + need < len(ratios) and np.all(ratios[index:index + need] >= 0.72):
                return (y_start + index) * 2400 // self.resolution_ratio_y
        return None

    def find_fudai_detail_top_y(self, allow_dark=True):
        """找到福袋详情顶部y轴的值"""
        y_range = (1700, 800)
        x = 30
        try:
            if allow_dark:
                sheet_top = self._dark_sheet_top_from_frame()
                if sheet_top:
                    print(f"找到最终福袋详情顶部纵坐标：{sheet_top}")
                    return sheet_top
            frame = self.screen.get_frame()
            height, width = frame.shape[:2]
            x_pix = x * self.resolution_ratio_x // 1080
            start_y, end_y = y_range
            step = -5 if start_y > end_y else 5
            y_prev = start_y
            y_prev_pix = y_prev * self.resolution_ratio_y // 2400
            r_prev, g_prev, b_prev = (int(v) for v in frame[y_prev_pix, x_pix, :3])
            last_match_y = y_prev
            y = y_prev + step
            while (step < 0 and y >= end_y) or (step > 0 and y <= end_y):
                y_pix = y * self.resolution_ratio_y // 2400
                r, g, b = (int(v) for v in frame[y_pix, x_pix, :3])

                if abs(r - r_prev) <= 5 and abs(g - g_prev) <= 5 and abs(b - b_prev) <= 5:
                    last_match_y = y
                    r_prev, g_prev, b_prev = r, g, b
                    y_prev = y
                else:
                    while last_match_y <= start_y:
                        y_verify_pix = last_match_y * self.resolution_ratio_y // 2400
                        x_verify_pix = 90 * self.resolution_ratio_x // 1080
                        try:
                            r_current, g_current, b_current = (int(v) for v in frame[y_verify_pix, x_pix, :3])
                            r_verify, g_verify, b_verify = (int(v) for v in frame[y_verify_pix, x_verify_pix, :3])
                            if (abs(r_verify - r_current) <= 2 and
                                abs(g_verify - g_current) <= 2 and
                                abs(b_verify - b_current) <= 2):
                                print(f"找到最终福袋详情顶部纵坐标：{last_match_y}")
                                return last_match_y
                        except IndexError:
                            break
                        last_match_y += 5
                    return last_match_y
                y += step
            print(f"扫描完成，最终福袋详情顶部纵坐标：{last_match_y}")
            return last_match_y
        except Exception as e:
            print(e)
            return None

    def _mmss_label(self, light, group, px):
        """这排亮字是不是 MM:SS。

        四个数字中间有一格冒号空档；冒号若被收成一块，就是中间那个上下两个点。
        榜单标题和店名是一排汉字，没有这格空档，点下去会打开带货榜。
        """
        ordered = sorted(group, key=lambda item: item[1])
        count = len(ordered)
        if count not in (4, 5):
            return False
        widths = [item[3] - item[1] for item in ordered]
        heights = [item[2] - item[0] for item in ordered]
        if min(heights) <= 0 or max(heights) > min(heights) * 1.9:
            return False

        def colon_glyph(item):
            y0, x0, y1, x1 = item
            patch = light[y0:y1, x0:x1]
            height = patch.shape[0]
            if height < px(8):
                return False
            top = float(patch[: height // 3].mean())
            middle = float(patch[height // 3: height * 2 // 3].mean())
            bottom = float(patch[height * 2 // 3 :].mean())
            return (
                top > 0.12
                and bottom > 0.12
                and middle < 0.08
                and middle < min(top, bottom) * 0.45
            )

        if count == 5:
            if not colon_glyph(ordered[2]):
                return False
            if widths[2] > min(widths[i] for i in range(5) if i != 2) * 0.75:
                return False
            digit_widths = [widths[i] for i in range(5) if i != 2]
        else:
            gaps = [ordered[i + 1][1] - ordered[i][3] for i in range(3)]
            if gaps[1] < max(gaps[0], gaps[2]) + px(3) or gaps[1] < px(4):
                return False
            digit_widths = widths
        if min(digit_widths) <= 0 or max(digit_widths) > min(digit_widths) * 2.4:
            return False
        return True

    def _fudai_from_countdown(self, image):
        """福袋图标底部有一排 MM:SS。用这排数字定位袋子中心。

        直播横幅上的红、紫、粉色块也会通过颜色扫描，点下去不是福袋。
        倒计时贴在袋子下缘，横幅上没有这种窄黑底数字。
        """
        import numpy as np
        from scipy import ndimage

        if not isinstance(image, np.ndarray):
            image = np.array(image)
        height, width = image.shape[:2]
        if height < 400 or width < 400:
            return None
        scale = width / 1080

        def px(value):
            return max(1, int(round(value * scale)))

        band_top = int(height * 0.12)
        band_bottom = int(height * 0.38)
        band_right = int(width * 0.55)
        if band_top >= band_bottom or band_right < 80:
            return None
        crop = image[band_top:band_bottom, :band_right]
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        light = (
            (red > 175) & (green > 165) & (blue > 150)
            & (np.abs(red - green) < 45) & (np.abs(green - blue) < 50)
        )
        labels, count = ndimage.label(light)
        if count == 0:
            return None
        glyphs = []
        for index, slices in enumerate(ndimage.find_objects(labels), 1):
            if slices is None:
                continue
            ys, xs = slices
            box_w = xs.stop - xs.start
            box_h = ys.stop - ys.start
            pixels = int((labels[ys, xs] == index).sum())
            if px(6) <= box_w <= px(30) and px(8) <= box_h <= px(30) and pixels >= px(10):
                glyphs.append((ys.start, xs.start, ys.stop, xs.stop))
        glyphs.sort()
        used = set()
        found = None
        for start, glyph in enumerate(glyphs):
            if start in used:
                continue
            group = [glyph]
            used.add(start)
            changed = True
            while changed:
                changed = False
                mid_y = (min(item[0] for item in group) + max(item[2] for item in group)) // 2
                right = max(item[3] for item in group)
                for other, candidate in enumerate(glyphs):
                    if other in used:
                        continue
                    candidate_y = (candidate[0] + candidate[2]) // 2
                    gap = candidate[1] - right
                    if abs(candidate_y - mid_y) < px(16) and -px(4) <= gap < px(18):
                        group.append(candidate)
                        used.add(other)
                        changed = True
            if len(group) < 4:
                continue
            label_x0 = min(item[1] for item in group)
            label_y0 = min(item[0] for item in group)
            label_x1 = max(item[3] for item in group)
            label_y1 = max(item[2] for item in group)
            label_w = label_x1 - label_x0
            label_h = label_y1 - label_y0
            if not (px(40) <= label_w <= px(110) and px(12) <= label_h <= px(36)):
                continue
            if not self._mmss_label(light, group, px):
                continue
            label = crop[label_y0:label_y1, label_x0:label_x1]
            luma = (label[:, :, 0].astype(np.int32) + label[:, :, 1] + label[:, :, 2]) // 3
            digit = (label[:, :, 0] > 170) & (label[:, :, 1] > 160)
            background = luma[~digit] if (~digit).any() else luma
            if int(np.median(background)) > 160:
                continue
            icon_x0 = max(0, label_x0 - px(8))
            icon_x1 = min(crop.shape[1], label_x1 + px(8))
            icon_y1 = label_y0
            icon_y0 = max(0, icon_y1 - px(90))
            if icon_y0 >= icon_y1:
                continue
            patch = crop[icon_y0:icon_y1, icon_x0:icon_x1]
            channel_r = patch[:, :, 0].astype(np.int16)
            channel_g = patch[:, :, 1].astype(np.int16)
            channel_b = patch[:, :, 2].astype(np.int16)
            peak = np.maximum(np.maximum(channel_r, channel_g), channel_b)
            sat = peak - np.minimum(np.minimum(channel_r, channel_g), channel_b)
            icon = (sat > 40) & (peak > 100)
            row_hit = np.where(icon.sum(axis=1) > px(12))[0]
            col_hit = np.where(icon.sum(axis=0) > px(8))[0]
            if row_hit.size == 0 or col_hit.size == 0:
                continue
            box_h = int(row_hit[-1] - row_hit[0])
            box_w = int(col_hit[-1] - col_hit[0])
            if not (px(40) <= box_w <= px(140) and px(36) <= box_h <= px(120)):
                continue
            if int(icon.sum()) < max(200, int(400 * scale * scale)):
                continue
            center_x = icon_x0 + (int(col_hit[0]) + int(col_hit[-1])) // 2
            center_y = band_top + icon_y0 + (int(row_hit[0]) + int(row_hit[-1])) // 2
            label_cx = (label_x0 + label_x1) // 2
            if abs(center_x - label_cx) > px(30):
                continue
            if found is None or center_x < found[0]:
                found = (center_x, center_y)
        if found is None:
            return None
        ratio_x = self.resolution_ratio_x or width
        ratio_y = self.resolution_ratio_y or height
        return (
            "福袋",
            found[0] * 1080 // max(ratio_x, 1),
            found[1] * 2400 // max(ratio_y, 1),
        )

    def _scan_fudai_fast(self, image):
        """在图标带里一次算出福袋色块。逐点扩散会把没福袋的画面扫到一秒以上。"""
        import numpy as np

        timed = self._fudai_from_countdown(image)
        if timed:
            return timed
        if not isinstance(image, np.ndarray):
            image = np.array(image)
        height, width = image.shape[:2]
        ratio_x = self.resolution_ratio_x or width
        ratio_y = self.resolution_ratio_y or height
        shifts = [0]
        if self.y_pianyi:
            shifts.extend([self.y_pianyi, -self.y_pianyi])
        seen_y = set()
        rows = []
        extra_rows = []
        for shift_index, shift in enumerate(shifts):
            bucket = rows if shift_index == 0 else extra_rows
            for dy in range(-100, 181, 2):
                y = (403 + shift + dy) * ratio_y // 2400
                if y < 0 or y >= height or y in seen_y:
                    continue
                seen_y.add(y)
                bucket.append(y)
        rows.extend(extra_rows)
        if not rows:
            return None
        slices = []
        for base in (0, 126, 252, 378):
            left = max(0, (16 + base) * ratio_x // 1080)
            right = min(width, (148 + base) * ratio_x // 1080)
            if left < right:
                slices.append((left, right))
        if not slices:
            return None
        margin = 110
        crop_y0 = max(0, min(rows) - margin)
        crop_y1 = min(height, max(rows) + margin + 1)
        crop_x0 = max(0, min(item[0] for item in slices) - margin)
        crop_x1 = min(width, max(item[1] for item in slices) + margin)
        crop = image[crop_y0:crop_y1, crop_x0:crop_x1]
        crop_h, crop_w = crop.shape[:2]
        local_rows = np.asarray([y - crop_y0 for y in rows], dtype=np.int32)
        scan = np.zeros((crop_h, crop_w), dtype=bool)
        order = np.full((crop_h, crop_w), np.int32(2_000_000_000), dtype=np.int32)
        rank = 0
        for left, right in slices:
            local_left = left - crop_x0
            local_right = right - crop_x0
            band_w = local_right - local_left
            scan[local_rows, local_left:local_right] = True
            order[np.ix_(local_rows, np.arange(local_left, local_right))] = (
                np.arange(len(local_rows), dtype=np.int32)[:, None] * band_w
                + np.arange(band_w, dtype=np.int32)[None, :]
                + rank
            )
            rank += len(local_rows) * band_w
        picked = crop[scan]
        if picked.size == 0:
            return None
        pr = picked[:, 0].astype(np.int16)
        pg = picked[:, 1].astype(np.int16)
        pb = picked[:, 2].astype(np.int16)
        # 扫描线上没有福袋色就结束。多数画面走这里，不必做整块膨胀
        if not (
            ((pr >= 210) & (pg < 80) & (pb < 100) & (pr >= pg + 90) & (pr >= pb + 90))
            | ((pb >= 175) & (pr >= 165) & (pb >= pg + 40) & ((pb + 45) >= pr) & (pg <= pr + 18))
            | ((pr >= 180) & (pb >= 115) & (pg <= 185) & (pr >= pg + 45) & (pb >= pg + 20))
        ).any():
            return None
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        red_mask = (red >= 210) & (green < 80) & (blue < 100) & (red >= green + 90) & (red >= blue + 90)
        purple_mask = (
            (blue >= 175) & (red >= 165) & (blue >= green + 40)
            & ((blue + 45) >= red) & (green <= red + 18)
        )
        pink_mask = (red >= 180) & (blue >= 115) & (green <= 185) & (red >= green + 45) & (blue >= green + 20)

        def box_count(y0, y1, x0, x1, kind):
            r = red[y0:y1, x0:x1]
            g = green[y0:y1, x0:x1]
            b = blue[y0:y1, x0:x1]
            if kind == "white":
                hit = (r > 220) & (g > 210) & (b > 200) & (np.abs(r - g) < 25) & (np.abs(g - b) < 30)
            elif kind == "gold":
                hit = (r > 190) & (g > 140) & (b < 160) & (r > b + 40) & (g > b)
            else:
                hit = (
                    (r >= 220) & (g >= 70) & (g <= 170) & (b >= 110) & (b <= 200)
                    & (r >= g + 80) & (r >= b + 40) & (b >= g + 10)
                )
            return int(hit.sum())

        from scipy import ndimage

        styles = (('粉福袋', pink_mask), ('红福袋', red_mask), ('紫福袋', purple_mask))
        kernel = np.ones((3, 3), dtype=bool)
        best = None
        for gap in (5, 8):
            found_gap = False
            for style_index, (style_name, mask) in enumerate(styles):
                if not (mask & scan).any():
                    continue
                # 只膨胀色块周围，结果与整图膨胀一致，色块越小越省
                ys_all, xs_all = np.where(mask)
                pad = gap
                sub_y0 = max(0, int(ys_all.min()) - pad)
                sub_y1 = min(crop_h, int(ys_all.max()) + pad + 1)
                sub_x0 = max(0, int(xs_all.min()) - pad)
                sub_x1 = min(crop_w, int(xs_all.max()) + pad + 1)
                sub_mask = mask[sub_y0:sub_y1, sub_x0:sub_x1]
                labels, _count = ndimage.label(
                    ndimage.binary_dilation(sub_mask, structure=kernel, iterations=gap)
                )
                sub_scan = scan[sub_y0:sub_y1, sub_x0:sub_x1]
                touched = labels[sub_scan & sub_mask]
                touched = touched[touched > 0]
                if touched.size == 0:
                    continue
                objects = ndimage.find_objects(labels)
                sub_red = red_mask[sub_y0:sub_y1, sub_x0:sub_x1]
                sub_pink = pink_mask[sub_y0:sub_y1, sub_x0:sub_x1]
                for index in np.unique(touched).tolist():
                    slices_xy = objects[index - 1]
                    if slices_xy is None:
                        continue
                    ys, xs = slices_xy
                    if ys.stop - ys.start > 140 + 2 * gap or xs.stop - xs.start > 150 + 2 * gap:
                        continue
                    original = sub_mask[ys, xs] & (labels[ys, xs] == index)
                    count = int(original.sum())
                    if count < 80 or count > 4000:
                        continue
                    seeds = sub_scan[ys, xs] & original
                    if not seeds.any():
                        continue
                    yy, xx = np.where(original)
                    miny = int(yy.min()) + ys.start + sub_y0
                    maxy = int(yy.max()) + ys.start + sub_y0
                    minx = int(xx.min()) + xs.start + sub_x0
                    maxx = int(xx.max()) + xs.start + sub_x0
                    box_w = maxx - minx
                    box_h = maxy - miny
                    if box_w > 150 or box_h > 140 or box_w < 36 or box_h < 28:
                        continue
                    red_hits = int((sub_red[ys, xs] & original).sum())
                    pink_hits = int((sub_pink[ys, xs] & original).sum())
                    white_count = box_count(miny, maxy + 1, minx, maxx + 1, "white")
                    style = None
                    if red_hits >= max(40, count // 3):
                        if white_count >= 25:
                            style = '红福袋'
                    else:
                        gold_count = box_count(miny, maxy + 1, minx, maxx + 1, "gold")
                        classic = (
                            46 <= box_w <= 100 and 46 <= box_h <= 110
                            and box_w <= box_h * 1.45 and box_h <= box_w * 1.55
                            and count >= box_w * box_h * 0.27
                            and gold_count >= 25
                        )
                        if classic:
                            style = '紫福袋'
                        elif pink_hits >= max(40, count // 3):
                            pouch_count = box_count(miny, maxy + 1, minx, maxx + 1, "pouch")
                            upper_y = miny + (maxy - miny) * 3 // 5
                            upper_white = box_count(miny, upper_y + 1, minx, maxx + 1, "white")
                            if (
                                50 <= box_w <= 120 and 48 <= box_h <= 130
                                and box_w <= box_h * 1.7 and box_h <= box_w * 1.85
                                and count >= box_w * box_h * 0.2
                                and pouch_count >= 120
                                and white_count >= 60
                                and upper_white >= 40
                            ):
                                style = '粉福袋'
                    if not style:
                        continue
                    seed_y, seed_x = np.where(seeds)
                    key = int(order[seed_y + ys.start + sub_y0, seed_x + xs.start + sub_x0].min())
                    if best is not None and (key, style_index) >= best[0]:
                        continue
                    center_x = (minx + maxx) // 2 + crop_x0
                    center_y = (miny + maxy) // 2 + crop_y0
                    best = (
                        (key, style_index),
                        style,
                        center_x * 1080 // ratio_x,
                        center_y * 2400 // ratio_y,
                    )
                    found_gap = True
            if found_gap:
                break
        if best is None:
            return None
        return best[1], best[2], best[3]

    def check_in_homepage(self):
        """判断是否在首页默认推荐页面"""
        self.cut_pic(50, 2150, 170, 2220, '', 'home_page')
        home_page = self.vision.analyse_pic_word('home_page')
        if "首页" in home_page:
            print("当前页面已在首页")
            return True
        return False

    def cut_pic(self, x_top=1, y_top=1, x_bottom=2, y_bottom=2, target='', cut_pic_name=''):
        """裁剪图片方法"""
        self.screen.cut_pic(
            (x_top * self.resolution_ratio_x // 1080, y_top * self.resolution_ratio_y // 2400),
            (x_bottom * self.resolution_ratio_x // 1080, y_bottom * self.resolution_ratio_y // 2400),
            target,
            cut_pic_name)

    def _light_fraction(self, x_top, y_top, x_bottom, y_bottom):
        """区域内接近白色的像素比例。读不到画面时返回 1，让后面的识别照旧进行。"""
        try:
            frame = self.screen.get_frame()
        except (OSError, ValueError):
            return 1.0
        height, width = frame.shape[:2]
        x0 = max(0, min(width - 1, x_top * self.resolution_ratio_x // 1080))
        y0 = max(0, min(height - 1, y_top * self.resolution_ratio_y // 2400))
        x1 = max(x0 + 1, min(width, x_bottom * self.resolution_ratio_x // 1080))
        y1 = max(y0 + 1, min(height, y_bottom * self.resolution_ratio_y // 2400))
        band = frame[y0:y1, x0:x1]
        if band.size == 0:
            return 1.0
        light = (band[:, :, 0] >= 220) & (band[:, :, 1] >= 220) & (band[:, :, 2] >= 220)
        return float(light.mean())

    def check_have_robot_analyse(self):
        """检查是否存在人机校验。验证弹层是浅色卡片，暗画面先跳过文字识别。"""
        if self._light_fraction(130, 790, 680, 870) >= 0.12:
            self.cut_pic(130, 790, 680, 870, '', 'zhibo_yanzheng')
            result = self.vision.analyse_pic_word('zhibo_yanzheng', 1)
            if "验证" in result:
                print("存在滑动图片人机校验，需要等待完成验证.")
                return 1
            elif "形状相同" in result:
                print("存在点击图片人机校验，需要等待完成验证.")
                return 2
        if self._light_fraction(340, 1415, 700, 1518) >= 0.12:
            self.cut_pic(340, 1415, 700, 1518, '', 'zhibo_yanzheng')
            result = self.vision.analyse_pic_word('zhibo_yanzheng')
            if "开始检测" in result:
                print("存在人脸识别人机校验，需要等待完成验证.")
                return 3
        return False

    def _sheet_top_design(self):
        """当前截图里挡住操作的半屏顶边，返回设计分辨率下的纵坐标。没有则返回 None。"""
        top = self._white_sheet_top()
        if top is not None and top >= self.resolution_ratio_y * 0.20:
            top = self._colored_header_top(top)
            return top * 2400 // max(self.resolution_ratio_y, 1)
        return self._dark_sheet_top_from_frame()

    def check_in_follow_list(self):
        """判断是否界面在我的关注的列表页"""
        self.cut_pic(244, 125, 875, 220, '', 'zhibo_follow_list')
        zhibo_list_title = self.vision.analyse_pic_word('zhibo_follow_list')
        if "关注" in zhibo_list_title and "粉丝" in zhibo_list_title:
            print("当前界面在用户关注列表")
            return True
        return False

    def check_in_zhibo_list(self):
        """检查是否当前在关注的直播列表"""
        self.cut_pic(400, 125, 675, 230, '', 'zhibo_list_title')
        zhibo_list_title = self.vision.analyse_pic_word('zhibo_list_title')
        if "正在直播" in zhibo_list_title:
            print("当前界面已经在关注的直播间列表")
            return True
        self.cut_pic(80, 290, 270, 380, '', 'zhibo_list_title')
        zhibo_list_title = self.vision.analyse_pic_word('zhibo_list_title')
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
        """直播已结束页：标题「直播已结束/已结束」或底部「猜你喜欢」。不在结束页时不刷屏。

        以前每种区域跑 2 种二值化，共 4 次 OCR；现在各区域一次识别即可。
        """
        if refresh:
            self.screen.get_screenshot(self.device_id)
        width = self.resolution_ratio_x
        height = self.resolution_ratio_y
        # 新版结束页标题偏上居中
        title_hits = self.vision.find_matching_keywords(
            ["已结束", "直播结束"],
            x0=int(width * 200 / 1080),
            y0=int(height * 60 / 2400),
            x1=int(width * 880 / 1080),
            y1=int(height * 380 / 2400),
        )
        if title_hits:
            print("当前直播间已关闭")
            return True
        # 带店铺商品时「猜你喜欢」可能偏低，扩大搜索带
        guess_hits = self.vision.find_matching_keywords(
            ["猜你喜欢"],
            x0=int(width * 300 / 1080),
            y0=int(height * 1450 / 2400),
            x1=int(width * 780 / 1080),
            y1=int(height * 2100 / 2400),
        )
        if guess_hits:
            print("当前直播间已关闭")
            return True
        return False

    def _has_say_something(self):
        """底部评论条。商品贴纸会挡住一小段，所以整条左下区域一起认。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        found = self.vision.find_matching_keywords(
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
        found = self.vision.find_matching_keywords(
            ["来了", "关注了", "点赞了", "送出了"],
            x0=0,
            y0=int(height * 0.42),
            x1=int(width * 0.7),
            y1=int(height * 0.86),
        )
        return bool(found)

    def _has_live_close_button(self):
        """直播间右上角的白色关闭叉。搜索页这个角落是空的。

        叉下面经常还有别的白字。不能把这一带所有白点收成一个大框，
        否则叉本身只有三十来像素，整框却被拉高，直播间会被当成不在房里。
        """
        try:
            import numpy as np
            from scipy import ndimage
            image = self.screen.get_frame()
        except (OSError, ImportError, ValueError):
            return False
        height, width = image.shape[:2]
        y0 = int(height * 0.05)
        y1 = int(height * 0.16)
        x0 = width - 110
        x1 = width - 4
        crop = image[y0:y1, x0:x1]
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        spot = (red > 210) & (green > 210) & (blue > 210)
        labels, _count = ndimage.label(spot)
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            pill_h = ys.stop - ys.start
            pill_w = xs.stop - xs.start
            # 搜索页右上角也有二十来像素的白图标。直播间的叉大约 32 像素，更实。
            if not (26 <= pill_w <= 52 and 26 <= pill_h <= 52):
                continue
            if not 0.65 <= pill_w / max(pill_h, 1) <= 1.5:
                continue
            area = int((labels[slices] == index).sum())
            if area >= 280:
                return True
        return False

    def _has_viewer_count(self):
        """关闭按钮左边的在线人数，一般是 1 到 6 位数字。"""
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        texts = self.vision.list_ocr_texts(
            int(width * 0.55),
            int(height * 0.05),
            width - 80,
            int(height * 0.16),
        )
        for text, _cx, _cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if re.fullmatch(r"\d{1,6}(?:\.\d)?万?\+?", compact):
                return True
        return False

    def is_in_live_room(self, refresh=True, check_ended=True):
        """是否在直播间。结束页不算。

        先看右上角关闭叉。商品条挡住「说点什么」、在线人数带「万」时，
        也不能把正在看的直播间判成不在房里。搜索结果页不算。
        check_ended=False：外层刚判定过未结束时跳过，避免重复 OCR。
        """
        if refresh:
            self.screen.get_screenshot(self.device_id)
        if check_ended and self.live_room_ended(refresh=False):
            return False
        # 关闭叉是像素判断，商品条挡住「说点什么」时也能认出直播间。
        # 搜索页的小白图标已经被尺寸滤掉，不能再要求在线人数，否则人数没认出来就从头搜。
        if self._has_live_close_button():
            return True
        if self._has_say_something():
            return True
        if self.is_on_search_result_page(refresh=False):
            return False
        if self._has_live_danmaku():
            return True
        return False

    def is_on_search_page(self, refresh=True):
        """搜索输入页：有「历史记录」或「猜你想搜」。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        found = self.vision.find_matching_keywords(
            ["历史记录", "猜你想搜"],
            x0=0,
            y0=self.resolution_ratio_y * 0.1,
            x1=self.resolution_ratio_x,
            y1=self.resolution_ratio_y * 0.55,
        )
        return bool(found)

    def _search_tab_box(self):
        """搜索结果顶部页签那一条。和点「直播」用同一块，同一张图只识别一次。"""
        height = int(self.resolution_ratio_y)
        width = int(self.resolution_ratio_x)
        return 0, int(height * 0.08), width, int(height * 0.28)

    def _search_tab_keywords(self):
        x0, y0, x1, y1 = self._search_tab_box()
        return self.vision.find_matching_keywords(
            ["综合", "直播", "商品", "视频", "店铺", "历史记录"],
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
        )

    def is_on_search_result_page(self, refresh=True):
        """搜索结果页：顶部页签里有「综合」，或同时有「直播」和「商品」。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        tabs = self._search_tab_keywords()
        if "历史记录" in tabs:
            return False
        return "综合" in tabs or ("直播" in tabs and "商品" in tabs)

    def search_field_text(self):
        """搜索框里正在搜的词。页签在更下面，不收进这块。"""
        height = int(self.resolution_ratio_y)
        width = int(self.resolution_ratio_x)
        texts = self.vision.list_ocr_texts(
            int(width * 0.08),
            int(height * 0.045),
            int(width * 0.72),
            int(height * 0.125),
        )
        parts = []
        for text, _cx, _cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if not compact or compact in ("搜索", "取消", "返回"):
                continue
            if re.fullmatch(r"[\d:：]+", compact):
                continue
            parts.append(compact)
        return "".join(parts)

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

    def list_search_history(self, refresh=True):
        """识别搜索历史关键词，返回 [(词, 像素x, 像素y), ...]。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        x0, y0, x1, y1 = self._pixel_region(20, 280, 1060, 780)
        texts = self.vision.list_ocr_texts(x0, y0, x1, y1)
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

    def _live_tab_point(self):
        """直播页签的点击位置。

        页签常被粘成「综合视频直播」一整条。点整段中心会落在「视频」上，
        所以只认单独的「直播」，否则按这两个字在整段里的位置来点。
        """
        x0, y0, x1, y1 = self._search_tab_box()
        regions = self.vision.list_ocr_regions(x0, y0, x1, y1)
        exact = []
        merged = []
        other_tabs = ("综合", "视频", "用户", "商品", "店铺", "团购", "音乐", "话题")
        for text, left, top, right, bottom in regions:
            compact = re.sub(r"\s+", "", text or "")
            if "直播" not in compact:
                continue
            height = bottom - top
            if height <= 0 or height > self.resolution_ratio_y * 0.08:
                continue
            cy = (top + bottom) / 2
            if compact == "直播":
                exact.append((cy, right - left, (left + right) / 2, cy))
                continue
            if not any(word in compact for word in other_tabs):
                continue
            index = compact.find("直播")
            char_width = (right - left) / max(len(compact), 1)
            tap_x = left + (index + 1) * char_width
            merged.append((len(compact), tap_x, cy))
        if exact:
            exact.sort(key=lambda item: (item[0], item[1]))
            return exact[0][2], exact[0][3]
        if merged:
            merged.sort()
            return merged[0][1], merged[0][2]
        return None

    def _search_content_texts(self):
        """搜索结果内容区的文字。空状态和在播角标共用这一次识别。"""
        height = int(self.resolution_ratio_y)
        width = int(self.resolution_ratio_x)
        # 页签大约在 16% 以上。账号名贴在页签下面、直播封面上面，从 28% 起会把这行裁掉。
        return self.vision.list_ocr_texts(0, int(height * 0.17), width, int(height * 0.92))

    def _content_says_no_live(self, texts):
        needles = ("暂无直播", "没有找到", "暂无内容", "暂无相关", "没有相关")
        for text, _cx, _cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if any(needle in compact for needle in needles):
                return True
        return False

    def _search_live_empty(self, refresh=False):
        """直播页签是否显示暂无在播。"""
        if refresh:
            self.screen.get_screenshot(self.device_id)
        return self._content_says_no_live(self._search_content_texts())

    @staticmethod
    def _longest_true_run(flags):
        """最长的一段连续 True。没有就返回 None。"""
        best = None
        start = None
        for index, flag in enumerate(list(flags) + [False]):
            if flag and start is None:
                start = index
            elif not flag and start is not None:
                if best is None or index - start > best[1] - best[0]:
                    best = (start, index)
                start = None
        return best

    def _shop_product_gutter(self, image):
        """店铺卡上，直播封面和右侧商品之间的深色竖缝。

        缝在画面偏右，左边是一整块封面。双列直播的中缝更靠中间，这里不把那边当成商品栏。
        """
        height, width = image.shape[:2]
        y0 = int(height * 0.42)
        y1 = int(height * 0.78)
        if y1 <= y0:
            return None
        lum = image[y0:y1].astype(np.int16).mean(axis=(0, 2))
        dark = lum < 42
        gutter = None
        for start, stop in self._true_runs(dark):
            run_w = stop - start
            if not (16 <= run_w <= 100 and start > width * 0.55):
                continue
            left = lum[max(0, start - 80):start]
            right = lum[stop:min(width, stop + 80)]
            if left.size == 0 or right.size == 0:
                continue
            if left.mean() > 55 and right.mean() > 35:
                gutter = start
                break
        return gutter

    @staticmethod
    def _true_runs(flags):
        runs = []
        start = None
        for index, flag in enumerate(list(flags) + [False]):
            if flag and start is None:
                start = index
            elif not flag and start is not None:
                runs.append((start, index))
                start = None
        return runs

    def _find_pink_live_pills(self):
        """按颜色找粉色「直播中」胶囊。

        综合结果里它贴在头像上沿，大约 100×40。直播页签封面上是「购物车 + 直播中」，
        同一台 1080 宽的屏幕上大约 190×60，比头像胶囊宽，整页 OCR 也经常认不出。
        返回 [(说明, 点击x, 点击y), ...]，靠上的在前。头像胶囊的点击点在胶囊下方的头像中心。
        封面上的胶囊点它自己的中心。点到胶囊下面会落到促销图，打开旁边的商品。
        """
        try:
            from scipy import ndimage
            image = self.screen.get_frame()
        except (OSError, ImportError, ValueError):
            return []
        full_h, full_w = image.shape[:2]
        y_min = int(full_h * 0.26)
        y_max = int(full_h * 0.92)
        band = image[y_min:y_max]
        red = band[:, :, 0].astype(np.int16)
        green = band[:, :, 1].astype(np.int16)
        blue = band[:, :, 2].astype(np.int16)
        # 实测胶囊约 (240, 40, 130)，和头像粉框、红色封面分开
        mask = (red > 200) & (green < 110) & (blue > 70) & ((red - green) > 90)
        height, width = full_h, full_w
        gutter = self._shop_product_gutter(image)
        labels, _count = ndimage.label(mask)
        pills = []
        scale = width / 1080
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            component = labels[ys, xs] == index
            row_counts = component.sum(axis=1)
            col_counts = component.sum(axis=0)
            if row_counts.size == 0 or int(row_counts.max()) < 40 * scale:
                continue
            row_peak = int(row_counts.max())
            col_peak = int(col_counts.max())
            row_run = self._longest_true_run(row_counts >= max(12 * scale, int(row_peak * 0.28)))
            col_run = self._longest_true_run(col_counts >= max(6 * scale, int(col_peak * 0.25)))
            if row_run is None or col_run is None:
                continue
            y0, y1 = row_run
            x0, x1 = col_run
            pill_h = y1 - y0
            pill_w = x1 - x0
            # 头像胶囊大约 100×40。直播页签封面上的「购物车 + 直播中」大约 190×60。
            if not (70 * scale <= pill_w <= 240 * scale and 28 * scale <= pill_h <= 72 * scale):
                continue
            area = int(component[y0:y1, x0:x1].sum())
            if area < pill_w * pill_h * 0.45:
                continue
            cx = xs.start + (x0 + x1) // 2
            cy = ys.start + (y0 + y1) // 2 + y_min
            # 右侧商品图上的红块不是直播入口
            if gutter is not None and cx >= gutter:
                continue
            ys_stop = ys.start + y1 + y_min
            # 头像上的胶囊更窄，贴在左上头像里；封面右上角的更宽
            if pill_w <= 130 * scale and cx < width * 0.45:
                tap_x = cx
                tap_y = min(height - 8, ys_stop + pill_h // 2)
                label = "头像上的直播中"
            else:
                tap_x = cx
                tap_y = min(height - 8, cy)
                label = "封面上的直播中"
            pills.append((tap_y, label, tap_x, tap_y))
        pills.sort()
        return [(label, tap_x, tap_y) for _sort_y, label, tap_x, tap_y in pills]

    def _badges_from_texts(self, texts):
        """内容区里所有在播角标，靠上的在前。"""
        strong = []
        weak = []
        for text, cx, cy in texts:
            compact = re.sub(r"\s+", "", text or "")
            if not compact:
                continue
            # 「直播间同价」「加入了直播间」里有「直播」，但不是在播标记。
            if "直播中" in compact or "正在直播" in compact or compact.upper() == "LIVE":
                strong.append((text, cx, cy))
                continue
            if compact in ("直播", "Live", "live"):
                weak.append((text, cx, cy))
        candidates = strong or weak
        candidates.sort(key=lambda item: item[2])
        return candidates

    def _badge_from_texts(self, texts):
        """从已经识别好的内容区文字里挑在播角标。"""
        candidates = self._badges_from_texts(texts)
        return candidates[0] if candidates else None

    def live_badge_candidates(self):
        """全部在播标记。粉色胶囊在前，文字角标补在后面。"""
        pills = self._find_pink_live_pills()
        texts = self._search_content_texts()
        extra = []
        for text, cx, cy in self._badges_from_texts(texts):
            if any(abs(cx - px) < 50 and abs(cy - py) < 90 for _label, px, py in pills):
                continue
            extra.append((text, cx, cy))
        return list(pills) + extra

    def _find_search_live_badge(self):
        """在搜索结果内容区找在播标记。优先粉色胶囊，OCR 作为补充。"""
        pills = self._find_pink_live_pills()
        if pills:
            return pills[0]
        return self._badge_from_texts(self._search_content_texts())

    def _top_signature(self):
        """顶部一条的粗略亮度。直播间和搜索页差得很远，用来判断画面有没有换掉。"""
        try:
            frame = self.screen.get_frame()
        except (OSError, ValueError):
            return None
        height = frame.shape[0]
        band = frame[int(height * 0.03):int(height * 0.20), ::6]
        if band.size == 0:
            return None
        parts = np.array_split(band, 4, axis=1)
        return tuple(int(part.mean()) // 5 * 5 for part in parts)

    @staticmethod
    def _signature_changed(before, after):
        if not before or not after:
            return True
        return sum(abs(left - right) for left, right in zip(before, after)) >= 80

    def read_anchor_name(self):
        """读直播间左上角的名字，用来对上关注名单。"""
        self.cut_pic(120, 90, 820, 230, "", "anchor_name")
        text = re.sub(r"\s+", "", self.vision.analyse_pic_word("anchor_name") or "")
        print(f"当前直播间名称：{text or '未识别'}")
        return text

    def check_zhibo_list_have_zhibo(self):
        """检查直播列表是否存在直播的内容"""
        self.screen.get_screenshot(self.device_id)
        try:
            frame = self.screen.get_frame()
            height, width = frame.shape[:2]
            x = 290 * self.resolution_ratio_x // 1080
            y = 490 * self.resolution_ratio_y // 2400
            if not (0 <= x < width and 0 <= y < height):
                return False
            red, green, blue = (int(v) for v in frame[y, x, :3])
            if red == 255 and green == 255 and blue == 255:
                print('直播间列表为空')
                return False
            print('直播间列表存在直播的内容')
            return True
        except (OSError, ValueError, IndexError) as exc:
            print(exc)
            return False

    def check_zhibo_have_popup(self):
        """判断直播间是否弹出了节假日红包弹窗"""
        self.cut_pic(425, 880, 660, 960, '', 'zhibo_hongbao')
        zhibo_list_title = self.vision.analyse_pic_word('zhibo_hongbao', 1)
        if "最高金额" in zhibo_list_title:
            print("直播间有红包弹窗")
            return True
        return False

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

    def _white_sheet_top(self):
        """抽屉和直播画面的分界，返回这条横边的纵坐标。没有则返回 None。

        不看抽屉是什么颜色。横边要跨过大部分屏宽，下面左右两边仍是同一块面板，
        并往下延伸一段。底部那条商品栏、普通直播画面没有这条边。
        """
        try:
            image = self.screen.get_frame()
            height, width = image.shape[:2]
            if height < 400 or width < 400:
                return None
            x0 = int(width * 0.10)
            x1 = int(width * 0.90)
            y0 = int(height * 0.16)
            y1 = int(height * 0.72)
            if y0 >= y1 or x0 >= x1:
                return None
            step = 2
            band = image[y0:y1:step, x0:x1:4].astype(np.int16)
            if band.shape[0] < 24:
                return None
            luma = band.mean(axis=2)
            delta = np.abs(luma[1:] - luma[:-1])
            span = (delta > 20).mean(axis=1)
            strength = delta.mean(axis=1)
            left = image[:, int(width * 0.02):int(width * 0.10):2].astype(np.int16).mean(axis=1)
            right = image[:, int(width * 0.90):int(width * 0.98):2].astype(np.int16).mean(axis=1)
            run = int(height * 0.16)
            for index in range(6, len(span) - 2):
                if span[index] < 0.48 or strength[index] < 14:
                    continue
                top = int(y0 + (index + 1) * step)
                bottom = min(height - 4, top + run)
                if bottom - top < int(run * 0.8):
                    continue
                left_run = left[top + 6:bottom:3]
                right_run = right[top + 6:bottom:3]
                if len(left_run) < 8:
                    continue
                left_drift = float(np.abs(left_run - left_run.mean()).mean())
                right_drift = float(np.abs(right_run - right_run.mean()).mean())
                side_gap = abs(float(left_run.mean() - right_run.mean()))
                if left_drift > 18 or right_drift > 18 or side_gap > 28:
                    continue
                above = float(image[max(0, top - 40):max(1, top - 4), x0:x1:6].astype(np.int16).mean())
                below = float(image[top + 8:top + 40, x0:x1:6].astype(np.int16).mean())
                if abs(above - below) < 12:
                    continue
                return top
        except (OSError, ValueError, ImportError) as exc:
            print(exc)
        return None

    def _mark_is_close_x(self, mask):
        """小叉：四角和中心有笔画，四边中点比较空。圆圈和感叹号不是。"""
        height, width = mask.shape[:2]
        if not (14 <= width <= 44 and 14 <= height <= 44):
            return False
        if not 0.72 <= width / max(height, 1) <= 1.4:
            return False
        fill = float(mask.mean())
        if not 0.16 <= fill <= 0.62:
            return False
        corner_h = max(height // 4, 1)
        corner_w = max(width // 4, 1)

        def fraction(y0, y1, x0, x1):
            piece = mask[y0:y1, x0:x1]
            if piece.size == 0:
                return 0.0
            return float(piece.mean())

        corners = (
            fraction(0, corner_h, 0, corner_w),
            fraction(0, corner_h, width - corner_w, width),
            fraction(height - corner_h, height, 0, corner_w),
            fraction(height - corner_h, height, width - corner_w, width),
        )
        mid_y0 = max(height // 2 - corner_h // 2, 0)
        mid_x0 = max(width // 2 - corner_w // 2, 0)
        center = fraction(mid_y0, mid_y0 + corner_h, mid_x0, mid_x0 + corner_w)
        sides = (
            fraction(0, corner_h, mid_x0, mid_x0 + corner_w),
            fraction(height - corner_h, height, mid_x0, mid_x0 + corner_w),
            fraction(mid_y0, mid_y0 + corner_h, 0, corner_w),
            fraction(mid_y0, mid_y0 + corner_h, width - corner_w, width),
        )
        if min(corners) < 0.12 or center < 0.12:
            return False
        return float(np.mean(sides)) < float(np.mean(corners)) * 0.9

    def _sheet_close_point(self, top):
        """抽屉顶栏右侧的关闭叉，返回实际像素。说明圆圈和省略号不要。"""
        try:
            from scipy import ndimage
            frame = self.screen.get_frame()
        except (OSError, ValueError, ImportError):
            return None
        height, width = frame.shape[:2]
        x0 = int(width * 0.76)
        x1 = min(width - 2, int(width * 0.985))
        y0 = max(0, int(top) + 6)
        y1 = min(height - 2, int(top) + int(height * 0.10))
        if y0 >= y1 or x0 >= x1:
            return None
        crop = frame[y0:y1, x0:x1]
        luma = crop.astype(np.int16).mean(axis=2)
        background = float(np.median(luma))
        if background >= 150:
            mark = luma < min(background - 45, 130)
        else:
            mark = luma > max(background + 45, 185)
        labels, count = ndimage.label(mark)
        if count == 0:
            return None
        best = None
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            glyph = labels[ys, xs] == index
            if not self._mark_is_close_x(glyph):
                continue
            center_x = x0 + (xs.start + xs.stop) // 2
            center_y = y0 + (ys.start + ys.stop) // 2
            # 越靠右、越靠上越像关闭
            rank = center_x * 3 - center_y
            if best is None or rank > best[0]:
                best = (rank, center_x, center_y)
        if best is None:
            return None
        return best[1], best[2]

    def _colored_header_top(self, top):
        """白底上沿上面如果还有一整条彩头，返回彩头真正的顶边。没有则返回原上沿。

        带货榜是上粉下白。白名单体的横边在页签下面，正上方仍是榜单标题和页签。
        彩头顶边是画面中部从直播突然变亮的那一条。
        """
        try:
            frame = self.screen.get_frame()
        except (OSError, ValueError):
            return int(top)
        height, width = frame.shape[:2]
        top = int(top)
        if top < int(height * 0.22):
            return top
        x0 = int(width * 0.34)
        x1 = int(width * 0.66)
        center = frame[:, x0:x1].astype(np.int16).mean(axis=(1, 2))
        best_y = top
        best_jump = 0.0
        start = int(height * 0.12) + 12
        for y in range(start, top - 16):
            above = float(center[y - 12:y].mean())
            below = float(center[y:y + 12].mean())
            jump = below - above
            if jump > best_jump and below > 110 and above < below - 40:
                best_jump = jump
                best_y = y
        if best_jump < 48 or top - best_y < 36:
            return top
        return best_y

    def _skin_fraction(self, patch):
        """一块画面里有多少像皮肤。主播的脸又平又亮，不能当成空白去点。"""
        red = patch[:, :, 0].astype(np.int16)
        green = patch[:, :, 1].astype(np.int16)
        blue = patch[:, :, 2].astype(np.int16)
        # 橙色领券按钮蓝很少，不能算进脸上
        skin = (
            (red > 150) & (red < 256)
            & (green > 80) & (green < 220)
            & (blue > 70) & (blue < 200)
            & (red > green + 12) & (red > blue + 15)
            & ((red - blue) < 120)
            & (green + 8 > blue)
        )
        if skin.size == 0:
            return 1.0
        return float(skin.mean())

    def _blank_above_sheet(self, top):
        """抽屉上沿上方的直播画面，用来点空白关闭。返回实际像素。

        左上头像的空白底、店名和主播的脸都很平，按「最平的一块」去点会点开头像。
        从画面右侧往左找，躲开这些地方，也躲开又平又亮的彩头页签。
        """
        frame = self.screen.get_frame()
        height, width = frame.shape[:2]
        top = int(self._colored_header_top(top))
        chrome = int(height * 0.18)
        y_above = max(12, top - 36)
        if y_above > chrome + 28:
            span = y_above - chrome
            click_y = y_above - min(span // 3, int(height * 0.06))
        else:
            click_y = y_above
        click_y = min(click_y, top - 24)
        click_y = max(int(height * 0.08), click_y)
        window = 36
        avatar_x = int(width * 0.24)
        avatar_y = int(height * 0.18)

        def acceptable(x, y):
            if y < 0 or x < 0 or y + window >= height or x + window >= width:
                return False
            center_x = x + window // 2
            center_y = y + window // 2
            # 左上角头像，连同它的空白底
            if center_x < avatar_x and center_y < avatar_y:
                return False
            # 右上角在线人数和直播间关闭
            if center_x > width * 0.84 and center_y < height * 0.16:
                return False
            patch = frame[y:y + window, x:x + window]
            values = patch.astype(np.int16)
            mean = float(values.mean())
            if mean > 168 or mean < 16:
                return False
            red = values[:, :, 0]
            green = values[:, :, 1]
            blue = values[:, :, 2]
            # 「5元」「领券」这种橙色按钮，点了会再开一层
            orange = (red > 190) & (green < 180) & (blue < 140) & (red > green + 40) & (red > blue + 70)
            if float(orange.mean()) > 0.12:
                return False
            # 白底按钮，比如「入会领券」。头像的空白底也是这种白。
            white = (red > 220) & (green > 220) & (blue > 220)
            if float(white.mean()) > 0.06:
                return False
            if self._skin_fraction(patch) > 0.12:
                return False
            # 头发贴着脸，小窗本身不像皮肤，但周围是头
            around = frame[
                max(0, y - 40):min(height, y + window + 40),
                max(0, x - 40):min(width, x + window + 40),
            ]
            if self._skin_fraction(around) > 0.08:
                return False
            return True

        def scan(y):
            y = int(y)
            for x in range(int(width * 0.84) - window, int(width * 0.18), -14):
                if acceptable(x, y):
                    return x + window // 2, y + window // 2
            return None

        rows = [click_y - window // 2]
        for delta in (-int(height * 0.045), -int(height * 0.09), int(height * 0.035)):
            shifted = click_y - window // 2 + delta
            if int(height * 0.08) <= shifted <= top - window - 8:
                rows.append(shifted)
        found = []
        for row in rows:
            point = scan(row)
            if point:
                found.append(point)
        if found:
            # 同一侧能点时，优先靠右，离左上头像更远
            found.sort(key=lambda point: (point[0], point[1]))
            return found[-1]
        return int(width * 0.72), max(int(height * 0.10), min(click_y, top - 30))

    def _gift_sheet_top(self):
        """礼物列表的顶边。整宽突然变黑，并一直盖到屏幕底部，右下角有「赠送」。

        普通直播间只有最底下一窄条是暗的，没有这条中部的边。
        福袋详情是紫色，不走这里。
        """
        try:
            frame = self.screen.get_frame()
        except (OSError, ValueError):
            return None
        height, width = frame.shape[:2]
        x0 = int(width * 0.06)
        x1 = int(width * 0.94)
        y0 = int(height * 0.30)
        y1 = int(height * 0.64)
        if y0 >= y1 or x0 >= x1:
            return None
        band = frame[y0:y1, x0:x1:4]
        red = band[:, :, 0].astype(np.int16)
        green = band[:, :, 1].astype(np.int16)
        blue = band[:, :, 2].astype(np.int16)
        # 接近纯黑。紫色福袋底蓝比红高，排除掉。
        dark = (red < 48) & (green < 48) & (blue < 62) & (blue < red + 22)
        ratios = dark.mean(axis=1)
        for index in range(8, len(ratios) - 10):
            if ratios[index] < 0.82:
                continue
            if float(ratios[index - 8:index].mean()) > 0.18:
                continue
            if float(ratios[index:index + 10].mean()) < 0.75:
                continue
            top = y0 + index
            lower_end = int(height * 0.93)
            if top >= lower_end:
                continue
            lower = frame[top:lower_end, x0:x1:6]
            lr = lower[:, :, 0].astype(np.int16)
            lg = lower[:, :, 1].astype(np.int16)
            lb = lower[:, :, 2].astype(np.int16)
            if float(((lr < 72) & (lg < 72) & (lb < 85)).mean()) < 0.55:
                continue
            if not self._has_gift_send_button(frame, top):
                continue
            return top
        return None

    def _has_gift_send_button(self, frame, top):
        """礼物列表右下角的粉色「赠送」。比底部爱心宽，避免把爱心当成礼物抽屉。"""
        height, width = frame.shape[:2]
        y0 = max(top + 80, int(height * 0.70))
        y1 = int(height * 0.96)
        x0 = int(width * 0.60)
        x1 = int(width * 0.99)
        if y0 >= y1 or x0 >= x1:
            return False
        crop = frame[y0:y1, x0:x1]
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        pink = (red > 200) & (green < 140) & (blue > 60) & (blue < 200) & (red > green + 60)
        if pink.size == 0 or float(pink.mean(axis=1).max()) < 0.32:
            return False
        return True

    def recharge_sheet_open(self):
        """下半屏是充值页：大块白底，并且写着钻石不足、宝石不足或充值并送出。"""
        try:
            frame = self.screen.get_frame()
        except (OSError, ValueError):
            return False
        height, width = frame.shape[:2]
        y0 = int(height * 0.46)
        y1 = int(height * 0.90)
        x0 = int(width * 0.08)
        x1 = int(width * 0.92)
        if y0 >= y1 or x0 >= x1:
            return False
        band = frame[y0:y1:3, x0:x1:3]
        red = band[:, :, 0]
        green = band[:, :, 1]
        blue = band[:, :, 2]
        white = (red > 236) & (green > 236) & (blue > 236)
        if float(white.mean()) < 0.28:
            return False
        found = self.vision.find_matching_keywords(
            ["钻石不足", "宝石不足", "充值并送出"],
            x0=0,
            y0=int(height * 0.40),
            x1=width,
            y1=int(height * 0.96),
        )
        return bool(found)

    def _open_member_close_point(self, top):
        """抽屉右上角的关闭叉，返回实际像素坐标。没有叉则返回 None。"""
        return self._sheet_close_point(top)

    def _looks_like_exhibition_hall(self):
        """展馆是上深下木色的大半屏。普通直播画面很少同时有这两块。"""
        try:
            image = self.screen.get_frame()
        except (OSError, ValueError):
            return False
        height, width = image.shape[:2]
        x0 = int(width * 0.12)
        x1 = int(width * 0.88)
        y0 = int(height * 0.28)
        y1 = int(height * 0.82)
        if y0 >= y1 or x0 >= x1:
            return False
        band = image[y0:y1:8, x0:x1:12].astype(np.int16)
        if band.size == 0:
            return False
        red, green, blue = band[:, :, 0], band[:, :, 1], band[:, :, 2]
        dark = (red < 75) & (green < 75) & (blue < 100)
        wood = (
            (red > 90) & (red < 210) & (green > 40) & (green < 150) & (blue < 110)
            & (red > green + 15) & (green > blue)
        )
        dark_rows = int((dark.mean(axis=1) >= 0.72).sum())
        wood_rows = int((wood.mean(axis=1) >= 0.55).sum())
        return dark_rows >= 3 and wood_rows >= 4

    def _read_fudai_regions(self, top_y):
        """按详情顶边裁内容和倒计时"""
        top_y = top_y or 1000
        self.cut_pic(180, top_y + 300, 1020, top_y + 620, '', 'fudai_content')
        self.cut_pic(60, top_y + 160, 1020, top_y + 360, '', 'fudai_countdown')
        content = self.vision.analyse_pic_word('fudai_content', 1) or ''
        time_text = self.vision.analyse_pic_word('fudai_countdown', 2) or ''
        return content, time_text

    def find_pink_comment_button(self):
        """当前截图里粉色参与按钮的中心，返回实际像素坐标。没有则返回 None"""
        try:
            image = self.screen.get_frame()
        except (OSError, ValueError) as exc:
            print(exc)
            return None
        height, width = image.shape[:2]
        y0 = int(height * 0.68)
        y1 = int(height * 0.93)
        x0 = int(width * 0.06)
        x1 = int(width * 0.94)
        if y0 >= y1 or x0 >= x1:
            return None
        band = image[y0:y1:2, x0:x1:4]
        red = band[:, :, 0].astype(np.int16)
        green = band[:, :, 1].astype(np.int16)
        blue = band[:, :, 2].astype(np.int16)
        pink = (
            (red > 220) & (green > 30) & (green < 170) & (blue > 70) & (blue < 200)
            & (red > green + 70) & (red > blue)
        )
        if not pink.any():
            return None
        columns = np.arange(pink.shape[1], dtype=np.int32)
        counts = pink.sum(axis=1)
        last_idx = np.where(pink, columns, -1).max(axis=1)
        first_idx = np.where(pink, columns, pink.shape[1]).min(axis=1)
        span = (last_idx - first_idx) * 4
        good = np.flatnonzero((counts >= 30) & (span >= width * 0.55))
        if good.size == 0:
            return None
        bands = []
        for index in good.tolist():
            y = y0 + index * 2
            xs = (x0 + int(first_idx[index]) * 4, x0 + int(last_idx[index]) * 4)
            if bands and y - bands[-1][1] <= 6:
                bands[-1][1] = y
                bands[-1][2] = xs
            else:
                bands.append([y, y, xs])
        chosen = max(bands, key=lambda item: item[1] - item[0])
        if chosen[1] - chosen[0] < 36:
            return None
        left, right = chosen[2]
        return (left + right) // 2, (chosen[0] + chosen[1]) // 2

    def _read_button_text(self, point):
        """读取粉色按钮上的文字，不做二值化，避免白字被洗掉"""
        _, cy = point
        frame = self.screen.get_frame()
        height, width = frame.shape[:2]
        top = max(0, cy - 70)
        bottom = min(height, cy + 70)
        self.screen.cut_pic((int(width * 0.12), top), (int(width * 0.88), bottom), '', 'attend_button')
        return self.vision.analyse_pic_word('attend_button', 0) or ''

    def draw_result_popup(self):
        """开奖结果卡片。标题不在固定小框里、弹窗略微上下移动时也能认出来。

        返回 None，或字典 kind、button、agreement_y。
        kind 为 miss、coupon、unknown、win。
        button 是 (文字, 像素x, 像素y)，没有认到按钮时为 None。
        agreement_y 是设计分辨率下「已阅读」那一行的纵坐标，中奖领奖用。
        只认屏幕中部的大字。左边弹幕里偶尔出现的「没有抽中」不算。
        2026 年的未中奖卡片标题是「未中奖，好运在路上」，按钮是白底红字「我知道了」。
        旧卡片仍是「没有抽中 / 没抽中福袋」或「抽中福袋」。
        """
        found = self._draw_result_from_band()
        if found:
            return found
        return self._legacy_draw_result_popup()

    def _draw_band_size(self):
        """开奖卡片用截图像素来定位。分辨率和实际画面不一致时，不能把标题裁到区域外。"""
        frame = None
        getter = getattr(self.screen, "get_frame", None)
        if getter is not None:
            try:
                frame = getter()
            except (OSError, AttributeError, ValueError):
                frame = None
        shape = getattr(frame, "shape", None)
        if shape is not None and len(shape) >= 2 and shape[0] > 1 and shape[1] > 1:
            return int(shape[1]), int(shape[0])
        return max(int(self.resolution_ratio_x), 1), max(int(self.resolution_ratio_y), 1)

    def _draw_result_from_band(self):
        """在卡片常出现的中部区域里找标题和按钮，并带上可点击的中心。"""
        width, height = self._draw_band_size()
        regions = self.vision.list_ocr_regions(
            int(width * 0.12),
            int(height * 0.10),
            int(width * 0.88),
            int(height * 0.78),
        )
        items = []
        for text, left, top, right, bottom in regions:
            compact = re.sub(r"\s+", "", text or "")
            if not compact:
                continue
            items.append({
                "text": compact,
                "cx": (left + right) / 2,
                "cy": (top + bottom) / 2,
            })

        def centered(item):
            return width * 0.28 <= item["cx"] <= width * 0.72

        titles = [item for item in items if centered(item)]

        def lowest(words):
            found = [item for item in titles if any(word in item["text"] for word in words)]
            if not found:
                return None
            found.sort(key=lambda item: item["cy"])
            return found[-1]

        # 「没抽中福袋」「未中奖」里也有「抽中」「中奖」，必须先认未中。
        miss_words = (
            "未中奖", "没有中奖", "没中奖",
            "没有抽中", "没抽中", "未抽中",
            "好运在路上", "送你一个好运气", "擦肩而过", "祝你一句祝福", "很遗憾",
        )
        miss = next(
            (item for item in titles if any(word in item["text"] for word in miss_words)),
            None,
        )
        if miss:
            coupon = lowest(("领取并使用",))
            know = lowest(("我知道了", "知道了"))
            if coupon:
                kind, button = "coupon", coupon
            elif know:
                kind, button = "miss", know
            else:
                kind, button = "unknown", None
            return {
                "kind": kind,
                "button": None if button is None else (button["text"], int(button["cx"]), int(button["cy"])),
                "agreement_y": None,
            }
        win_words = ("恭喜你中奖", "恭喜中奖", "恭喜获得", "中奖啦", "抽中福袋")
        win = next(
            (item for item in titles if any(word in item["text"] for word in win_words)),
            None,
        )
        if not win:
            return None
        agreement = lowest(("已阅读",))
        agreement_y = None
        if agreement:
            agreement_y = int(agreement["cy"] * 2400 / height)
        claim = lowest(("去领奖", "立即领取", "领取奖品"))
        return {
            "kind": "win",
            "button": None if claim is None else (claim["text"], int(claim["cx"]), int(claim["cy"])),
            "agreement_y": agreement_y,
        }

    def _legacy_draw_result_popup(self):
        """原来的小裁剪。大区域没认出字时，固定位置的卡片仍按旧结果处理。"""
        self.cut_pic(350, 655, 740, 755, '', 'lucky_draw_result')
        lucky_draw_result = self.vision.analyse_pic_word('lucky_draw_result') or ""
        if any(word in lucky_draw_result for word in (
            "未中奖", "没有中奖", "没中奖", "没有抽中", "没抽中", "未抽中",
            "好运在路上", "擦肩而过", "祝你一句祝福",
        )):
            self.cut_pic(340, 1200, 730, 1350, '', 'no_award_confirm')
            no_award_confirm = self.vision.analyse_pic_word('no_award_confirm') or ""
            if "我知道了" in no_award_confirm or "知道了" in no_award_confirm:
                kind = "miss"
            elif "领取并使用" in no_award_confirm:
                kind = "coupon"
            else:
                kind = "unknown"
            return {"kind": kind, "button": None, "agreement_y": None}
        if any(word in lucky_draw_result for word in ("抽中福袋", "恭喜你中奖", "恭喜中奖", "恭喜获得")):
            for y in (1438, 1490):
                self.cut_pic(280, y - 30, 660, y + 30, '', 'have_read_user_agreement')
                have_read_user_agreement = self.vision.analyse_pic_word('have_read_user_agreement') or ""
                if "已阅读" in have_read_user_agreement:
                    return {"kind": "win", "button": None, "agreement_y": y}
            return {"kind": "win", "button": None, "agreement_y": None}
        return None

    def check_lucky_draw_result(self):
        """判定福袋抽奖的结果。1 未中，2 优惠券，3 未中但按钮未知，其它真值是中奖协议行的纵坐标。"""
        self.screen.get_screenshot(self.device_id)
        popup = self.draw_result_popup()
        self._draw_popup = popup
        if not popup:
            return False
        kind = popup["kind"]
        if kind == "miss":
            return 1
        if kind == "coupon":
            return 2
        if kind == "unknown":
            return 3
        print("恭喜中奖了！")
        # 没有「已阅读」时也要当成中奖。返回 False 会让这场开奖根本不记入历史。
        return popup.get("agreement_y") or "win"

    def check_have_reward_notice_confirm(self):
        """判断是否有领奖的二次确认提醒"""
        self.screen.get_screenshot(self.device_id)
        self.cut_pic(370, 1350, 680, 1440, '', 'reward_notice_confirm')  # 提醒领取奖品的弹窗
        reward_notice_confirm = self.vision.analyse_pic_word('reward_notice_confirm', 1)
        if "我知道了" in reward_notice_confirm:
            print("存在奖品领取提醒")
            return True
        return False

    def check_in_order_confirm_page(self):
        """判断是否在中奖下单后的购买成功的页面"""
        self.screen.get_screenshot(self.device_id)
        self.cut_pic(370, 120, 700, 220, '', 'order_confirm')  # 提醒领取奖品的弹窗
        order_confirm = self.vision.analyse_pic_word('order_confirm')
        if "购买成功" in order_confirm:
            print("福袋商品下单成功！")
            return True
        return False

    def check_stop_charging(self):
        """针对vivo设备，判断长时间连接弹出停止充电的弹窗"""
        self.cut_pic(225, 1951, 865, 2051, '', 'charging_stop_notice')
        charging_stop_notice = self.vision.analyse_pic_word('charging_stop_notice')
        if "充电" in charging_stop_notice:
            print("设备弹出停止充电提醒！")
            return True
        return False

    def _find_live_like_button(self):
        """底部工具条上的粉色爱心。购物车更扁，不点。"""
        try:
            from scipy import ndimage
            frame = self.screen.get_frame()
        except (OSError, ImportError, ValueError):
            return None
        height, width = frame.shape[:2]
        y0 = int(height * 0.84)
        y1 = int(height * 0.97)
        x0 = int(width * 0.40)
        x1 = int(width * 0.99)
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return None
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        pink = (
            (red > 190) & (green > 40) & (green < 160) & (blue > 80) & (blue < 210)
            & (red > green + 50) & (red > blue)
        )
        labels, _count = ndimage.label(pink)
        candidates = []
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            pill_h = ys.stop - ys.start
            pill_w = xs.stop - xs.start
            if not (24 <= pill_w <= 72 and 32 <= pill_h <= 80):
                continue
            if pill_h < pill_w * 0.85:
                continue
            area = int((labels[slices] == index).sum())
            if area < 180:
                continue
            cx = x0 + (xs.start + xs.stop) // 2
            cy = y0 + (ys.start + ys.stop) // 2
            # 最右边的粉色礼物盒偏红，爱心偏紫。别把赠送当成点赞。
            if cx > width * 0.90:
                continue
            if int(frame[min(height - 1, cy), min(width - 1, cx), 2]) < 105:
                continue
            candidates.append((cx, cy, area))
        if not candidates:
            return None
        # 同一颗爱心可能被高光拆成两块，先收成一颗，再取最靠右的
        groups = []
        for cx, cy, area in sorted(candidates, key=lambda item: item[2], reverse=True):
            if any(abs(cx - other_x) <= 40 and abs(cy - other_y) <= 40 for other_x, other_y, _area in groups):
                continue
            groups.append((cx, cy, area))
        cx, cy, _area = max(groups, key=lambda item: item[0])
        return cx, cy

    def find_pink_send_pill(self, top, bottom):
        """输入框右侧的粉色发送块。调用方已经把范围收在键盘上方那一行。"""
        try:
            from scipy import ndimage
            frame = self.screen.get_frame()
        except (OSError, ImportError, ValueError):
            return None
        height, width = frame.shape[:2]
        y0 = max(0, min(int(top), height - 1))
        y1 = max(y0 + 1, min(int(bottom), height))
        x0 = int(width * 0.62)
        x1 = width
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return None
        red = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        blue = crop[:, :, 2].astype(np.int16)
        pink = (
            (red > 200) & (green < 130) & (blue < 180)
            & (red > green + 70) & (red > blue + 30)
        )
        labels, _count = ndimage.label(pink)
        best = None
        for index, slices in enumerate(ndimage.find_objects(labels), start=1):
            if slices is None:
                continue
            ys, xs = slices
            pill_h = ys.stop - ys.start
            pill_w = xs.stop - xs.start
            if not (70 <= pill_w <= 280 and 36 <= pill_h <= 130):
                continue
            if pill_w < pill_h * 0.85:
                continue
            area = int((labels[slices] == index).sum())
            if area < pill_w * pill_h * 0.45:
                continue
            cx = x0 + (xs.start + xs.stop) // 2
            cy = y0 + (ys.start + ys.stop) // 2
            if cx < width * 0.70:
                continue
            if best is None or area > best[2]:
                best = (cx, cy, area)
        if best is None:
            return None
        return best[0], best[1]

    def _comment_panel_open(self):
        """评论列表或键盘还盖在直播间上。单凭「发送」两个字不够，避免误按返回退出直播。"""
        if self._white_sheet_top() is not None:
            return True
        if self._has_say_something():
            return False
        height = self.resolution_ratio_y
        width = self.resolution_ratio_x
        found = self.vision.find_matching_keywords(
            ["发送", "表情"],
            x0=int(width * 0.45),
            y0=int(height * 0.35),
            x1=width,
            y1=int(height * 0.98),
        )
        return "发送" in found or "表情" in found

