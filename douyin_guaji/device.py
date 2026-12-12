"""把截屏、操作、文字识别装成一次挂机会话。

新代码请直接用 Screen、Actions、Vision。DeviceController 只是旧入口，
方法会转到对应的那一块，行为与拆分前一致。
"""
from douyin_guaji.actions import Actions
from douyin_guaji.paths import load_setting, remember_device_offsets
from douyin_guaji.screen import Screen
from douyin_guaji.vision import Vision


class DeviceSession:
    """一次挂机用到的三块能力：截屏、操作、文字识别。"""

    def __init__(self):
        self.screen = Screen()
        self.actions = Actions()
        self.vision = Vision(self.screen)

    def close(self):
        """关掉文字识别进程，丢掉当前画面。"""
        self.vision.close()
        self.screen.close()


class DeviceController:
    """旧的总入口。截屏、点击、识别已经拆开，这里按原方法名转发。"""

    def __init__(self):
        session = DeviceSession()
        self.screen = session.screen
        self.actions = session.actions
        self.vision = session.vision

    def close(self):
        """关掉 OCR 子进程，释放原生内存。"""
        self.vision.close()
        self.screen.close()

    def load_config(self, key="contains_want"):
        """从应用数据目录的 settings.json 读取一项。"""
        return load_setting(key)

    def update_config_with_offsets(self, device_offsets=None):
        """把新设备的偏移值记到软件设置里，不覆盖已有记录。"""
        return remember_device_offsets(device_offsets)

    def __getattr__(self, name):
        for part in (self.vision, self.screen, self.actions):
            if name in dir(part):
                return getattr(part, name)
        raise AttributeError(name)
