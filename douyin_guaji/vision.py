"""文字识别：只读当前截图，返回文字和位置。不点击，也不负责截屏。"""
import os

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "2")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

import re
from datetime import datetime, timedelta

import numpy as np
from PIL import Image

from douyin_guaji.ocr_worker import OcrClient
from douyin_guaji.paths import PIC_DIR


class Vision:
    """对 Screen 里的当前帧做 OCR。同一帧同一区域只识别一次。"""

    def __init__(self, screen):
        self.screen = screen
        self._ocr = OcrClient()
        self._ocr_cache = {}
        screen.on_frame_cleared(self._drop_cache)

    def close(self):
        """关掉 OCR 子进程，释放原生内存。"""
        self._ocr_cache = {}
        self._ocr.close(silent=True)

    def _drop_cache(self):
        self._ocr_cache = {}

    def _recognize(self, image):
        return self._ocr.recognize(image)

    def _ocr_items(self, x0=0, y0=0, x1=None, y1=None):
        """识别当前截图的一块区域，返回文字条目和裁剪左上角。没有文字时条目为空。"""
        frame = self.screen.get_frame()
        height, width = frame.shape[:2]
        if x1 is None:
            x1 = width
        if y1 is None:
            y1 = height
        x0 = max(0, min(int(x0), width - 1))
        y0 = max(0, min(int(y0), height - 1))
        x1 = max(x0 + 1, min(int(x1), width))
        y1 = max(y0 + 1, min(int(y1), height))
        cache_key = (self.screen.frame_id, x0, y0, x1, y1)
        cached = self._ocr_cache.get(cache_key)
        if cached is not None:
            return cached
        crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
        result = self._recognize(crop)
        del crop
        if not result or result == [None] or not result[0]:
            parsed = ([], x0, y0)
        else:
            parsed = (result[0], x0, y0)
        self._ocr_cache[cache_key] = parsed
        return parsed

    def _ocr_line(self, item):
        """拆一条识别结果。空结果或结构不完整时返回 None。"""
        if not item or not isinstance(item, (list, tuple)) or len(item) < 2:
            return None
        box, payload = item[0], item[1]
        if not box or not payload:
            return None
        if isinstance(payload, (list, tuple)):
            if not payload or payload[0] is None:
                return None
            text = str(payload[0])
        else:
            text = str(payload)
        if not text or not isinstance(box, (list, tuple)):
            return None
        try:
            cx = int(sum(point[0] for point in box) / 4)
            cy = int(sum(point[1] for point in box) / 4)
            width = max(point[0] for point in box) - min(point[0] for point in box)
        except (TypeError, IndexError, ZeroDivisionError):
            return None
        return text, cx, cy, width

    def list_ocr_texts(self, x0=0, y0=0, x1=None, y1=None):
        """识别区域文字，返回 [(文字, 中心x, 中心y), ...]，坐标为实际像素。"""
        items, x0, y0 = self._ocr_items(x0, y0, x1, y1)
        results = []
        for item in items:
            parsed = self._ocr_line(item)
            if not parsed:
                continue
            text, cx, cy, _width = parsed
            results.append((text, cx + x0, cy + y0))
        return results

    def list_ocr_regions(self, x0=0, y0=0, x1=None, y1=None):
        """识别区域文字，返回 [(文字, 左, 上, 右, 下), ...]，坐标为实际像素。"""
        items, origin_x, origin_y = self._ocr_items(x0, y0, x1, y1)
        regions = []
        for item in items:
            if not item or not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            box = item[0]
            parsed = self._ocr_line(item)
            if not parsed or not box:
                continue
            try:
                left = min(point[0] for point in box) + origin_x
                right = max(point[0] for point in box) + origin_x
                top = min(point[1] for point in box) + origin_y
                bottom = max(point[1] for point in box) + origin_y
            except (TypeError, IndexError):
                continue
            regions.append((parsed[0], left, top, right, bottom))
        return regions

    def find_text_center(self, keywords, x0=0, y0=0, x1=None, y1=None, prefer="bottom"):
        """在当前截图里查找关键词，返回文字中心（实际像素坐标）。
        prefer='bottom' 取最靠下更宽的；prefer='top' 取最靠上的。
        """
        items, x0, y0 = self._ocr_items(x0, y0, x1, y1)
        if not items:
            return None
        best = None
        compact_keywords = [re.sub(r"\s+", "", keyword) for keyword in keywords if keyword]
        for item in items:
            parsed = self._ocr_line(item)
            if not parsed:
                continue
            text, cx, cy, box_width = parsed
            cx += x0
            cy += y0
            compact_text = re.sub(r"\s+", "", text)
            if not any(keyword in compact_text for keyword in compact_keywords):
                continue
            if prefer == "top":
                score = (-cy, box_width)
            else:
                # 优先更靠下、更宽的按钮，避开详情里的小字说明
                score = (cy, box_width)
            if best is None or score > best[0]:
                best = (score, text, cx, cy)
        if best is None:
            return None
        return best[1], best[2], best[3]

    def find_matching_keywords(self, keywords, x0=0, y0=0, x1=None, y1=None):
        """一次识别，返回这块区域里实际出现过的关键词"""
        items, _, _ = self._ocr_items(x0, y0, x1, y1)
        if not items:
            return []
        compact_keywords = [(keyword, re.sub(r"\s+", "", keyword)) for keyword in keywords if keyword]
        found = []
        for item in items:
            parsed = self._ocr_line(item)
            if not parsed:
                continue
            compact_text = re.sub(r"\s+", "", parsed[0])
            for keyword, compact_keyword in compact_keywords:
                if keyword not in found and compact_keyword in compact_text:
                    found.append(keyword)
        return found

    def analyse_pic_word(self, picname="", change_color=0):
        """识别图像中的文字, change_color=1或2为不同的二值化模式，其他不做处理。

        优先用刚裁好的内存图，避免再解码一遍 PNG。二值化走数组运算，不再对每个像素调 Python。
        """
        filename = "cut.png" if picname == "" else f"{picname}.png"
        crop = self.screen.crops.get((str(PIC_DIR), filename))
        try:
            if crop is None:
                with Image.open(PIC_DIR / filename) as source:
                    gray = np.asarray(source.convert("L"))
            else:
                gray = np.asarray(Image.fromarray(crop).convert("L"))
            if change_color == 1:
                gray = np.where(gray < 128, 0, 255).astype(np.uint8)
            elif change_color == 2:
                gray = np.where(gray < 180, 0, 255).astype(np.uint8)
            else:
                gray = np.ascontiguousarray(gray)
            result = self._recognize(gray)
        except OSError as exc:
            print(f"识别截图失败：{exc}")
            return ""
        return self.extract_ocr_content(result) or ""

    def extract_ocr_content(self, content):
        """对OCR识别到的内容进行取值和拼接，变成完整的一段内容。没有文字时返回空字符串。"""
        if not content or content == [None]:
            return ""
        lines = content[0] if isinstance(content, (list, tuple)) else None
        if not lines:
            return ""
        extracted_content = []
        for item in lines:
            parsed = self._ocr_line(item)
            if parsed and parsed[0]:
                extracted_content.append(parsed[0])
        return "".join(extracted_content)

    def check_countdown(self, last_time="", quiet=False):
        """对倒计时时间进行转化，变成秒存储。quiet 时格式不对不打印，方便先确认参与状态"""
        def fail():
            if not quiet:
                print("时间格式异常")
            return False

        try:
            text = last_time or ""
            matched = re.search(r"(\d{1,2})\s*[:：]\s*(\d{2})", text)
            fen = re.search(r"(\d{1,2})\s*分\s*(\d{1,2})\s*秒", text)
            if matched:
                minutes = int(matched.group(1))
                seconds = int(matched.group(2))
            elif fen:
                minutes = int(fen.group(1))
                seconds = int(fen.group(2))
            else:
                # 只接受短文本里的纯数字，避免把整段弹幕里的数字拼成时间
                compact = re.sub(r"\s+", "", text)
                digits = "".join(char for char in compact if char.isdigit())
                if len(compact) <= 16 and len(digits) == 3:
                    minutes = int(digits[0])
                    seconds = int(digits[1:])
                elif len(compact) <= 16 and len(digits) >= 4:
                    minutes = int(digits[:2])
                    seconds = int(digits[2:4])
                else:
                    return fail()
            if seconds >= 60 or minutes > 99:
                return fail()
            total_seconds = minutes * 60 + seconds
            print("剩余总秒数：", total_seconds)
            if total_seconds > 900:  # 如果识别到的分钟大于15，说明识别异常了，按15分钟处理
                total_seconds = 890
            now = datetime.now()
            future_time = now + timedelta(seconds=total_seconds)
            future_timestamp = future_time.timestamp()
            future_datetime = datetime.fromtimestamp(future_timestamp)
            formatted_future_time = future_datetime.strftime("%Y-%m-%d %H:%M:%S")
            print("预计开奖时间：", formatted_future_time)
            return total_seconds, future_timestamp
        except ValueError:
            if not quiet:
                print("输入的字符串不是有效的时间格式")
            return False
