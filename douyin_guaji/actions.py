"""操作：点击、滑动、输入、返回，以及启停抖音。

不看画面，也不识别文字。坐标是手机上的实际像素。
"""
import random
import re
import time
from datetime import datetime
from pathlib import Path

from douyin_guaji.adb import adb, command_output, run


class Actions:
    """对手机下手。调用方自己决定点哪里。"""

    def connected_devices(self, timeout=None):
        """当前处于 device 状态的手机，不含未授权的。"""
        totalstring = command_output(["adb", "devices"], timeout=timeout)
        pattern = r"(\b(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?::[0-9]+)?|[A-Za-z0-9]{8,})\b)\s*device\b"
        return re.findall(pattern, totalstring)

    def select_device(self):
        """选择需要连接的设备"""
        from douyin_guaji.control import choose_device, note_device

        devicelist = self.connected_devices()
        devicenum = len(devicelist)
        if devicenum == 0:
            print("当前无设备连接电脑,请检查设备连接情况!")
            return False
        elif devicenum == 1:
            print("当前有一台设备连接，编号:%s." % devicelist[0])
            note_device(devicelist[0])
            return devicelist[0]
        else:
            print("当前存在多台设备连接，请选择一台")
            choices = []
            for i in range(devicenum):
                modestring = command_output(
                    ["adb", "-s", devicelist[i], "shell", "getprop", "ro.product.device"]
                ).strip()
                label = "%s:%s---%s" % (i + 1, devicelist[i], modestring)
                print(label)
                choices.append((i + 1, devicelist[i], label))
            chosen = choose_device(choices)
            if chosen:
                note_device(chosen)
                return chosen
            note_device(choices[0][1])
            return choices[0][1]

    def device_for_shutdown(self):
        """定时关闭用。优先刚才挂机的那台，不弹出选择框。"""
        from douyin_guaji.control import current_device, note_device

        devices = self.connected_devices(timeout=15)
        if not devices:
            print("当前无设备连接电脑，无法退出抖音")
            return False
        preferred = current_device()
        if preferred in devices:
            return preferred
        chosen = devices[0]
        if len(devices) > 1:
            print(f"定时关闭：连接了多台手机，先关闭 {chosen}")
        else:
            print(f"当前有一台设备连接，编号:{chosen}.")
        note_device(chosen)
        return chosen

    def get_current_hour(self):
        """获取当前的时间小时数"""
        time_hour = datetime.now().strftime("%H")
        print("当前时间{}点".format(time_hour))
        return int(time_hour)

    def click_confirm(self, device_id):
        """点击确认键"""
        adb(["adb", "-s", device_id, "shell", "input", "keyevent", "66"])
        print("点击确认键")

    def click_back(self, device_id):
        """点击返回键"""
        adb(["adb", "-s", device_id, "shell", "input", "keyevent", "4"])
        print("点击返回键")

    def get_battery_level(self, device_id):
        """获取设备电量信息"""
        battery_info_string = command_output(
            ["adb", "-s", device_id, "shell", "dumpsys", "battery"]
        )
        location = re.search(r"level:\s*(\d+)", battery_info_string or "")
        if not location:
            print("未读到电量，按100继续")
            return 100
        battery_level = int(location.group(1))
        print("设备当前电量为{}".format(battery_level))
        return battery_level

    def get_device_resolution(self, device_id):
        """获取设备分辨率"""
        resolution_info_string = command_output(
            ["adb", "-s", device_id, "shell", "wm", "size"]
        )
        match = re.search(r"Physical size: (\d+)x(\d+)", resolution_info_string)
        if match:
            width = int(match.group(1))
            height = int(match.group(2))
            print("设备分辨率为：{}*{}".format(width, height))
            return width, height
        raise ValueError("Could not find resolution in adb output")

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

    def swipe(self, device_id, left_up_x=0, left_up_y=0, right_down_x=1080, right_down_y=1500, steps=200):
        """划动屏幕。touchscreen 源才能被直播间的上下滑手势稳定接住。"""
        adb([
            "adb", "-s", device_id, "shell", "input", "touchscreen", "swipe",
            str(left_up_x), str(left_up_y), str(right_down_x), str(right_down_y), str(steps),
        ])

    def click(self, device_id, x=500, y=500):
        """点击坐标位置"""
        adb(["adb", "-s", device_id, "shell", "input", "tap", str(x), str(y)])

    def input_text(self, device_id: str, text: str):
        """输入文本"""
        try:
            adb(["adb", "-s", device_id, "shell", "input", "text", text])
        except Exception:
            adb(["adb", "-s", device_id, "shell", "input", "text", "good!"])

    def clear_focused_text(self, device_id, times=40):
        """把当前输入框里的字删掉。"""
        adb(["adb", "-s", device_id, "shell", "input", "keyevent", "123"])
        if times > 0:
            adb(["adb", "-s", device_id, "shell", "input", "keyevent", *["67"] * times])

    def open_url(self, device_id, url):
        """用系统打开一个链接，用来进抖音搜索。"""
        from douyin_guaji.control import ShutdownRequested, should_abort

        if should_abort():
            raise ShutdownRequested()
        adb([
            "adb", "-s", device_id, "shell", "am", "start",
            "-a", "android.intent.action.VIEW", "-d", url,
        ])

    def show_ime_with_hardware_keyboard(self, device_id, enabled=None):
        """硬键盘在不在时，要不要把底部输入法弹出来。

        不传 enabled 就只读取。评论输入时关掉，字才能直接进输入框，输入法区域不会盖上来。
        """
        if enabled is None:
            output = command_output(
                ["adb", "-s", device_id, "shell", "settings", "get", "secure", "show_ime_with_hard_keyboard"],
                timeout=8,
            )
            value = (output or "").strip()
            return value if value in ("0", "1") else "1"
        adb([
            "adb", "-s", device_id, "shell", "settings", "put", "secure",
            "show_ime_with_hard_keyboard", "1" if enabled else "0",
        ])
        return None

    def _input_with_yadb(self, device_id, text):
        """把中文直接写进当前输入框。

        这台手机的 cmd clipboard 是空命令，粘贴键不会把字送进输入框。
        """
        binary = Path(__file__).resolve().parent / "vendor" / "yadb"
        if not binary.is_file() or not text:
            return False
        pushed = run(
            ["adb", "-s", device_id, "push", str(binary), "/data/local/tmp/yadb"],
            capture=True,
            text=True,
        )
        if pushed.returncode != 0:
            return False
        import shlex

        command = (
            "CLASSPATH=/data/local/tmp/yadb app_process /data/local/tmp "
            f"com.ysbing.yadb.Main -keyboard {shlex.quote(text)}"
        )
        result = run(
            ["adb", "-s", device_id, "shell", command],
            capture=True,
            text=True,
        )
        output = f"{result.stdout or ''}{result.stderr or ''}"
        return result.returncode == 0 and "Copy text:true" in output and "MainException" not in output

    def input_unicode(self, device_id, text):
        """输入中文。优先写进当前输入框，剪贴板不可用时不再假装成功。"""
        if self._input_with_yadb(device_id, text):
            return True
        import shlex

        quoted = shlex.quote(text or "")
        for command in (
            f"cmd clipboard set-text {quoted}",
            f"cmd clipboard set {quoted}",
        ):
            result = run(
                ["adb", "-s", device_id, "shell", command],
                capture=True,
                text=True,
            )
            output = f"{result.stdout or ''}{result.stderr or ''}"
            if "No shell command" in output or "Error" in output or "Exception" in output or "Unknown" in output:
                continue
            if result.returncode == 0:
                adb(["adb", "-s", device_id, "shell", "input", "keyevent", "279"])
                return True
        result = run(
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
            output = command_output(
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
            output = command_output(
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
        from douyin_guaji.control import ShutdownRequested, should_abort

        if should_abort():
            raise ShutdownRequested()
        try:
            package_name = self.get_douyin_package_name(device_id)
            component = self.get_douyin_activity_name(device_id, package_name)
            cmd = ["adb", "-s", device_id, "shell", "am", "start", "-n", component]
            adb(cmd)
            print(f"已在设备 {device_id} 启动: {package_name}")
            self.delay(3)
        except Exception as e:
            print(f"启动应用时出错: {e}")

    def stop_douyin_app(self, device_id):
        """强制关闭抖音"""
        try:
            package_name = self.get_douyin_package_name(device_id)
            cmd = ["adb", "-s", device_id, "shell", "am", "force-stop", package_name]
            adb(cmd)
            print(f"已在设备 {device_id} 关闭: {package_name}")
            self.delay(2)
        except Exception as e:
            print(f"关闭应用时出错: {e}")

    def list_douyin_packages(self, device_id):
        """手机上名称里带 aweme 的包，抖音和极速版都会算上。"""
        output = command_output(
            ["adb", "-s", device_id, "shell", "pm", "list", "packages"],
            timeout=20,
        )
        names = []
        for line in output.splitlines():
            if "aweme" in line and ":" in line:
                name = line.split(":", 1)[1].strip()
                if name and name not in names:
                    names.append(name)
        return names

    def screen_is_on(self, device_id):
        """True 亮屏，False 已熄，None 看不出来。"""
        try:
            output = command_output(
                ["adb", "-s", device_id, "shell", "dumpsys", "power"],
                timeout=8,
            )
        except Exception:
            return None
        if "mWakefulness=Awake" in output:
            return True
        if "mWakefulness=Asleep" in output or "mWakefulness=Dozing" in output:
            return False
        return None

    def lock_screen(self, device_id):
        """熄屏锁屏。先发休眠键；屏幕还亮着再补一次电源键。"""
        run(
            ["adb", "-s", device_id, "shell", "input", "keyevent", "223"],
            timeout=10,
        )
        time.sleep(0.8)
        state = self.screen_is_on(device_id)
        if state is True:
            run(
                ["adb", "-s", device_id, "shell", "input", "keyevent", "26"],
                timeout=10,
            )
            time.sleep(0.5)
            state = self.screen_is_on(device_id)
            if state is True:
                print("已发送锁屏，但这台手机屏幕还亮着")
                return False
        print("已锁屏")
        return True

    def exit_douyin_and_lock(self, device_id):
        """定时关闭：强制退出抖音（含极速版），再熄屏锁屏。返回给界面的一句话。"""
        from douyin_guaji.paths import ensure_dirs

        ensure_dirs()
        stopped = []
        try:
            packages = self.list_douyin_packages(device_id)
            if not packages:
                print("没有找到抖音")
            for name in packages:
                run(
                    ["adb", "-s", device_id, "shell", "am", "force-stop", name],
                    timeout=15,
                )
                stopped.append(name)
                print(f"已退出：{name}")
        except Exception as exc:
            print(f"退出抖音时出错：{exc}")
        try:
            locked = self.lock_screen(device_id)
        except Exception as exc:
            print(f"锁屏时出错：{exc}")
            locked = False
        if stopped and locked:
            return "已关闭"
        if stopped:
            return "未锁屏"
        if locked:
            return "未找到抖音"
        return "关闭失败"
