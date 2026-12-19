"""ADB 命令。只负责跟手机进程说话，不解析画面。

长时间截图后 adb.exe 会崩。Windows 会为每次崩溃弹出「程序错误」，
进程不退出，调用方又没有超时，挂机线程就一直卡着。
这里关掉崩溃弹窗，命令加上超时，服务不稳就重启。
"""
import ctypes
import os
import subprocess
import sys
import threading
import time

# 必须在 numpy / OpenMP 加载前设置，否则颜色扫描会占满全部核心。
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "2")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

# 窗口程序里跑 adb 时不要弹出黑控制台。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX
_NO_FAULT_BOX = 0x0001 | 0x0002 | 0x8000

_DEFAULT_TIMEOUT = 30
_MAX_SERVER_AGE = 30 * 60
_MAX_COMMANDS = 2000
_RESTART_COOLDOWN = 20
_TIMEOUT_STREAK = 2

_lock = threading.Lock()
_failures = 0
_command_count = 0
_last_restart = 0.0
_server_started = time.monotonic()


def _silence_crash_dialogs():
    """子进程会继承这个设置，adb.exe 崩溃时不再弹出程序错误。"""
    if sys.platform != "win32":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.SetErrorMode.restype = ctypes.c_uint
        kernel32.SetErrorMode.argtypes = (ctypes.c_uint,)
        previous = kernel32.SetErrorMode(_NO_FAULT_BOX)
        kernel32.SetErrorMode(previous | _NO_FAULT_BOX)
    except Exception:
        pass


def _restart_server(reason):
    """重启 ADB 服务。长时间连截图会把服务撑崩，之后每条命令都跟着崩。"""
    global _failures, _command_count, _last_restart, _server_started
    now = time.monotonic()
    if now - _last_restart < _RESTART_COOLDOWN:
        return False
    _last_restart = now
    _failures = 0
    _command_count = 0
    _server_started = now
    print(f"ADB {reason}，正在重启服务")
    _silence_crash_dialogs()
    ok = True
    for cmd, limit in ((["adb", "kill-server"], 8), (["adb", "start-server"], 15)):
        try:
            subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW,
                timeout=limit,
            )
        except Exception:
            ok = False
            break
    if not ok:
        print("ADB 服务重启未完成，下次会再试")
    return ok


def _maybe_maintain_server():
    """跑久了或调用太多次，趁命令间隙把服务换掉。"""
    global _command_count
    _command_count += 1
    if time.monotonic() - _server_started >= _MAX_SERVER_AGE:
        _restart_server("已连续运行较久")
        return
    if _command_count >= _MAX_COMMANDS:
        _restart_server("调用次数过多")


def _failed(args, check, capture, text):
    stdout = stderr = None
    if capture:
        stdout = "" if text else b""
        stderr = "" if text else b""
    if check:
        raise subprocess.CalledProcessError(124, args, stdout, stderr)
    return subprocess.CompletedProcess(args, 124, stdout, stderr)


def _finish_timeout(args, check, capture, text):
    global _failures
    _failures += 1
    restarted = _restart_server("多次超时") if _failures >= _TIMEOUT_STREAK else False
    if not restarted:
        print("ADB 超时，已结束卡住的 adb.exe")
    return _failed(args, check, capture, text)


def run(args, check=False, capture=False, text=False, timeout=None):
    """执行命令，不弹控制台。超时或崩溃都不会把调用方一直卡住。"""
    global _failures
    if timeout is None:
        timeout = _DEFAULT_TIMEOUT
    _silence_crash_dialogs()
    with _lock:
        _maybe_maintain_server()
        kwargs = {
            "args": args,
            "stdin": subprocess.DEVNULL,
            "creationflags": _NO_WINDOW,
            "timeout": timeout,
        }
        if capture:
            kwargs["capture_output"] = True
            kwargs["text"] = text
        else:
            kwargs["stdout"] = subprocess.DEVNULL
            kwargs["stderr"] = subprocess.DEVNULL
        try:
            result = subprocess.run(**kwargs)
        except subprocess.TimeoutExpired:
            return _finish_timeout(args, check, capture, text)
        code = result.returncode
        if code is not None and code < 0:
            if not _restart_server("出现程序错误"):
                time.sleep(1.0)
        else:
            _failures = 0
        if check and code:
            raise subprocess.CalledProcessError(code, args, result.stdout, result.stderr)
        return result


def adb(args, check=False, timeout=None):
    """执行 adb，不把传输进度打到控制台。"""
    return run(args, check=check, timeout=timeout)


def command_output(args, timeout=None):
    """执行命令并取回文本。用完即关闭管道，避免长时间运行漏掉句柄。"""
    if isinstance(args, str):
        args = args.split()
    result = run(args, capture=True, timeout=timeout)
    output = result.stdout
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return str(output)


def normalize_png_bytes(data: bytes) -> bytes:
    """部分机型/通道下 screencap 会带 CRLF，修成合法 PNG。"""
    if not data:
        return data
    if data.startswith(b"\x89PNG"):
        return data
    fixed = data.replace(b"\r\n", b"\n")
    if fixed.startswith(b"\x89PNG"):
        return fixed
    return data


_silence_crash_dialogs()
