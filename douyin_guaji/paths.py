"""运行时路径。截图、日志、设置都放在本机应用数据目录，不写到 exe 旁边。"""
import atexit
import json
import os
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from douyin_guaji.log import ConsoleLog, enable_ansi

DEFAULT_LIVE_COMMENTS = [
    "哈哈哈哈😂",
    "笑死🤣",
    "666👍",
    "来了来了",
    "支持一下❤️",
    "蹲一个",
    "围观👀",
    "路过",
    "前排",
    "好看✨",
    "牛啊🔥",
    "可以可以",
    "绝了",
    "爱了❤️",
    "冲冲冲",
    "哈哈好",
    "笑不活了😂",
    "好家伙",
    "啊这",
    "确实",
    "有点东西",
    "气氛到位🎉",
    "开心😄",
    "嘿嘿",
    "哇",
    "顶",
    "沙发",
    "在的",
    "没走",
    "接着看",
    "随便看看",
    "热闹",
    "氛围不错",
    "好听🎵",
    "舒服",
    "乐呵",
    "刚来",
    "来晚了",
    "还在",
    "继续看",
    "坐等",
    "围观中",
    "路过支持",
    "加油💪",
    "稳",
    "中",
    "行",
    "可以的",
    "不错👍",
    "真不错",
    "有内味了",
    "哈哈这",
    "笑死我了🤣",
    "我先坐这",
    "瞅一眼",
    "看看",
    "嗨",
    "哟",
    "噢",
    "嘿嘿嘿",
    "哈哈哈",
    "哈哈哈哈哈哈",
    "👏👏👏",
    "❤️❤️",
    "🔥🔥🔥",
    "👍👍",
    "😂😂😂",
    "来啦",
    "到了",
    "在呢",
    "接着嗨",
    "真乐",
    "有意思",
    "好看哎",
    "爱看",
    "继续",
    "冲",
    "顶一个",
    "板凳",
    "后排",
    "哈哈来了",
    "笑出声了",
    "太逗了😂",
    "这波可以",
    "快乐",
    "轻松",
    "好看的",
    "支持支持",
    "点赞了👍",
    "在看",
    "哈哈好家伙",
    "🥳🥳",
    "🌟",
    "🤣🤣",
    "🥰",
    "来了😂",
    "哈哈路过",
    "嘿嘿支持",
    "👀👀",
    "🎉",
    "哈哈稳",
    "真行👍",
]


