from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"photo_voice_demo"),str(ROOT/"skills/pine-memory")]
import finger_memory as fm
import memory_store
import reader
import voice_preview

STAMP = "2026-12-04T12:00:00+08:00"
ITEM = fm.Shot(STAMP,b"\xff\xd8item\xff\xd9")
PLACE = fm.Shot(STAMP,b"\xff\xd8place\xff\xd9")


def identify(shot, destination):
    return fm.Target(shot,140,195),dict(item="耳机盒",place="蓝色收纳盒里" if destination else "杯子旁")


class SpokenMemory(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"private.db"
        self.enterContext(patch.object(memory_store,"DATABASE",self.path))
        self.pool = self.enterContext(ThreadPoolExecutor(2))
        self.session = fm.Session(Mock(return_value=ITEM),identify)
        self.session.ready(True)

    def call(self, action, utterance="", **kwargs):
        return self.session.submit(dict(action=action,utterance=utterance,**kwargs))[1]

    def capture(self, action, utterance=""):
        task = self.pool.submit(self.call,action,utterance)
        until = time.monotonic()+3
        while not task.done() and time.monotonic()<until:
            self.session.pump()
            time.sleep(.001)
        return task.result(timeout=2)

    def start(self):
        self.assertEqual(self.call("prepare","帮我记住这个")["status"],"pending")
        self.assertEqual(self.capture("scan")["status"],"review")

    def test_one_sentence_saves_recent_frame_and_labels_inference(self):
        self.session.recent = Mock(return_value=ITEM)
        self.session.identify = lambda shot, _: (fm.Target(shot,140,195,True),
                                                dict(item="耳机盒",place="黄色杯子旁"))
        result = self.capture("prepare","松果，帮我记住这个放在这里。")
        self.assertEqual(result["status"],"saved")
        self.session.capture.assert_not_called()
        self.assertFalse(self.session.active)
        for name in ("耳机盒", reader.RECENT_VIEW):
            row = reader.query([name],[],path=self.path)["results"][0]["records"][0]
            self.assertEqual(row["evidence"],"auto_view")
            self.assertIn("未经本人核对",row["detail"])

    def test_uncertain_and_missing_place_need_an_answer(self):
        import desk_voice
        for place,answer in [("",dict(action="correct",utterance="在玄关蓝盒里")),
                             ("黄杯旁",dict(action="confirm",utterance="是的"))]:
            session = fm.Session(identify=lambda shot,_:(fm.Target(shot,100,200),dict(item="耳机盒",place=place)))
            self.assertEqual(session.quick(ITEM)[1]["status"],"review")
            req = desk_voice.ObservationRequest(remember_view=True,finger=fm.Session())
            req.resume_draft = (session.object,session.values)
            req.ready(True)
            if not place:
                self.assertFalse(self.path.exists())
                self.assertNotEqual(req.submit_view(dict(action="confirm",utterance="是的"))[1]["status"],"saved")
                self.assertNotEqual(req.submit_view(dict(action="correct",utterance="在玄关吗",place_hint="玄关"))[1]["status"],"saved")
            self.assertEqual(req.submit_view(answer)[1]["status"],"saved")
            self.assertTrue(req.should_end(time.monotonic()))
            self.assertIn("记住",req.receipt)
            self.assertNotEqual(req.submit_view(answer)[1]["status"],"saved")

    def test_no_point_or_ambiguous_place_never_auto_saves(self):
        import json
        for phrase in ("不要帮我记住这个放在这里","他说记住这个放在这里","记住这个放在这里吗？","拍照记住这个"):
            self.assertFalse(fm.instant_request(phrase))
        session = fm.Session()
        for pointing,place in [(False,"黄杯旁"),(True,"手里"),(True,"桌上"),(True,"可能在抽屉")]:
            data=dict(pointing=pointing,place=place,item="耳机盒",clear=True,x=500,y=500)
            with patch.object(fm.map_client,"describe_images",return_value=json.dumps(data)):
                self.assertNotEqual(session.quick(ITEM)[1]["status"],"saved")
        self.assertFalse(self.path.exists())

    def test_buffer_is_bounded_and_discards_stale_or_disconnected_frames(self):
        import point_window
        window = point_window.Window()
        frame = Mock()
        with patch.object(point_window.time,"monotonic",side_effect=range(12)):
            for _ in range(10):
                window.add(frame)
            self.assertEqual(len(window.frames),7)
            self.assertIs(window.frames[-1][-1],frame.copy.return_value)
            window.add(None)
            self.assertFalse(window.frames)

    def test_two_photos_one_record_only_after_confirmation(self):
        self.start()
        self.session.capture.return_value = PLACE
        self.assertIn("蓝色",self.capture("place")["place"])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.call("confirm")["status"],"saved")
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        with closing(memory_store.connect()) as db:
            self.assertEqual(db.execute("SELECT jpeg FROM captures").fetchone()[0],ITEM.jpeg)
            self.assertEqual(db.execute("SELECT place_jpeg FROM pointing_views").fetchone()[0],PLACE.jpeg)
            self.assertEqual(db.execute("SELECT count(*) FROM placements").fetchone()[0],1)
        latest=reader.query([reader.RECENT_VIEW],[],path=self.path)["results"][0]["records"][0]
        self.assertIn("分开",latest["detail"])
        self.assertIn("蓝色",latest["detail"])

    def test_live_question_does_not_save_or_replace_draft(self):
        self.session.peek=Mock(return_value=PLACE)
        with patch.object(fm,"describe_now",return_value="我看到蓝色盒子") as model:
            self.assertIn("蓝色",self.capture("look","你现在看到了什么")["message"])
            model.assert_called_once_with(PLACE,"你现在看到了什么")
            self.start()
            self.capture("look","看看画面")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.call("confirm")["status"],"saved")

    def test_correction_and_retake(self):
        self.start()
        result=self.call("correct","位置改成玄关",place_hint="玄关")
        self.assertEqual(result["place"],"玄关")
        self.assertEqual(self.call("confirm")["status"],"saved")
        self.start()
        self.session.identify=lambda *a:None
        self.assertEqual(self.capture("place")["status"],"retry")
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        self.assertEqual(self.capture("scan")["status"],"retry")
        self.assertNotEqual(self.call("confirm")["status"],"saved")

    def test_cancel_disconnect_and_expiry(self):
        self.start()
        self.call("cancel")
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        self.start()
        self.session.ready(False)
        self.session.ready(True)
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        self.start()
        self.session.deadline=time.monotonic()-1
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        self.assertFalse(self.path.exists())

    def test_cancel_during_model_request_discards_late_result(self):
        started,release=threading.Event(),threading.Event()
        def slow(*args):
            started.set()
            release.wait(2)
            return identify(*args)
        self.session.identify=slow
        self.call("prepare")
        task=self.pool.submit(self.capture,"scan")
        self.assertTrue(started.wait(2))
        self.call("cancel")
        release.set()
        self.assertEqual(task.result(timeout=3)["status"],"cancelled")
        self.assertNotEqual(self.call("confirm")["status"],"saved")
        self.assertFalse(self.path.exists())

    def test_reject_unpointed_invalid_and_out_of_frame(self):
        for raw in ('{}','bad','{"pointing":false,"item":"杯子"}',
                    '{"pointing":true,"item":"杯子","x":2000,"y":25}',
                    '{"pointing":true,"item":"这个","x":12,"y":42}'):
            with patch.object(fm.map_client,"describe_images",return_value=raw):
                self.assertIsNone(fm.recognize(ITEM,False))

    def test_lost_camera_never_reuses_previous_frame(self):
        cam=Mock()
        cam.read.side_effect=[object(),None,OSError()]
        feed=voice_preview.Preview(lambda:cam)
        feed.read()
        self.assertIsNotNone(feed.frame)
        feed.read()
        self.assertIsNone(feed.frame)
        feed.read()
        self.assertIsNone(feed.frame)
        cam.close.assert_called_once()
