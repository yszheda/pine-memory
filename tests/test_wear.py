import sys
import unittest
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))

import memory_store
import wear


def pattern(offset=0):
    return bytes(50 + (120 if ((x + offset) // 8 + y // 6) % 2 else 0)
                 for y in range(wear.HEIGHT) for x in range(wear.WIDTH))


class SelectionTest(unittest.TestCase):
    def test_exposure_and_low_detail(self):
        selector = wear.Keyframes()
        self.assertFalse(selector.accept(bytes(wear.WIDTH * wear.HEIGHT), 0))
        self.assertFalse(selector.accept(bytes([120]) * (wear.WIDTH * wear.HEIGHT), 1))
        self.assertTrue(selector.accept(pattern(), 2))

    def test_rate_limit_duplicates_and_heartbeat(self):
        selector = wear.Keyframes()
        selector.saved(pattern(), 0)
        self.assertFalse(selector.accept(pattern(8), 3))
        self.assertFalse(selector.accept(pattern(), 15))
        self.assertTrue(selector.accept(pattern(8), 15))
        self.assertTrue(selector.accept(pattern(), 95))


class EventTest(unittest.TestCase):
    def test_session_breaks_and_time_ranges(self):
        with TemporaryDirectory() as folder, closing(
                memory_store.connect(Path(folder) / "captures.sqlite3")) as db:
            wear.initialize(db)
            before = wear.Recorder(db)
            first = before.save("2026-12-04T12:00:00+08:00", b"jpg1")
            second = before.save("2026-12-04T12:01:30+08:00", b"jpg2")
            before.save("2026-12-04T12:06:00+08:00", b"jpg3")
            after = wear.Recorder(db)
            after.save("2026-12-04T12:06:20+08:00", b"jpg4")
            events = wear.list_events(db, "2026-12-04", "2026-12-05")
            self.assertEqual([row["frame_count"] for row in events], [1, 1, 2])
            self.assertEqual(wear.event_capture_ids(db, events[-1]["id"]), [first, second])
            self.assertEqual(wear.event_capture_ids(
                db, events[-1]["id"], start="2026-12-04T12:01:00+08:00"), [second])
            self.assertEqual(len(wear.list_events(db, end="2026-12-04T12:01:00+08:00")), 1)
            self.assertTrue(all(row["source"] == "wear" for row in memory_store.search(db)))

    def test_limit_rolls_back_event_and_capture(self):
        with closing(memory_store.connect(Path(":memory:"))) as db:
            recorder = wear.Recorder(db)
            first = "2026-12-04T12:00:00+08:00"
            second = "2026-12-04T12:01:30+08:00"
            recorder.save(first, b"jpg1")
            with patch.object(wear, "DAILY_LIMIT", 1):
                with self.assertRaises(wear.WearLimit):
                    recorder.save(second, b"jpg2")
            self.assertEqual(wear.list_events(db)[0]["ended_at"], first)
            self.assertEqual(len(memory_store.search(db)), 1)
            recorder.save(second, b"jpg2")
            self.assertEqual(wear.list_events(db)[0]["frame_count"], 2)


class WearInteractionTest(unittest.TestCase):
    def test_screen_off_keeps_saving_and_next_tap_pauses(self):
        maix = SimpleNamespace(app=Mock(), camera=Mock(), display=Mock(), err=Mock(),
                               image=Mock(), nn=Mock(), touchscreen=Mock())
        maix.app.need_exit.return_value = False
        spec = spec_from_file_location("pineacam_test_main", Path(memory_store.__file__).with_name("main.py"))
        main = module_from_spec(spec)
        with patch.dict(sys.modules, {"maix": maix}):
            spec.loader.exec_module(main)
        demo = object.__new__(main.Demo)
        demo.width, demo.height = 640, 480
        demo.wear_screen = Mock()
        demo.screen = Mock()
        demo.screen.get_backlight.return_value = 60
        demo.touch = Mock()
        demo.touch.read.side_effect = [
            (430, 20, True),  # Holding the button that opened the recorder
            (430, 20, False), (548, 42, True), (548, 42, False), (10, 19, True),
        ]
        cam = maix.camera.Camera.return_value
        frame = cam.read.return_value
        gray = frame.resize.return_value.to_format.return_value
        gray.to_bytes.return_value = pattern()
        main.time = SimpleNamespace(monotonic=Mock(side_effect=[0, 1, 2, 5]))
        main.jpeg_bytes = Mock(return_value=b"sample")
        with closing(memory_store.connect(Path(":memory:"))) as db:
            self.assertIn("本次 1 张", demo.wear_capture(db))
            self.assertEqual(len(memory_store.search(db)), 1)
        self.assertEqual(demo.screen.set_backlight.call_args_list, [call(20), call(0), call(60)])
        demo.wear_screen.assert_called_once_with(0)
        cam.close.assert_called_once()

class PreviewTouchTest(unittest.TestCase):
    def test_voice_and_release(self):
        maix = SimpleNamespace(app=Mock(), camera=Mock(), display=Mock(), err=Mock(),
                               image=Mock(), nn=Mock(), touchscreen=Mock())
        maix.app.need_exit.return_value = False
        spec = spec_from_file_location("preview_main", Path(memory_store.__file__).with_name("main.py"))
        main = module_from_spec(spec)
        with patch.dict(sys.modules, {"maix": maix}):
            spec.loader.exec_module(main)
        demo = object.__new__(main.Demo)
        demo.wake_enabled = True
        demo.observer = None
        demo.teaching = False
        buttons = demo.header_buttons()
        self.assertEqual(main.preview_action(508, 26, buttons), "voice")
        self.assertIsNone(main.preview_action(508, 61, buttons))
        self.assertEqual(main.preview_action(320, 220, buttons), "capture")
        touch = Mock()
        touch.read.side_effect = [(0,0,v) for v in (False, True, False, True, False, False)]
        main.time = SimpleNamespace(monotonic=Mock(side_effect=[0,.01,.02,.04,.06,.14,.34]), sleep=Mock())
        main.wait_release(touch)
        self.assertEqual(touch.read.call_count, 6)
