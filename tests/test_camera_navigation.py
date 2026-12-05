"""Run the camera's actual menu handlers without Maix hardware."""
from contextlib import closing, nullcontext
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import threading
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "photo_voice_demo"
sys.path.insert(0, str(APP))
import memory_store


def load_camera():
    maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: False),
                           camera=Mock(), display=Mock(), err=Mock(), image=Mock(),
                           nn=Mock(), touchscreen=Mock())
    spec = spec_from_file_location("camera_navigation", APP / "main.py")
    module = module_from_spec(spec)
    with patch.dict(sys.modules, {"maix": maix}):
        spec.loader.exec_module(module)
    demo = object.__new__(module.Demo)
    demo.width, demo.height = 640, 480
    demo.wake_enabled = demo.teaching = demo.hands_free_desk = False
    demo.observer = None
    demo.history = module.HistoryUI(demo)
    return module, demo


class Navigation(unittest.TestCase):
    def setUp(self):
        self.main, self.demo = load_camera()
        self.ui = self.demo.history
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = self.enterContext(closing(memory_store.connect(Path(folder) / "memory.sqlite3")))

    def test_language_toggle_closes_paused_worker_before_changing_preference(self):
        changes = []
        self.demo.language = "zh"
        self.demo._wake_listener = Mock()
        self.demo._wake_listener.close.side_effect = lambda: changes.append("stopped")
        with patch.object(self.main.app_locale, "save", side_effect=changes.append):
            self.assertEqual(self.demo.switch_language(), "Switched to English")
            self.assertEqual(changes, ["stopped", "en"])
            self.assertIsNone(self.demo._wake_listener)
            self.assertEqual(self.demo.label("语音对话"), "Voice")
            self.assertEqual(self.demo.switch_language(), "已切换到中文")
        self.assertEqual(self.demo.label("语音对话"), "语音对话")

    def test_english_long_saved_notice_keeps_the_gap_before_the_pin_button(self):
        self.demo.language = "en"
        self.demo.screen = Mock()
        self.demo.background, self.demo.accent = Mock(), Mock()
        frame = Mock()
        frame.width.return_value, frame.height.return_value = 640, 480
        status = "Saved. " + "W" * 29 + " is beside the yellow mug."
        with patch.object(self.main, "label_width", side_effect=lambda text: len(text) * 20):
            self.demo.draw(status, "Another long " + "W" * 29, frame=frame, preview=True)
        lines = [call for call in frame.draw_string.call_args_list if call.args[0] == 18]
        self.assertTrue(lines[0].args[2].startswith("Saved."))
        self.assertTrue(any("yellow mug" in call.args[2] for call in lines))
        for call in lines:
            x, _, text = call.args[:3]
            self.assertLessEqual(x + len(text) * 20 * call.kwargs["scale"], self.main.PIN_LEFT - 14)
        self.assertEqual(self.main.preview_action(500, 450, self.demo.header_buttons()), "remember_view")

    def test_english_wear_wakeup_localizes_the_prefix_and_voice_outcome(self):
        self.demo.language = "en"
        self.demo.draw = Mock()
        self.demo.preview = Mock(side_effect=[("wear", None), ("exit", None)])
        self.demo.wear_capture = Mock(return_value="wake_voice")
        with patch.object(self.main, "device_busy", return_value=nullcontext()), \
                patch.object(self.main.memory_store, "connect", return_value=Mock()), \
                patch.object(self.main.voice_session, "run", return_value="语音已结束") as voice:
            self.demo.run_main()
        voice.assert_called_once_with(self.demo, wake_triggered=True)
        self.assertEqual(self.demo.preview.call_args.args[1], "Wear Capture stopped · Voice ended")

    def test_english_photo_detail_localizes_marker_and_preserves_the_original_text(self):
        import view_memory
        self.demo.language = "en"
        self.demo.accent = Mock()
        shot = b"\xff\xd8fixture\xff\xd9"
        photo_id = view_memory.save(self.db, "2026-12-05T09:00:00+08:00", shot, 20, 30,
                                    "black earbuds", "by the yellow mug", language="en", pointed=True, automatic=True)
        row = self.db.execute("SELECT * FROM captures WHERE id=?", (photo_id,)).fetchone()
        maix = SimpleNamespace(app=self.main.app, camera=self.main.camera, image=self.main.image, nn=Mock())
        with patch.dict(sys.modules, {"maix": maix}):
            import history_ui
            ui = history_ui.HistoryUI(self.demo)
            ui.screen = Mock(return_value=0)
            frame = Mock()
            frame.width.return_value, frame.height.return_value = 640, 480
            frame.copy.return_value = Mock()
            with patch.object(history_ui, "decode_photo", return_value=frame):
                ui.detail(self.db, row)
        _, _, lines = ui.screen.call_args.args
        self.assertIn("Automatic · Estimated pointing marker", lines[0][2])
        self.assertIn("black earbuds · by the yellow mug", " ".join(line[2] for line in lines))

    def test_cancelling_point_recognition_discards_even_a_late_clear_result(self):
        started, finish = threading.Event(), threading.Event()
        from finger_memory import Session, Shot, Target

        shot = Shot("2026-12-05T12:00:00+08:00", b"illustration")
        def identify(photo, _):
            started.set()
            if not finish.wait(2):
                raise TimeoutError()
            return Target(photo, 50, 50, True), {"item": "钥匙", "place": "杯子左侧"}
        session = Session(identify=identify)
        self.demo.touch = Mock()
        self.demo.touch.read.side_effect = lambda: (0, 0, started.is_set())
        try:
            notice, result = self.main.point_recognition(self.demo, session, shot)
            self.assertIn("取消", notice)
            self.assertIsNone(result)
        finally:
            finish.set()
        self.assertIsNotNone(self.demo._point_request.result(2))
        self.assertIsNone(session.object)
        self.assertEqual(self.db.execute("SELECT count(*) FROM placements").fetchone()[0], 0)

    def test_saved_receipt_and_detail_play_sequentially_and_synthesize_in_parallel(self):
        items = []
        synthesizing = threading.Event()
        self.demo.touch = Mock()
        self.demo.touch.read.return_value = (0, 0, False)
        self.demo.draw = Mock()
        def synthesize(text):
            self.assertEqual(text, "耳机放在黄杯左边。")
            synthesizing.set()
            return b"detail"
        def receipt(pcm, _):
            self.assertTrue(synthesizing.wait(2))
            items.append(pcm)
            return True
        def detail(wav, _):
            items.append(wav)
            return True
        with patch.object(self.main.voice_greeting, "saved_pcm", return_value=b"saved receipt"), \
                patch.object(self.main.map_client, "synthesize", side_effect=synthesize), \
                patch.object(self.main, "play_pcm", side_effect=receipt), \
                patch.object(self.main, "play_wav", side_effect=detail):
            self.assertTrue(self.demo.speak_saved_point("记住了，耳机放在黄杯左边。", Mock()))
        self.assertEqual(items, [self.main.PLAYBACK_LEAD + b"saved receipt", b"detail"])

    def test_unavailable_receipt_keeps_the_original_full_message(self):
        self.demo.speak = Mock(return_value=True)
        frame = Mock()
        with patch.object(self.main.voice_greeting, "saved_pcm", return_value=None):
            self.assertTrue(self.demo.speak_saved_point("记住了，耳机放在黄杯左边。", frame))
        self.demo.speak.assert_called_once_with("记住了，耳机放在黄杯左边。", frame)

    def test_cancelling_the_local_receipt_never_plays_the_follow_up(self):
        self.demo.touch = Mock()
        self.demo.draw = Mock()
        with patch.object(self.main.voice_greeting, "saved_pcm", return_value=b"saved receipt"), \
                patch.object(self.main.map_client, "synthesize", return_value=b"detail"), \
                patch.object(self.main, "play_pcm", return_value=False), \
                patch.object(self.main, "play_wav") as detail:
            self.assertFalse(self.demo.speak_saved_point("记住了，耳机放在黄杯左边。", Mock()))
        detail.assert_not_called()

    def test_cancel_empty_review_and_commit_failure_do_not_play_saved_receipt(self):
        from finger_memory import Shot, Target

        self.demo.draw = Mock()
        self.demo.speak = Mock()
        self.demo.speak_saved_point = Mock()
        shot = Shot("2026-12-05T12:00:00+08:00", b"illustration")
        values = {"item": "耳机", "place": "黄杯左边"}
        with patch.dict(sys.modules, {"observation": SimpleNamespace(decode_photo=Mock(return_value=Mock()))}), \
                patch.object(self.main.voice_session, "run", return_value="clarification"), \
                patch("view_memory.save", side_effect=RuntimeError("simulated database failure")), \
                patch.object(memory_store, "DATABASE", Path(self.db.execute("PRAGMA database_list").fetchone()[2])):
            for notice in ("已取消，这次没有保存。", ""):
                with patch.object(self.main, "point_recognition", return_value=(notice, None)):
                    self.assertIn("没", self.demo.quick_memory(shot))
            with patch.object(self.main, "point_recognition", return_value=("", (Target(shot, 1, 1), values))):
                self.assertEqual(self.demo.quick_memory(shot), "clarification")
            with patch.object(self.main, "point_recognition", return_value=("", (Target(shot, 1, 1, True), values))):
                self.demo.quick_memory(shot)
                self.assertIn("保存失败", self.demo.speak.call_args.args[0])
        self.demo.speak_saved_point.assert_not_called()

    def test_home_and_teach_are_distinct_and_gaps_do_nothing(self):
        buttons = self.demo.header_buttons()
        self.assertEqual([b[3] for b in buttons], ["find","monitor","history","voice","more"])
        for _, x, w, action in buttons:
            self.assertEqual(self.main.preview_action(x+w//2, 26, buttons), action)
            self.assertIsNone(self.main.preview_action(x+w, 26, buttons))
        self.assertIsNone(self.main.preview_action(10, 92, buttons))
        self.assertIsNone(self.main.preview_action(10, 453, buttons))
        self.demo.teaching = True
        self.assertEqual([b[3] for b in self.demo.header_buttons()], ["teach"])
        self.assertIn("拍样本", self.demo.preview_hint())

    def test_wear_ignores_stray_taps_but_dark_touch_stops(self):
        action = self.main.wear_action
        self.assertIsNone(action(220,170,False,640,480))
        self.assertEqual(action(220,170,True,640,480),"stop")
        self.assertEqual(action(540,40,False,640,480),"dark")
        self.assertEqual(action(240,410,False,640,480),"stop")

    def test_auto_and_more_never_start_when_dismissed(self):
        self.ui.screen = Mock(side_effect=[None,0,1,2,None,0,1,2,3])
        self.assertEqual([self.demo.auto_menu() for _ in range(4)], [None,None,"monitor","wear"])
        self.assertEqual([self.demo.more_menu() for _ in range(5)], [None,None,"teach","wake","exit"])

    def test_desk_start_is_idempotent_stop_and_failure_are_visible(self):
        self.demo.teaching = True
        with patch.object(self.main, "DeskObserver") as observer:
            observer.return_value.baseline = None
            self.demo.set_desk_observation(True)
            self.demo.set_desk_observation(True)
            observer.assert_called_once()
            self.assertFalse(self.demo.teaching)
            self.assertIn("移开手", self.demo.preview_hint())
            self.assertEqual(self.demo.header_buttons()[1][0], "停止观察")
            self.demo.set_desk_observation(False)
            self.assertIsNone(self.demo.observer)
            observer.side_effect = RuntimeError()
            self.assertIn("无法", self.demo.set_desk_observation(True))
            self.assertIsNone(self.demo.observer)

    def test_find_disambiguate_go_earlier_open_photo_and_retrace(self):
        with self.db:
            self.db.executemany("INSERT INTO placements VALUES(?,?,?,?,?)", [
                (1,"车钥匙","外套","2026-12-04T12:00:00","spoken"),
                (2,"家门钥匙","玄关","2026-12-04T11:00:00","spoken")])
        number = memory_store.save_capture(self.db,"2026-12-04T10:00:00",b"jpg","车钥匙在桌上")
        self.ui.screen = Mock(side_effect=[1,1,1,0,0,0])
        self.ui.detail = Mock()
        self.ui.clues(self.db,"钥匙")
        self.assertEqual(self.ui.detail.call_args.args[1]["id"],number)
        calls = self.ui.screen.call_args_list
        self.assertEqual([c.args[0] for c in calls],["找 钥匙","找 车钥匙","更早的记录 · 车钥匙","更早的记录 · 车钥匙","找 车钥匙","找 钥匙"])
        self.assertIn("外套",str(calls[1]))
        self.assertIn("看原照片",str(calls[2]))

    def test_missing_links_to_photos_not_a_claim_of_absence(self):
        self.ui.screen = Mock(side_effect=[1,0])
        self.ui.browse = Mock()
        self.ui.clues(self.db,"雨伞")
        self.ui.browse.assert_called_once_with(self.db)
        self.assertIn("没有匹配的文字",str(self.ui.screen.call_args))

    def test_cancel_upload_and_cancel_sample_keep_database_empty(self):
        self.ui.screen = Mock(side_effect=[5,0,0])
        suggest = Mock()
        self.assertIsNone(self.ui.keyboard("起名",suggest=suggest))
        suggest.assert_not_called()
        self.ui.screen = Mock(side_effect=[2,0,0])
        frame = Mock()
        frame.width.return_value, frame.height.return_value = 640, 480
        self.ui.learn(self.db,frame,"2026-12-04")
        self.assertEqual(memory_store.search(self.db),[])

    def test_hands_free_needs_explicit_session_opt_in(self):
        self.ui.screen = Mock(side_effect=[4,0,1])
        self.assertEqual(self.demo.more_menu(), "hands_free")
        self.demo.toggle_hands_free()
        self.assertFalse(self.demo.hands_free_desk)
        self.demo.toggle_hands_free()
        self.assertTrue(self.demo.hands_free_desk)
        self.demo.toggle_hands_free()
        self.assertFalse(self.demo.hands_free_desk)

    def test_menu_dispatch_returns_to_viewfinder_without_accidental_capture(self):
        actions = iter(["monitor","monitor","monitor","find","more","teach","more"])
        demo = self.demo
        demo.draw, demo.show_result = Mock(), Mock()
        demo.preview = Mock(side_effect=lambda *_: (next(actions),None))
        demo.auto_menu = Mock(side_effect=[None,"monitor"])
        demo.more_menu = Mock(side_effect=["teach","exit"])
        self.ui.find = Mock(return_value="voice")
        with patch.object(self.main, "device_busy", nullcontext), patch.object(
                self.main.memory_store,"connect",return_value=Mock()), patch.object(
                self.main,"DeskObserver") as observer, patch.object(
                self.main.voice_session,"run",return_value="结束") as voice:
            demo.run()
        observer.assert_called_once()
        voice.assert_called_once_with(demo)
        self.assertIsNone(demo.observer)
        self.assertFalse(demo.teaching)
        demo.show_result.assert_not_called()

    def test_voice_shortcut_and_back(self):
        self.ui.screen = Mock(side_effect=[1,0])
        self.assertEqual(self.ui.find(self.db),"voice")
        self.assertIsNone(self.ui.find(self.db))
