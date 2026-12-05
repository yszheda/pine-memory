import io
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import configure_voice as config
import desk_voice
import voice_session as voice


POINTING = {"action": "prepare", "utterance": "帮我记住这个放在这里"}
NAMED = {"action": "prepare", "utterance": "请帮我拍照记住红色耳机放在玄关柜上",
         "item_hint": "红色耳机", "place_hint": "玄关柜上"}


class ViewRequestTest(unittest.TestCase):
    def setUp(self):
        self.request = desk_voice.ObservationRequest(remember_view=True)

    def answer(self, args, token="Bearer session"):
        handler = desk_voice.ObservationHandler.__new__(desk_voice.ObservationHandler)
        handler.path = "/remember_view"
        handler.server = SimpleNamespace(authorization=b"Bearer session", observation=self.request)
        data = json.dumps(args).encode()
        handler.headers = {"Authorization": token, "Content-Length": str(len(data))}
        handler.rfile = io.BytesIO(data)
        handler.reply = Mock()
        handler.do_POST()
        return handler.reply.call_args.args

    def test_tool_auth_requires_current_ready_session(self):
        self.assertEqual(self.answer(POINTING)[0], 409)
        self.request.ready(True)
        self.assertEqual(self.answer(POINTING, token="Bearer old-session")[0], 403)
        self.assertEqual(self.request.pending(), (None, None))
        self.assertEqual(self.answer(POINTING)[1]["status"], "pending")
        self.request.finish()
        self.assertEqual(self.answer(POINTING)[0], 409)

    def test_view_requires_current_direct_request(self):
        self.request.ready(True)
        for utterance in ("昨天我说过帮我记住这个放在这里", "如果你帮我记住这个放在这里",
                          "不要记住这个", "刚才拍照记的那个东西在哪", "钥匙在玄关帮我记住",
                          "帮我记住钥匙在玄关", "帮我拍照记住这个，但不要拍照",
                          "如果我把这个放在这里了，帮我记住", "他说我把这个放这里了，帮我记住",
                          "这个放这里，先不要记住"):
            with self.subTest(utterance=utterance):
                self.assertEqual(self.answer(dict(POINTING, utterance=utterance))[0], 400)
        self.assertEqual(self.answer(dict(POINTING, item_hint=["耳机"]))[0], 400)
        self.assertEqual(self.answer(dict(POINTING, extra=True))[0], 400)
        self.assertEqual(self.request.pending(), (None, None))

    def test_nameless_and_fabricated_hints_are_blank(self):
        self.request.ready(True)
        for item, place in (("这个", "这里"), ("工牌", "玄关"), ("我", "放在这里")):
            self.assertEqual(self.answer(dict(POINTING, item_hint=item, place_hint=place))[0], 200)
        self.assertTrue(self.request.confirm_view(self.request.pending()[1]))
        self.assertEqual(self.request.finish(), desk_voice.ViewHandoff("", "", False))

    def test_common_pointing_phrase_can_carry_a_concrete_name(self):
        self.request.ready(True)
        request = dict(POINTING, utterance="请帮我把这把蓝色雨伞记下来", item_hint="蓝色雨伞")
        self.assertEqual(self.answer(request)[0], 200)
        self.assertTrue(self.request.confirm_view(self.request.pending()[1]))
        self.assertEqual(self.request.finish(), desk_voice.ViewHandoff("蓝色雨伞", "", False))

    def test_pointing_clause_can_come_before_the_record_request(self):
        self.request.ready(True)
        for utterance in ("我把这个放在这里了，帮我记住", "这个放这里，记一下",
                          "我把红色耳机放在这里了，帮我记住"):
            with self.subTest(utterance=utterance):
                self.assertEqual(self.answer(dict(POINTING, utterance=utterance))[0], 200)

    def test_replacement_requires_fresh_confirmation_and_preserves_explicit_hints(self):
        self.request.ready(True)
        self.assertEqual(self.answer(POINTING)[0], 200)
        _, earlier = self.request.pending()
        self.assertEqual(self.answer(NAMED)[0], 200)
        _, displayed = self.request.pending()
        self.assertEqual(self.answer(NAMED)[0], 200)
        self.assertEqual(self.request.pending()[1], displayed)
        self.assertFalse(self.request.confirm_view(earlier))
        self.assertTrue(self.request.confirm_view(displayed))
        self.assertEqual(self.request.finish(), desk_voice.ViewHandoff("红色耳机", "玄关柜上", False))

    def test_view_clears_start_but_preserves_stop_even_if_cancelled(self):
        self.request.ready(True)
        self.request.submit("start")
        _, start = self.request.pending()
        self.assertEqual(self.answer(POINTING)[0], 200)
        self.assertFalse(self.request.confirm_start(start))
        self.assertEqual(self.request.submit("start")[1]["status"], "view_pending")
        self.assertEqual(self.request.submit("stop")[1]["status"], "stop_locked")
        _, view = self.request.pending()
        self.assertEqual(self.answer({"action": "cancel"})[1]["status"], "cancelled")
        self.assertFalse(self.request.confirm_view(view))
        self.assertEqual(self.request.finish(), "stop")

    def test_mic_loss_clears_pending_before_ready_returns(self):
        self.request.ready(True)
        self.assertEqual(self.answer(POINTING)[0], 200)
        _, view = self.request.pending()
        self.request.ready(False)
        self.request.ready(True)
        self.assertFalse(self.request.confirm_view(view))
        self.assertIsNone(self.request.finish())


