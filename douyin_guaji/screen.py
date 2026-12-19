"""截屏：把手机画面拿到本机，缓存在内存里，并按区域裁剪。

这里不识别文字，也不点击。
"""
import time
from io import BytesIO

import numpy as np
from PIL import Image

from douyin_guaji.adb import adb, normalize_png_bytes, run
from douyin_guaji.paths import PIC_DIR, TARGET_PIC_DIR

# exec-out 把整张图从 adb.exe 的标准输出拉回来。这条通道在 Windows 上跑久了会把
# adb.exe 打崩并弹出程序错误，崩过之后先改走文件拉取。
_exec_out_skip_until = 0.0
_exec_out_crashes = 0


def _exec_out_allowed():
    return time.monotonic() >= _exec_out_skip_until


def _note_exec_out_ok():
    global _exec_out_crashes
    _exec_out_crashes = 0


def _note_exec_out_crash():
    global _exec_out_skip_until, _exec_out_crashes
    _exec_out_crashes += 1
    pause = 180 if _exec_out_crashes < 3 else 60 * 60
    _exec_out_skip_until = time.monotonic() + pause
    if _exec_out_crashes == 1:
        print("截图时 adb.exe 崩溃，暂时改用拉取，减少报错弹窗")
    elif _exec_out_crashes == 3:
        print("截图通道连续崩溃，一小时内改为拉取屏幕")


class Screen:
    """当前这一帧画面。识别和点击都从这里取像素，但本类不做这两件事。"""

    def __init__(self):
        self._frame = None  # RGB uint8 ndarray，与 screenshot.png 同步
        self.frame_id = 0
        self.crops = {}
        self._listeners = []

    def on_frame_cleared(self, callback):
        """画面作废时通知文字识别丢掉缓存。"""
        self._listeners.append(callback)

    def close(self):
        """丢掉当前帧。"""
        self._frame = None
        self.crops = {}
        self._notify()

    def _notify(self):
        for callback in self._listeners:
            callback()

    def _invalidate_frame(self):
        self._frame = None
        self.crops = {}
        self._notify()

    def _set_frame_from_image(self, image):
        rgb = image.convert("RGB")
        self._frame = np.asarray(rgb, dtype=np.uint8)
        self.frame_id += 1
        self.crops = {}
        self._notify()
        if rgb is not image:
            try:
                rgb.close()
            except Exception:
                pass

    def _set_frame_from_bytes(self, data: bytes):
        with Image.open(BytesIO(data)) as image:
            self._set_frame_from_image(image)

    def _load_frame_from_disk(self):
        path = PIC_DIR / "screenshot.png"
        with Image.open(path) as image:
            self._set_frame_from_image(image)

    def get_frame(self):
        """当前截图的 RGB 数组；没有缓存时从磁盘读一次。"""
        if self._frame is None:
            self._load_frame_from_disk()
        return self._frame

    def _save_screenshot_bytes(self, data: bytes, save_dir):
        data = normalize_png_bytes(data)
        if not data.startswith(b"\x89PNG"):
            raise ValueError("截图数据不是 PNG")
        save_dir.mkdir(parents=True, exist_ok=True)
        target = save_dir / "screenshot.png"
        target.write_bytes(data)
        self._set_frame_from_bytes(data)
        return True

    def _capture_exec_out(self, device_id):
        """一次把屏幕拉回来。这条通道崩溃过就先停用。"""
        if not _exec_out_allowed():
            return None
        result = run(
            ["adb", "-s", device_id, "exec-out", "screencap", "-p"],
            capture=True,
            timeout=15,
        )
        code = result.returncode
        if code is not None and code < 0:
            _note_exec_out_crash()
            return None
        if code == 0 and result.stdout and len(result.stdout) > 1000:
            _note_exec_out_ok()
            return result.stdout
        return None

    def get_screenshot(self, device_id, path="pic", _retry=True):
        """截图。优先 exec-out 一次拉回，失败再退回 shell+pull。"""
        save_dir = PIC_DIR if path == "pic" else TARGET_PIC_DIR
        save_dir.mkdir(parents=True, exist_ok=True)
        self._invalidate_frame()
        try:
            data = self._capture_exec_out(device_id)
            if not data:
                raise RuntimeError("exec-out 截图失败")
            self._save_screenshot_bytes(data, save_dir)
            print("获取屏幕截图")
            return True
        except Exception:
            try:
                adb(
                    ["adb", "-s", device_id, "shell", "screencap", "-p", "/sdcard/DCIM/screenshot.png"],
                    check=True,
                    timeout=20,
                )
                adb(
                    ["adb", "-s", device_id, "pull", "/sdcard/DCIM/screenshot.png", str(save_dir)],
                    check=True,
                    timeout=20,
                )
                self._load_frame_from_disk()
                print("获取屏幕截图")
                return True
            except Exception:
                if not _retry:
                    print("获取屏幕截图失败")
                    return False
                adb(
                    ["adb", "-s", device_id, "shell", "screencap", "-p", "/sdcard/DCIM/screenshot1.png"],
                    timeout=20,
                )
                adb(
                    [
                        "adb", "-s", device_id, "shell", "mv",
                        "/sdcard/DCIM/screenshot1.png", "/sdcard/DCIM/screenshot.png",
                    ],
                    timeout=15,
                )
                return self.get_screenshot(device_id, path, _retry=False)

    def cut_pic(self, left_up=(0, 63), right_down=(1080, 1620), target="", name=""):
        """裁剪图片，优先用内存帧，避免反复解码全图。坐标是实际像素。"""
        base = PIC_DIR if target in ("", False) else PIC_DIR / target
        base.mkdir(parents=True, exist_ok=True)
        filename = "cut.png" if name == "" else f"{name}.png"
        x0, y0 = int(left_up[0]), int(left_up[1])
        x1, y1 = int(right_down[0]), int(right_down[1])
        try:
            frame = self.get_frame()
            height, width = frame.shape[:2]
            x0 = max(0, min(x0, width - 1))
            y0 = max(0, min(y0, height - 1))
            x1 = max(x0 + 1, min(x1, width))
            y1 = max(y0 + 1, min(y1, height))
            crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
            self.crops[(str(base), filename)] = crop
            Image.fromarray(crop).save(base / filename)
        except OSError as exc:
            print(f"裁剪截图失败：{exc}")
            return False
        return True

    def save_reward_pic(self, device_id):
        """另存一张中奖截图，不替换当前帧。"""
        from datetime import datetime

        PIC_DIR.mkdir(parents=True, exist_ok=True)
        timepic = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
        reward_path = PIC_DIR / f"{timepic}.png"
        try:
            data = self._capture_exec_out(device_id)
            if data:
                reward_path.write_bytes(normalize_png_bytes(data))
                print("中奖了，点击领奖，保存中奖图片{}.png".format(timepic))
                return
        except Exception:
            pass
        adb(
            ["adb", "-s", device_id, "shell", "screencap", "-p", "/sdcard/DCIM/screenshot.png"],
            check=True,
            timeout=20,
        )
        adb(
            ["adb", "-s", device_id, "pull", "/sdcard/DCIM/screenshot.png", str(reward_path)],
            check=True,
            timeout=20,
        )
        adb(
            ["adb", "-s", device_id, "shell", "rm", "/sdcard/DCIM/screenshot.png"],
            timeout=15,
        )
        print("中奖了，点击领奖，保存中奖图片{}.png".format(timepic))
