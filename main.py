"""抖音直播福袋挂机入口。

在项目根目录执行：

    python main.py
"""
import os
import sys

# 在 numpy / OpenMP 加载前限制线程，避免颜色扫描占满全部核心。
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "2")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")


if __name__ == "__main__":
    # 打包后的 exe 用同一入口拉起 OCR 子进程，便于归还 Paddle 内存
    if "--ocr-worker" in sys.argv:
        from douyin_guaji.ocr_worker import main as ocr_main

        raise SystemExit(ocr_main() or 0)
    from douyin_guaji.app import main

    main()
