"""Live local view during audio chat. Only a requested still crosses the model boundary."""
from datetime import datetime
import textwrap
import time

import app_locale


class Preview:
    def __init__(self, open_camera=None):
        self.open_camera = open_camera or self._open
        self.cam = self.frame = None
        self.retry_at = 0
        self.stamp = None

    @staticmethod
    def _open():
        from maix import camera, image
        return camera.Camera(640, 480, image.Format.FMT_RGB888, fps=15)

    def read(self):
        # Never use a previous frame when a read fails or the camera reconnects.
        self.frame = None
        if time.monotonic() < self.retry_at:
            return
        try:
            if self.cam is None:
                self.cam = self.open_camera()
            self.frame = self.cam.read(block_ms=180)
            if self.frame is not None:
                self.stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        except Exception as exc:
            print("Voice preview unavailable",type(exc).__name__,flush=True)
            self.close()
            self.retry_at = time.monotonic()+2

    def shot(self, pointing=True):
        from finger_memory import Shot, local_tip
        from observation import jpeg_bytes
        if self.frame is None:
            raise RuntimeError("no current frame")
        return Shot(self.stamp, jpeg_bytes(self.frame), local_tip(self.frame) if pointing else None)

    def close(self):
        cam, self.cam, self.frame = self.cam, None, None
        if cam is not None:
            try:
                cam.close()
            except Exception as exc:
                print("Voice camera close failed",type(exc).__name__,flush=True)


def draw(demo, image, preview, label, ready, pending, hands_free, buttons):
    canvas = image.Image(demo.width,demo.height)
    canvas.draw_rect(0,0,demo.width,demo.height,demo.background,-1)
    if preview.frame is None:
        demo.text(canvas,110,154,"正在等待相机画面")
    else:
        canvas.draw_image(8,12,preview.frame.resize(432,324))
    color = demo.accent if ready else image.Color.from_rgb(255,190,72)
    canvas.draw_rect(455,28,15,15,color,-1)
    demo.text(canvas,480,23,"语音对话",.92)
    if pending == "start":
        hints = ["桌面观察", "说「取消」可撤回" if hands_free else "点下方按钮确认"]
    elif pending == "stop":
        hints = ["已停止观察","还可继续说话"]
    elif pending == "remember_view":
        hints = ["指着物品说","「拍照识别」","也可点去取景"]
    elif pending == "finger":
        hints = ["请听松果回答","没看清时再补充","说取消可放弃"]
    elif pending == "ending":
        hints = ["正在退出对话"]
    elif not ready:
        hints = ["请等语音就绪"]
    else:
        hints = ["试着问松果","现在看到什么？","或指着物品说","记住这个放在这里"]
        if getattr(demo,"observer",None):
            hints.append("桌面观察已暂停")
    if app_locale.english(demo):
        labels = textwrap.wrap(app_locale.translate("en", label), width=18)[:2]
        lines = [line for hint in hints for line in textwrap.wrap(app_locale.translate("en", hint), width=18)]
        for i, line in enumerate(lines[:8]):
            demo.text(canvas,452,109+i*24,line,.75)
    else:
        labels = [label[i:i+9] for i in range(0,len(label),9)]
        for i,line in enumerate(hints):
            demo.text(canvas,452,104+i*38,line,.77)
    for i, line in enumerate(labels):
        demo.text(canvas,452,60+i*21,line,.76)
    for text,rect in buttons:
        demo.button(canvas,text,*rect)
    demo.text(canvas,14,432,"问画面或指物识别时发单张给 ModelBest · 说「关闭对话」可退出",.75)
    demo.screen.show(canvas)
