"""独立 OCR 子进程。

Paddle 的原生内存池只涨不缩，挂在主进程里会把 RSS 顶到数 GB。
识别放进子进程，父进程按次数杀掉重建，Windows 才会真正收回内存。
"""
from __future__ import annotations

import os
import pickle
import struct
import sys
import traceback


# 识别子进程只用 2 个核，并且线程空闲时立刻睡，避免 OpenMP 空转把 CPU 打满。
_OCR_THREADS = "2"


def _configure_paddle_env():
    os.environ["OMP_NUM_THREADS"] = _OCR_THREADS
    os.environ["MKL_NUM_THREADS"] = _OCR_THREADS
    os.environ["OPENBLAS_NUM_THREADS"] = _OCR_THREADS
    os.environ["NUMEXPR_NUM_THREADS"] = _OCR_THREADS
    os.environ["OMP_WAIT_POLICY"] = "PASSIVE"
    os.environ["KMP_BLOCKTIME"] = "0"
    os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
    os.environ.setdefault("FLAGS_eager_delete_tensor_gb", "0.0")
    os.environ.setdefault("FLAGS_memory_fraction_of_eager_deletion", "1.0")
    os.environ.setdefault("FLAGS_fast_eager_deletion_mode", "1")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    # 子进程不要抢 GPU / 不要刷屏
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
    os.environ.setdefault("FLAGS_use_gpu", "0")


