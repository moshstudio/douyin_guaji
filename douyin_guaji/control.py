"""界面按钮控制：暂停、继续、重新开始、切换直播间、定时关闭。

挂机线程在等待时会看到这些状态。
"""
import re
import threading
import time
from datetime import datetime, timedelta


class RestartRequested(Exception):
    """用户要求从头重新挂机。"""


class SwitchRequested(Exception):
    """用户要换到设置里的某个直播间。名字先留在队列里，真正开切时才拿走。"""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


class ShutdownRequested(BaseException):
    """到了设定时间，停止挂机。

    继承 BaseException，是为了穿过抽奖循环里的 except Exception，
    避免被当成普通错误吞掉后继续刷。
    """


_lock = threading.Lock()
_paused = False
_restart = False
_active = False
_chooser = None
_current_room = ""
_switch_to = None
_switch_busy = False
_switch_armed = False
_device_id = ""
_prize = ""
_draw_at = None
_shutdown_at = None
_shutdown_label = ""
_shutdown_stop = False
_shutdown_done = False
_shutdown_result = ""
_cleanup_started = False
_cleanup_thread = None
_schedule_gen = 0


def set_device_chooser(chooser):
    """多台手机时，由界面弹出选择。chooser 接收 [(序号, 设备号, 说明), ...]。"""
    global _chooser
    _chooser = chooser


def choose_device(choices):
    chooser = _chooser
    if chooser is None:
        return None
    return chooser(choices)


def pause():
    global _paused
    with _lock:
        if not _active or _paused:
            return False
        _paused = True
    print("已暂停")
    return True


def resume():
    global _paused
    with _lock:
        if not _paused:
            return False
        _paused = False
    print("已继续挂机")
    return True


def request_restart():
    global _paused, _restart
    with _lock:
        if not _active:
            return False
        _paused = False
        _restart = True
    print("准备重新开始")
    return True


def set_current_room(name):
    """挂机线程上报当前直播间。空字符串表示还没认出。"""
    global _current_room
    text = str(name or "").strip()
    with _lock:
        _current_room = text


def request_switch(name):
    """界面请求换到这个直播间。没在跑也会记下，开始后进入。"""
    global _switch_to
    text = str(name or "").strip()
    if not text:
        return False
    with _lock:
        _switch_to = text
        active = _active
        paused = _paused
    if not active:
        print(f"已选定直播间：{text}，开始后进入")
    elif paused:
        print(f"已选定直播间：{text}，继续后切换")
    else:
        print(f"准备切换到直播间：{text}")
    return True


def pending_switch():
    with _lock:
        return _switch_to


def begin_switch():
    """开始切换。这段时间里不要再被同一个请求打断。"""
    global _switch_busy
    with _lock:
        _switch_busy = True


def end_switch(name=None):
    """切换结束。还是这个请求就清掉；中途又选了别的直播间则留着。"""
    global _switch_to, _switch_busy
    text = str(name or "").strip()
    with _lock:
        if text and _switch_to == text:
            _switch_to = None
        _switch_busy = False


def arm_room_switch(armed):
    """设备偏移找完后再响应切换，避免初始化做到一半被拉去别的直播间。"""
    global _switch_armed
    with _lock:
        _switch_armed = bool(armed)


def room_caption(state):
    """主界面「当前直播间」那一行。返回文字和样式：room、pending、muted。"""
    room = str(state.get("room") or "").strip()
    target = str(state.get("switch_to") or "").strip()
    active = bool(state.get("active"))
    paused = bool(state.get("paused"))
    if target and target != room:
        if not active:
            return f"开始后进入：{target}", "pending"
        if paused:
            return f"继续后切换：{target}", "pending"
        return f"正在切换：{target}", "pending"
    if room:
        return room, "room"
    if active:
        return "识别中", "muted"
    return "未在直播间", "muted"


def mark_active(active):
    global _active, _paused, _restart, _current_room, _switch_busy, _switch_armed
    global _prize, _draw_at
    with _lock:
        _active = active
        _prize = ""
        _draw_at = None
        if active:
            _current_room = ""
        else:
            _paused = False
            _restart = False
            _switch_busy = False
            _switch_armed = False


_PRIZE_CUT = (
    "参考价", "参与任务", "一键发表", "去发表", "一键评论", "发表评论",
    "已达成", "未达成", "请勿离开", "勿离开", "等待开奖", "人已参与",
    "抽奖资格", "无门槛", "开始观看", "加入粉丝团",
)


