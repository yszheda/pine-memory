import subprocess
import textwrap
import time

from pathlib import Path

from maix import app, image

import app_locale
import gallery
import map_client
import memory_store
from observation import OBJECT_NAMES, center_object, decode_photo, jpeg_bytes


def recent_names(db, language="zh"):
    rows = db.execute("""SELECT name FROM (
        SELECT item AS name, recorded_at AS stamp FROM placements
        UNION ALL SELECT s.name,c.captured_at FROM object_samples s JOIN captures c ON s.capture_id=c.id
    ) GROUP BY name ORDER BY max(stamp) DESC LIMIT 45""")
    choices = ["耳机", "钥匙", "工牌", "手机", "眼镜", "钱包", "雨伞", "水杯", "背包"]
    if language == "en":
        choices = [app_locale.translate(language, value).lower() for value in choices]
    return list(dict.fromkeys([r[0] for r in rows if r[0]] + choices))


class HistoryUI:
    def __init__(self, demo):
        self.demo = demo

    def label(self, text):
        return app_locale.translate(getattr(self.demo, "language", "zh"), text)

    def screen(self, title, buttons, lines=(), photo=None, photo_area=None, left_preview=False):
        demo = self.demo
        canvas = image.Image(demo.width, demo.height)
        canvas.draw_rect(0, 0, demo.width, demo.height, demo.background, -1)
        if photo is not None and left_preview:
            canvas.draw_image(21, 122, photo.resize(258, 258))
        elif photo is not None and photo_area is not None:
            top, height = photo_area
            scale = min(demo.width / photo.width(), height / photo.height())
            preview = photo.resize(max(1, int(photo.width() * scale)),
                                   max(1, int(photo.height() * scale)))
            canvas.draw_image((demo.width - preview.width()) // 2,
                              top + (height - preview.height()) // 2, preview)
        elif photo is not None:
            thumbnail = photo.resize(320, 240)
            canvas.draw_image((demo.width - thumbnail.width()) // 2, 55, thumbnail)
        if title:
            demo.text(canvas, 16, 10, title)
        for x, y, text in lines:
            demo.text(canvas, x, y, text, scale=0.83)
        for label, x, y, width, height in buttons:
            demo.button(canvas, label, x, y, width, height)
        demo.screen.show(canvas)

        _, _, pressed = demo.touch.read()
        while not app.need_exit():
            x, y, down = demo.touch.read()
            if down and not pressed:
                for index, (_, left, top, width, height) in enumerate(buttons):
                    if left <= x < left + width and top <= y < top + height:
                        return index
            pressed = down
            time.sleep(0.014)
        return None

    def keyboard(self, title, initial="", suggest=None, maximum=24):
        value = initial
        notice = "可输入字母、数字和空格"
        while not app.need_exit():
            buttons = [("取消", 548, 6, 80, 41), ("确定", 538, 411, 90, 48),
                       ("退格", 430, 411, 93, 48), ("清空", 330, 411, 86, 48),
                       ("空格", 227, 411, 88, 48)]
            if suggest:
                buttons.append(("上传取名", 12, 411, 195, 48))
            for row, keys in enumerate(("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm")):
                for column, char in enumerate(keys):
                    buttons.append((char, 12 + column * 62, 132 + row * 62, 54, 50))
            choice = self.screen(title, buttons, [(17, 58, value[-29:] or "请输入"), (17, 94, notice)])
            if choice is None:
                return None
            label = buttons[choice][0]
            if label == "取消":
                return None
            if label == "确定":
                return value.strip()
            if label == "退格":
                value = value[:-1]
            elif label == "清空":
                value = ""
            elif label == "上传取名":
                if self.screen("上传框内图片，获取中文名字建议？",
                               [("返回", 65, 350, 175, 60), ("上传取名", 353, 350, 190, 60)],
                               [(24, 122, "只发送中央裁剪图给云端模型。确认名字后才保存样本。")]) != 1:
                    continue
                self.demo.draw("正在获取名称建议…")
                try:
                    value = suggest()
                    notice = "确认名称后保存，可用退格或清空修改"
                except map_client.MapError as exc:
                    notice = app_locale.select(self.demo, str(exc), "Could not suggest a name. Type one or retry.")
            elif len(value) < maximum:
                value += " " if label == "空格" else label
        return None

    def learn(self, db, frame, captured_at):
        def suggest():
            english = app_locale.english(self.demo)
            prompt = app_locale.select(self.demo,
                "请给画面中央最明显的单件物品起一个简短中文名称。仅输出名称，最多12个字。",
                "Name the single clearest item in the center. Return only a short English name, at most 24 characters.")
            answer = map_client.describe(jpeg_bytes(center_object(frame)), prompt=prompt)
            return answer.strip("。！？：\"“”《》.!?")[:24 if english else 12]

        # Show the same crop that the classifier will use, before saving anything.
        crop = center_object(frame)
        names = recent_names(db, getattr(self.demo, "language", "zh"))[:6]
        while not app.need_exit():
            buttons = [("取消", 524, 8, 100, 50), ("自己输入或请云端取名", 306, 349, 292, 60)]
            buttons.extend((name[:12 if app_locale.english(self.demo) else 6], 306 + i % 2 * 151, 107 + i // 2 * 74, 141, 59)
                           for i, name in enumerate(names))
            choice = self.screen("给物品起名", buttons,
                [(25, 83, "看看框里拍清楚了吗？"), (308, 72, "选常用名字，或自己起名"),
                 (25, 427, "保存后，手动拍照会尝试认出它。记位置请回首页点「记这里」。")],
                photo=crop, photo_area=None, left_preview=True)
            if not choice:
                break
            name = self.keyboard("给框内物品命名", suggest=suggest) if choice == 1 else names[choice - 2]
            if not name:
                continue
            if self.screen("保存这个物品样本？",
                           [("改名字", 48, 396, 170, 60), ("保存样本", 389, 396, 190, 60)],
                           [(26, 316, name[:24]), (26, 352, "本机保存整张照片，中央区域用于认物。")], photo=crop, photo_area=(58, 232)) != 1:
                continue
            try:
                capture_id = memory_store.teach(db, captured_at, jpeg_bytes(frame), name)
            except ValueError as exc:
                return app_locale.select(self.demo, str(exc), "Sample not saved. Check the photo and name.")
            print(f"Learned object sample capture={capture_id}", flush=True)
            return f"已记住「{name}」的样子 · 照片 #{capture_id}"
        return "已取消，未保存样本"

    def find(self, db):
        language = getattr(self.demo, "language", "zh")
        names = recent_names(db, language)
        if db.execute("SELECT 1 FROM view_links LIMIT 1").fetchone():
            names.insert(0, "recent photo item" if language == "en" else "最近拍照记的物品")
        page = 0
        while not app.need_exit():
            visible = names[page:page + 9]
            buttons = [("返回", 526, 6, 100, 52), ("语音问松果", 18, 366, 180, 61),
                       ("输入名字", 210, 366, 146, 61)]
            buttons.extend((name[:18 if language == "en" else 9], 18 + i % 3 * 203, 110 + i // 3 * 76, 193, 62)
                           for i, name in enumerate(visible))
            if page:
                buttons.append(("上一页", 369, 366, 114, 61))
            if page + 9 < len(names):
                buttons.append(("下一页", 497, 366, 114, 61))
            choice = self.screen("你在找什么？", buttons, [
                (20, 67, "点名字查本机记录。想说中文或记新位置，点语音问松果。"),
                (20, 448, "语音需要联网，会发送音频。名字列表包含常用示例。")])
            if not choice:
                return
            if choice == 1:
                return "voice"
            if choice == 2:
                name = self.keyboard("输入物品名")
            elif choice - 3 < len(visible):
                name = visible[choice - 3]
            else:
                page += -9 if buttons[choice][0] == "上一页" else 9
                continue
            if name:
                self.clues(db, name)

    def clues(self, db, name):
        from item_dialog import reader

        # Each back tap retraces exactly one choice or one earlier record.
        path = Path(db.execute("PRAGMA database_list").fetchone()[2])
        trail = [(name, "")]
        while trail and not app.need_exit():
            name, cursor = trail[-1]
            result = reader.safe_query(dict(items=[name], cursors=[cursor] if cursor else [], limit=1), path)
            item = result.get("results", [result])[0]
            buttons = [("返回", 526, 6, 100, 52)]
            lines = []
            resolved = item.get("item", name)
            choices = item.get("choices", [])
            row = next(iter(item.get("records", [])), None)
            if item["status"] == "ambiguous":
                lines.append((22, 78, "你指哪一件？请选择具体名字。"))
                for i, label in enumerate(choices):
                    buttons.append((label[:27], 22, 116 + 59*i, 590, 52))
                if item.get("generic_record_present"):
                    lines.append((22, 418, "另有只写泛称的记录，无法判断属于哪一件。"))
                if item.get("more_choices"):
                    lines.append((22, 446, "还有其他名字，返回后可输入更具体的名称。"))
            elif row:
                source = (f"照片 #{row['photo_id']} 的线索" if row["kind"] == "photo" else
                          "你确认的位置" if row["source"] == "confirmed_view" else "你说的位置")
                if row.get("evidence") == "auto_view":
                    source = f"自动识别 · 照片 #{row['photo_id']}"
                if row.get("evidence") == "confirmed_view":
                    source = f"本人确认 · 照片 #{row['photo_id']}"
                if app_locale.english(self.demo):
                    source = (f"Photo #{row['photo_id']} · Description" if row["kind"] == "photo" and
                              row.get("evidence") not in ("auto_view", "confirmed_view") else self.label(source))
                lines.append((22, 80, row["time"][:19].replace("T", " ") + "   " + source))
                detail = " ".join((row["detail"] or row["name"] or "没有位置描述").split())
                if len(detail) > 140:
                    detail = detail[:139] + "…"
                lines.extend((22, 134 + 34*i, detail[j:j+28]) for i,j in enumerate(range(0,len(detail),28)))
                lines.append((22, 323, "这是当时的记录，东西可能已经移动。"))
                if row["kind"] == "photo":
                    buttons.append(("看原照片", 22, 385, 170, 62))
                if item.get("more"):
                    buttons.append(("再往前找", 220, 385, 178, 62))
                else:
                    lines.append((410, 404, "没有更早记录"))
            else:
                message = {"not_found": "没有匹配的文字。试试别名，或翻翻照片。",
                           "no_earlier": "没有更早的记录。", "anchor_missing": "原记录已不可用，请重新查找。"}.get(
                               item["status"], "暂时无法查询，请返回重试。")
                lines.extend([(22, 112, message), (22, 178, "随身拍的照片可能还没有文字，可打开照片补识别。")])
                buttons.append(("去看照片", 22, 360, 190, 62))
            title = app_locale.select(self.demo, "更早的记录 · " if cursor else "找 ",
                                      "Earlier record · " if cursor else "Find ")
            choice = self.screen(title + name[:22 if app_locale.english(self.demo) else 12], buttons, lines)
            if not choice:
                trail.pop()
            elif choices:
                trail.append((choices[choice-1], ""))
            elif not row:
                self.browse(db)
            elif buttons[choice][0] == "再往前找":
                trail.append((resolved, row["cursor"]))
            else:
                photo = db.execute("SELECT id,captured_at,description,source FROM captures WHERE id=?",
                                   (row["photo_id"],)).fetchone()
                if photo is not None:
                    self.detail(db, photo)
                else:
                    self.screen("原照片已不可用", [("返回", 526, 6, 100, 52)])

    def filters(self, db):
        samples = db.execute("SELECT DISTINCT name FROM object_samples ORDER BY name LIMIT 24").fetchall()
        descriptions = " ".join((row["description"] or "") + " " + row["tags"]
                                for row in memory_store.search(db, limit=75))
        keywords = dict.fromkeys([row[0] for row in samples] +
                                 [value for value in OBJECT_NAMES.values() if value in descriptions])
        buttons = [("取消", 548, 6, 80, 41), ("全部", 12, 66, 180, 47),
                   ("输入关键词", 208, 66, 180, 47)]
        for index, word in enumerate(list(keywords)[:18]):
            buttons.append((word[:8], 12 + (index % 3) * 208, 126 + (index // 3) * 56, 194, 46))
        choice = self.screen("筛选历史", buttons)
        if choice is None or choice == 0:
            return None
        if choice == 1:
            return ""
        if choice == 2:
            return self.keyboard("搜索物品")
        return list(keywords)[choice - 3]

    def browse(self, db):
        query, page = "", 0
        while not app.need_exit():
            rows = memory_store.search(db, query, limit=6, offset=page * 5)
            buttons = [("返回", 548, 6, 80, 41), ("搜索", 430, 6, 98, 41)]
            lines = []
            for index, row in enumerate(rows[:5]):
                y = 65 + index * 63
                fallback = "随身拍 · 点开补识别" if row["source"] == "wear" else "尚无描述 · 点开补识别"
                label = (row["description"] or self.label(fallback))[:34 if app_locale.english(self.demo) else 16]
                buttons.append((f'#{row["id"]}  {row["captured_at"][5:16].replace("T", " ")}  {label}', 12, y, 616, 53))
            if not rows:
                lines.append((20, 108, "没有匹配照片。口述位置请回首页点「找东西」。" if query else "还没有照片。返回后点取景画面拍第一张。"))
            if page:
                buttons.append(("上一页", 14, 401, 114, 45))
            if len(rows) > 5:
                buttons.append(("下一页", 502, 401, 124, 45))
            buttons.append(("回忆图", 244, 401, 140, 45))
            index = self.screen(f"历史照片{f' · {query[:10]}' if query else ''}", buttons, lines)
            if index is None or index == 0:
                return
            if index == 1:
                term = self.filters(db)
                if term is not None:
                    query, page = term, 0
            elif index - 2 < min(len(rows), 5):
                self.detail(db, rows[index - 2])
            elif buttons[index][0] == "回忆图":
                self.browse_album(db)
            elif buttons[index][0] == "上一页":
                page -= 1
            else:
                page += 1

    def browse_album(self, db):
        from recall_image import ALBUM

        page = 0
        while not app.need_exit():
            entries, has_next = gallery.album_page(ALBUM, page)
            if page and not entries:
                page -= 1
                continue
            buttons = [("返回", 548, 6, 80, 41)]
            for index, entry in enumerate(entries):
                label = f"{entry.created}  {entry.title[:19]}"
                buttons.append((label, 12, 65 + index * 63, 616, 53))
            if page:
                buttons.append(("上一页", 14, 401, 114, 45))
            if has_next:
                buttons.append(("下一页", 502, 401, 124, 45))
            lines = [] if entries else [(20, 108, "还没有回忆图。回到取景，点「语音对话」试着说"),
                                       (20, 150, "「把今天的照片做成回忆图」。")]
            selected = self.screen(f"回忆图 · 第 {page + 1} 页", buttons, lines)
            if not selected:
                return
            if selected <= len(entries):
                self.album_detail(db, entries[selected - 1])
            else:
                page += -1 if buttons[selected][0] == "上一页" else 1

    def album_detail(self, db, entry):
        try:
            photo = image.load(str(entry.path))
        except (OSError, RuntimeError, ValueError):
            photo = None
        if photo is None:
            self.screen("无法打开回忆图", [("返回", 548, 6, 80, 41)])
            return
        buttons = [("返回", 472, 411, 124, 49), ("全屏", 44, 411, 124, 49),
                   ("查看原图", 247, 411, 146, 49)]
        while not app.need_exit():
            selected = self.screen(None, buttons, photo=photo, photo_area=(8, 394))
            if not selected:
                return
            if selected == 1:
                self.demo.screen.show(photo)
                _, _, pressed = self.demo.touch.read()
                while not app.need_exit():
                    _, _, down = self.demo.touch.read()
                    if down and not pressed:
                        break
                    pressed = down
                    time.sleep(0.014)
            else:
                self.album_sources(db, entry.frames)

    def album_sources(self, db, frames):
        page = 0
        while not app.need_exit():
            start = page * gallery.PAGE_SIZE
            current = frames[start:start + gallery.PAGE_SIZE]
            rows = gallery.original_rows(db, current)
            buttons = [("返回", 548, 6, 80, 41)]
            for index, frame in enumerate(current):
                row = rows.get(frame.id)
                stamp = (row["captured_at"] if row is not None else frame.captured_at)
                stamp = stamp[5:16].replace("T", " ") or f"#{frame.id}"
                caption = "原图已不可用" if row is None else (frame.caption or "原始照片")
                buttons.append((f"#{frame.id}  {stamp}  {caption[:16]}", 12, 65 + index * 63, 616, 53))
            if page:
                buttons.append(("上一页", 14, 401, 114, 45))
            if start + gallery.PAGE_SIZE < len(frames):
                buttons.append(("下一页", 502, 401, 124, 45))
            lines = [(20, 108, "这张回忆图没有原图记录")] if not frames else []
            selected = self.screen("回忆图的原始照片", buttons, lines)
            if not selected:
                return
            if selected <= len(current):
                row = rows.get(current[selected - 1].id)
                if row is not None:
                    self.detail(db, row)
                else:
                    self.screen("这张原始照片已不可用", [("返回", 548, 6, 80, 41)])
            else:
                page += -1 if buttons[selected][0] == "上一页" else 1

    def detail(self, db, row):
        english = app_locale.english(self.demo)
        result = db.execute("SELECT jpeg FROM captures WHERE id=?", (row["id"],)).fetchone()
        try:
            frame = decode_photo(result[0]) if result is not None else None
        except (OSError, RuntimeError, ValueError):
            frame = None
        if frame is None:
            self.screen("无法打开这张原始照片", [("返回", 548, 6, 80, 41)])
            return
        data = result[0]
        detail = row["description"] or self.label("照片已保存，暂无描述")
        can_describe = row["source"] in ("wear", "manual") and not row["description"]
        can_read = bool(row["description"])
        marked = None
        show_mark = False
        pointing = None
        showing_place = False
        if row["source"] in ("confirmed_view","auto_view"):
            point = db.execute("SELECT target_x,target_y FROM view_links WHERE capture_id=?", (row["id"],)).fetchone()
            if point:
                from view_ui import marked_copy
                marked = marked_copy(frame, point[0], point[1], self.demo.accent)
                show_mark = True
                pointing = db.execute("SELECT place_at,place_jpeg,place_x,place_y FROM pointing_views WHERE capture_id=?",
                                      (row["id"],)).fetchone()
        paired = pointing is not None and pointing[1] is not None
        place_frame = place_mark = None
        page, page_size = 0, 5 * 29
        while not app.need_exit():
            if english:
                wrapped = textwrap.wrap(detail, width=53)
                start, used, total = 5 * page, 5, len(wrapped)
            else:
                start, used, total = page * page_size, page_size, len(detail)
            stamp = pointing[0] if showing_place else row["captured_at"]
            caption = ("所指位置" if showing_place else "所指物品") if paired else ""
            if row["source"] == "auto_view":
                caption = "自动识别"
            if english:
                caption = self.label(caption)
            if pointing is not None and show_mark:
                caption += " · " + self.label("绿框为估计指向")
            lines = [(16, 306, stamp.replace("T", " ") + "  " + caption)]
            visible = wrapped[start:start + used] if english else (
                detail[pos:pos + 29] for pos in range(start, min(start + used, total), 29))
            lines.extend((16, 337 + index * 27, value) for index, value in enumerate(visible))
            buttons = [("返回", 548, 6, 80, 41)]
            if page:
                buttons.append(("前一页", 278, 6, 112, 41))
            if start + used < total:
                buttons.append(("后一页", 414, 6, 112, 41))
            if can_describe:
                buttons.append(("云端识别", 152, 6, 118, 41))
            if can_read:
                buttons.append(("云端朗读", 152, 6, 118, 41))
            if marked is not None:
                buttons.append(("隐藏绿框" if show_mark else "看选点", 12, 118, 132, 54))
            if paired:
                buttons.append(("看物品图" if showing_place else "看位置图", 12, 194, 132, 54))
            photo = (place_mark if show_mark else place_frame) if showing_place else (marked if show_mark else frame)
            selected = self.screen(f"照片 #{row['id']}", buttons, lines, photo=photo)
            if selected is None or selected == 0:
                return
            if buttons[selected][0] in ("隐藏绿框", "看选点"):
                show_mark = not show_mark
                continue
            if buttons[selected][0] in ("看物品图", "看位置图"):
                if place_frame is None:
                    try:
                        place_frame = decode_photo(pointing[1])
                        place_mark = marked_copy(place_frame, pointing[2], pointing[3], self.demo.accent)
                    except (OSError, RuntimeError, ValueError, AttributeError):
                        place_frame = None
                        self.screen("无法打开位置图", [("返回", 526, 6, 100, 52)])
                        continue
                showing_place = not showing_place
                continue
            if buttons[selected][0] == "云端朗读":
                if self.screen("发送描述文字给 VoxCPM2 朗读？",
                               [("取消", 80, 370, 170, 55), ("朗读", 370, 370, 170, 55)],
                               [(18, 310, "将按这条描述的原始语言朗读。")]
                               if english else (), photo=frame) == 1:
                    try:
                        self.demo.speak(detail, frame)
                    except (map_client.MapError, OSError, RuntimeError, subprocess.TimeoutExpired):
                        self.screen("朗读失败，请检查网络和扬声器", [("返回", 548, 6, 80, 41)])
                continue
            if buttons[selected][0] == "云端识别":
                if self.screen("上传这张照片给 MiniCPM-V？",
                               [("取消", 80, 370, 170, 55), ("上传识别", 370, 370, 170, 55)],
                               photo=frame) == 1:
                    self.demo.draw("正在识别…")
                    try:
                        detail = map_client.describe(data, map_client.ENGLISH_DESCRIPTION) if english else map_client.describe(data)
                        with db:
                            db.execute("UPDATE captures SET description=?,status='described' WHERE id=?",
                                       (detail, row["id"]))
                        can_describe = False
                        can_read = True
                    except map_client.MapError as exc:
                        detail = app_locale.select(self.demo, str(exc), "照片识别失败。请检查连接后重试。")
                    page = 0
                continue
            page += -1 if buttons[selected][0] == "前一页" else 1
