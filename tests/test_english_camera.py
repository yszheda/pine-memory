import json
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import app_locale
import desk_voice
import english_voice
import finger_memory
import memory_store
import one_pass_wake
import stream_wake
import voice_session
import view_memory


class EnglishCamera(unittest.TestCase):
    def test_locale_defaults_to_chinese_and_persists_both_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings" / "language"
            self.assertEqual(app_locale.read(path), "zh")
            app_locale.save("en", path)
            self.assertEqual(app_locale.read(path), "en")
            self.assertEqual(app_locale.translate("en", "语音对话"), "Voice")
            for text, message in (("上一张还在处理，请稍后再试。", "The previous photo is still processing. Try again shortly."),
                                  ("已取消，这次没有保存。", "Cancelled. Nothing was saved."),
                                  ("识别超时，这次没有保存。", "Recognition timed out. Nothing was saved.")):
                self.assertEqual(app_locale.translate("en", text), message)
            with self.assertRaises(ValueError):
                app_locale.save("fr", path)
            self.assertEqual(app_locale.read(path), "en")
            app_locale.save("zh", path)
            self.assertEqual(app_locale.read(path), "zh")

    def test_english_wake_exact_whole_utterance_matches(self):
        for text in ("HELLO PINE", "HELLOPINE"):
            self.assertEqual(one_pass_wake.english_command(text), stream_wake.WAKE_KEYWORD)
        self.assertEqual(one_pass_wake.english_command("PINE REMEMBER THIS HERE"), stream_wake.POINT_KEYWORD)
        for text in ("PAID PINE", "WHAT IS THIS", "DON'T SAY HELLO PINE", "PINE DON'T REMEMBER THIS HERE",
                     "PINE REMEMBER THIS HERE JUST KIDDING", "PINE REMEMBER THIS", "I SAID PINE REMEMBER THIS HERE",
                     "NI HAO SONG GUO"):
            self.assertIsNone(one_pass_wake.english_command(text), text)
        self.assertEqual(one_pass_wake.command("NI HAO SONG GUO"), stream_wake.WAKE_KEYWORD)

    def test_warm_worker_loads_one_language_only(self):
        recognizer = Mock()
        with patch.object(stream_wake, "english_available", return_value=True), \
                patch.object(one_pass_wake, "recognizer", recognizer), \
                patch.object(stream_wake.os, "getppid", return_value=4), \
                patch.object(stream_wake.os, "read", return_value=b"!"):
            stream_wake.listen_warm(4, 5, Mock(), language="en")
            recognizer.assert_called_once_with(stream_wake.ENGLISH_ROOT,
                                               stream_wake.model_files(stream_wake.ENGLISH_ROOT),
                                               library=stream_wake.ROOT / "lib")
            recognizer.reset_mock()
            stream_wake.listen_warm(4, 5, Mock(), language="zh")
            recognizer.assert_called_once_with(stream_wake.ROOT, stream_wake.model_files())
        with patch.object(stream_wake, "english_available", return_value=False), \
                patch.object(one_pass_wake, "recognizer") as model:
            stream_wake.listen_warm(4, 5, Mock(), language="en")
            model.assert_not_called()

    def test_english_intent_rejects_quotes_negations_and_vague_hints(self):
        self.assertTrue(english_voice.valid("prepare", "Please remember this item right here."))
        self.assertTrue(english_voice.valid("scan", "Take a picture."))
        self.assertTrue(english_voice.valid("place", "Please take a picture here."))
        self.assertTrue(english_voice.valid("look", "What can you see right now?"))
        self.assertTrue(english_voice.valid("finish", "End conversation."))
        self.assertTrue(english_voice.valid("cancel", "Never mind."))
        for text in ("Don't remember this here.", 'He said "remember this here"', "What if you remember this here?",
                     "Pine remember this here, just kidding", "Remember the badge is in the white drawer"):
            self.assertFalse(english_voice.valid("prepare", text), text)
        self.assertFalse(english_voice.valid("confirm", "Yes"))
        self.assertTrue(english_voice.valid("confirm", "Yes", allow_yes=True))
        self.assertFalse(english_voice.valid("correct", "Change the location to maybe a drawer"))
        self.assertEqual(english_voice.literal_hint("This item", "Remember this item here", 40), "")
        self.assertEqual(english_voice.literal_hint("blue drawer", "Change location to the red drawer", 100), "")

    def test_english_view_handoff_cancels_then_routes_plain_spoken_save(self):
        session = finger_memory.Session(language="en")
        request = desk_voice.ObservationRequest(remember_view=True, finger=session, language="en")
        def use(action, utterance):
            request.ready(True)
            return request.submit_view({"action": action, "utterance": utterance})
        self.assertEqual(use("prepare", "Please remember this item right here.")[1]["status"], "pending")
        with patch.object(desk_voice, "forward_spoken") as storage:
            spoken = "Please remember my black badge is in the outer pocket of the work bag."
            self.assertEqual(use("prepare", spoken)[1]["status"], "view_pending")
            storage.assert_not_called()
            self.assertEqual(use("cancel", "Cancel memory.")[1]["status"], "cancelled")
            storage.return_value = (200, {"saved": True, "item": "black badge", "location": "in the outer pocket of the work bag"})
            self.assertEqual(use("prepare", spoken)[1]["status"], "spoken_saved")
            storage.assert_called_once_with({"item": "black badge", "location": "in the outer pocket of the work bag", "evidence": "spoken"})
        self.assertEqual(use("finish", "End conversation.")[1]["status"], "ending")

    def test_cancel_and_spoken_busy_are_english_on_the_tool_wire(self):
        def post(observation, path, args):
            observation.ready(True)
            handler = desk_voice.ObservationHandler.__new__(desk_voice.ObservationHandler)
            handler.path = path
            handler.server = SimpleNamespace(authorization=b"Bearer fixture", observation=observation)
            body = json.dumps(args).encode()
            handler.headers = {"Authorization": "Bearer fixture", "Content-Length": str(len(body))}
            handler.rfile, handler.wfile = BytesIO(body), BytesIO()
            handler.send_response = Mock()
            handler.send_header = handler.end_headers = Mock()
            handler.do_POST()
            return handler.send_response.call_args.args[0], json.loads(handler.wfile.getvalue())

        preview = desk_voice.ObservationRequest(remember_view=True, language="en")
        status, response = post(preview, "/remember_view", {"action": "cancel"})
        self.assertEqual((status, response["status"], response["message"]),
                         (200, "cancelled", "Camera request cancelled."))

        finger = finger_memory.Session(language="en")
        speech = desk_voice.ObservationRequest(remember_view=True, finger=finger, language="en")
        speech._spoken_busy = True
        status, response = post(speech, desk_voice.SPOKEN_PATH, {"item": "keys", "location": "on the desk"})
        self.assertEqual((status, response["saved"], response["message"]),
                         (409, False, "The previous spoken note is still saving."))
        status, response = post(speech, "/remember_view", {"action": "prepare", "utterance": "Remember this here."})
        self.assertEqual((status, response["status"], response["message"]),
                         (409, "busy", "The previous spoken note is still saving. Wait before starting a photo memory."))

    def test_english_quick_save_commits_long_location_and_real_provenance(self):
        shot = finger_memory.Shot("2026-12-05T09:00:00+08:00", b"\xff\xd8fixture\xff\xd9")
        values = {"item": "black earbuds", "place": "in the black case on the wooden table, to the left of the yellow mug"}
        target = finger_memory.Target(shot, 110, 170, True)
        with tempfile.TemporaryDirectory() as folder, patch.object(memory_store, "DATABASE", Path(folder) / "sample.sqlite"):
            session = finger_memory.Session(language="en")
            _, payload = session.finish_quick((target, values))
            self.assertEqual(payload["status"], "saved")
            self.assertTrue(payload["message"].startswith("Saved. black earbuds"))
            with closing(memory_store.connect()) as db:
                row = db.execute("select item, location, evidence from placements").fetchone()
                self.assertEqual(tuple(row), (*values.values(), "auto_view"))
        self.assertEqual(view_memory.hints("this", "on the table", language="en")["item"], "")
        self.assertEqual(view_memory.hints("black earbuds", "maybe on the table", language="en")["place"], "")

    def test_o5_english_configuration_is_session_local(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            base = {"foreground": {"taskPrompt": "中文任务", "apiKey": "synthetic"},
                    "tools": {"custom": {"http": [{"name": "pineacam_find_items", "description": "中文描述"}]}}}
            source = path / "source.json"
            target = path / "english.json"
            source.write_text(json.dumps(base))
            voice_session.session_config(source, target, wake_triggered=True, language="en")
            configured = json.loads(target.read_text())
            self.assertIn("Speak concise, natural English", configured["foreground"]["taskPrompt"])
            self.assertIn("What can I help you with?", configured["foreground"]["taskPrompt"])
            self.assertNotIn("中文任务", configured["foreground"]["taskPrompt"])
            self.assertIn("last recorded", configured["tools"]["custom"]["http"][0]["description"])
            self.assertEqual(json.loads(source.read_text()), base)