def prize_caption(content):
    """从福袋详情文字里取出奖品名。认不出时用「福袋」。"""
    text = re.sub(r"\s+", "", content or "")
    if not text:
        return "福袋"
    text = re.sub(r"^\d{1,2}[:：]\d{2}后开奖", "", text)
    text = re.sub(r"^\d{1,2}分\d{1,2}秒后开奖", "", text)
    text = re.sub(r"^后开奖", "", text)
    while text.startswith("超级福袋") or text.startswith("福袋奖品"):
        for prefix in ("超级福袋", "福袋奖品"):
            if text.startswith(prefix):
                text = text[len(prefix):]
    cut = len(text)
    for marker in _PRIZE_CUT:
        index = text.find(marker)
        if index > 0:
            cut = min(cut, index)
    price = re.search(r"价值\s*[￥¥]?\d", text)
    if price and price.start() > 0:
        cut = min(cut, price.start())
    text = text[:cut]
    text = re.sub(r"\d{1,2}[:：]\d{2}", "", text)
    text = re.sub(r"[￥¥]\s*\d+(?:[,，]\d{3})*(?:\.\d+)?", "", text)
    text = re.sub(r"\d+(?:\.\d+)?元", "", text)
    text = re.sub(r"共\d+[个份件]", "", text)
    text = re.sub(r"\d+[个份]$", "", text)
    text = re.sub(r"后开奖$", "", text)
    text = text.replace("参考价", "")
    text = re.sub(r"^[^\w\u4e00-\u9fff【】\[\]（）()]+|[^\w\u4e00-\u9fff【】\[\]（）()]+$", "", text)
    text = text.strip()
    if len(text) < 2 or text.isdigit():
        return "福袋"
    if len(text) > 22:
        return text[:22] + "…"
    return text


def set_draw(prize, deadline):
    """参与成功后记下奖品和开奖时间。界面用这个倒计时。"""
    global _prize, _draw_at
    text = str(prize or "").strip() or "福袋"
    when = float(deadline)
    with _lock:
        _prize = text
        _draw_at = when


def clear_draw():
    """开奖结束、换房或停止时收起奖品。"""
    global _prize, _draw_at
    with _lock:
        if not _prize and _draw_at is None:
            return
        _prize = ""
        _draw_at = None


def draw_clock(deadline, now=None):
    """开奖倒计时。到点是（即将开奖, 空），否则是（02:31, 后开奖）。"""
    now = time.time() if now is None else now
    remain = float(deadline) - now
    if remain <= 0:
        return "即将开奖", ""
    total = int(remain)
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        clock = f"{hours:d}:{minutes:02d}:{seconds:02d}"
    else:
        clock = f"{minutes:02d}:{seconds:02d}"
    return clock, "后开奖"


def snapshot():
    with _lock:
        return {
            "active": _active,
            "paused": _paused,
            "room": _current_room,
            "switch_to": _switch_to or "",
            "prize": _prize,
            "draw_at": _draw_at,
        }


def note_device(device_id):
    """记下当前挂机的手机，定时关闭时优先关这一台。"""
    global _device_id
    text = str(device_id or "").strip()
    if not text or text == "xxxxxxxx":
        return
    with _lock:
        _device_id = text


def current_device():
    with _lock:
        return _device_id


def parse_clock_deadline(text, now=None):
    """把 23:30 解析成下一次到达的时间戳和说明。今天已过则算明天。"""
    raw = str(text or "").strip().replace("：", ":").replace(".", ":")
    match = re.fullmatch(r"(\d{1,2})\s*:\s*(\d{2})", raw)
    if not match:
        raise ValueError("时间请写成 23:30 这样")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError("时间请写成 23:30 这样")
    now = now or datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    if target.date() == now.date():
        when = ""
    elif target.date() == now.date() + timedelta(days=1):
        when = f"明天 {target:%H:%M}"
    else:
        when = f"{target:%m-%d %H:%M}"
    return target.timestamp(), when


def parse_minutes_deadline(text, now=None):
    """把分钟数解析成从现在起的时间戳和说明。"""
    raw = str(text or "").strip().replace("分钟", "").strip()
    if not re.fullmatch(r"\d+", raw):
        raise ValueError("分钟数请填 1 到 10080 的整数")
    minutes = int(raw)
    if minutes < 1 or minutes > 10080:
        raise ValueError("分钟数请填 1 到 10080 的整数")
    now = now or datetime.now()
    target = now + timedelta(minutes=minutes)
    if target.date() == now.date():
        when = ""
    elif target.date() == now.date() + timedelta(days=1):
        when = f"明天 {target:%H:%M}"
    else:
        when = f"{target:%m-%d %H:%M}"
    return target.timestamp(), when


def parse_shutdown_text(text, now=None):
    """23:30 表示到点，纯数字表示多少分钟后。"""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("填 23:30，或填分钟数")
    try:
        if any(mark in raw for mark in (":", "：", ".")):
            return parse_clock_deadline(raw, now)
        return parse_minutes_deadline(raw, now)
    except ValueError:
        raise ValueError("填 23:30，或填分钟数") from None


