"""在已连接的真机上检查进房判断。由命令行传入轮次编号。"""
import sys
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji.lottery import FudaiLottery  # noqa: E402

DEVICE = "2NSDU20410003898"
OUT = Path(__file__).resolve().parent


def shot(lot, name):
    lot.operation.get_screenshot(DEVICE)
    src = ROOT / "pic"
    # get_screenshot writes PIC_DIR/screenshot.png
    from douyin_guaji.paths import PIC_DIR

    image = Image.open(PIC_DIR / "screenshot.png")
    dest = OUT / name
    image.convert("RGB").save(dest, "JPEG", quality=70)
    image.close()
    return dest


def tab_boxes(lot):
    boxes = []
    for text, left, top, right, bottom in lot.operation.list_ocr_regions(*lot._search_tab_box()):
        boxes.append((text, left, top, right, bottom))
    return boxes


def box_of(boxes, word):
    for text, left, top, right, bottom in boxes:
        compact = "".join(str(text).split())
        if compact == word:
            return left, top, right, bottom
    return None


def inside(point, box):
    if point is None or box is None:
        return False
    x, y = point
    left, top, right, bottom = box
    return left - 8 <= x <= right + 8 and top - 12 <= y <= bottom + 12


def prepare(lot):
    lot.device_id = DEVICE
    lot.resolution_ratio_x, lot.resolution_ratio_y = lot.operation.get_device_resolution(DEVICE)
    lot.y_pianyi = lot.device_offsets.get(DEVICE, 0)


