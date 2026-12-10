"""界面按钮控制：暂停、继续、重新开始。挂机线程在等待时会看到这些状态。"""
import threading
import time


class RestartRequested(Exception):
    """用户要求从头重新挂机。"""


_lock = threading.Lock()
_paused = False
_restart = False
_active = False
_chooser = None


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


def mark_active(active):
    global _active, _paused, _restart
    with _lock:
        _active = active
        if not active:
            _paused = False
            _restart = False


def snapshot():
    with _lock:
        return {"active": _active, "paused": _paused}


def checkpoint():
    """挂机线程调用。暂停时停在这里，重新开始时抛出 RestartRequested。"""
    global _paused, _restart
    while True:
        with _lock:
            if _restart:
                _restart = False
                _paused = False
                raise RestartRequested()
            paused = _paused
        if not paused:
            return
        time.sleep(0.1)
