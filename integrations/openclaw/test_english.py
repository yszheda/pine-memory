"""Language switching and evidence checks, using synthetic SQLite and an in-process relay."""
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import english
import run
from showcase import Showcase, public_reply
from test_showcase import cli_output


class EnglishProjection(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.sqlite"
        run.fixture(self.db)

    def query(self, items, before=None, sample=True):
        result = run.lookup(dict(items=items, before=before or []), self.db, None)
        return english.localize(result, sample=sample)

    def test_offline_switch_keeps_library_and_language_is_per_session(self):
        screen = Showcase("offline", db=self.db)
        other = Showcase("offline", db=self.db)
        before = self.db.read_bytes()
        screen.submit({"lang": "en"})
        state = screen.state()
        self.assertEqual(state["lang"], "en")
        self.assertEqual(state["comparison"]["earlier"]["photo_id"], 41)
        self.assertIn("yellow mug", state["comparison"]["anchor"]["detail"])
        self.assertNotRegex(json.dumps(state, ensure_ascii=False), r"[\u3400-\u9fff]")
        self.assertEqual(other.state()["lang"], "zh")
        self.assertEqual(self.db.read_bytes(), before)
        screen.submit({"items": ["earbuds"], "place": "red backpack"})
        screen.submit({"lang": "zh"})
        screen.submit({"items": ["耳机"]})
        self.assertEqual(screen.calls[0]["result"]["results"][0]["records"][0]["detail"], "red backpack")
        screen.submit({"lang": "en"})
        screen.submit({"reset": True})
        self.assertEqual(screen.question, "earbuds")
        self.assertEqual(screen.calls[0]["result"]["results"][0]["records"][0]["photo_id"], 42)

    def test_numbered_locations_and_false_citations(self):
        screen = Showcase("offline", db=self.db)
        screen.submit({"lang": "en"})
        for place in ("Booth #12 desk", "Room #402"):
            screen.submit({"items": ["badge"], "place": place})
            reply = english.summary(screen.calls)
            self.assertIn(place, reply)
            self.assertEqual(public_reply(cli_output(reply), screen.calls, lang="en"), (reply, "shown"))
            for fake in (" #99", " photo #99", " 照片 #99"):
                altered = reply.replace(place, place + fake)
                self.assertEqual(public_reply(cli_output(altered), screen.calls, lang="en"), ("", "unsupported"))

    def test_localized_followup_and_length_error(self):
        screen = Showcase("offline", db=self.db)
        screen.submit({"lang": "en"})
        screen.submit({"items": ["recent photo item"], "compare": True})
        self.assertEqual(screen.calls[1]["request"]["items"], ["black earbuds"])
        self.assertEqual(screen.calls[1]["result"]["results"][0]["records"][0]["photo_id"], 41)
        self.assertIn("120 characters", screen.message("请填写有效文字，最多 120 个字符"))

    def test_english_checklist_choices_and_recent_photo(self):
        screen = Showcase("offline", db=self.db)
        screen.submit({"lang": "en"})
        screen.submit({"checklist": ["keys", "badge", "工牌", "umbrella", "earbuds"]})
        state = screen.state()
        self.assertEqual([r["status"] for r in state["checklist"]], ["ambiguous", "spoken", "missing", "photo"])
        choices = state["calls"][0]["result"]["results"][0]["choices"]
        self.assertCountEqual(choices, ["house keys", "car keys"])
        screen.submit({"items": ["house keys"]})
        self.assertIn("wooden tray", screen.calls[0]["result"]["results"][0]["records"][0]["detail"])
        screen.submit({"items": ["recent photo item"]})
        recent = screen.calls[0]["result"]["results"][0]
        self.assertEqual(recent["item"], "black earbuds")
        screen.submit({"compare_with": {"item": recent["item"], "cursor": "photo:42"}})
        self.assertIn("blue notebook", screen.state()["comparison"]["earlier"]["detail"])

    def test_live_cross_language_lookup_preserves_original_evidence_even_for_fixture_ids(self):
        item, = self.query(["earbuds"], sample=False)["results"]
        self.assertEqual(item["records"][0]["detail"], "黑色耳机 · 黄色杯子旁")
        self.assertIn("owner confirmed", item["display_line"])
        self.assertEqual(self.query(["recent photo item"], sample=False)["results"][0]["item"], "黑色耳机")
        self.assertEqual(self.query(["car keys"], sample=False)["results"][0]["records"][0]["detail"], "外套右口袋")

    def test_recent_photo_can_anchor_comparison_only_for_resolved_item(self):
        screen = Showcase("offline", db=self.db)
        screen.submit({"lang": "en"})
        screen.submit({"items": ["recent photo item"], "compare": True})
        pair = screen.state()["comparison"]
        self.assertEqual((pair["item"], pair["earlier"]["photo_id"]), ("black earbuds", 41))
        screen.calls[-1]["request"]["items"] = ["badge"]
        self.assertIsNone(screen.state()["comparison"])

    def test_automatic_detection_cannot_be_upgraded_to_owner_confirmation(self):
        result = run.lookup({"items": ["earbuds"]}, self.db, None)
        row = result["results"][0]["records"][0]
        row.update(evidence="auto_view", source="auto_view", detail="耳机 · 木桌上" + english.AUTO)
        localized = english.localize(result)
        calls = [{"result": localized}]
        text = english.summary(calls)
        self.assertIn("木桌上", text)
        self.assertIn("automatic, unconfirmed", text)
        self.assertEqual(public_reply(cli_output(text), calls, lang="en"), (text, "shown"))
        bad = text.replace("automatic, unconfirmed", "owner confirmed")
        self.assertEqual(public_reply(cli_output(bad), calls, lang="en"), ("", "unsupported"))
        self.assertTrue(row["detail"].endswith(english.AUTO))

    def test_overlap_between_language_switch_and_photo_fetch_revokes_delivery(self):
        def photo(number):
            screen.submit({"lang": "en"})
            return b"\xff\xd8fake"
        screen = Showcase("live", photo=photo)
        screen.begin("test")
        screen.record({"items": ["耳机"]}, self.query(["耳机"], sample=False))
        screen.finish()
        with self.assertRaises(ValueError):
            screen.image(42, screen.turn)

    def test_language_switch_invalidates_old_photo_and_draft(self):
        screen = Showcase("live", photo=lambda _: b"\xff\xd8photo")
        screen.begin("test")
        screen.record({"items": ["耳机"]}, self.query(["耳机"], sample=False))
        screen.finish()
        old = screen.turn
        self.assertTrue(screen.may_view_photo(42, old))
        screen.submit({"lang": "en"})
        self.assertFalse(screen.may_view_photo(42, old))
        self.assertEqual(screen.state()["calls"], [])
        self.assertFalse(screen.state()["note"]["enabled"])
        screen = Showcase("model", note_db=self.db)
        screen.toggle_notes(True)
        screen.note_pending = dict(token="old", expires=float("inf"))
        screen.submit({"lang": "en"})
        screen.toggle_notes(True)
        with self.assertRaises(ValueError):
            screen.complete_note("old", True)
        screen.note_attempted = True
        with self.assertRaises(ValueError):
            screen.submit({"lang": "zh"})
        self.assertEqual(screen.lang, "en")

    def test_no_midturn_switch_and_no_mixed_write_commands(self):
        screen = Showcase("live")
        screen.begin("lookup")
        with self.assertRaises(ValueError):
            screen.submit({"lang": "en"})
        screen.finish()
        for request in ({"lang": "fr"}, {"lang": "en", "request_note": {}}, {"lang": None}):
            with self.assertRaises(ValueError):
                screen.submit(request)
        self.assertEqual(screen.lang, "zh")

    def test_mixed_results_and_false_current_claims(self):
        result = self.query(["earbuds", "badge", "umbrella"])
        calls = [{"result": result}]
        text = "\n".join(i["display_line"] for i in result["results"]) + "\nItems may have moved."
        self.assertEqual(public_reply(cli_output(text), calls, lang="en"), (text, "shown"))
        natural = "Earbuds were last seen beside the yellow mug (photo #42). Badge: in the outer pocket of the work bag (spoken). No record found for umbrella."
        self.assertEqual(public_reply(cli_output(natural), calls, lang="en"), (natural, "shown"))
        for bad in (text.replace("#42", "#99"), text.replace("09:21", "09:18"),
                    text.replace("spoken note", "owner confirmed"), text.replace("outer pocket", "locker"),
                    text.replace("no record found", "in photo #42"), text + " It is still by the door.",
                    text + " The umbrella is on the desk.", text.replace("umbrella: no record found.", ""),
                    text.replace("beside", "currently beside"), text + " See photo 100."):
            with self.subTest(bad=bad):
                self.assertEqual(public_reply(cli_output(bad), calls, lang="en"), ("", "unsupported"))

    def test_previous_photo_and_ambiguous_keys_have_distinct_sources(self):
        result = self.query(["earbuds", "keys"], ["photo:42", ""])
        calls = [{"result": result}]
        text = english.summary(calls)
        self.assertEqual(public_reply(cli_output(text), calls, lang="en"), (text, "shown"))
        for bad in (text.replace("photo description", "owner confirmed"), text.replace("house keys", "bike keys")):
            self.assertEqual(public_reply(cli_output(bad), calls, lang="en"), ("", "unsupported"))

    def test_unsupported_model_text_never_reaches_summary(self):
        screen = Showcase("model")
        screen.submit({"lang": "en"})
        def ask(question, number):
            screen.record({"items": ["umbrella"]}, self.query(["umbrella"]))
            return SimpleNamespace(returncode=0, stdout=cli_output("Your umbrella is definitely in a secret drawer."))
        screen.ask = ask
        screen.submit({"question": "Where is my umbrella?"})
        screen.worker.join()
        self.assertEqual(screen.answer_status, "tool_summary")
        self.assertNotIn("secret drawer", screen.answer)
        self.assertIn("no record", screen.answer)

    def test_relay_prompt_and_results_use_turn_language(self):
        screen = Showcase("model", note_db=self.db)
        screen.submit({"lang": "en"})
        screen.begin("Where are my earbuds?")
        turn = run.Turn(screen, screen.turn)

        def post(path, payload):
            body = json.dumps(payload).encode()
            handler = object.__new__(run.Relay)
            handler.server = SimpleNamespace(turn=turn, db=self.db, host="unused")
            handler.path = path
            handler.headers = {"Authorization": "Bearer " + turn.ticket, "Content-Length": str(len(body))}
            handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
            handler.send_error, handler.send_response = Mock(), Mock()
            handler.send_header, handler.end_headers = Mock(), Mock()
            handler.do_POST()
            handler.send_error.assert_not_called()
            return json.loads(handler.wfile.getvalue())

        with patch.object(run.subprocess, "run") as proc:
            response = post("/lookup", {"items": ["earbuds"]})
            self.assertIn("yellow mug", response["results"][0]["display_line"])
            self.assertEqual(response, screen.calls[0]["result"])
            proc.assert_not_called()
            proc.return_value = Mock(returncode=0, stdout=b"{}")
            post("/v1/chat/completions", {"messages": [{"role": "system", "content": "old context"}]})
            payload = json.loads(proc.call_args.kwargs["input"])
            self.assertEqual(payload["messages"], [{"role": "system", "content": english.TASK}])
            self.assertNotIn("old context", str(payload))