class ViewDialogTest(unittest.TestCase):
    def simulate(self, commands, *, tap=None, fault=None, stopped=True, fails_stop=False, language="zh"):
        now = [10]
        steps = []
        labels = []
        request = desk_voice.ObservationRequest(hands_free=True, remember_view=True, language=language)
        process = Mock()
        process.poll.side_effect = lambda: 1 if fault == "disconnect" and now[0] >= 13 else None

        class Demo:
            hands_free_desk = True
            touch = Mock()
            draw = Mock()

            def set_desk_observation(self, enabled):
                steps.append(("observe", enabled))
                if fails_stop:
                    raise RuntimeError
                return "观察已关闭"

            def remember_view(self, item, place):
                steps.append(("view", item, place))
                return "已退出取景"

        demo = Demo()
        demo.language = language
        demo.touch.read.side_effect = lambda: tap(now[0]) if tap else (0, 0, False)
        app = SimpleNamespace(need_exit=lambda: now[0] >= 18)
        maix = SimpleNamespace(app=app, image=Mock())

        @contextmanager
        def tools(folder, **options):
            expected = {"hands_free": True, "remember_view": True, "observation": True}
            if language == "en":
                expected["language"] = "en"
            self.assertEqual(options, expected)
            yield request

        def start(unit, _):
            directory = runtime / unit.removesuffix(".service")
            directory.mkdir()
            (directory / "session.log").write_text("o5.session: state -> Ready\n")
            return process

        def stop(*_):
            steps.append(("stop_o5",))
            return stopped

        def advance(_):
            now[0] += 1
            for action in commands.get(now[0], ()):
                if isinstance(action, dict):
                    request.submit_view(action)
                else:
                    request.submit(action)

        with tempfile.TemporaryDirectory() as root:
            runtime = Path(root)
            with patch.dict(sys.modules, {"maix": maix}), patch.multiple(
                    voice, RUNTIME=runtime, start_unit=start, stop_unit=stop), patch.object(
                    voice.desk_voice, "session_tool", tools), patch.object(
                    voice.time, "monotonic", side_effect=lambda: now[0]), patch.object(
                    voice.time, "sleep", side_effect=advance), patch.object(
                    voice, "mic_active", side_effect=lambda _: not (fault == "mic" and now[0] == 13)), patch.object(
                    voice, "show_status", side_effect=lambda *args: labels.append(args[2])):
                result = voice.run(demo)
        return result, steps, labels

    def test_only_fresh_go_to_view_tap_hands_off_after_o5(self):
        commands = {11: [POINTING]}
        _, steps, labels = self.simulate(commands, tap=lambda t: (150, 360, t == 11))
        self.assertEqual(steps, [("stop_o5",)])
        self.assertNotIn("已登记取景请求", labels)
        result, steps, labels = self.simulate(commands, tap=lambda t: (150, 360, t == 13))
        self.assertEqual(result, "已退出取景")
        self.assertEqual(steps, [("stop_o5",), ("view", "", "")])
        self.assertIn("已登记取景请求", labels)

    def test_no_handoff_after_cancel_fault_cleanup_failure_or_old_revision(self):
        for name, commands, x, fault, stopped in (
                ("screen cancel", {11: [POINTING]}, 350, None, True),
                ("voice cancel", {11: [POINTING], 13: [{"action": "cancel"}]}, 150, None, True),
                ("disconnect", {11: [POINTING]}, 150, "disconnect", True),
                ("mic loss", {11: [POINTING]}, 150, "mic", True),
                ("unsafe cleanup", {11: [POINTING]}, 150, None, False),
                ("stale button", {11: [POINTING], 13: [NAMED]}, 150, None, True)):
            with self.subTest(name=name):
                _, steps, _ = self.simulate(commands, tap=lambda t: (x, 360, t == 13),
                                             fault=fault, stopped=stopped)
                self.assertEqual(steps, [("stop_o5",)])

    def test_view_waits_for_touch_even_with_hands_free_start_and_respects_stop(self):
        _, steps, _ = self.simulate({11: ["start"], 12: [NAMED, "start"]})
        self.assertEqual(steps, [("stop_o5",)])
        commands = {11: ["start"], 12: ["stop", NAMED, "start"]}
        tap = lambda t: (150, 360, t == 14)
        _, steps, _ = self.simulate(commands, tap=tap)
        self.assertEqual(steps, [("stop_o5",), ("observe", False), ("view", "红色耳机", "玄关柜上")])
        for options in ({"stopped": False}, {"fails_stop": True}):
            _, steps, _ = self.simulate(commands, tap=tap, **options)
            self.assertEqual(steps, [("stop_o5",), ("observe", False)])

    def test_view_screen_explains_where_to_aim_and_offers_cancel(self):
        demo, image = Mock(), Mock()
        voice.show_status(demo, image, "已登记取景请求", True, "remember_view", True)
        self.assertEqual([call.args[1] for call in demo.button.call_args_list], ["去取景", "取消"])
        self.assertTrue(any("对准物品和周围参照物" in call.args[3] for call in demo.text.call_args_list))

    def test_english_view_handoff_reports_desk_stop_failure(self):
        commands = {11: ["stop", {"action": "prepare", "utterance": "Please remember this item here."}]}
        result, steps, _ = self.simulate(commands, tap=lambda t: (150, 360, t == 13), fails_stop=True, language="en")
        self.assertEqual(steps, [("stop_o5",), ("observe", False)])
        self.assertEqual(result, "Could not stop desk watch. Camera view was not opened.")


