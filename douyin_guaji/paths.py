"""项目内固定路径。不依赖启动时的工作目录。打包后数据放在 exe 旁边。"""
import atexit
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from douyin_guaji.log import ConsoleLog, enable_ansi


def _bundle_root():
    """只读资源：源码时是项目根，打包后是解压目录。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def _runtime_root():
    """可写数据：源码时是项目根，打包后是 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = _runtime_root()
LOG_DIR = ROOT / "logs"
PIC_DIR = ROOT / "pic"
PIC_SAVE_DIR = PIC_DIR / "save"
TARGET_PIC_DIR = ROOT / "target_pic"
CONFIG_PATH = ROOT / "config.json"
SCREENSHOT_PATH = PIC_DIR / "screenshot.png"

_log_file = None
_original_stdout = None


def ensure_dirs():
    """创建运行时需要的目录，并把打包进去的配置放到 exe 旁边。"""
    for directory in (LOG_DIR, PIC_DIR, PIC_SAVE_DIR, TARGET_PIC_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    bundled_config = _bundle_root() / "config.json"
    if not CONFIG_PATH.exists() and bundled_config.exists() and bundled_config.resolve() != CONFIG_PATH.resolve():
        shutil.copyfile(bundled_config, CONFIG_PATH)
    adb_dir = _bundle_root() / "adb"
    adb_exe = adb_dir / "adb.exe"
    if adb_exe.exists():
        os.environ["PATH"] = str(adb_dir) + os.pathsep + os.environ.get("PATH", "")


def ocr_model_dirs():
    """打包进 exe 的识别模型。源码运行时仍用本机已下载的模型。"""
    root = _bundle_root() / "ocr_models"
    det = root / "det"
    rec = root / "rec"
    if (det / "inference.pdmodel").exists() and (rec / "inference.pdmodel").exists():
        return det, rec
    return None, None


def resolve_config(config_path=None):
    """把配置路径解析到项目根目录。传入绝对路径时保持不变。"""
    if config_path is None:
        return CONFIG_PATH
    path = Path(config_path)
    if path.is_absolute():
        return path
    return ROOT / path


def setup_run_log():
    """按天追加日志到 logs/YYYY-MM-DD.log，控制台同步显示并上色。"""
    global _log_file, _original_stdout
    if _log_file is not None and not _log_file.closed:
        return LOG_DIR / f"{datetime.now():%Y-%m-%d}.log"

    ensure_dirs()
    log_path = LOG_DIR / f"{datetime.now():%Y-%m-%d}.log"
    _original_stdout = sys.stdout
    enable_ansi(_original_stdout)
    _log_file = open(log_path, "a", encoding="utf-8")
    _log_file.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} 启动 =====\n")
    _log_file.flush()
    sys.stdout = ConsoleLog(_original_stdout, _log_file)
    atexit.register(close_run_log)
    print(f"日志文件：{log_path}")
    return log_path


def close_run_log():
    """恢复标准输出并关闭日志文件。"""
    global _log_file, _original_stdout
    if sys.stdout is not None and sys.stdout is not _original_stdout:
        sys.stdout.flush()
    if _original_stdout is not None:
        sys.stdout = _original_stdout
        _original_stdout = None
    if _log_file is not None and not _log_file.closed:
        _log_file.close()
    _log_file = None
