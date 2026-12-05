import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import desk_voice
import voice_memory
import voice_session as voice


PREPARE = {"action": "prepare", "utterance": "帮我记住这个放在这里"}
SCAN = {"action": "scan", "utterance": "拍照识别"}
CONFIRM = {"action": "confirm", "utterance": "确认保存"}
CANCEL = {"action": "cancel", "utterance": "取消记忆"}
FINISH = {"action": "finish", "utterance": "结束对话"}


class FingerStub:
    def __init__(self):
        self.calls = []
        self.events = []
        self.active = False
        self.save_failure = False

    def ready(self, enabled):
        self.events.append(("ready", enabled))
        if not enabled:
            self.active = False

    def pump(self):
        self.events.append(("pump",))

    def close(self):
        self.events.append(("close",))

    def submit(self, args):
        self.calls.append(args)
        action = args["action"]
        if action == "look":
            return 200, {"status": "look", "message": "合成蓝色杯子。"}
        status = {"prepare": "pending", "scan": "review", "place": "review", "correct": "review",
                  "confirm": "saved", "cancel": "cancelled"}[action]
        if action == "confirm" and self.save_failure:
            status = "retry"
        self.active = status not in ("saved", "cancelled")
        return 200, {"status": status, "message": status}


class FingerToolTest(unittest.TestCase):
    def setUp(self):
        self.finger = FingerStub()
        self.request = desk_voice.ObservationRequest(remember_view=True, finger=self.finger)
        self.request.ready(True)

    def assert_status(self, args, status):
        self.assertEqual(self.request.submit_view(args)[1]["status"], status)

    def test_prepare_scan_place_correct_confirm_preserves_original_words(self):
        self.assert_status(SCAN, "not_prepared")
        self.assert_status(PREPARE, "pending")
        action, revision = self.request.pending()
        self.assertEqual(action, "remember_view")
        self.assert_status(CONFIRM, "not_ready")
        self.assert_status(SCAN, "review")
        self.assertFalse(self.request.confirm_view(revision))
        self.assertEqual(self.request.pending()[0], "finger")
        self.assertEqual(self.request.submit("start")[1]["status"], "view_pending")
        self.assert_status({"action": "place", "utterance": "好，拍这里。"}, "review")
        correction = {"action": "correct", "utterance": "位置改成蓝色柜子里", "place_hint": "蓝色柜子里"}
        self.assert_status(correction, "review")
        self.assertEqual(self.finger.calls[-1], dict(correction, item_hint=""))
        self.assert_status(CONFIRM, "saved")
        self.assertEqual(self.request.pending(), (None, None))
        self.assert_status(CONFIRM, "not_prepared")

    def test_only_explicit_current_command_and_affirmative_corrections(self):
        self.assert_status(dict(PREPARE, utterance="帮我记住这句话「拍照识别」"), "invalid")
        self.assert_status(PREPARE, "pending")
        self.assert_status(SCAN, "review")
        for action, utterance in (("scan", "先不要拍照识别"), ("scan", "拍照识别，确认保存"),
                                  ("confirm", "他说确认保存"), ("confirm", "如果我说确认保存"),
                                  ("confirm", "先别确认保存"), ("confirm", "确认保存吗？"),
                                  ("cancel", "不是取消记忆"), ("finish", "我不想结束对话"),
                                  ("finish", ""), ("place", "然后随便拍这里")):
            with self.subTest(action=action, utterance=utterance):
                self.assert_status({"action": action, "utterance": utterance}, "invalid")
        self.assert_status({"action": "correct", "utterance": "位置改成白色托盘，别改",
                            "place_hint": "白色托盘"}, "invalid")
        correction = {"action": "correct", "utterance": "不是红色耳机，是蓝色耳机"}
        self.assert_status(dict(correction, item_hint="红色耳机"), "invalid")
        self.assert_status(dict(correction, item_hint="蓝色耳机", place_hint="这里"), "review")
        self.assertEqual(self.finger.calls[-1]["item_hint"], "蓝色耳机")
        self.assertEqual(self.finger.calls[-1]["place_hint"], "")
        self.assert_status(dict(CONFIRM, utterance="没错，确认保存吧。"), "saved")

    def test_save_error_allows_new_confirmation_for_same_draft(self):
        self.assert_status(PREPARE, "pending")
        self.assert_status(SCAN, "review")
        self.finger.save_failure = True
        self.assert_status(CONFIRM, "retry")
        self.finger.save_failure = False
        self.assert_status(CONFIRM, "saved")

    def test_touch_fallback_and_finish_prune_pending_and_keep_stop(self):
        self.request.submit("stop")
        self.assert_status(PREPARE, "pending")
        self.assertTrue(self.request.confirm_view(self.request.pending()[1]))
        self.assertEqual(self.request.finish(), desk_voice.ViewHandoff("", "", True))
        self.assertEqual(self.request.finish(), desk_voice.ViewHandoff("", "", True))
        self.assertEqual(self.finger.events.count(("close",)), 1)
        self.assert_status(SCAN, "unavailable")

        request = desk_voice.ObservationRequest(remember_view=True, finger=self.finger)
        request.ready(True)
        request.submit_view(PREPARE)
        now = desk_voice.time.monotonic()
        utterance = "停止观察，关闭对话，不想跟你说了。"
        ready_events = len(self.finger.events)
        self.assertEqual(request.submit_view(dict(FINISH, utterance=utterance))[1]["status"], "ending")
        self.assertEqual(self.finger.events[ready_events:], [("ready", False)])
        request.ready(True)
        self.assertEqual(self.finger.events[-1], ("ready", False))
        self.assertFalse(request.should_end(now))
        self.assertTrue(request.should_end(now + desk_voice.FINISH_GRACE + 1))
        self.assertEqual(request.pending(), ("ending", None))
        self.assertEqual(request.submit_view(CONFIRM)[1]["status"], "unavailable")
        self.assertEqual(request.finish(), "stop")

    def test_expired_draft_retracts_touch_and_confirmation(self):
        self.assert_status(PREPARE, "pending")
        _, revision = self.request.pending()
        self.finger.active = False
        self.request.ready(True)
        self.assertFalse(self.request.confirm_view(revision))
        self.assert_status(CONFIRM, "not_prepared")

    def test_spoken_write_is_blocked_until_cancel_or_expiry(self):
        args = {"item": "测试钥匙", "location": "玄关", "evidence": "spoken"}
        with patch.object(desk_voice, "forward_spoken", return_value=(200, {"saved": True})) as forward:
            self.assertTrue(self.request.submit_spoken(args)[1]["saved"])
            self.assert_status(PREPARE, "pending")
            self.assertEqual(self.request.submit_spoken(args)[1]["status"], "view_pending")
            self.assert_status(SCAN, "review")
            self.assertFalse(self.request.submit_spoken(args)[1]["saved"])
            self.assertEqual(forward.call_count, 1)
            self.assert_status(CANCEL, "cancelled")
            self.assertTrue(self.request.submit_spoken(args)[1]["saved"])
            self.assert_status(PREPARE, "pending")
            self.finger.active = False
            self.request.ready(True)
            self.assertTrue(self.request.submit_spoken(args)[1]["saved"])
            self.request.finish()
            self.assertFalse(self.request.submit_spoken(args)[1]["saved"])
            self.assertEqual(forward.call_count, 3)

    def test_named_oral_request_misrouted_to_camera_uses_the_same_guard(self):
        utterance = "把演示工牌放在玄关白柜第二格这件事记下来"
        oral = {"item": "演示工牌", "location": "玄关白柜第二格", "evidence": "spoken"}
        args = dict(PREPARE, utterance=utterance, item_hint="相机", place_hint="书桌")
        self.assertFalse(desk_voice.explicit_view_request(utterance))
        with patch.object(desk_voice, "forward_spoken", return_value=(200, {**oral, "saved": True})) as forward:
            self.assert_status(PREPARE, "pending")
            self.assert_status(SCAN, "review")
            self.assert_status(args, "view_pending")
            forward.assert_not_called()
            self.assertTrue(self.finger.active)
            self.assert_status(CANCEL, "cancelled")
            self.assert_status(args, "spoken_saved")
            forward.assert_called_once_with(oral)
        self.assertEqual([call["action"] for call in self.finger.calls], ["prepare", "scan", "cancel"])
        self.assertEqual(self.request.pending(), (None, None))

    def test_temporary_clarification_closes_when_the_draft_expires(self):
        self.assert_status(PREPARE, "pending")
        self.request.single_question = True
        self.finger.active = False
        self.request.ready(True)
        self.assertTrue(self.request.should_end(desk_voice.time.monotonic()))
        self.assertEqual(self.request.pending(), ("ending", None))
        self.assertIn("没有保存", self.request.receipt)
        self.assert_status(CONFIRM, "unavailable")

    def test_no_oral_fallback_for_pointing_quotes_questions_or_negation(self):
        for utterance in (
            "把演示工牌放在这里这件事记下来",
            "把这个放在玄关这件事记下来",
            "把工牌放在玄关这件事记下来吗？",
            "她说把工牌放在玄关这件事记下来",
            "「把工牌放在玄关这件事记下来」",
            "把工牌放在玄关这件事先不要记下来",
            "把工牌放在玄关这件事取消记录下来",
            "假如我把工牌放在玄关这件事记下来",
            "帮我拍照记住工牌放在玄关",
        ):
            with self.subTest(utterance=utterance):
                self.assertIsNone(desk_voice.spoken_placement(utterance))
        self.assertTrue(desk_voice.explicit_view_request(PREPARE["utterance"]))
        self.assertTrue(desk_voice.explicit_view_request("帮我拍照记住工牌放在玄关"))

    def test_spoken_proxy_uses_fixed_service_target_and_current_token(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(desk_voice, "HTTPConnection") as client:
            token = Path(temp) / "token"
            token.write_text("current-fixture-token")
            response = client.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"saved":true}'
            args = {"item": "钥匙", "location": "抽屉", "evidence": "spoken"}
            with patch.object(voice_memory, "TOKEN_FILE", token):
                self.assertEqual(desk_voice.forward_spoken(args), (200, {"saved": True}))
            client.assert_called_once_with("127.0.0.1", voice_memory.PORT, timeout=5)
            method, path, body, headers = client.return_value.request.call_args.args
            self.assertEqual((method, path), ("POST", "/remember"))
            self.assertEqual(json.loads(body), args)
            self.assertEqual(headers["Authorization"], "Bearer current-fixture-token")

    def test_current_view_does_not_need_prepare_or_modify_the_draft(self):
        look = {"action": "look", "utterance": "你现在看到了什么？"}
        self.assertEqual(self.request.submit_view(look)[1]["message"], "合成蓝色杯子。")
        self.assert_status(dict(look, utterance="我问过你现在看到了什么"), "invalid")
        self.assert_status(PREPARE, "pending")
        pending = self.request.pending()
        self.assert_status(look, "look")
        self.assertEqual(self.request.pending(), pending)
        self.assert_status(SCAN, "review")
        self.assert_status(look, "look")
        self.assert_status(CONFIRM, "saved")

    def test_disconnect_or_cancel_invalidates_scan_before_late_result(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                self.request.ready(True)
                self.assert_status(PREPARE, "pending")
                self.request.submit("stop")
                entered, release = threading.Event(), threading.Event()
                answers = []
                normal_submit = self.finger.submit

                def delayed(args):
                    if args == SCAN:
                        entered.set()
                        self.assertTrue(release.wait(2))
                        return 200, {"status": "review", "message": "迟到的草稿"}
                    return normal_submit(args)

                with patch.object(self.finger, "submit", side_effect=delayed):
                    thread = threading.Thread(target=lambda: answers.append(self.request.submit_view(SCAN)))
                    thread.start()
                    try:
                        self.assertTrue(entered.wait(2))
                        self.assert_status(CONFIRM, "busy")
                        if cancel:
                            self.assert_status(CANCEL, "cancelled")
                        else:
                            self.request.ready(False)
                            self.request.ready(True)
                    finally:
                        release.set()
                        thread.join(2)
                self.assertFalse(thread.is_alive())
                self.assertEqual(answers[0][1]["status"], "unavailable")
                self.assertEqual(self.request.pending(), ("stop", None))
                self.assert_status(CONFIRM, "not_prepared")

    def test_runtime_schema_and_prompt_only_expand_for_finger_sessions(self):
        with tempfile.TemporaryDirectory() as root, patch.object(desk_voice, "ThreadingHTTPServer") as listener, \
                patch.object(desk_voice.threading, "Thread"):
            listener.return_value.__enter__.return_value.server_port = 22042
            folder = Path(root)
            base = folder / "base.json"
            original_spoken = {"name": desk_voice.SPOKEN_TOOL_NAME,
                               "url": "http://127.0.0.1:8789/remember",
                               "headers": {"Authorization": "Bearer original"}}
            base_config = {"foreground": {"taskPrompt": "base"}, "tools": {"custom": {"http": [original_spoken]}}}
            base.write_text(json.dumps(base_config))
            for finger in (None, self.finger):
                with desk_voice.session_tool(folder, remember_view=True, finger=finger):
                    spec = json.loads((folder / desk_voice.VIEW_TOOL_FILE).read_text())
                runtime = folder / f"runtime-{bool(finger)}.json"
                voice.session_config(base, runtime, view_tool=spec)
                config = json.loads(runtime.read_text())
                prompt = config["foreground"]["taskPrompt"]
                self.assertEqual(spec["parameters"]["required"], ["action", "utterance"] if finger else ["action"])
                self.assertEqual(spec.get("timeoutSeconds"), desk_voice.FINGER_TIMEOUT if finger else None)
                self.assertIn(desk_voice.FINGER_PROMPT if finger else desk_voice.VIEW_PROMPT, prompt)
                spoken = config["tools"]["custom"]["http"][0]
                if finger:
                    self.assertEqual(spoken["url"], "http://127.0.0.1:22042" + desk_voice.SPOKEN_PATH)
                    self.assertEqual(spoken["headers"], spec["headers"])
                else:
                    self.assertEqual(spoken, original_spoken)
                self.assertEqual(json.loads(base.read_text()), base_config)


class DialogTest(unittest.TestCase):
    def test_enabled_demo_pumps_camera_and_finishes_without_touch_while_preserving_stop(self):
        class Demo:
            finger_memory = True
            touch = SimpleNamespace(read=lambda: (0, 0, False))
            draw = Mock()
            remember_view = Mock()
            set_desk_observation = Mock(return_value="观察已关闭")

        now = [20.0]
        finger = FingerStub()
        request = desk_voice.ObservationRequest(remember_view=True, finger=finger)
        fake_maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: now[0] >= 30), image=Mock())
        process = Mock()
        process.poll.return_value = None

        def start(unit, _):
            directory = runtime / unit.removesuffix(".service")
            directory.mkdir()
            (directory / "session.log").write_text("o5.session: state -> Ready\n")
            return process

        def advance(_):
            now[0] += 0.5
            if now[0] == 21:
                request.submit("stop")
                request.submit_view(PREPARE)
            if now[0] == 22:
                request.submit_view(SCAN)
                request.submit_view(FINISH)

        with tempfile.TemporaryDirectory() as root:
            runtime = Path(root)
            context = Mock()
            context.__enter__ = Mock(return_value=request)
            context.__exit__ = Mock()
            preview = Mock()
            modules = {"maix": fake_maix, "finger_memory": SimpleNamespace(Session=lambda: finger),
                       "voice_preview": SimpleNamespace(Preview=lambda: preview, draw=Mock())}
            with patch.dict(sys.modules, modules), \
                    patch.multiple(voice, RUNTIME=runtime, start_unit=start, stop_unit=Mock(return_value=True),
                                   mic_active=Mock(return_value=True), show_status=Mock()), \
                    patch.object(voice.desk_voice, "session_tool", return_value=context) as tool, \
                    patch.object(voice.time, "monotonic", side_effect=lambda: now[0]), \
                    patch.object(voice.time, "sleep", side_effect=advance):
                self.assertEqual(voice.run(Demo()), "观察已关闭")
            self.assertIs(tool.call_args.kwargs["finger"], finger)
        self.assertIn(("pump",), finger.events)
        self.assertEqual(finger.events[-1], ("close",))
        Demo.set_desk_observation.assert_called_once_with(False)
        Demo.remember_view.assert_not_called()
        self.assertEqual(now[0], 24)


if __name__ == "__main__":
    unittest.main()
