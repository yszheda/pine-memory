import os
import subprocess
import tempfile
from array import array
from concurrent.futures import Future
import math
import threading
import voice_session
from point_window import Window
import time
import textwrap
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from maix import app, camera, display, err, image, touchscreen

import app_locale
import map_client
import memory_store
import voice_greeting
import wear
from history_ui import HistoryUI
from observation import DeskObserver, OBJECT_NAMES, ObjectLearner, jpeg_bytes


BUSY = Path("/maixapp/modelbest/run/busy")
FONT = "/maixapp/share/font/SourceHanSansCN-Regular.otf"
WAKE_FLAG = Path("/root/.config/pineacam/wake_enabled")
FONT_NAME = "photo_voice_cn"
SAMPLE_RATE = 48000
SPEAKER = "hw:CARD=Audio,DEV=1"
POINT_LOOK_TIMEOUT = 22
PLAYBACK_LEAD = bytes(SAMPLE_RATE // 2)
PIN_LEFT = 455


@lru_cache(maxsize=256)
def label_width(label):
    return image.string_size(label, font=FONT_NAME).width()


def _play_point_cue():
    length = SAMPLE_RATE // 12
    samples = array("h")
    for index in range(length):
        envelope = min(1, index / 250, (length - index) / 250)
        sample = round(2600 * envelope * math.sin(2 * math.pi * 880 * index / SAMPLE_RATE))
        samples.extend((sample, sample))
    try:
        subprocess.run(["aplay", "-q", "-D", SPEAKER, "-t", "raw", "-f", "S16_LE",
                        "-r", str(SAMPLE_RATE), "-c", "2"], input=samples.tobytes(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1)
    except (OSError, subprocess.SubprocessError):
        pass


def play_point_cue():
    threading.Thread(target=_play_point_cue, daemon=True).start()


def background_call(function, *args):
    future = Future()

    def run():
        try:
            result = function(*args)
        except Exception as exc:
            future.set_exception(exc)
        else:
            future.set_result(result)

    threading.Thread(target=run, daemon=True).start()
    return future


def wait_for_job(future, touch, held, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, _, down = touch.read()
        if app.need_exit() or (down and not held):
            return "cancelled", None
        held = down
        if future.done():
            return "ready", future.result()
        time.sleep(.025)
    return "timeout", None


def point_recognition(demo, session, shot):
    """The worker can return a proposal. Only the foreground can accept and save it."""
    _, _, held = demo.touch.read()
    previous = getattr(demo, "_point_request", None)
    if isinstance(previous, Future) and not previous.done():
        return "上一张还在处理，请稍后再试。", None
    if app.need_exit():
        return "已取消，这次没有保存。", None
    demo._point_request = background_call(session.identify, shot, False)
    status, result = wait_for_job(demo._point_request, demo.touch, held, POINT_LOOK_TIMEOUT)
    messages = {"cancelled": "已取消，这次没有保存。", "timeout": "识别超时，这次没有保存。"}
    return messages.get(status, ""), result

@contextmanager
def device_busy():
    # The OTA updater ignores a busy marker whose PID no longer exists.
    if BUSY.exists():
        owner = BUSY.read_text().strip()
        if not owner.isdigit() or Path(f"/proc/{owner}").exists():
            raise RuntimeError("Another app is using the device")
        BUSY.unlink()

    with BUSY.open("x") as marker:
        marker.write(f"{os.getpid()}\n")
        identity = os.fstat(marker.fileno())
    try:
        yield
    finally:
        try:
            current = BUSY.stat()
            if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                BUSY.unlink()
        except FileNotFoundError:
            pass


def play_wav(wav, touch):
    decoded = subprocess.run(
        ["/usr/local/bin/ffmpeg", "-v", "error", "-f", "wav", "-i", "pipe:0",
         "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "2", "pipe:1"],
        input=wav, capture_output=True, timeout=12,
    )
    if decoded.returncode or not decoded.stdout:
        raise RuntimeError("语音 WAV 解码失败")
    return play_pcm(PLAYBACK_LEAD + decoded.stdout, touch)


def play_pcm(pcm, touch):
    duration = len(pcm) / (4 * SAMPLE_RATE)
    # A seekable input lets the UI poll touch while ALSA drains the audio.
    with tempfile.TemporaryFile() as audio:
        audio.write(pcm)
        audio.seek(0)
        _, _, held = touch.read()
        player = subprocess.Popen(
            ["aplay", "-q", "-D", SPEAKER, "-t", "raw", "-f", "S16_LE",
             "-r", str(SAMPLE_RATE), "-c", "2"], stdin=audio)
        try:
            deadline = time.monotonic() + duration + 5
            while player.poll() is None:
                _, _, down = touch.read()
                if app.need_exit() or (down and not held):
                    return False
                held = down
                if time.monotonic() >= deadline:
                    raise RuntimeError("扬声器播放超时")
                time.sleep(.025)
            if player.returncode:
                raise RuntimeError("扬声器播放失败")
        finally:
            if player.poll() is None:
                player.terminate()
                try:
                    player.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    player.kill()
                    player.wait()
    print(f"Speaker playback drained: {duration:.2f}s at {SAMPLE_RATE} Hz", flush=True)
    return True


def preview_action(x, y, buttons, panel_top=422):
    if PIN_LEFT <= x < 632 and 427 <= y < 479 and any(b[3] == "find" for b in buttons):
        return "remember_view"
    if 60 <= y < 102 or y >= panel_top:
        return None
    if y < 60:
        for _, left, width, action in buttons:
            if 3 <= y < 57 and left <= x < left + width:
                return action
        return None
    return "capture"


def wear_action(x, y, dark, width, height):
    if dark:
        return "stop"
    if width - 158 <= x < width - 22 and 20 <= y < 74:
        return "dark"
    if 30 <= x < width - 30 and height - 92 <= y < height - 32:
        return "stop"
    return None


def wait_release(touch):
    # Drain queued taps from playback. Require a fresh press after a quiet release.
    quiet = time.monotonic()
    while not app.need_exit():
        if touch.read()[2]:
            quiet = time.monotonic()
        elif time.monotonic() - quiet >= 0.25:
            return
        time.sleep(0.008)


class Demo:
    finger_memory = True

    def __init__(self):
        self.screen = display.Display()
        self.touch = touchscreen.TouchScreen()
        self.width = self.screen.width()
        self.height = self.screen.height()
        self.background = image.Color.from_rgb(13, 27, 42)
        self.accent = image.Color.from_rgb(93, 233, 183)
        err.check_raise(image.load_font(FONT_NAME, FONT, 24), "Cannot load Chinese font")
        self.history = HistoryUI(self)
        self.language = app_locale.read()
        self.learner = ObjectLearner()
        self.observer = None
        self.desk_saved = 0
        self.teaching = False
        self.wake_enabled = WAKE_FLAG.exists()
        self.hands_free_desk = False

    def listen(self):
        if not getattr(self, "wake_enabled", False):
            return None
        from wake import WakeListener
        listener = getattr(self, "_wake_listener", None)
        if listener is None:
            options = {}
            if app_locale.english(self):
                from stream_wake import english_available
                if not english_available():
                    return None
                options["language"] = "en"
            listener = self._wake_listener = WakeListener(allow_point=True, warm_point=True, **options)
        else:
            listener.resume()
        return listener

    def stop_wake(self):
        listener = getattr(self, "_wake_listener", None)
        if listener is not None:
            listener.close()
            self._wake_listener = None
        window = getattr(self, "_point_window", None)
        if window is not None:
            window.release()

    def point_frames(self):
        window = getattr(self, "_point_window", None)
        if window is None:
            window = self._point_window = Window()
        window.clear()
        if getattr(self, "wake_enabled", False):
            window.warm()
        return window

    def point_accepted(self):
        play_point_cue()
        self.draw("已听到，正在看你指的地方…")

    def switch_language(self):
        language = "zh" if app_locale.english(self) else "en"
        # Closing waits for the previous process to exit before the new locale
        # can launch its model. A paused worker still owns its model memory.
        self.stop_wake()
        self.wake_ready = False
        app_locale.save(language)
        self.language = language
        return "已切换到中文" if language == "zh" else "Switched to English"

    def toggle_wake(self):
        if self.wake_enabled:
            WAKE_FLAG.unlink(missing_ok=True)
            self.wake_enabled = False
            self.stop_wake()
            return "语音唤醒已关闭"
        choice = self.history.screen("开启语音唤醒和指物记忆？",
            [("取消", 70, 355, 180, 55), ("开启唤醒", 365, 355, 190, 55)],
            [(28, 108, "取景和随身拍时本机监听。说「你好松果」聊天。"),
             (28, 157, "松果，帮我记住这个放在这里。"),
             (28, 206, "上传单张给 ModelBest，清楚就保存，否则追问。"),
             (28, 255, "唤醒会停止随身拍。可在更多关闭唤醒。")])
        if choice == 1:
            WAKE_FLAG.parent.mkdir(parents=True, exist_ok=True)
            WAKE_FLAG.touch(mode=0o600)
            self.wake_enabled = True
            return "等待蓝色提示后再说「你好松果」"
        return ""

    def text(self, canvas, x, y, text, scale=1.0):
        text = self.label(text)
        if app_locale.english(self) and text:
            scale = min(scale, max(0.58, (self.width - x - 12) / max(1, label_width(text))))
        canvas.draw_string(x, y, text, image.COLOR_WHITE, scale=scale, font=FONT_NAME)

    def label(self, value):
        return app_locale.translate(getattr(self, "language", "zh"), value)

    def button(self, canvas, label, x, y, width, height):
        label = self.label(label)
        canvas.draw_rect(x, y, width, height, self.accent, 1)
        # Keep long history rows left-aligned and short touch targets centered.
        if app_locale.english(self):
            measured = max(1, label_width(label))
            scale = min(1 if height >= 50 else .82, (width - 18) / measured)
            offset = max(9, int((width - measured * scale) / 2)) if width <= 302 else 9
            self.text(canvas, x + offset, y + (height - 24) // 2, label, scale)
            return
        units = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in label)
        scale = 1.0 if height >= 50 and units * 12 <= width - 18 else 0.82
        offset = max(9, int((width - units * 12 * scale) / 2)) if width <= 302 else 9
        self.text(canvas, x + offset, y + (height - 24) // 2, label, scale)

    def header_buttons(self):
        if self.teaching:
            return (("取消认物", 8, 140, "teach"),)
        return (
            ("找东西", 8, 112, "find"),
            ("停止观察" if self.observer else "自动拍照", 128, 134, "monitor"),
            ("看照片", 270, 106, "history"),
            ("语音对话", 384, 138, "voice"),
            ("更多", 530, 102, "more"),
        )

    def remember_view(self, item_hint="", place_hint=""):
        import view_ui
        return view_ui.remember(self, item_hint, place_hint)

    def set_desk_observation(self, enabled):
        if not enabled:
            was_active = self.observer is not None
            self.observer = None
            return f"桌面观察已关闭 · 本次存了 {self.desk_saved} 张" if was_active else "桌面观察已关闭"
        self.teaching = False
        if self.observer is None:
            try:
                self.observer = DeskObserver()
                self.desk_saved = 0
            except Exception as exc:
                print("Desk observer unavailable", type(exc).__name__, flush=True)
                return "无法开启桌面观察 · 请检查本机模型"
        return "桌面观察已开启 · 固定相机，移开手"

    def auto_menu(self):
        choice = self.history.screen("什么时候自动拍照？", [
            ("返回", 530, 6, 98, 52),
            ("开始桌面观察", 18, 94, 202, 78),
            ("开始随身拍", 18, 235, 202, 78),
        ], [
            (240, 90, "相机固定放好，先记住桌面原样。"),
            (240, 128, "杯子等物品变化、手移开后存图。"),
            (240, 166, "仅识别部分种类，不能保证认出小物件。"),
            (240, 230, "手动开启，走动时自动挑选清晰画面。"),
            (240, 268, "挂胸前或手持都可以，需手动停止。"),
            (20, 365, "两种模式都在本机存照片。请先告知身边的人。"),
            (20, 406, "随身照片默认没有文字，需在「看照片」中补识别。"),
        ])
        return {1: "monitor", 2: "wear"}.get(choice)

    def more_menu(self):
        choice = self.history.screen("更多", [
            ("返回", 530, 6, 98, 52),
            ("教它认物", 20, 78, 178, 64),
            ("关闭唤醒" if self.wake_enabled else "开启唤醒", 20, 166, 178, 64),
            ("退出应用", 20, 379, 178, 64),
            ("关闭免确认" if self.hands_free_desk else "语音免确认", 20, 254, 178, 64),
            ("中文" if app_locale.english(self) else "English", 20, 325, 178, 46),
        ], [
            (215, 76, "给物品拍样本、起名，以后尝试认出它。"),
            (215, 109, "要记位置，点语音说「记住钥匙在玄关」。"),
            (215, 181, "开启后，可在取景时说「你好松果」。"),
            (215, 251, "说「开始桌面观察」后，免去点屏确认。"),
            (215, 287, "仅本次打开应用有效。对话中可说停止观察。"),
            (215, 334, "App language / 应用语言"),
            (215, 395, "停止拍摄和监听，返回系统桌面。"),
        ])
        return {1: "teach", 2: "wake", 3: "exit", 4: "hands_free", 5: "language"}.get(choice)

    def toggle_hands_free(self):
        if self.hands_free_desk:
            self.hands_free_desk = False
            return "语音开启观察时，需要点屏确认"
        choice = self.history.screen("允许用语音直接开启桌面观察？", [
            ("取消", 45, 376, 190, 62), ("本次允许", 366, 376, 215, 62),
        ], [
            (24, 90, "进入语音对话，说「开始桌面观察」。"),
            (24, 139, "倒计时内可取消。随后结束对话，回到取景自动观察。"),
            (24, 188, "物品变化时会在本机存图。请先告知周围的人。"),
            (24, 237, "设备可能听错，也可能响应旁人。退出应用后授权失效。"),
            (24, 286, "随时点「停止观察」，或在语音对话里说「停止观察」。"),
        ])
        self.hands_free_desk = choice == 1
        return "本次允许语音直接开启桌面观察" if self.hands_free_desk else ""

    def preview_hint(self):
        if self.teaching:
            return "把一件物品放进框里，点画面拍样本，再起名"
        if self.observer:
            if self.observer.baseline is None:
                return "桌面观察中 · 请固定相机，移开手，等待几秒"
            return f"观察已存 {self.desk_saved} 张 · 等待变化，手动拍会上传"
        if getattr(self, "wake_ready", False):
            return "松果，帮我记住这个放在这里"
        return "点画面拍照，上传识别并朗读"

    def draw(self, status, detail="", frame=None, preview=False):
        if frame is None:
            canvas = image.Image(self.width, self.height)
            canvas.draw_rect(0, 0, self.width, self.height, self.background, -1)
        else:
            canvas = frame
            if (frame.width(), frame.height()) != (self.width, self.height):
                canvas = frame.resize(self.width, self.height)
        canvas.draw_rect(0, 0, self.width, 60 if preview else 52, self.background, -1)
        if not preview:
            canvas.draw_string(18, 11, self.label("松果记忆"), self.accent, font=FONT_NAME)
        if preview:
            for label, x, width, _ in self.header_buttons():
                self.button(canvas, label, x, 3, width, 54)
            canvas.draw_rect(0, 60, self.width, 42, self.background, -1)
            listening = self.wake_enabled and getattr(self, "wake_ready", False)
            label = ("你好松果 · 指物会上传一张并记位置" if listening else
                     "正在恢复唤醒监听…" if self.wake_enabled else "点语音对话说「记住钥匙在玄关」· 唤醒已关")
            if app_locale.english(self) and self.wake_enabled and not listening:
                from stream_wake import english_available
                if not english_available():
                    label = "Tap Voice to talk. English wake is unavailable."
            if self.teaching:
                label = "取样时暂停唤醒和桌面观察 · 取消可回到取景"
            color = image.Color.from_rgb(86, 174, 255) if listening else image.Color.from_rgb(165, 175, 185)
            canvas.draw_rect(14, 74, 16, 16, color, -1)
            self.text(canvas, 42, 69, label, 0.82 if self.hands_free_desk else 0.92)
            if self.hands_free_desk:
                canvas.draw_string(493, 69, self.label("观察免确认"), self.accent, scale=0.85, font=FONT_NAME)
            if self.teaching:
                self.text(canvas, 175, 17, "教它认物 · 保存外观和名字", 0.88)
                size = min(self.width, self.height) // 2
                canvas.draw_rect((self.width - size) // 2, (self.height - size) // 2,
                                 size, size, self.accent, 2)
        pin = preview and not self.teaching
        status, detail = self.label(status), self.label(detail)
        english = app_locale.english(self)
        line_width = (29 if pin else max(20, (self.width - 36) // 12)) if english else (
            17 if pin else max(10, (self.width - 36) // 24))
        lines = textwrap.wrap(status, width=line_width)
        if len(lines) > 4:
            lines = lines[:4]
            lines[-1] = lines[-1][:-1] + "…"
        panel_height = max(58 if pin else 0, 20 + 32 * (len(lines) + bool(detail)))
        y = self.height - panel_height if frame is not None else (self.height - panel_height) // 2
        canvas.draw_rect(0, y, self.width, panel_height, self.background, -1)
        text_left = 18
        # Keep wide glyphs on the text side, even in a 29-character line.
        text_width = PIN_LEFT - text_left - 14
        for index, line in enumerate(lines):
            scale = min(1.0, text_width / max(1, label_width(line))) if english and pin else 1.0
            canvas.draw_string(text_left, y + 9 + index * 32, line, image.COLOR_WHITE, scale=scale, font=FONT_NAME)
        if pin:
            self.button(canvas, "记这里", PIN_LEFT, 427, 177, 52)
        if detail:
            scale = min(0.8, text_width / max(1, label_width(detail))) if english and pin else 0.8
            canvas.draw_string(text_left, y + 9 + len(lines) * 32, detail, self.accent, scale=scale, font=FONT_NAME)
        self.screen.show(canvas)
        if preview:
            # Match the visible status panel, including multi-line notices.
            self.preview_panel_top = y

    def wear_screen(self, count):
        canvas = image.Image(self.width, self.height)
        canvas.draw_rect(0, 0, self.width, self.height, self.background, -1)
        canvas.draw_string(30, 44, self.label("● 随身拍正在选照片"), image.Color.from_rgb(255, 115, 115),
                           scale=1.4, font=FONT_NAME)
        self.text(canvas, 30, 116, f"本次已保存 {count} 张 · 照片留在本机")
        if self.wake_enabled:
            label = "本地唤醒中 · 说你好松果可停止拍照并对话" if self.wake_ready else "正在恢复唤醒监听…"
            self.text(canvas, 30, 169, label)
        self.text(canvas, 30, 230, "息屏后仍会拍照。息屏时轻触任意位置即停止。")
        self.text(canvas, 30, 280, "在「看照片」里可逐张补识别。")
        self.button(canvas, "息屏继续拍", self.width - 158, 20, 136, 54)
        self.button(canvas, "停止随身拍，返回取景", 30, self.height - 92, self.width - 60, 60)
        self.screen.show(canvas)

    def wear_capture(self, db):
        window = self.point_frames()
        recorder = wear.Recorder(db)
        selector = wear.Keyframes()
        count = 0
        self.wake_ready = False
        self.wear_screen(count)
        brightness = self.screen.get_backlight()
        dark = False
        cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=15)
        listener = None
        try:
            listener = self.listen()
            self.screen.set_backlight(min(brightness, 20))
            _, _, pressed = self.touch.read()
            next_sample = time.monotonic() + 1.5
            print("Wear recording started", flush=True)
            while not app.need_exit():
                if listener and listener.poll():
                    if getattr(listener,"point_requested",False) is True:
                        self.point_accepted()
                        return ("quick",window.take())
                    return "wake_voice"
                if listener and listener.ready != self.wake_ready:
                    self.wake_ready = listener.ready
                    if not dark:
                        self.wear_screen(count)
                frame = cam.read(block_ms=250)
                if listener:
                    window.add(frame, checking=getattr(listener, "checking_point", False) is True)
                x, y, down = self.touch.read()
                if down and not pressed:
                    action = wear_action(x, y, dark, self.width, self.height)
                    if action == "dark":
                        self.screen.set_backlight(0)
                        dark = True
                    elif action == "stop":
                        return f"随身拍已停止 · 本次 {count} 张"
                pressed = down
                now = time.monotonic()
                if frame is None or now < next_sample:
                    continue
                next_sample = now + wear.SAMPLE_SECONDS
                thumb = frame.resize(wear.WIDTH, wear.HEIGHT).to_format(image.Format.FMT_GRAYSCALE)
                pixels = bytes(thumb.to_bytes())
                if not selector.accept(pixels, now):
                    continue
                capture_id = recorder.save(capture_time(), jpeg_bytes(frame))
                selector.saved(pixels, now)
                count += 1
                print(f"Wear frame saved: {capture_id}", flush=True)
                if not dark:
                    self.wear_screen(count)
        except wear.WearLimit as exc:
            return str(exc)
        finally:
            try:
                if listener:
                    listener.pause()
                cam.close()
            finally:
                self.screen.set_backlight(brightness)
            print(f"Wear recording stopped: {count} frames", flush=True)
        return ""

    def speak(self, sentence, frame):
        self.draw(sentence, "正在合成语音…", frame.copy())
        wav = map_client.synthesize(sentence)
        self.draw(sentence, "播报中 · 轻触停止", frame.copy())
        return play_wav(wav, self.touch)

    def speak_saved_point(self, message, frame):
        if app_locale.english(self):
            pcm = voice_greeting.saved_pcm(voice_greeting.ENGLISH_SAVED_CACHE)
            detail = message.removeprefix("Saved. ")
        else:
            pcm = voice_greeting.saved_pcm()
            detail = message.removeprefix("记住了，")
        if pcm is None or detail == message:
            return self.speak(message, frame)
        if app.need_exit():
            return False
        self.draw(message, "位置播报 · 轻触停止", frame.copy())
        job = background_call(map_client.synthesize, detail)
        try:
            if not play_pcm(PLAYBACK_LEAD + pcm, self.touch):
                return False
        except (OSError, RuntimeError, subprocess.SubprocessError):
            print("Saved receipt audio unavailable", flush=True)
        status, wav = wait_for_job(job, self.touch, False, 30)
        if status == "timeout":
            raise TimeoutError("位置播报超时")
        return status == "ready" and play_wav(wav, self.touch)

    def show_result(self, db, frame, captured_at):
        jpeg = jpeg_bytes(frame)
        capture_id = memory_store.save_capture(db, captured_at, jpeg)
        print(f"Capture {capture_id} saved: {captured_at}, JPEG {len(jpeg)} bytes", flush=True)
        self.draw("正在理解画面…", "照片已保存", frame.copy())
        known = None
        try:
            known = self.learner.match(db, frame)
        except Exception as exc:
            print(f"Local item matching failed: {exc}", flush=True)
        try:
            if app_locale.english(self):
                sentence = map_client.describe(jpeg, map_client.ENGLISH_DESCRIPTION)
            else:
                sentence = map_client.describe(jpeg)
        except map_client.MapError as exc:
            with db:
                db.execute("UPDATE captures SET status = 'vision_failed', error = ? WHERE id = ?",
                           (str(exc), capture_id))
            print(f"Capture {capture_id}: {exc}", flush=True)
            return app_locale.select(self, f"{exc} · 照片已保存", "Description failed. The photo was saved.")

        if known:
            sentence = app_locale.select(self, f"画面中央可能是你教过的{known}。{sentence}",
                                         f"The object in the center may be your saved sample, {known}. {sentence}")
        with db:
            db.execute("UPDATE captures SET status = 'described', description = ?, tags = ? WHERE id = ?",
                       (sentence, known or "", capture_id))
        print(f"Capture {capture_id} described by {map_client.VISION_MODEL}", flush=True)
        try:
            completed = self.speak(sentence, frame)
        except (map_client.MapError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            message = "语音处理超时" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
            with db:
                db.execute("UPDATE captures SET status = 'speech_failed', error = ? WHERE id = ?",
                           (message, capture_id))
            print(f"Capture {capture_id} speech failed: {message}", flush=True)
            return "播报失败 · 描述已保存"
        with db:
            db.execute("UPDATE captures SET status = ? WHERE id = ?",
                       ("played" if completed else "stopped", capture_id))
        if not completed:
            return "已停止播报 · 照片和描述已保存"
        return "播报结束 · 已回到取景"

    def preview(self, db, notice):
        window = self.point_frames()
        cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30)
        listener = None
        try:
            listener = None if self.teaching else self.listen()
            message_until = time.monotonic() + 2 if notice else 0
            next_observation = time.monotonic() + 1
            ready = False
            self.preview_panel_top = 0
            wait_release(self.touch)
            pressed = False
            while not app.need_exit():
                if listener and listener.poll():
                    if getattr(listener,"point_requested",False) is True:
                        self.point_accepted()
                        return "quick", window.take()
                    return "wake_voice", None
                frame = cam.read(block_ms=500)
                if listener:
                    window.add(frame, checking=getattr(listener, "checking_point", False) is True)
                x, y, down = self.touch.read()
                if down and not pressed:
                    action = preview_action(x, y, self.header_buttons(), self.preview_panel_top)
                    if action and action != "capture":
                        print("Preview action", action, flush=True)
                        return action, None
                    if action == "capture" and frame is not None:
                        print(f"Tap at {x}, {y}", flush=True)
                        return "capture", (frame.copy(), capture_time())
                pressed = down
                if frame is not None:
                    now = time.monotonic()
                    if self.observer and not self.teaching and now >= next_observation:
                        next_observation = now + 1.5
                        try:
                            event = self.observer.observe(frame)
                            if event:
                                labels = [OBJECT_NAMES.get(name, name) for name in event]
                                description = "，".join(f"{label}{state}" for label, state in zip(labels, event.values()))
                                capture_id = memory_store.save_capture(db, capture_time(), jpeg_bytes(frame),
                                    description, source="observation", tags=" ".join(labels + list(event)))
                                print(f"Observation saved: {capture_id}", flush=True)
                                self.desk_saved += 1
                                notice, message_until = f"已存照片 #{capture_id} · {description}", now + 3
                        except Exception as exc:
                            print(f"Observation failed: {exc}", flush=True)
                            self.observer = None
                            notice, message_until = "观察出错，已关闭 · 可重新开启", now + 3
                    message = notice if now < message_until else self.preview_hint()
                    if window.held_at is not None:
                        message = "正在听清指令，已暂留画面"
                    self.wake_ready = bool(listener and listener.ready)
                    self.draw(message, frame=frame, preview=True)
                    if not ready:
                        print("Live preview ready", flush=True)
                        ready = True
        finally:
            if listener:
                listener.pause()
            cam.close()
        return "exit", None

    def quick_memory(self, shot):
        import finger_memory
        from observation import decode_photo
        if shot is None:
            return "没有可用画面，请再指一次"
        session = finger_memory.Session(language="en") if app_locale.english(self) else finger_memory.Session()
        try:
            frame = decode_photo(shot.jpeg)
            self.draw("正在看你指的物品和位置…", "单张画面发给 ModelBest · 轻触取消", frame.copy())
            notice, identified = point_recognition(self, session, shot)
            if notice:
                return self.label(notice)
            _, result = session.finish_quick(identified)
        except Exception:
            message = self.label("这次识别没完成，没有保存，请稍后再试。")
            try:
                self.speak(message, decode_photo(shot.jpeg))
            except Exception:
                pass
            return message
        message = result["message"]
        saved = result["status"] == "saved"
        if not saved and session.object is None:
            message = self.label("没看清，还没保存。请靠近一点，再说「松果，帮我记住这个放在这里」。")
        try:
            if saved:
                self.speak_saved_point(message, frame)
            else:
                wait = app_locale.select(self, "稍等，接通语音后请回答。", " Wait for voice to connect before answering.")
                self.speak(message if session.object is None else message + wait, frame)
        except Exception:
            if saved:
                return message + app_locale.select(self, " · 播报失败", " · audio unavailable")
        if saved or session.object is None:
            return message
        self.stop_wake()
        return voice_session.run(self,clarification=(session.object,session.values,message))

    def run(self):
        try:
            self.run_main()
        finally:
            self.stop_wake()

    def run_main(self):
        print("Pine UI language", getattr(self, "language", "zh"), flush=True)
        self.draw("正在启动取景…")
        with device_busy(), closing(memory_store.connect()) as db:
            notice = ""
            while not app.need_exit():
                action, capture = self.preview(db, notice)
                if action == "exit" or app.need_exit():
                    break
                try:
                    notice = ""
                    if action == "more":
                        action = self.more_menu()
                    elif action == "monitor" and not self.observer:
                        action = self.auto_menu()
                    if action is None:
                        continue
                    if action == "exit":
                        break
                    if action == "find":
                        action = self.history.find(db)
                        if action != "voice":
                            continue
                    if action == "remember_view":
                        notice = self.remember_view()
                    elif action == "language":
                        notice = self.switch_language()
                    elif action == "hands_free":
                        notice = self.toggle_hands_free()
                    elif action == "wake":
                        notice = self.toggle_wake()
                    elif action == "quick":
                        notice = self.quick_memory(capture)
                    elif action == "wake_voice":
                        self.stop_wake()
                        notice = voice_session.run(self, wake_triggered=True)
                    elif action == "history":
                        self.history.browse(db)
                    elif action == "monitor":
                        notice = self.set_desk_observation(self.observer is None)
                    elif action == "teach":
                        self.teaching = not self.teaching
                    elif action == "wear":
                        self.teaching = False
                        notice = self.wear_capture(db)
                        if isinstance(notice,tuple) and notice[0]=="quick":
                            notice = self.quick_memory(notice[1])
                        elif notice == "wake_voice":
                            self.stop_wake()
                            prefix = app_locale.select(self, "随身拍已停止 · ", "Wear Capture stopped · ")
                            notice = prefix + self.label(voice_session.run(self, wake_triggered=True))
                    elif action == "voice":
                        self.stop_wake()
                        notice = voice_session.run(self)
                    elif action == "capture" and self.teaching:
                        self.teaching = False
                        notice = self.history.learn(db, *capture)
                    elif action == "capture":
                        notice = self.show_result(db, *capture)
                except Exception as exc:
                    print(f"Recognition error: {exc}", flush=True)
                    notice = "操作未完成，请重试"


def capture_time():
    return datetime.now().astimezone().isoformat(timespec="seconds")


if __name__ == "__main__":
    Demo().run()
