# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
adb = Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk" / "platform-tools"
ocr = Path.home() / ".paddleocr" / "whl"

datas = [
    (str(root / "config.json"), "."),
    (str(root / "assets" / "fudai.ico"), "assets"),
    (str(root / "assets" / "fudai_icon.png"), "assets"),
    (str(adb / "adb.exe"), "adb"),
    (str(adb / "AdbWinApi.dll"), "adb"),
    (str(adb / "AdbWinUsbApi.dll"), "adb"),
    (str(ocr / "det" / "ch" / "ch_PP-OCRv4_det_infer"), "ocr_models/det"),
    (str(ocr / "rec" / "ch" / "ch_PP-OCRv4_rec_infer"), "ocr_models/rec"),
]
binaries = []
hiddenimports = [
    "douyin_guaji",
    "douyin_guaji.runner",
    "douyin_guaji.lottery",
    "douyin_guaji.device",
    "douyin_guaji.paths",
    "douyin_guaji.log",
    "douyin_guaji.control",
    "douyin_guaji.app",
    "pystray",
    "pystray._win32",
    "imghdr",
    "skimage",
    "imgaug",
    "pyclipper",
    "lmdb",
    "shapely",
    "scipy",
    "yaml",
]

for package in ("paddle", "paddleocr"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "notebook", "IPython", "pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="抖音福袋挂机",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(root / "assets" / "fudai.ico"),
)
