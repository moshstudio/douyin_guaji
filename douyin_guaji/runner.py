"""挂机循环：找到手机就一直抽福袋，找不到就等一会儿再找。"""
import gc

from douyin_guaji.control import RestartRequested, mark_active
from douyin_guaji.lottery import FudaiLottery


def run():
    mark_active(True)
    lottery = None
    try:
        while True:
            lottery = FudaiLottery()
            try:
                while True:
                    device_id = lottery.actions.select_device()
                    if device_id:
                        lottery.fudai_choujiang(device_id, False, 15)
                        return True
                    lottery.actions.delay(10)
            except RestartRequested:
                print("重新开始挂机")
            finally:
                if lottery is not None:
                    try:
                        lottery.close()
                    except Exception:
                        pass
                    lottery = None
                gc.collect()
    finally:
        if lottery is not None:
            try:
                lottery.close()
            except Exception:
                pass
        mark_active(False)