_DEFAULT_SETTINGS = {
    "contains_want": ["鱼竿", "钓箱", "钓杆", "鱼漂盒", "钓竿"],
    "contains_not_want": ["店铺红包", "窝米", "钓箱趣味贴纸", "鱼线", "钓鱼毛巾", "钻石", "巨物钓线"],
    "live_comments": list(DEFAULT_LIVE_COMMENTS),
    "random_like": True,
    "random_comment": True,
    "followed_lives": [],
    "device_offsets": {},
    "shutdown_mode": "off",
    "shutdown_clock": "23:30",
    "shutdown_minutes": 60,
    "shutdown_deadline": None,
    "shutdown_label": "",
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
DRAW_HISTORY_PATH = ROOT / "draw_history.json"
DRAW_STATS_PATH = ROOT / "draw_stats.json"
_settings_lock = threading.RLock()
_history_lock = threading.RLock()
SCREENSHOT_PATH = PIC_DIR / "screenshot.png"

_log_file = None
_original_stdout = None


def stop_bundled_adb():
    """关掉打包目录里的 adb。否则退出后它还占着临时目录，窗口会提示删不掉。"""
    if not getattr(sys, "frozen", False):
        return
    adb_exe = _bundle_root() / "adb" / "adb.exe"
    if not adb_exe.is_file():
        return
    import subprocess

    try:
        subprocess.run(
            [str(adb_exe), "kill-server"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=5,
        )
    except Exception:
        pass


# Windows 单条环境变量上限。超过后 os.environ 赋值会失败，
# CreateProcess 也会因环境块过大返回 WinError 8（内存资源不足）。
_ENV_VALUE_LIMIT = 32767


def _path_key(entry):
    return os.path.normcase(os.path.normpath(entry))


def _ensure_adb_on_path(adb_dir):
    """把打包的 adb 目录放到 PATH 最前，并且只保留一份。

    读设置、存设置、建目录都会走到这里。每次都往前拼接的话，PATH 会一直变长，
    直到超过 Windows 的 32767 字符上限。
    """
    directory = os.path.normpath(str(adb_dir))
    target = _path_key(directory)
    with _settings_lock:
        current = os.environ.get("PATH", "")
        entries = [entry for entry in current.split(os.pathsep) if entry]
        kept = [entry for entry in entries if _path_key(entry) != target]
        already_once = (
            len(entries) == len(kept) + 1
            and entries
            and _path_key(entries[0]) == target
        )
        if already_once:
            return
        updated = directory if not kept else directory + os.pathsep + os.pathsep.join(kept)
        if len(updated) > _ENV_VALUE_LIMIT:
            return
        os.environ["PATH"] = updated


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
        _ensure_adb_on_path(adb_dir)


def load_setting(key, default=None):
    """读取设置里的一项。设备偏移缺省是字典，其余缺省是列表。"""
    settings = load_settings()
    if default is None:
        default = {} if key == "device_offsets" else []
    value = settings.get(key, default)
    return default if value is None else value


def remember_device_offsets(device_offsets=None):
    """把新设备的偏移值记到设置里，不覆盖已有记录。"""
    if not device_offsets:
        return False
    settings = load_settings()
    existing_map = settings.get("device_offsets") or {}
    if not isinstance(existing_map, dict):
        existing_map = {}
    new_entries = {
        device_id: offset
        for device_id, offset in device_offsets.items()
        if device_id not in existing_map
    }
    if not new_entries:
        return False
    existing_map.update(new_entries)
    settings["device_offsets"] = existing_map
    save_settings(settings)
    return True


def load_settings():
    """读取软件内的设置。没有文件时写入并返回内置默认值。"""
    with _settings_lock:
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
    with _settings_lock:
        ensure_dirs()
        stored = json.loads(json.dumps(_DEFAULT_SETTINGS))
        if isinstance(settings, dict):
            stored.update(settings)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as file:
            json.dump(stored, file, indent=4, ensure_ascii=False)
        return SETTINGS_PATH


def _clean_history_text(value, limit=80):
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def _history_file(path=None):
    return Path(path) if path is not None else DRAW_HISTORY_PATH


def _stats_file(path=None):
    if path is None:
        return DRAW_STATS_PATH
    return Path(path).with_name("draw_stats.json")


def empty_draw_stats():
    return {"total": 0, "win": 0, "miss": 0, "coupon": 0}


def draw_stats_from_records(records):
    stats = empty_draw_stats()
    for item in records or []:
        kind = str((item or {}).get("result") or "").strip()
        if kind not in ("win", "miss", "coupon"):
            continue
        stats[kind] += 1
        stats["total"] += 1
    return stats


def _normalize_draw_stats(data):
    if not isinstance(data, dict):
        return None
    stats = empty_draw_stats()
    try:
        stats["win"] = max(0, int(data.get("win") or 0))
        stats["miss"] = max(0, int(data.get("miss") or 0))
        stats["coupon"] = max(0, int(data.get("coupon") or 0))
        stats["total"] = max(0, int(data.get("total") or 0))
    except (TypeError, ValueError):
        return None
    counted = stats["win"] + stats["miss"] + stats["coupon"]
    if stats["total"] < counted:
        stats["total"] = counted
    return stats


def _merge_draw_stats(stored, counted):
    if stored is None:
        return dict(counted)
    return {
        "total": max(stored["total"], counted["total"]),
        "win": max(stored["win"], counted["win"]),
        "miss": max(stored["miss"], counted["miss"]),
        "coupon": max(stored["coupon"], counted["coupon"]),
    }


def _read_draw_stats(path=None):
    stats_path = _stats_file(path)
    if not stats_path.is_file():
        return None
    try:
        with open(stats_path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return None
    return _normalize_draw_stats(data)


def _write_draw_stats(stats, path=None):
    stats_path = _stats_file(path)
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    with open(stats_path, "w", encoding="utf-8") as file:
        json.dump(stats, file, indent=2, ensure_ascii=False)
    return stats


def load_draw_history(path=None):
    """读开奖历史。文件按时间从早到晚排列。"""
    path = Path(path) if path is not None else DRAW_HISTORY_PATH
    with _history_lock:
        if not path.is_file():
            return []
        try:
            with open(path, "r", encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError):
            return []
    if not isinstance(data, list):
        return []
    records = []
    for item in data:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("result") or "").strip()
        if kind not in ("win", "miss", "coupon"):
            continue
        records.append({
            "time": _clean_history_text(item.get("time"), 32),
            "room": _clean_history_text(item.get("room")),
            "prize": _clean_history_text(item.get("prize")),
            "result": kind,
        })
    return records


def load_draw_stats(path=None):
    """读累计开奖统计。清空明细后，这里的场次还在。"""
    path = _history_file(path)
    with _history_lock:
        counted = draw_stats_from_records(load_draw_history(path))
        return _merge_draw_stats(_read_draw_stats(path), counted)


def clear_draw_history(path=None):
    """清空开奖明细。累计统计先写下来，再删记录。"""
    path = _history_file(path)
    with _history_lock:
        stats = _merge_draw_stats(
            _read_draw_stats(path),
            draw_stats_from_records(load_draw_history(path)),
        )
        _write_draw_stats(stats, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump([], file)
        return []


def append_draw_history(record, path=None):
    """追加一场开奖。历史全部保留，直到用户手动清空。"""
    path = _history_file(path)
    kind = str(record.get("result") or "").strip()
    if kind not in ("win", "miss", "coupon"):
        return load_draw_history(path)
    item = {
        "time": _clean_history_text(record.get("time"), 32),
        "room": _clean_history_text(record.get("room")),
        "prize": _clean_history_text(record.get("prize")),
        "result": kind,
    }
    with _history_lock:
        records = load_draw_history(path)
        stats = _merge_draw_stats(
            _read_draw_stats(path),
            draw_stats_from_records(records),
        )
        records.append(item)
        stats[kind] += 1
        stats["total"] += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump(records, file, indent=2, ensure_ascii=False)
        _write_draw_stats(stats, path)
        return records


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
    atexit.register(stop_bundled_adb)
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
