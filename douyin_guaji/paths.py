"""运行时路径。截图、日志、设置都放在本机应用数据目录，不写到 exe 旁边。"""
import atexit
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from douyin_guaji.log import ConsoleLog, enable_ansi

_DEFAULT_SETTINGS = {
    "contains_want": ["鱼竿", "钓箱", "钓杆", "鱼漂盒", "钓竿"],
    "contains_not_want": ["店铺红包", "窝米", "钓箱趣味贴纸", "鱼线", "钓鱼毛巾", "钻石", "巨物钓线"],
    "video_comment": [
        "The video is amazing, liked and recommended!",
        "Full of creativity, well-produced!",
        "Deep and meaningful content, so talented!",
    ],
    "followed_lives": [],
    "device_offsets": {},
}


def _bundle_root():
    """只读资源：源码时是项目根，打包后是解压目录。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def _exe_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _data_root():
    """本机应用数据。绝不会落到 exe 所在目录。"""
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or tempfile.gettempdir()
    root = Path(local) / "douyin_guaji"
    exe_dir = _exe_dir()
    if exe_dir is not None:
        try:
            resolved = root.resolve()
        except OSError:
            resolved = root
        if resolved == exe_dir or exe_dir in resolved.parents:
            root = Path(tempfile.gettempdir()) / "douyin_guaji_data"
    return root


ROOT = _data_root()
TEMP_ROOT = ROOT
LOG_DIR = ROOT / "logs"
PIC_DIR = ROOT / "pic"
PIC_SAVE_DIR = PIC_DIR / "save"
TARGET_PIC_DIR = ROOT / "target_pic"
SETTINGS_PATH = ROOT / "settings.json"
SCREENSHOT_PATH = PIC_DIR / "screenshot.png"

_log_file = None
_original_stdout = None


def ensure_dirs():
    """只在应用数据目录里建运行目录，不在 exe 旁边生成文件。"""
    exe_dir = _exe_dir()
    for directory in (LOG_DIR, PIC_DIR, PIC_SAVE_DIR, TARGET_PIC_DIR):
        if exe_dir is not None and (directory == exe_dir or exe_dir in directory.parents):
            raise RuntimeError(f"拒绝在程序目录创建文件夹：{directory}")
        directory.mkdir(parents=True, exist_ok=True)
    adb_dir = _bundle_root() / "adb"
    adb_exe = adb_dir / "adb.exe"
    if adb_exe.exists():
        os.environ["PATH"] = str(adb_dir) + os.pathsep + os.environ.get("PATH", "")


def load_settings():
    """读取软件内的设置。没有文件时写入并返回内置默认值。"""
    ensure_dirs()
    if not SETTINGS_PATH.is_file():
        defaults = json.loads(json.dumps(_DEFAULT_SETTINGS))
        save_settings(defaults)
        return defaults
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        data = {}
    settings = json.loads(json.dumps(_DEFAULT_SETTINGS))
    if isinstance(data, dict):
        for key, default in _DEFAULT_SETTINGS.items():
            value = data.get(key, default)
            settings[key] = default if value is None else value
    return settings


def save_settings(settings):
    """把设置写到应用数据目录。"""
    ensure_dirs()
    stored = json.loads(json.dumps(_DEFAULT_SETTINGS))
    if isinstance(settings, dict):
        stored.update(settings)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as file:
        json.dump(stored, file, indent=4, ensure_ascii=False)
    return SETTINGS_PATH


def ocr_model_dirs():
    """打包进 exe 的识别模型。源码运行时仍用本机已下载的模型。"""
    root = _bundle_root() / "ocr_models"
    det = root / "det"
    rec = root / "rec"
    if (det / "inference.pdmodel").exists() and (rec / "inference.pdmodel").exists():
        return det, rec
    return None, None


def resolve_config(config_path=None):
    """设置文件固定在应用数据目录，不再使用 exe 旁边的 config.json。"""
    return SETTINGS_PATH


def setup_run_log():
    """按天追加日志到临时目录 logs/YYYY-MM-DD.log，控制台同步显示并上色。"""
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
