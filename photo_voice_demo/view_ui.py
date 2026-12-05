"""Point at an object in a fresh frame, review the proposed location, then commit."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import sqlite3
import textwrap
import time

from maix import app, camera, image

import memory_store
import app_locale
import view_memory
from history_ui import recent_names
from observation import jpeg_bytes

# Show the full 4:3 frame between the title and the hint. Touch maps back to
# the original, including its edges. Never paint the marker into the evidence.
LEFT, TOP, WIDTH, HEIGHT = 80, 58, 480, 360
CANCEL = ("取消", 519, 3, 110, 50)
PLACES = ["桌面左侧", "桌面右侧", "玄关", "背包里", "外套口袋", "抽屉里",
          "沙发旁", "书架上", "床头柜上"]


def target(x, y, width, height):
    if LEFT <= x < LEFT + WIDTH and TOP <= y < TOP + HEIGHT:
        return (int((x - LEFT) * width / WIDTH), int((y - TOP) * height / HEIGHT))


def focus(frame, x, y):
    radius = min(frame.width(),frame.height()) // 4
    left, top = max(0,x-radius), max(0,y-radius)
    return frame.crop(left, top, min(frame.width(),x+radius)-left, min(frame.height(),y+radius)-top)


def marked_copy(frame, x, y, color):
    marked = frame.copy()
    radius = 44
    left, top = max(0, x-radius), max(0, y-radius)
    right, bottom = min(frame.width()-1, x+radius), min(frame.height()-1, y+radius)
    marked.draw_rect(left, top, right-left, bottom-top, color, 3)
    return marked


def aim(demo):
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=15)
    try:
        held = demo.touch.read()[2]
        last_frame = time.monotonic()
        while not app.need_exit():
            frame = cam.read(block_ms=250)
            if frame is None:
                if time.monotonic() - last_frame > 4:
                    raise RuntimeError("camera unavailable")
                continue
            last_frame = time.monotonic()
            canvas = image.Image(demo.width, demo.height)
            canvas.draw_rect(0, 0, demo.width, demo.height, demo.background, -1)
            demo.text(canvas, 18, 14, "记这里 · 点画面里的那件物品")
            demo.button(canvas, *CANCEL)
            canvas.draw_image(LEFT, TOP, frame.resize(WIDTH, HEIGHT))
            demo.text(canvas, 18, 436, "把物品和周围一起拍进来。下一步再选是否上传。", 0.92)
            demo.screen.show(canvas)
            x, y, down = demo.touch.read()
            if down and not held:
                if 519 <= x < 629 and 3 <= y < 53:
                    return None
                point = target(x, y, frame.width(), frame.height())
                if point:
                    return frame.copy(), datetime.now().astimezone().isoformat(timespec="seconds"), point
            held = down
    finally:
        cam.close()


def suggest(demo, frame, marked, point, spoken):
    # A cancelled network call may finish, but the worker never touches the
    # camera, UI or database. Only the foreground review can save a result.
    worker = ThreadPoolExecutor(max_workers=1)
    try:
        options = {"language": "en"} if app_locale.english(demo) else {}
        job = worker.submit(view_memory.propose, jpeg_bytes(focus(frame, *point)), jpeg_bytes(frame), *point,
                            marked.width(), marked.height(), spoken, **options)
        demo.draw("正在看你选的物品和周围的位置…", "轻触跳过等待，改为手填。图片可能已发送。", marked.copy())
        held = demo.touch.read()[2]
        while not job.done() and not app.need_exit():
            down = demo.touch.read()[2]
            if down and not held:
                job.cancel()
                return {}, "已跳过等待，请自行填写或重拍"
            held = down
            time.sleep(.045)
        try:
            result = job.result(timeout=0)
        except Exception:
            return {}, "识别未完成，可手填或重拍"
        if any(spoken[k] and result[k] and spoken[k] != result[k] for k in spoken):
            return result, "口述与识别用词不同，已优先填入口述，请核对"
        if not all(result.values()):
            return result, "没看清物品或位置，请补充或重拍"
        return result, "这是识别建议，请核对后再保存"
    finally:
        worker.shutdown(wait=False)


def edit(ui, db, key, old):
    language = getattr(ui.demo, "language", "zh")
    names = recent_names(db, language) if key == "item" else [app_locale.translate(language, value) for value in PLACES]
    labels = names[:9]
    buttons = [("返回", 519, 4, 110, 50), ("用键盘修改", 20, 390, 180, 60)]
    buttons.extend((name[:18 if language == "en" else 9], 17+i%3*204, 126+i//3*77, 194, 62)
                   for i,name in enumerate(labels))
    title = "这是什么？" if key == "item" else "放在哪里？"
    choice = ui.screen(title, buttons, [(18, 72, "当前填写　" + (old[:21] or "空")),
                                        (218, 407, "可输入字母和数字，也可选上面的中文")])
    if not choice:
        return old
    if choice == 1:
        limits = view_memory.ENGLISH_LIMITS if language == "en" else view_memory.LIMITS
        value = ui.keyboard(title, old, maximum=limits[key])
        return old if value is None else value
    return labels[choice-2]


def review(ui, db, marked, values, note):
    language = getattr(ui.demo, "language", "zh")
    while not app.need_exit():
        valid = view_memory.hints(**values, language=language)
        item, place = values["item"], values["place"]
        buttons = [("取消", 519, 3, 110, 50), ("改物品", 485, 262, 134, 51),
                   ("改位置", 485, 326, 134, 51), ("重拍", 20, 410, 118, 56)]
        if all(valid.values()):
            buttons.append(("确认记住", 400, 410, 218, 56))
        lines = [(18, 222, note[:29]), (18, 277, "物品  " + (item[:17] or "请点右侧填写")),
                 (18, 337, "位置  " + (place[:17] or "请点右侧填写"))]
        if language == "en":
            lines = [(18, 222, app_locale.translate(language, note))]
            for first_y, title, value in ((277, "Item: ", item), (333, "Location: ", place)):
                lines.extend((18, first_y + index * 21, line) for index,line in enumerate(
                    textwrap.wrap(title + (value or "Tap Edit to enter"), width=39)))
        elif len(item)>17 or len(place)>17:
            # Wrap the remainder so confirmation never hides part of a value.
            if len(item)>17:
                lines.append((75, 303, item[17:]))
            if len(place)>17:
                lines.extend([(75, 363, place[17:36]), (75, 384, place[36:])])
        if not all(valid.values()):
            lines.append((158, 429, "请填具体物品和位置，或重新拍照"))
        choice = ui.screen("这件东西，放在这里？", buttons, lines, photo=marked, photo_area=(48,165))
        if not choice:
            return None
        if choice == 3:
            return "retry"
        if choice == 4:
            return valid
        key = "item" if choice == 1 else "place"
        values[key] = edit(ui, db, key, values[key])
        note = "请核对物品和位置，确认后连同原图保存在本机"
    return None


def remember(demo, item_hint="", place_hint=""):
    ui = demo.history
    language = getattr(demo, "language", "zh")
    spoken = view_memory.hints(item_hint, place_hint, language=language)
    while not app.need_exit():
        try:
            shot = aim(demo)
            if not shot:
                break
            frame, stamp, point = shot
            original = jpeg_bytes(frame)
            marked = marked_copy(frame, *point, demo.accent)
        except (RuntimeError, OSError, ValueError):
            return "取景失败，未保存 · 请重新打开记这里"
        choice = ui.screen("绿框选对了吗？", [
            CANCEL, ("重拍", 14, 406, 113, 60), ("只在本机填", 146, 406, 188, 60),
            ("上传这张帮我认", 352, 406, 269, 60)],
            [(20, 347, "上传局部、整张照片和口述提示给 ModelBest。")],
            photo=marked, photo_area=(59,275))
        if not choice:
            break
        if choice == 1:
            continue
        proposed, note = ({}, "仅在本机填写，确认后保存原图")
        if choice == 3:
            proposed, note = suggest(demo, frame, marked, point, spoken)
        values = {k: spoken[k] or proposed.get(k, "") for k in spoken}
        try:
            with closing(memory_store.connect()) as db:
                decision = review(ui, db, marked, values, note)
                if decision == "retry":
                    continue
                if not decision or app.need_exit():
                    break
                number = view_memory.save(db, stamp, original, *point, **decision, language=language)
        except (sqlite3.Error, OSError, ValueError):
            return "没有保存成功 · 请检查空间或重拍"
        # Never turn a failure to display the receipt into a failed-write message.
        if not app.need_exit():
            ui.screen(f"已记住 · 照片 #{number}", [("回到取景", 214, 406, 212, 60)],
                      [(18, 265, decision["item"]), (18, 295, decision["place"][:28]),
                       (18, 321, decision["place"][28:]), (18, 361, "下次点「找东西」或问「刚才拍照记的那件放哪了？」")],
                      photo=frame, photo_area=(52,200))
        return f"已存照片 #{number} · 点「找东西」可以再看"
    return "已取消，没有保存这次记录"
