"""Board-only navigation check using Maix rendering, synthetic input and private storage.

No physical camera, display, microphone, user database or network is used.
"""
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import base64
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"photo_voice_demo"))


def run():
    from maix import image
    import main, view_ui, memory_store
    image.load_font(main.FONT_NAME,main.FONT,24)
    scene = image.load(str(ROOT/"integrations/openclaw/screen/scene.png"))
    w,h = scene.width()//2, scene.height()
    frame = scene.crop(w,(h-w*3//4)//2,w,w*3//4).resize(640,480)
    demo = object.__new__(main.Demo)
    demo.width, demo.height = 640,480
    demo.accent = image.Color.from_rgb(93,233,183)
    demo.background = image.Color.from_rgb(13,27,42)
    demo.wake_enabled = demo.teaching = demo.hands_free_desk = False
    demo.observer = None
    demo.history = main.HistoryUI(demo)
    demo.screen = Mock()
    def show(canvas):
        print("FRAME",base64.b64encode(main.jpeg_bytes(canvas)).decode(),flush=True)
    demo.screen.show.side_effect = show
    demo.draw(demo.preview_hint(),frame=frame.copy(),preview=True)
    # Advance only on fresh touches, including through the original-photo toggle.
    taps = [(196,275),(462,426),(501,437),(288,434),(75,408),(75,140),(580,22),(580,22)]
    demo.touch = Mock()
    demo.touch.read.side_effect = [event for x,y in taps for event in [(0,0,False),(x,y,True)]]
    cam = Mock()
    cam.read.return_value = frame
    proposal = dict(item="黑色耳机盒",place="木桌上，黄色杯子左侧")
    with tempfile.TemporaryDirectory() as folder, patch.object(memory_store,"DATABASE",Path(folder)/"test.db"), \
         patch.object(view_ui,"camera",SimpleNamespace(Camera=lambda *a,**kw:cam)), \
         patch.object(view_ui,"suggest",return_value=(proposal,"这是识别建议，请核对后再保存")):
        assert "#1" in demo.remember_view()
        cam.close.assert_called_once()
        with closing(memory_store.connect()) as db:
            assert db.execute("SELECT count(*) FROM view_links").fetchone()[0] == 1
            demo.history.clues(db,"最近拍照记的物品")
    print("PASS simulated touch, real Maix rendering, isolated save and recall")


if __name__=="__main__":
    run()
