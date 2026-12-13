"""ADB 命令。只负责跟手机进程说话，不解析画面。"""
import os
import subprocess

# 必须在 numpy / OpenMP 加载前设置，否则颜色扫描会占满全部核心。
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "2")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

# 窗口程序里跑 adb 时不要弹出黑控制台。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(args, check=False, capture=False, text=False, timeout=None):
    """执行命令，不弹控制台窗口。"""
    kwargs = {
        "args": args,
        "check": check,
        "creationflags": _NO_WINDOW,
    }
    if timeout is not None:
        kwargs["timeout"] = timeout
    if capture:
        kwargs["capture_output"] = True
        kwargs["text"] = text
    else:
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    return subprocess.run(**kwargs)


def adb(args, check=False):
    """执行 adb，不把传输进度打到控制台。"""
    return run(args, check=check)


def command_output(args, timeout=None):
    """执行命令并取回文本。用完即关闭管道，避免长时间运行漏掉句柄。"""
    if isinstance(args, str):
        args = args.split()
    result = run(args, capture=True, timeout=timeout)
    return result.stdout.decode("utf-8", errors="replace")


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