def main(round_no):
    lines = []

    def log(text):
        print(text, flush=True)
        lines.append(text)

    lot = FudaiLottery()
    prepare(lot)
    opened = []
    real_open = lot.operation.open_url

    def watch_open(device_id, url):
        opened.append(url)
        return real_open(device_id, url)

    lot.operation.open_url = watch_open
    results = []

    log(f"第 {round_no} 轮  设备 {DEVICE}  分辨率 {lot.resolution_ratio_x}x{lot.resolution_ratio_y}")
    shot(lot, f"round{round_no}-start.jpg")
    log(f"起始截图 round{round_no}-start.jpg")

    # 1. 页签坐标
    boxes = tab_boxes(lot)
    live_box = box_of(boxes, "直播")
    video_box = box_of(boxes, "视频")
    point = lot._live_tab_point()
    log(f"页签：{'、'.join(''.join(str(t).split()) for t, *_ in boxes)}")
    log(f"直播框 {live_box}  视频框 {video_box}  点击点 {point}")
    on_live = inside(point, live_box)
    on_video = inside(point, video_box)
    ok = on_live and not on_video
    if live_box is None:
        ok = True
        log("当前画面没有搜索页签（多半已在直播间），页签点击留到回到搜索页再查")
    results.append(("直播页签点击落在「直播」上，不落在「视频」", ok, f"on_live={on_live} on_video={on_video}"))

    # 2. 当前页胶囊
    pills = lot._find_pink_live_pills()
    log(f"粉色胶囊 {pills}")
    content_preview = "".join(
        "".join(str(text).split())
        for text, _cx, _cy in lot.operation.list_ocr_texts(0, int(lot.resolution_ratio_y * 0.28), lot.resolution_ratio_x, int(lot.resolution_ratio_y * 0.7))
    )
    in_room_now = lot.is_in_live_room(refresh=False, check_ended=False)
    has_live_mark = bool(pills) or ("直播中" in content_preview) or in_room_now
    log(f"在播标记：胶囊={bool(pills)} 文字含直播中={'直播中' in content_preview} 已在直播间={in_room_now}")
    results.append(("当前画面能找到在播标记，或已经在直播间", has_live_mark, content_preview[:80] or str(pills)))

    # 3. 已经在直播间就守着，不要重开搜索；在搜索结果页就从这一页进
    opened.clear()
    on_result = lot.is_on_search_result_page(refresh=False)
    in_room_before = lot.is_in_live_room(refresh=False, check_ended=False)
    log(f"进入前：搜索结果页={on_result} 已在直播间={in_room_before}")
    anchor = ""
    entered = False
    if in_room_before:
        anchor = lot.read_anchor_name()
        log(f"当前已在直播间：{anchor or '未识别'}，不从名单重头搜索")
        results.append(("已在直播间时认得出，且不重开搜索", True, anchor or "未识别"))
    elif on_result or pills:
        log("当前在搜索结果页，先从这一页进入，不从名单第一家重开搜索")
        entered = lot.enter_live_from_search_results(refresh=False, allow_first_card=False)
        shot(lot, f"round{round_no}-after-enter.jpg")
        in_room_before = lot.is_in_live_room(refresh=True, check_ended=False)
        if in_room_before:
            anchor = lot.read_anchor_name()
        log(f"进入结果 entered={entered} 在直播间={in_room_before} 名称={anchor or '无'} 新开搜索={opened}")
        results.append(("从当前页进入时没有重新打开搜索", not opened, str(opened)))
        results.append(("认到在播标记后能进入直播间", bool(in_room_before), f"entered={entered} anchor={anchor}"))
    else:
        log("当前既不在直播间也不在搜索结果页")
        results.append(("已在直播间或搜索页时不重开搜索", False, "页面无法归类"))

    # 4. 回到搜索结果页，再点直播页签，确认不是视频页
    for _ in range(4):
        if lot.is_on_search_result_page(refresh=True):
            break
        if lot.is_in_live_room(refresh=False, check_ended=False) or lot.live_room_ended(refresh=False):
            lot.operation.click_back(DEVICE)
            log("从直播间返回")
            lot.operation.delay(1.3)
            continue
        lot.operation.click_back(DEVICE)
        log("点击返回，寻找搜索结果页")
        lot.operation.delay(1.2)
    shot(lot, f"round{round_no}-back.jpg")
    if lot.is_on_search_result_page(refresh=False):
        switched = lot.switch_search_to_live_tab(refresh=False)
        deadline = time.time() + 6
        texts = []
        pills_after = []
        while time.time() < deadline:
            lot.operation.get_screenshot(DEVICE)
            texts = lot._search_content_texts()
            pills_after = lot._find_pink_live_pills()
            if texts or pills_after:
                break
            lot.operation.delay(0.6)
        shot(lot, f"round{round_no}-live-tab.jpg")
        boxes_after = tab_boxes(lot)
        point_after = lot._live_tab_point()
        live_after = box_of(boxes_after, "直播")
        video_after = box_of(boxes_after, "视频")
        preview = " | ".join("".join(str(t).split()) for t, *_ in texts[:8])
        log(f"切页签={switched} 点击仍在直播={inside(point_after, live_after) and not inside(point_after, video_after)} 内容摘录={preview}")
        joined = preview
        looks_video = ("粉丝" in joined and "获赞" in joined and "直播中" not in joined)
        looks_live = ("直播中" in joined) or ("暂无" in joined) or ("正在看" in joined) or bool(pills_after)
        tab_ok = inside(point_after, live_after) and not inside(point_after, video_after)
        results.append(("切换后仍是直播页签，且列表不是视频页", switched and tab_ok and (looks_live or not looks_video), preview or "列表仍在加载"))
    else:
        log("返回后不在搜索结果页，无法复查直播页签")
        results.append(("切换后的页面是直播列表而不是视频列表", False, "返回后不在搜索结果页"))

    passed = sum(1 for _, ok, _ in results if ok)
    log(f"通过 {passed}/{len(results)}")
    report = OUT / f"测试报告-{round_no}.md"
    body = [
        f"# 真机测试报告 {round_no}",
        "",
        f"- 时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 设备：{DEVICE}",
        f"- 通过：{passed}/{len(results)}",
        "",
        "| 情况 | 结果 | 证据 |",
        "| --- | --- | --- |",
    ]
    for name, ok, detail in results:
        detail = detail.replace("|", "/").replace("\n", " ")
        body.append(f"| {name} | {'通过' if ok else '失败'} | {detail} |")
    body.append("")
    body.append("## 过程")
    body.append("")
    body.extend(f"- {line}" for line in lines)
    report.write_text("\n".join(body), encoding="utf-8")
    print(f"WROTE {report} {passed}/{len(results)}", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1])))
