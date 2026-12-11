"""手机连接、截图、点击和文字识别。入口是项目根目录的 main.py。"""
import os

# 必须在加载 Paddle 之前设置。默认分配器只进不出，长时间识别会把内存越占越大。
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
os.environ.setdefault("FLAGS_eager_delete_tensor_gb", "0.0")
os.environ.setdefault("FLAGS_memory_fraction_of_eager_deletion", "1.0")
os.environ.setdefault("FLAGS_fast_eager_deletion_mode", "1")
os.environ.setdefault("FLAGS_use_mkldnn", "0")

from paddleocr import PaddleOCR
import gc
import subprocess
from datetime import datetime, timedelta
import time
from PIL import Image
import numpy as np
import logging
import re
import random

from douyin_guaji.paths import PIC_DIR, TARGET_PIC_DIR

# 窗口程序里跑 adb 时不要弹出黑控制台。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args, check=False, capture=False, text=False):
    """执行命令，不弹控制台窗口。"""
    kwargs = {
        "args": args,
        "check": check,
        "creationflags": _NO_WINDOW,
    }
    if capture:
        kwargs["capture_output"] = True
        kwargs["text"] = text
    else:
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    return subprocess.run(**kwargs)


def _adb(args, check=False):
    """执行 adb，不把传输进度打到控制台。"""
    return _run(args, check=check)