def _lower_process_priority():
    """识别进程让出 CPU，前台操作不容易被卡住。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL
    except Exception:
        pass


def _read_message(stream):
    header = stream.read(4)
    if not header or len(header) < 4:
        return None
    size = struct.unpack(">I", header)[0]
    if size == 0:
        return None
    payload = b""
    while len(payload) < size:
        chunk = stream.read(size - len(payload))
        if not chunk:
            return None
        payload += chunk
    return pickle.loads(payload)


def _write_message(stream, obj):
    payload = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(struct.pack(">I", len(payload)))
    stream.write(payload)
    stream.flush()


def _build_ocr():
    import logging

    from paddleocr import PaddleOCR

    for name in ("ppocr", "paddle", "paddleocr"):
        logging.getLogger(name).setLevel(logging.ERROR)

    options = {
        "show_log": False,
        "enable_mkldnn": False,
        "use_angle_cls": False,
        "use_gpu": False,
        "cpu_threads": int(_OCR_THREADS),
        "det_limit_side_len": 640,
        "det_db_score_mode": "fast",
        "rec_batch_num": 1,
    }
    try:
        from douyin_guaji.paths import ocr_model_dirs

        det_dir, rec_dir = ocr_model_dirs()
        if det_dir is not None and rec_dir is not None:
            options["det_model_dir"] = str(det_dir)
            options["rec_model_dir"] = str(rec_dir)
    except Exception:
        pass
    return PaddleOCR(**options)


def main():
    """从 stdin 读识别请求，结果写到 stdout。"""
    _configure_paddle_env()
    _lower_process_priority()
    # Windows 下二进制模式，避免换行被改写
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    stderr = sys.stderr

    try:
        ocr = _build_ocr()
    except Exception as exc:
        _write_message(stdout, {"ok": False, "error": f"OCR 初始化失败: {exc}"})
        return 1

    _write_message(stdout, {"ok": True, "ready": True})

    while True:
        try:
            message = _read_message(stdin)
        except Exception as exc:
            _write_message(stdout, {"ok": False, "error": f"读请求失败: {exc}"})
            break
        if message is None:
            break
        op = message.get("op")
        if op == "stop":
            _write_message(stdout, {"ok": True, "stopped": True})
            break
        if op != "ocr":
            _write_message(stdout, {"ok": False, "error": f"未知操作: {op}"})
            continue
        try:
            import numpy as np

            shape = tuple(message["shape"])
            dtype = np.dtype(message["dtype"])
            array = np.frombuffer(message["data"], dtype=dtype).reshape(shape)
            # paddle 可能改写输入，给一份可写副本
            result = ocr.ocr(array.copy(), cls=False)
            _write_message(stdout, {"ok": True, "result": result})
        except Exception as exc:
            traceback.print_exc(file=stderr)
            _write_message(stdout, {"ok": False, "error": str(exc)})
    return 0


class OcrClient:
    """父进程侧：启动/重启 OCR 子进程，并转发识别请求。"""

    # 每识别这么多次就杀掉子进程，让系统收回 Paddle 内存池。
    # 间隔稍拉开，避免模型反复加载把 CPU 打满。
    RESTART_EVERY = 120
    START_TIMEOUT = 180
    OCR_TIMEOUT = 60

    def __init__(self):
        self._proc = None
        self._calls = 0
        self._lock = None

    def _get_lock(self):
        if self._lock is None:
            import threading

            self._lock = threading.Lock()
        return self._lock

    @staticmethod
    def _worker_command():
        if getattr(sys, "frozen", False):
            return [sys.executable, "--ocr-worker"]
        return [sys.executable, "-m", "douyin_guaji.ocr_worker"]

    def _spawn(self):
        import subprocess

        self.close(silent=True)
        creationflags = 0
        if sys.platform == "win32":
            below_normal = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | below_normal
        self._proc = subprocess.Popen(
            self._worker_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        ready = self._recv(timeout=self.START_TIMEOUT)
        if not ready or not ready.get("ok") or not ready.get("ready"):
            error = (ready or {}).get("error", "子进程无响应")
            self.close(silent=True)
            raise RuntimeError(error)
        self._calls = 0

    def _recv(self, timeout=None):
        import queue
        import threading

        proc = self._proc
        if proc is None or proc.stdout is None:
            return None

        result_box = queue.Queue(maxsize=1)

        def reader():
            try:
                header = b""
                while len(header) < 4:
                    if proc.poll() is not None and len(header) == 0:
                        raise RuntimeError(f"OCR 子进程已退出，code={proc.returncode}")
                    chunk = proc.stdout.read(4 - len(header))
                    if not chunk:
                        raise RuntimeError(f"OCR 子进程已退出，code={proc.returncode}")
                    header += chunk
                size = struct.unpack(">I", header)[0]
                payload = b""
                while len(payload) < size:
                    chunk = proc.stdout.read(size - len(payload))
                    if not chunk:
                        raise RuntimeError(f"OCR 子进程已退出，code={proc.returncode}")
                    payload += chunk
                result_box.put(("ok", pickle.loads(payload)))
            except Exception as exc:
                result_box.put(("err", exc))

        thread = threading.Thread(target=reader, name="ocr-recv", daemon=True)
        thread.start()
        try:
            status, value = result_box.get(timeout=timeout)
        except queue.Empty:
            self.close(silent=True)
            raise TimeoutError("等待 OCR 结果超时")
        if status == "err":
            raise value
        return value

    def _send(self, obj):
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RuntimeError("OCR 子进程未启动")
        payload = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
        proc.stdin.write(struct.pack(">I", len(payload)))
        proc.stdin.write(payload)
        proc.stdin.flush()

    def ensure_started(self):
        with self._get_lock():
            if self._proc is None or self._proc.poll() is not None:
                self._spawn()

    def recognize(self, array):
        """识别一张 RGB / 灰度 ndarray，返回 PaddleOCR 原始结果。"""
        import numpy as np

        if not isinstance(array, np.ndarray):
            array = np.asarray(array)
        if not array.flags["C_CONTIGUOUS"]:
            array = np.ascontiguousarray(array)
        request = {
            "op": "ocr",
            "shape": array.shape,
            "dtype": str(array.dtype),
            "data": array.tobytes(),
        }
        with self._get_lock():
            if self._proc is None or self._proc.poll() is not None:
                self._spawn()
            try:
                self._send(request)
                response = self._recv(timeout=self.OCR_TIMEOUT)
            except Exception:
                self.close(silent=True)
                self._spawn()
                self._send(request)
                response = self._recv(timeout=self.OCR_TIMEOUT)
            self._calls += 1
            if self._calls >= self.RESTART_EVERY:
                # 主动重启，归还原生内存
                self.close(silent=True)
            if not response or not response.get("ok"):
                error = (response or {}).get("error", "识别失败")
                raise RuntimeError(error)
            return response.get("result")

    def close(self, silent=False):
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    payload = pickle.dumps({"op": "stop"}, protocol=pickle.HIGHEST_PROTOCOL)
                    proc.stdin.write(struct.pack(">I", len(payload)))
                    proc.stdin.write(payload)
                    proc.stdin.flush()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
        except Exception:
            if not silent:
                raise
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass


if __name__ == "__main__":
    sys.exit(main() or 0)