def format_shutdown_clock(deadline, now=None):
    """关闭时刻。今天只显示钟点，跨天带上明天或日期。"""
    now = now or datetime.now()
    target = datetime.fromtimestamp(deadline)
    if target.date() == now.date():
        return f"{target:%H:%M}"
    if target.date() == now.date() + timedelta(days=1):
        return f"明天 {target:%H:%M}"
    return f"{target:%m-%d %H:%M}"


def format_remaining(seconds):
    """剩余时间，给界面一行字用。"""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}小时{minutes}分"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"


def schedule_shutdown(deadline, label, quiet=False):
    """设定到这个时间点关闭。再次设定会换掉上一次。"""
    global _schedule_gen, _shutdown_at, _shutdown_label, _shutdown_stop
    global _shutdown_done, _shutdown_result, _cleanup_started, _cleanup_thread
    text = str(label or "").strip()
    with _lock:
        _schedule_gen += 1
        _shutdown_at = float(deadline)
        _shutdown_label = text
        _shutdown_stop = False
        _shutdown_done = False
        _shutdown_result = ""
        _cleanup_started = False
        _cleanup_thread = None
    if not quiet:
        print(f"定时：{text or '已设定'}")
    return True


def cancel_shutdown():
    """取消定时。已经开始锁屏的那一下可能还会做完。"""
    global _schedule_gen, _shutdown_at, _shutdown_label, _shutdown_stop
    global _shutdown_done, _shutdown_result, _cleanup_started, _cleanup_thread
    with _lock:
        active = _shutdown_at is not None or _shutdown_stop or _shutdown_done or bool(_shutdown_result)
        _schedule_gen += 1
        _shutdown_at = None
        _shutdown_label = ""
        _shutdown_stop = False
        _shutdown_done = False
        _shutdown_result = ""
        _cleanup_started = False
        _cleanup_thread = None
    if active:
        print("已取消定时")
    return active


def generation():
    with _lock:
        return _schedule_gen


def shutdown_status():
    with _lock:
        return {
            "deadline": _shutdown_at,
            "label": _shutdown_label,
            "done": _shutdown_done,
            "stop": _shutdown_stop,
            "result": _shutdown_result,
        }


def shutdown_due():
    """到点且这次关闭还没开始执行。"""
    with _lock:
        if _shutdown_done or _cleanup_started or _shutdown_at is None:
            return False
        return time.time() >= _shutdown_at


def begin_cleanup(gen):
    """只有第一次调用的那个线程去关抖音、锁屏。gen 对不上说明用户改过设定。"""
    global _cleanup_started, _shutdown_stop, _cleanup_thread, _shutdown_done, _shutdown_at
    with _lock:
        if gen != _schedule_gen or _shutdown_done or _cleanup_started:
            return False
        _shutdown_stop = True
        _shutdown_done = True
        _cleanup_started = True
        _cleanup_thread = threading.current_thread()
        _shutdown_at = None
        return True


def note_shutdown_result(text):
    global _shutdown_result
    with _lock:
        if not _shutdown_done:
            return
        _shutdown_result = str(text or "")


def clear_finished_shutdown():
    """开始新的一轮时，清掉上一轮已经做完的提示。还在计时或正在锁屏的不动。"""
    global _shutdown_done, _shutdown_result, _cleanup_started, _cleanup_thread
    with _lock:
        if _shutdown_at is not None or _shutdown_stop:
            return False
        if not _shutdown_done and not _shutdown_result and not _cleanup_started:
            return False
        _shutdown_done = False
        _shutdown_result = ""
        _cleanup_started = False
        _cleanup_thread = None
        return True


def release_shutdown_stop():
    """挂机线程已经离开，或关闭做完且没有挂机线程。之后可以再点开始。"""
    global _shutdown_stop, _cleanup_thread
    with _lock:
        _shutdown_stop = False
        if threading.current_thread() is _cleanup_thread:
            _cleanup_thread = None


def should_abort():
    """到点之后不要再把抖音打开。正在执行关闭的那条线程自己除外。"""
    with _lock:
        if _cleanup_started and threading.current_thread() is _cleanup_thread:
            return False
        if _shutdown_stop:
            return True
        if _shutdown_at is not None and not _shutdown_done and time.time() >= _shutdown_at:
            return True
        return False


def _shutdown_pending():
    with _lock:
        if _cleanup_started and threading.current_thread() is _cleanup_thread:
            return False
        if _shutdown_stop:
            return True
        if _shutdown_at is not None and not _shutdown_done and time.time() >= _shutdown_at:
            return True
        return False


def checkpoint():
    """挂机线程调用。暂停时停在这里；重新开始、切换直播间或到点关闭时抛出对应异常。"""
    global _paused, _restart
    while True:
        if _shutdown_pending():
            raise ShutdownRequested()
        with _lock:
            if _restart:
                _restart = False
                _paused = False
                raise RestartRequested()
            switch = _switch_to if _switch_armed and not _switch_busy else None
            paused = _paused
        if switch and not paused:
            raise SwitchRequested(switch)
        if not paused:
            return
        time.sleep(0.1)
