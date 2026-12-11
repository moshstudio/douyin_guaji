"""把 print 收成同一行格式，控制台按类型上色，日志文件保持纯文本。"""
import os
import re
import sys
from datetime import datetime

_LEADING_TIME = re.compile(
    r"^(?:\[\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}:\d{2}\]\s*|\d{2}:\d{2}:\d{2}\s+)"
)
_NOISE = (
    "ppocr DEBUG",
    "ppocr INFO",
    "ppocr WARNING",
    "Namespace(",
    "file pulled",
    "files pulled",
)
_ERROR = ("出错", "失败", "异常", "无设备", "无法", "报错", "Exception", "Traceback", "Error", "Could not", "不正确")
_WARN = ("没匹配", "不满足", "电量较低", "已关闭", "人机", "暂无", "为空", "未找到", "未判定", "时间格式", "没有抽中", "不够", "请检查", "请联系")
_DEBUG = ("获取屏幕截图", "剩余总秒数", "纵坐标", "图标倒计时", "次判定")
_OK = ("恭喜", "已经参与", "已参与", "找到福袋", "详情已打开", "中奖", "福袋内容", "一台设备")
_STEP = ("点击", "上划", "上滑", "下划", "关闭", "切换", "打开", "输入评论", "勾选", "滑轨", "启动")

_LABELS = {
    "DEBUG": "调试",
    "INFO": "信息",
    "OK": "成功",
    "WARN": "警告",
    "ERROR": "错误",
    "STEP": "操作",
}
_COLORS = {
    "DEBUG": "\033[90m",
    "INFO": "\033[96m",
    "OK": "\033[92m",
    "WARN": "\033[93m",
    "ERROR": "\033[91m",
    "STEP": "\033[94m",
}


def enable_ansi(stream):
    """让 Windows 控制台识别颜色码。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        return
    if stream is not None and hasattr(stream, "reconfigure"):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            return


def _normalize(line):
    text = line.strip()
    if not text or any(part in text for part in _NOISE):
        return None
    text = _LEADING_TIME.sub("", text).strip()
    if not text or any(part in text for part in _NOISE):
        return None
    return text


def _heading(message):
    """只看冒号前的说明，避免直播间文案里的词把颜色带偏。"""
    for separator in ("：", ":"):
        if separator in message:
            head = message.split(separator, 1)[0].strip()
            if 0 < len(head) <= 24:
                return head
    return message


def classify(message):
    """按文案判断这条日志属于哪一类。"""
    text = _heading(message)
    if any(word in text for word in _ERROR):
        return "ERROR"
    if any(word in text for word in _WARN):
        return "WARN"
    if any(word in text for word in _DEBUG):
        return "DEBUG"
    if any(word in text for word in _OK):
        return "OK"
    if any(word in text for word in _STEP):
        return "STEP"
    return "INFO"


def _render(level, message, color):
    stamp = datetime.now().strftime("%H:%M:%S")
    label = _LABELS[level]
    plain = f"{stamp}  {label}  {message}"
    if not color:
        return plain
    tag = _COLORS[level]
    if level == "DEBUG":
        body = f"\033[90m{message}\033[0m"
    elif level == "INFO":
        body = message
    else:
        body = f"{tag}{message}\033[0m"
    return f"\033[90m{stamp}\033[0m  {tag}{label}\033[0m  {body}"


class ConsoleLog:
    """按行整理输出：控制台带颜色，日志文件不带颜色码。

    打包后的 exe 不把调试日志打到界面，仍写入日志文件便于排查。
    """

    def __init__(self, console, log_file):
        self.console = console
        self.log_file = log_file
        self._buffer = ""
        self._color = bool(getattr(console, "isatty", lambda: False)()) and not os.environ.get("NO_COLOR")
        self._hide_debug = bool(getattr(sys, "frozen", False))
        self.encoding = getattr(console, "encoding", "utf-8")

    def write(self, data):
        if not data:
            return 0
        self._buffer += data.replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._emit(line)
        return len(data)

    def flush(self):
        if self._buffer.strip():
            pending = self._buffer
            self._buffer = ""
            self._emit(pending)
        self.console.flush()
        if self.log_file is not None and not self.log_file.closed:
            self.log_file.flush()

    def isatty(self):
        return self._color

    def _emit(self, line):
        message = _normalize(line)
        if message is None:
            return
        level = classify(message)
        plain = _render(level, message, color=False)
        if self.log_file is not None and not self.log_file.closed:
            self.log_file.write(plain + "\n")
            self.log_file.flush()
        if level == "DEBUG" and self._hide_debug:
            return
        self.console.write(_render(level, message, color=self._color) + "\n")
        self.console.flush()