class ViewConfigurationTest(unittest.TestCase):
    def test_view_tool_is_private_and_recent_view_uses_persistent_local_read(self):
        with tempfile.TemporaryDirectory() as root:
            base, session = Path(root) / "base", Path(root) / "session"
            base.write_text('{"foreground":{"taskPrompt":"原提示"}}')
            with patch.multiple(config, CONFIG=base, TOKEN_FILE=Path(root) / "token", KEY_FILE=Path(root) / "key"):
                config.configure()
            persistent = json.loads(base.read_text())
            tool = {"name": desk_voice.VIEW_TOOL_NAME, "foreground": True, "background": False}
            voice.session_config(base, session, view_tool=tool)
            self.assertEqual(persistent, json.loads(base.read_text()))
            active = json.loads(session.read_text())
        self.assertEqual(active["tools"]["custom"]["http"][-1], tool)
        prompt = persistent["foreground"]["taskPrompt"]
        self.assertIn('items=["最近拍照记的物品"]', prompt)
        self.assertIn("delegate_confirmed=false", prompt)
        self.assertIn("kind=photo 且 evidence=confirmed_view", prompt)
        self.assertIn("追问时沿用实际物品名", prompt)
        remember = next(t for t in persistent["tools"]["custom"]["http"] if t["name"] == "pineacam_remember")
        self.assertEqual(remember["parameters"]["properties"]["evidence"]["enum"], ["spoken"])

    def test_runtime_declares_two_foreground_tools_on_the_same_private_listener(self):
        with tempfile.TemporaryDirectory() as root, patch.object(
                desk_voice, "ThreadingHTTPServer") as listener, patch.object(desk_voice.threading, "Thread"):
            server = listener.return_value.__enter__.return_value
            server.server_port = 22042
            with desk_voice.session_tool(Path(root), remember_view=True) as request:
                desk = json.loads((Path(root) / desk_voice.TOOL_FILE).read_text())
                view = json.loads((Path(root) / desk_voice.VIEW_TOOL_FILE).read_text())
                self.assertIs(request, server.observation)
                self.assertEqual(listener.call_args.args[0], ("127.0.0.1", 0))
        self.assertEqual(desk["name"], desk_voice.TOOL_NAME)
        self.assertEqual(view["name"], desk_voice.VIEW_TOOL_NAME)
        self.assertEqual(view["url"], "http://127.0.0.1:22042/remember_view")
        self.assertEqual(view["headers"], desk["headers"])
        self.assertTrue(view["foreground"])
        self.assertFalse(view["background"])


if __name__ == "__main__":
    unittest.main()