def _quiet_ocr_logs():
    for name in ("ppocr", "paddle", "paddleocr"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _command_output(args):
    """执行命令并取回文本。用完即关闭管道，避免长时间运行漏掉句柄。"""
    if isinstance(args, str):
        args = args.split()
    result = _run(args, capture=True)
    return result.stdout.decode("utf-8", errors="replace")


# 已开 FLAGS_allocator_strategy=auto_growth，不必再高频整机重建。
# 轻量 GC 压 Python 侧；原生内存仍会涨，隔较久再重建一次。
_OCR_GC_EVERY = 40
_OCR_REBUILD_EVERY = 200


class DeviceController:
    """手机侧操作：ADB、截图、OCR、配置读写。"""
    def __init__(self):
        self._ocr_calls = 0
        self._create_ocr()

    def _create_ocr(self):
        _quiet_ocr_logs()
        from douyin_guaji.paths import ocr_model_dirs

        options = {"show_log": False, "enable_mkldnn": False, "use_angle_cls": False}
        det_dir, rec_dir = ocr_model_dirs()
        if det_dir is not None and rec_dir is not None:
            options["det_model_dir"] = str(det_dir)
            options["rec_model_dir"] = str(rec_dir)
        self.ocr = PaddleOCR(**options)
        _quiet_ocr_logs()
        self._ocr_calls = 0

    def _release_ocr(self):
        """销毁识别器，把 Paddle 占住的原生内存还回去。静默执行，避免刷屏。"""
        engine = self.ocr
        self.ocr = None
        del engine
        gc.collect()
        self._create_ocr()

    def _recognize(self, image):
        try:
            return self.ocr.ocr(image, cls=False)
        finally:
            self._ocr_calls += 1
            if self.ocr is None:
                return
            # 先轻量回收；满阈值再重建（重建会重新加载模型，较慢）
            if self._ocr_calls % _OCR_GC_EVERY == 0:
                gc.collect()
            if self._ocr_calls >= _OCR_REBUILD_EVERY:
                self._release_ocr()

    def select_device(self):
        """选择需要连接的设备"""
        totalstring = _command_output(["adb", "devices"])
        # print(totalstring)
        pattern = r'(\b(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?::[0-9]+)?|[A-Za-z0-9]{8,})\b)\s*device\b'
        devicelist = re.findall(pattern, totalstring)
        # devicelist = re.compile(r'(\w*)\s*device\b').findall(totalstring)
        devicenum = len(devicelist)
        if devicenum == 0:
            print("当前无设备连接电脑,请检查设备连接情况!")
            return False
        elif devicenum == 1:
            print("当前有一台设备连接，编号:%s." % devicelist[0])
            return devicelist[0]
        else:
            print("当前存在多台设备连接，请选择一台")
            choices = []
            for i in range(devicenum):
                modestring = _command_output(
                    ["adb", "-s", devicelist[i], "shell", "getprop", "ro.product.device"]
                ).strip()
                label = "%s:%s---%s" % (i + 1, devicelist[i], modestring)
                print(label)
                choices.append((i + 1, devicelist[i], label))
            from douyin_guaji.control import choose_device

            chosen = choose_device(choices)
            if chosen:
                return chosen
            return choices[0][1]

    def get_screenshot(self, device_id, path='pic', _retry=True):
        """截图3个adb命令需要2S左右的时间"""
        save_dir = PIC_DIR if path == 'pic' else TARGET_PIC_DIR
        save_dir.mkdir(parents=True, exist_ok=True)
        try:
            _adb(['adb', '-s', device_id, 'shell', 'screencap', '-p', '/sdcard/DCIM/screenshot.png'], check=True)
            _adb(['adb', '-s', device_id, 'pull', '/sdcard/DCIM/screenshot.png', str(save_dir)], check=True)
            print("获取屏幕截图")
            return True
        except Exception:
            if not _retry:
                print("获取屏幕截图失败")
                return False
            _adb(['adb', '-s', device_id, 'shell', 'screencap', '-p', '/sdcard/DCIM/screenshot1.png'])
            _adb(['adb', '-s', device_id, 'shell', 'mv', '/sdcard/DCIM/screenshot1.png', '/sdcard/DCIM/screenshot.png'])
            return self.get_screenshot(device_id, path, _retry=False)

    def get_current_hour(self):
        """获取当前的时间小时数"""
        time_hour = datetime.now().strftime('%H')
        print("当前时间{}点".format(time_hour))
        return int(time_hour)

    def click_confirm(self, device_id):
        """点击确认键"""
        _adb(["adb", "-s", device_id, "shell", "input", "keyevent", "66"])
        print("点击确认键")

    def click_back(self, device_id):
        """点击返回键"""
        _adb(["adb", "-s", device_id, "shell", "input", "keyevent", "4"])
        print("点击返回键")

    def get_battery_level(self, device_id):
        """获取设备电量信息"""
        battery_info_string = _command_output(
            ["adb", "-s", device_id, "shell", "dumpsys", "battery"]
        )
        location = re.search(r'level:\s*(\d+)', battery_info_string or '')
        if not location:
            print("未读到电量，按100继续")
            return 100
        battery_level = int(location.group(1))
        print("设备当前电量为{}".format(battery_level))
        return battery_level

    def get_device_resolution(self, device_id):
        """获取设备分辨率"""
        resolution_info_string = _command_output(
            ["adb", "-s", device_id, "shell", "wm", "size"]
        )
        match = re.search(r'Physical size: (\d+)x(\d+)', resolution_info_string)
        if match:
            width = int(match.group(1))
            height = int(match.group(2))
            print("设备分辨率为：{}*{}".format(width, height))
            return width, height
        raise ValueError("Could not find resolution in adb output")

    def save_reward_pic(self, device_id):
        PIC_DIR.mkdir(parents=True, exist_ok=True)
        timepic = datetime.now().strftime('%Y-%m-%d-%H-%M-%S')
        reward_path = PIC_DIR / f"{timepic}.png"
        _adb(['adb', '-s', device_id, 'shell', 'screencap', '-p', '/sdcard/DCIM/screenshot.png'], check=True)
        _adb(['adb', '-s', device_id, 'pull', '/sdcard/DCIM/screenshot.png', str(reward_path)], check=True)
        _adb(['adb', '-s', device_id, 'shell', 'rm', '/sdcard/DCIM/screenshot.png'])
        print("中奖了，点击领奖，保存中奖图片{}.png".format(timepic))

    def cut_pic(self, left_up=(0, 63), right_down=(1080, 1620), target='', name=''):
        """裁剪图片，获取需要的区域小图片方便识别"""
        base = PIC_DIR if target in ('', False) else PIC_DIR / target
        base.mkdir(parents=True, exist_ok=True)
        filename = 'cut.png' if name == '' else f'{name}.png'
        try:
            with Image.open(base / 'screenshot.png') as pic:
                pic.crop((left_up[0], left_up[1], right_down[0], right_down[1])).save(base / filename)
        except OSError as exc:
            print(f"裁剪截图失败：{exc}")
            return False
        return True

    def _ocr_items(self, x0=0, y0=0, x1=None, y1=None):
        """识别当前截图的一块区域，返回文字条目和裁剪左上角。没有文字时条目为空。"""
        with Image.open(PIC_DIR / 'screenshot.png') as source:
            img = source.convert('RGB')
            width, height = img.size
            if x1 is None:
                x1 = width
            if y1 is None:
                y1 = height
            x0 = max(0, min(int(x0), width - 1))
            y0 = max(0, min(int(y0), height - 1))
            x1 = max(x0 + 1, min(int(x1), width))
            y1 = max(y0 + 1, min(int(y1), height))
            crop = img.crop((x0, y0, x1, y1))
            array = np.array(crop)
            crop.close()
            img.close()
            result = self._recognize(array)
            del array
        if not result or result == [None] or not result[0]:
            return [], x0, y0
        return result[0], x0, y0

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

    def find_text_center(self, keywords, x0=0, y0=0, x1=None, y1=None, prefer='bottom'):
        """在当前截图里查找关键词，返回文字中心（实际像素坐标）。
        prefer='bottom' 取最靠下更宽的；prefer='top' 取最靠上的。
        """
        items, x0, y0 = self._ocr_items(x0, y0, x1, y1)
        if not items:
            return None
        best = None
        compact_keywords = [re.sub(r'\s+', '', keyword) for keyword in keywords if keyword]
        for item in items:
            parsed = self._ocr_line(item)
            if not parsed:
                continue
            text, cx, cy, box_width = parsed
            cx += x0
            cy += y0
            compact_text = re.sub(r'\s+', '', text)
            if not any(keyword in compact_text for keyword in compact_keywords):
                continue
            if prefer == 'top':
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
        compact_keywords = [(keyword, re.sub(r'\s+', '', keyword)) for keyword in keywords if keyword]
        found = []
        for item in items:
            parsed = self._ocr_line(item)
            if not parsed:
                continue
            compact_text = re.sub(r'\s+', '', parsed[0])
            for keyword, compact_keyword in compact_keywords:
                if keyword not in found and compact_keyword in compact_text:
                    found.append(keyword)
        return found

    def analyse_pic_word(self, picname='', change_color=0):
        """识别图像中的文字, change_color=1或2为不同的二值化模式，其他不做处理"""
        filename = 'cut.png' if picname == '' else f'{picname}.png'
        try:
            with Image.open(PIC_DIR / filename) as source:
                gray = source.convert('L')
                img = gray
                if change_color == 1:
                    img = gray.point(lambda x: 0 if x < 128 else 255)  # 二值化
                elif change_color == 2:
                    img = gray.point(lambda x: 0 if x < 180 else 255)  # 二值化
                try:
                    img_np = np.array(img)
                finally:
                    if img is not gray:
                        img.close()
                    gray.close()
                result = self._recognize(img_np)
                del img_np
        except OSError as exc:
            print(f"识别截图失败：{exc}")
            return ''
        return self.extract_ocr_content(result) or ''

    def extract_ocr_content(self, content):
        """对OCR识别到的内容进行取值和拼接，变成完整的一段内容。没有文字时返回空字符串。"""
        if not content or content == [None]:
            return ''
        lines = content[0] if isinstance(content, (list, tuple)) else None
        if not lines:
            return ''
        extracted_content = []
        for item in lines:
            parsed = self._ocr_line(item)
            if parsed and parsed[0]:
                extracted_content.append(parsed[0])
        return ''.join(extracted_content)

    def delay(self, seconds=1):
        """分段等待，方便中途暂停或重新开始。暂停期间不计时。"""
        from douyin_guaji.control import checkpoint

        remaining = max(0, float(seconds))
        while remaining > 0:
            checkpoint()
            step = min(0.2, remaining)
            time.sleep(step)
            remaining -= step

    def random_delay(self, min_seconds=1, max_seconds=100):
        """等待随机的时长"""
        random_wait_seconds = random.randint(min_seconds, max_seconds)
        print("随机等待{}秒.".format(random_wait_seconds))
        self.delay(random_wait_seconds)

    def check_countdown(self, last_time='', quiet=False):
        """对倒计时时间进行转化，变成秒存储。quiet 时格式不对不打印，方便先确认参与状态"""
        def fail():
            if not quiet:
                print("时间格式异常")
            return False

        try:
            text = last_time or ''
            matched = re.search(r'(\d{1,2})\s*[:：]\s*(\d{2})', text)
            fen = re.search(r'(\d{1,2})\s*分\s*(\d{1,2})\s*秒', text)
            if matched:
                minutes = int(matched.group(1))
                seconds = int(matched.group(2))
            elif fen:
                minutes = int(fen.group(1))
                seconds = int(fen.group(2))
            else:
                # 只接受短文本里的纯数字，避免把整段弹幕里的数字拼成时间
                compact = re.sub(r'\s+', '', text)
                digits = ''.join(char for char in compact if char.isdigit())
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
            # 转换为总秒数
            total_seconds = minutes * 60 + seconds
            print("剩余总秒数：", total_seconds)
            if total_seconds > 900:  # 如果识别到的分钟大于15，说明识别异常了，按15分钟处理
                total_seconds = 890
            # datetime.strptime(in_time, '%H:%M')
            # time_obj = datetime.strptime(in_time, '%H:%M')
            # print("转换后的时间格式：", time_obj)
            now = datetime.now()
            future_time = now + timedelta(seconds=total_seconds)
            # 将到期时间转换为时间戳
            future_timestamp = future_time.timestamp()
            future_datetime = datetime.fromtimestamp(future_timestamp)
            # 将datetime对象格式化为通常的时间格式
            formatted_future_time = future_datetime.strftime('%Y-%m-%d %H:%M:%S')
            print("预计开奖时间：", formatted_future_time)
            return total_seconds, future_timestamp
        except ValueError:
            if not quiet:
                print("输入的字符串不是有效的时间格式")
            return False

    def swipe(self, device_id, left_up_x=0, left_up_y=0, right_down_x=1080, right_down_y=1500, steps=200):
        """划动屏幕。touchscreen 源才能被直播间的上下滑手势稳定接住。"""
        _adb([
            "adb", "-s", device_id, "shell", "input", "touchscreen", "swipe",
            str(left_up_x), str(left_up_y), str(right_down_x), str(right_down_y), str(steps),
        ])

    def click(self, device_id, x=500, y=500):
        """点击坐标位置"""
        _adb(["adb", "-s", device_id, "shell", "input", "tap", str(x), str(y)])

    def input_text(self, device_id: str, text: str):
        """输入文本"""
        try:
            _adb(["adb", "-s", device_id, "shell", "input", "text", text])
        except Exception:
            _adb(["adb", "-s", device_id, "shell", "input", "text", "good!"])

    def clear_focused_text(self, device_id, times=40):
        """把当前输入框里的字删掉。"""
        _adb(["adb", "-s", device_id, "shell", "input", "keyevent", "123"])
        if times > 0:
            _adb(["adb", "-s", device_id, "shell", "input", "keyevent", *["67"] * times])

    def open_url(self, device_id, url):
        """用系统打开一个链接，用来进抖音搜索。"""
        _adb([
            "adb", "-s", device_id, "shell", "am", "start",
            "-a", "android.intent.action.VIEW", "-d", url,
        ])

    def input_unicode(self, device_id, text):
        """输入中文。先写入手机剪贴板再粘贴，不行再交给输入法。"""
        import shlex

        quoted = shlex.quote(text or "")
        for command in (
            f"cmd clipboard set-text {quoted}",
            f"cmd clipboard set {quoted}",
        ):
            result = _run(
                ["adb", "-s", device_id, "shell", command],
                capture=True,
                text=True,
            )
            output = f"{result.stdout or ''}{result.stderr or ''}"
            if result.returncode == 0 and "Error" not in output and "Exception" not in output and "Unknown" not in output:
                _adb(["adb", "-s", device_id, "shell", "input", "keyevent", "279"])
                return True
        result = _run(
            ["adb", "-s", device_id, "shell", "am", "broadcast", "-a", "ADB_INPUT_TEXT", "--es", "msg", text],
            capture=True,
            text=True,
        )
        output = f"{result.stdout or ''}{result.stderr or ''}"
        if "result=" in output:
            return True
        if text and text.isascii():
            self.input_text(device_id, text)
            return True
        print(f"无法把「{text}」输入到手机")
        return False

    def get_douyin_package_name(self, device_id):
        """获取抖音app的包名"""
        try:
            output = _command_output(
                ["adb", "-s", device_id, "shell", "pm", "list", "packages"]
            )
            for line in output.splitlines():
                if "aweme" in line and ":" in line:
                    return line.split(":", 1)[1].strip()
        except Exception as e:
            print(f"获取包名时出错: {e}")
        return None

    def get_douyin_activity_name(self, device_id, package_name):
        try:
            output = _command_output(
                ["adb", "-s", device_id, "shell", "dumpsys", "package", package_name]
            )
            for line in output.splitlines():
                if "activity" in line and package_name in line:
                    parts = line.split()
                    if len(parts) > 1:
                        return parts[1]
        except Exception as e:
            print(f"获取活动名时出错: {e}")
        return None

    def start_douyin_app(self, device_id):
        """启动抖音"""
        try:
            # 运行 adb 命令启动应用（指定设备）
            package_name = self.get_douyin_package_name(device_id)
            component = self.get_douyin_activity_name(device_id, package_name)
            cmd = ['adb', '-s', device_id, 'shell', 'am', 'start', '-n', component]
            _adb(cmd)
            print(f"已在设备 {device_id} 启动: {package_name}")
            self.delay(3)
        except Exception as e:
            print(f"启动应用时出错: {e}")

    def stop_douyin_app(self, device_id):
        """强制关闭抖音"""
        try:
            package_name = self.get_douyin_package_name(device_id)
            cmd = ['adb', '-s', device_id, 'shell', 'am', 'force-stop', package_name]
            _adb(cmd)
            print(f"已在设备 {device_id} 关闭: {package_name}")
            self.delay(2)
        except Exception as e:
            print(f"关闭应用时出错: {e}")

    def load_config(self, key="contains_want"):
        """从应用数据目录的 settings.json 读取一项。"""
        from douyin_guaji.paths import load_settings

        settings = load_settings()
        default = {} if key == "device_offsets" else []
        value = settings.get(key, default)
        return default if value is None else value

    def update_config_with_offsets(self, device_offsets=None):
        """把新设备的偏移值记到软件设置里，不覆盖已有记录。"""
        from douyin_guaji.paths import load_settings, save_settings

        if not device_offsets:
            return False
        settings = load_settings()
        existing_map = settings.get("device_offsets") or {}
        if not isinstance(existing_map, dict):
            existing_map = {}
        new_entries = {
            device_id: offset
            for device_id, offset in device_offsets.items()
            if device_id not in existing_map
        }
        if not new_entries:
            return False
        existing_map.update(new_entries)
        settings["device_offsets"] = existing_map
        save_settings(settings)
        return True

