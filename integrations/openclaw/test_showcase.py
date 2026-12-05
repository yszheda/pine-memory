import io
import json
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import run
import stage
from showcase import Page, Showcase, public_reply


def cli_output(text, **meta):
    return json.dumps({
        "payloads": [{"text": "other envelope content"}],
        "meta": {"finalAssistantVisibleText": text, "finalAssistantRawText": "PRIVATE",
                 "completion": {"finishReason": "stop"},
                 "terminalReply": {"disposition": "visible", "text": text}, **meta},
    }).encode()


class ProjectionResponse(unittest.TestCase):
    def photo_request(self):
        page = Page.__new__(Page)
        body = b'{"id":42,"turn":1}'
        page.path = "/photo"
        page.headers = {"Content-Length": str(len(body)), "X-Pine": "test-ticket"}
        page.rfile = io.BytesIO(body)
        page.wfile = Mock()
        page.server = Mock(ticket="test-ticket")
        page.server.screen.image.return_value = b"sample photo"
        page.send_response = Mock()
        page.send_header = Mock()
        page.end_headers = Mock()
        page.close_connection = False
        return page

    def test_abandoned_photo_does_not_attempt_a_second_response(self):
        for error in (BrokenPipeError, ConnectionResetError):
            for write in ("headers", "body"):
                with self.subTest(error=error.__name__, write=write):
                    page = self.photo_request()
                    sink = page.end_headers if write == "headers" else page.wfile.write
                    sink.side_effect = error

                    page.do_POST()

                    page.server.screen.image.assert_called_once_with(42, 1)
                    page.send_response.assert_called_once_with(200)
                    self.assertTrue(page.close_connection)

    def test_business_errors_still_return_an_error_response(self):
        for error, status in ((ValueError("图片已收起"), 400), (ConnectionResetError(), 503)):
            with self.subTest(status=status):
                page = self.photo_request()
                page.server.screen.image.side_effect = error

                page.do_POST()

                page.send_response.assert_called_once_with(status)
                self.assertIn("error", json.loads(page.wfile.write.call_args.args[0]))
                self.assertFalse(page.close_connection)


class Projection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = Path(folder.name) / "sample.db"
        run.fixture(db)
        self.screen = Showcase("offline", db=db)

    def results(self):
        return [c["result"]["results"][0] for c in self.screen.state()["calls"]]

    def test_change_follow_and_reset(self):
        self.assertEqual([r["records"][0]["photo_id"] for r in self.results()], [42, 41])
        self.screen.submit(dict(items=["耳机"], place="背包"))
        first = self.results()[0]["records"][0]
        self.assertEqual(first["detail"], "背包")
        self.screen.submit(dict(items=["耳机"], before=first["cursor"]))
        self.assertEqual(self.results()[1]["records"][0]["photo_id"], 42)
        self.screen.submit(dict(reset=True))
        self.assertEqual(self.results()[0]["records"][0]["photo_id"], 42)

    def test_choose_and_missing(self):
        self.screen.submit(dict(reset=True))
        self.screen.submit(dict(items=["钥匙"], compare=True))
        result, = self.results()
        self.assertEqual(result["status"], "ambiguous")
        self.assertFalse(result["records"])
        self.assertCountEqual(result["choices"], ["车钥匙", "家门钥匙"])
        self.screen.submit(dict(items=["车钥匙", "雨伞"]))
        found, missing = self.screen.calls[0]["result"]["results"]
        self.assertEqual(found["records"][0]["detail"], "外套右口袋")
        self.assertEqual(missing["status"], "not_found")

    def test_generic_note_never_replaces_specific_choices(self):
        self.screen.submit(dict(items=["钥匙"], place="桌上", compare=True))
        result, = self.results()
        self.assertTrue(result["generic_record_present"])
        self.assertEqual(result["records"], [])
        self.assertCountEqual(result["choices"], ["家门钥匙", "车钥匙"])

    def test_bad_input_keeps_last_result(self):
        old = self.screen.state()
        for data in [None, {}, dict(items=[" "]), dict(items=["耳机"], before="bad"),
                     dict(items=["耳机"], place=""), dict(items=["a"] * 7)]:
            with self.assertRaises(ValueError):
                self.screen.submit(data)
        self.assertEqual(old, self.screen.state())

    def test_only_explicit_current_live_photo(self):
        with self.assertRaises(ValueError):
            self.screen.image(42, self.screen.turn)
        fetch = Mock(return_value=b"\xff\xd8example")
        live = Showcase("live", photo=fetch)
        call = self.screen.calls[0]
        live.record(**call)
        with self.assertRaises(ValueError):
            live.image(41, live.turn)
        fetch.assert_not_called()
        self.assertEqual(live.image(42, live.turn), fetch.return_value)
        live.begin("下一问")
        with self.assertRaises(ValueError):
            live.image(42, live.turn - 1)
        fetch.assert_called_once_with(42)

    def test_comparison_only_retains_the_cited_anchor_across_a_turn(self):
        screen = Showcase("live", photo=Mock(return_value=b"\xff\xd8example"))
        def ask(question, turn):
            self.assertIn("photo:42", question)
            request = {"items": ["耳机"], "before": ["photo:42"]}
            index = screen.start_lookup(turn, request)
            screen.complete_lookup(turn, index, run.lookup(request, self.screen.db, None))
            return Mock(returncode=0, stdout=cli_output("上一次的照片 #41。"))
        screen.ask = ask
        screen.record(**self.screen.calls[0])
        with self.assertRaises(ValueError):
            screen.submit({"compare_with": {"item": "工牌", "cursor": "photo:42"}})
        old_turn = screen.turn
        screen.submit({"compare_with": {"item": "耳机", "cursor": "photo:42"}})
        screen.worker.join(3)
        result = screen.state()["comparison"]
        self.assertEqual(result["status"], "found")
        self.assertEqual([result[key]["photo_id"] for key in ("anchor", "earlier")], [42, 41])
        screen.image(42, screen.turn)
        screen.image(41, screen.turn)
        with self.assertRaises(ValueError):
            screen.image(42, old_turn)
        with self.assertRaises(ValueError):
            screen.image(999, screen.turn)
        screen.begin("新的话题")
        screen.finish()
        self.assertIsNone(screen.state()["comparison"])
        with self.assertRaises(ValueError):
            screen.image(42, screen.turn)

    def test_offline_pair_reuses_cited_cursor_and_handles_single_record(self):
        original = self.screen.turn
        self.screen.submit({"compare_with": {"item": "耳机", "cursor": "photo:42"}})
        self.assertEqual(self.screen.state()["comparison"]["earlier"]["photo_id"], 41)
        self.assertEqual(self.screen.turn, original)
        self.screen.submit({"compare_with": {"item": "耳机", "cursor": "photo:41"}})
        self.assertEqual(self.screen.state()["comparison"]["status"], "no_earlier")

    def test_offline_opens_the_explicit_compare_example_without_stealing_other_flows(self):
        self.assertIsNone(self.screen.state()["comparison"])
        self.screen.submit({"items": ["耳机"], "compare": True})
        pair = self.screen.state()["comparison"]
        self.assertEqual([pair[key]["photo_id"] for key in ("anchor", "earlier")], [42, 41])
        for data in ({"items": ["耳机"], "place": "背包", "compare": True},
                     {"reset": True}, {"items": ["耳机"], "before": "photo:42"}):
            self.screen.submit(data)
            self.assertIsNone(self.screen.state()["comparison"])

    def test_model_opens_a_complete_same_turn_pair_without_an_extra_lookup(self):
        screen = Showcase("live", ask=Mock(), photo=Mock())
        screen.begin("比较耳机最近两次记录")
        for call in self.screen.calls:
            index = screen.start_lookup(screen.turn, call["request"])
            screen.complete_lookup(screen.turn, index, call["result"])
        self.assertIsNone(screen.state()["comparison"])
        screen.finish()

        state = screen.state()
        pair = state["comparison"]
        self.assertEqual((pair["status"], pair["item"]), ("found", "耳机"))
        self.assertEqual([pair[key]["cursor"] for key in ("anchor", "earlier")], ["photo:42", "photo:41"])
        self.assertEqual(len(state["calls"]), 2)
        screen.ask.assert_not_called()
        screen.photo.assert_not_called()

        previous_turn = screen.turn
        screen.begin("查另一件物品")
        screen.finish()
        state = screen.state()
        self.assertGreater(state["turn"], previous_turn)
        self.assertIsNone(state["comparison"])
        self.assertFalse(state["calls"])
        self.assertFalse(screen.may_view_photo(42, state["turn"]))

    def test_model_does_not_auto_pair_unlinked_records_or_checklists(self):
        for case in ("missing before", "wrong before", "first before", "same record", "other object",
                     "other item", "batch request", "checklist", "pending call", "missing earlier", "failed"):
            with self.subTest(case=case):
                latest, old = deepcopy(self.screen.calls)
                item = old["result"]["results"][0]
                if case == "missing before":
                    old["request"].pop("before")
                elif case == "wrong before":
                    old["request"]["before"] = ["photo:99"]
                elif case == "first before":
                    latest["request"]["before"] = ["photo:99"]
                elif case == "same record":
                    item["records"][0]["cursor"] = "photo:42"
                elif case == "other object":
                    item["records"][0]["name"] = "白色耳机"
                elif case == "other item":
                    old["request"]["items"] = ["工牌"]
                    item["item"] = "工牌"
                elif case == "batch request":
                    latest["request"]["items"].append("工牌")
                elif case == "pending call":
                    old["result"] = None
                elif case == "missing earlier":
                    item.update(status="no_earlier", records=[])
                screen = Showcase("model")
                screen.begin("比较耳机最近两次记录", checklist_items=["耳机"] if case == "checklist" else [])
                for call in (latest, old):
                    screen.record(**call)
                screen.finish(stage="failed" if case == "failed" else "done")
                self.assertIsNone(screen.state()["comparison"])

    def test_inflight_photo_is_rejected_if_its_retained_anchor_changes_in_the_same_turn(self):
        live = Showcase("live")
        row = self.screen.calls[0]["result"]["results"][0]["records"][0]
        live.begin("对比", comparison={"item": "耳机", "row": row, "more": True})
        live.record(**self.screen.calls[1])
        live.finish()
        original = live.turn
        def fetch(_):
            live.start_comparison({"item": "耳机", "cursor": "photo:41"})
            self.assertEqual(live.turn, original)
            return b"\xff\xd8example"
        live.photo = fetch
        with self.assertRaisesRegex(ValueError, "已结束"):
            live.image(42, original)

    def test_inflight_photo_is_discarded_on_new_turn_even_if_id_repeats(self):
        live = Showcase("live")
        call = self.screen.calls[0]
        live.record(**call)
        first = live.turn
        def fetch(number):
            live.begin("下一问")
            live.record(**call)
            live.finish()
            return b"\xff\xd8example"
        live.photo = fetch
        with self.assertRaisesRegex(ValueError, "已结束"):
            live.image(42, first)

    def test_model_busy_and_no_tool_are_visible(self):
        release = threading.Event()
        def ask(question, turn):
            release.wait(2)
            return Mock(returncode=0)
        screen = Showcase("model", ask=ask)
        screen.submit(dict(question="耳机在哪"))
        try:
            self.assertTrue(screen.state()["busy"])
            with self.assertRaises(ValueError):
                screen.submit(dict(question="第二问"))
        finally:
            release.set()
        screen.worker.join(3)
        self.assertIn("没有调用", screen.state()["error"])
        self.assertFalse(screen.state()["calls"])

    def test_public_reply_reads_only_visible_text_and_current_photo_ids(self):
        text = "最新的记录在黄色杯子旁（照片 #42）。"
        calls = [self.screen.calls[0]]
        self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        self.assertEqual(public_reply(cli_output(text, replayInvalid=True), calls), (text, "shown"))
        self.assertEqual(public_reply(cli_output("目前耳机还在厕所。"), calls), ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("照片 #42 证明耳机现在就在黄杯旁。"), calls),
                         ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("照片编号为 99，去找耳机。"), calls), ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("请核对照片编号photo：９９。"), calls), ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("耳机仍在黄杯旁。"), calls), ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("耳机现在已经不在黄杯旁。"), calls), ("", "unsupported"))
        for claim in ("耳机现在的位置是抽屉。", "耳机当前位置为抽屉。", "耳机目前的位置：抽屉。", "耳机现位置为抽屉。"):
            self.assertEqual(public_reply(cli_output(claim), calls), ("", "unsupported"))
        caution = "最新记录在黄色杯子旁（照片 #42），无法确认现在的位置。"
        self.assertEqual(public_reply(cli_output(caution), calls), (caution, "shown"))
        self.assertEqual(public_reply(cli_output("上次记录显示耳机现在就在黄杯旁。"), calls),
                         ("", "unsupported"))
        for history in ("目前在记录里查到耳机在黄杯旁。",
                        "目前只记录到一条在黄色杯子旁的记录。",
                        "上次记录显示耳机就在黄色杯子旁。"):
            self.assertEqual(public_reply(cli_output(history), calls), (history, "shown"))
        self.assertEqual(public_reply(cli_output("照片 #42。当时就在黄杯旁，无法确认现在是否还在。"), calls)[1],
                         "shown")
        self.assertEqual(public_reply(cli_output("请看照片 #41。"), calls), ("", "unsupported"))
        self.assertEqual(public_reply(cli_output("请看照片42。"), calls), ("请看照片42。", "shown"))
        for payload in (b"raw log", cli_output("<think>internal</think>"), cli_output(text, aborted=True),
                        cli_output(text, terminalReply={"disposition": "silent"}),
                        cli_output(text, terminalReply={"disposition": "visible", "text": "另一个回答"}),
                        cli_output(text, completion={"finishReason": "length"}),
                        cli_output("x" * 1201), b'{"payloads":[{"text":"raw"}]}'):
            self.assertEqual(public_reply(payload, calls), ("", "unavailable"))
        for missing in ([], [{"result": None}], [{"result": {"status": "offline"}}],
                        [{"result": {"status": "ok", "results": [{"records": []}]}}]):
            self.assertEqual(public_reply(cli_output(text), missing), ("", "no_evidence"))

    def test_known_query_statuses_allow_supported_replies_and_fail_closed(self):
        def calls(*items):
            return [{"result": run.lookup({"items": list(items)}, self.screen.db, None)}]

        ambiguous = "你指的是哪一把钥匙？"
        missing = "没有查到雨伞的记录。"
        self.assertEqual(public_reply(cli_output(ambiguous), calls("钥匙")), (ambiguous, "shown"))
        self.assertEqual(public_reply(cli_output(missing), calls("雨伞")), (missing, "shown"))
        for text in ("雨伞在门口。", missing + "它放在门口。", missing + "请看照片编号为99。"):
            self.assertEqual(public_reply(cli_output(text), calls("雨伞")), (missing, "tool_clarification"))
        mixed = "耳机上次在黄色杯子旁（照片 #42）。" + missing
        self.assertEqual(public_reply(cli_output(mixed), calls("耳机", "雨伞")), (mixed, "shown"))
        wrong = "耳机上次在黄色杯子旁（照片 #42）。雨伞放在门口。"
        self.assertEqual(public_reply(cli_output(wrong), calls("耳机", "雨伞")), ("", "unsupported"))

    def test_mixed_query_shows_supported_reply_verbatim(self):
        request = {"items": ["耳机", "工牌", "雨伞"]}
        calls = [{"result": run.lookup(request, self.screen.db, None)}]
        for text in (
                "耳机：照片 #42 在黄色杯子旁。工牌：口述在通勤包外袋。雨伞：没有查到雨伞的记录。",
                "耳机在照片 #42 黄色杯子旁，工牌口述在通勤包外袋。没有查到雨伞的记录，出门前记得看一眼雨伞。",
                "耳机上次在黄色杯子旁（照片 #42）。工牌：口述在通勤包外袋。没有查到雨伞的记录，无法判断是否带了雨伞。",
                "耳机：照片 #42 在黄色杯子旁。工牌：口述在通勤包外袋。雨伞：没有查到记录。",
                "耳机：照片 #42 在黄色杯子旁。工牌：口述在通勤包外袋。雨伞：暂无记录。"):
            with self.subTest(text=text):
                self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))

    def test_mixed_evidence_fields_can_be_reported_in_different_orders(self):
        calls = [{"result": run.lookup({"items": ["耳机", "工牌", "雨伞"]}, self.screen.db, None)}]
        photo = "耳机（2026-12-04 09:21:52，照片 #42，本人确认）：黄色杯子旁。"
        spoken = "工牌（2026-12-04 09:18:00，口述）：通勤包外袋。"
        missing = "雨伞：没有查到雨伞的记录。"
        caution = "以上均为历史记录，物品可能已移动。"
        text = photo + spoken + missing + caution
        self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for from_openclaw in (
                "- 耳机：照片 #42（2026-12-04 09:21:52，确认记录）在「黄色杯子旁」\n"
                "- 工牌：口述在「通勤包外袋」（2026-12-04 09:18:00）\n- 雨伞：没有查到记录",
                "- **耳机**：黑色耳机，最近记录在**黄色杯子旁**（2026-12-04，照片 #42，经确认的位置）。\n"
                "- **工牌**：在**通勤包外袋**（2026-12-04，口述记录）。\n"
                "- **雨伞**：没有查到记录（无更早记录可供追溯）。",
                "耳机：黑色耳机，位于黄色杯子旁（照片 #42，确认记录，2026-12-04 09:21）。\n\n"
                "工牌：通勤包外袋（口述记录，2026-12-04 09:18）。\n\n雨伞：没有查到记录。"):
            self.assertEqual(public_reply(cli_output(from_openclaw), calls), (from_openclaw, "shown"))
        reordered = ("据2026-12-04T09:21:52+08:00的本人确认记录，照片 #42 中的耳机在黄色杯子旁。"
                     "工牌在通勤包外袋（口述记录，2026年12月4日09:18）。" + missing + caution)
        self.assertEqual(public_reply(cli_output(reordered), calls), (reordered, "shown"))
        for wrong in (
                text.replace("09:21:52", "09:18:00"),
                text.replace("09:18:00", "09:18:01"),
                text.replace("09:21:52", "09:21:52 GMT+9"),
                reordered.replace("+08:00", "+07:00"),
                text.replace("工牌（", "工牌（照片 #42，"),
                text.replace("口述", "本人确认"),
                text.replace("黄色杯子旁", "木柜第二格"),
                text.replace("物品可能已移动。", "它可能还在抽屉里。"),
                text.replace(missing, "出门前记得看一眼雨伞。")):
            with self.subTest(text=wrong):
                self.assertEqual(public_reply(cli_output(wrong), calls), ("", "unsupported"))

    def test_mixed_photo_description_does_not_turn_into_a_confirmed_location(self):
        request = {"items": ["耳机", "工牌", "雨伞"], "before": ["photo:42", "", ""]}
        result = run.lookup(request, self.screen.db, None)
        self.assertEqual(result["results"][0]["records"][0]["evidence"], "photo_mention")
        calls = [{"result": result}]
        rest = "工牌（口述）：通勤包外袋。雨伞：没有查到记录。以上是历史线索，物品可能已移动。"
        result["results"][0]["records"][0]["detail"] += "。"
        for photo in ("照片 #41 的描述提到黑色耳机在蓝色笔记本上。",
                      "照片 #41 显示黑色耳机在蓝色笔记本上。",
                      "照片 #41 提到黑色耳机在蓝色笔记本上。",
                      "照片 #41 拍到黑色耳机在蓝色笔记本上。",
                      "耳机（照片 #41，2026-12-04 09:21:10，照片描述）：蓝色笔记本上。"):
            text = photo + rest
            self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for photo in ("耳机：照片 #41 本人确认在蓝色笔记本上。",
                      "耳机：照片 #41 自动识别在蓝色笔记本上。",
                      "照片 #41 的描述提到黑色耳机在通勤包外袋。",
                      "耳机：照片 #41 在蓝色笔记本上。"):
            self.assertEqual(public_reply(cli_output(photo + rest), calls), ("", "unsupported"))
        result["results"][0]["records"][0]["detail"] = "不能确定黑色耳机在蓝色笔记本上"
        text = "照片 #41 的描述提到黑色耳机在蓝色笔记本上。" + rest
        self.assertEqual(public_reply(cli_output(text), calls), ("", "unsupported"))
        quote = "耳机（照片 #41 的描述）：不能确定黑色耳机在蓝色笔记本上。" + rest
        self.assertEqual(public_reply(cli_output(quote), calls), (quote, "shown"))
        result["results"][0]["records"][0]["detail"] = "黑色耳机在蓝色笔记本上？"
        claim = "照片 #41 显示黑色耳机在蓝色笔记本上。" + rest
        self.assertEqual(public_reply(cli_output(claim), calls), ("", "unsupported"))

    def test_automatic_photo_in_mixed_query_requires_accurate_attribution(self):
        with closing(sqlite3.connect(self.screen.db)) as db, db:
            db.execute("CREATE TABLE pointing_views (capture_id INTEGER, place_at TEXT)")
            db.execute("UPDATE placements SET evidence='auto_view' WHERE id=4")
        result = run.lookup({"items": ["耳机", "雨伞"]}, self.screen.db, None)
        row = result["results"][0]["records"][0]
        self.assertEqual(row["detail"], "黑色耳机 · 黄色杯子旁（自动识别，未经本人核对）")
        calls = [{"result": result}]
        missing = "雨伞：没有查到记录。"
        for clause in ("耳机：照片 #42 自动识别记录在黄色杯子旁。",
                       "耳机：最近自动识别到的位置在黄色杯子旁（照片 #42）。",
                       "耳机在黄色杯子旁（照片 #42，自动识别，未经本人核对）。"):
            text = clause + missing
            self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for clause in ("耳机：照片 #42 在黄色杯子旁。", "耳机：本人确认黄色杯子旁（照片 #42）。",
                       "耳机在黄色杯子旁（照片 #42，自动识别，本人确认）。",
                       "耳机：照片 #42 自动识别记录在抽屉里。"):
            self.assertEqual(public_reply(cli_output(clause + missing), calls), ("", "unsupported"))
        row.update(source="photo", evidence="photo_mention")
        text = "耳机：照片 #42 自动识别记录在黄色杯子旁。" + missing
        self.assertEqual(public_reply(cli_output(text), calls), ("", "unsupported"))

    def test_a_comma_inside_the_recorded_location_stays_with_that_record(self):
        with closing(sqlite3.connect(self.screen.db)) as db, db:
            db.execute("CREATE TABLE pointing_views (capture_id INTEGER, place_at TEXT)")
            db.execute("UPDATE placements SET evidence='auto_view', location='木桌上，黄色杯子左侧' WHERE id=4")
        result = run.lookup({"items": ["耳机", "工牌", "雨伞"]}, self.screen.db, None)
        calls = [{"result": result}]
        evidence = "耳机：照片 #42 自动识别在木桌上，黄色杯子左侧"
        rest = "，工牌口述在通勤包外袋。雨伞：暂无记录。"
        text = evidence + rest
        self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for wrong in (evidence + "，它也在抽屉里" + rest,
                      evidence.replace("左侧", "右侧") + rest,
                      evidence.replace("，黄色杯子左侧", "") + rest):
            self.assertEqual(public_reply(cli_output(wrong), calls), ("", "unsupported"))

    def test_same_name_clarification_can_accompany_a_confirmed_record(self):
        request = {"items": ["耳机", "钥匙"]}
        calls = [{"result": run.lookup(request, self.screen.db, None)}]
        prefix = "耳机：照片 #42 在黄色杯子旁。"
        for clause in ("钥匙：你指的是哪一把钥匙？", "钥匙：你说的是车钥匙还是家门钥匙？",
                       "钥匙：你指的是哪一把钥匙？可以选车钥匙、家门钥匙。"):
            text = prefix + clause
            self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for clause in ("出门前记得看一眼钥匙。", "钥匙：你指的是车钥匙还是办公室钥匙？"):
            self.assertEqual(public_reply(cli_output(prefix + clause), calls), ("", "unsupported"))

    def test_mixed_query_uses_all_evidence_when_any_claim_is_unsupported(self):
        request = {"items": ["耳机", "工牌", "雨伞"]}
        calls = [{"result": run.lookup(request, self.screen.db, None)}]
        found = "耳机：照片 #42 在黄色杯子旁。工牌口述在通勤包外袋。"
        missing = "没有查到雨伞的记录。"
        for text in (
                found + "出门前记得看一眼雨伞。",
                found + "无法判断是否带了雨伞。",
                missing,
                found + missing + "它可能放在门口。",
                found + missing + "可能在抽屉里。",
                found + missing + "工牌也在抽屉里。",
                found + missing + "出门前记得看一眼雨伞在玄关的位置。",
                found + missing + "请看照片编号为 99。",
                found.replace("工牌口述", "工牌：照片 #42") + missing,
                found.replace("黄色杯子旁", "抽屉里") + missing,
                found.replace("照片 #42", "口述") + missing,
                found.replace("工牌口述在通勤包外袋。", "") + missing):
            with self.subTest(text=text):
                self.assertEqual(public_reply(cli_output(text), calls), ("", "unsupported"))

    def test_all_unresolved_still_uses_tool_generated_clarification(self):
        request = {"items": ["钥匙", "雨伞"]}
        calls = [{"result": run.lookup(request, self.screen.db, None)}]
        text = "钥匙：你指的是哪一把钥匙？雨伞：没有查到雨伞的记录，出门前记得看一眼雨伞。"
        self.assertEqual(public_reply(cli_output(text), calls), (text, "shown"))
        for wrong in ("钥匙在黄杯旁，雨伞在抽屉里。", text + "它可能已经不在门口。"):
            clarification, status = public_reply(cli_output(wrong), calls)
            self.assertEqual(status, "tool_clarification")
            self.assertIn("车钥匙、家门钥匙", clarification)
            self.assertIn("没有查到雨伞的记录。", clarification)

    def test_model_progress_and_previous_callbacks_are_scoped_to_the_turn(self):
        screen = Showcase("model")
        screen.begin("第一问")
        previous = screen.turn
        request, result = (self.screen.calls[0][name] for name in ("request", "result"))
        screen.model_started(previous)
        self.assertEqual(screen.state()["stage"], "processing")
        index = screen.start_lookup(previous, {"items": ["钥匙", "耳机"], "before": ["", "photo:42"],
                                               "private": "omitted"})
        self.assertIsNone(screen.state()["calls"][0]["result"])
        self.assertNotIn("private", screen.state()["calls"][0]["request"])
        self.assertEqual(screen.state()["calls"][0]["request"]["before"], ["", "photo:42"])
        screen.complete_lookup(previous, index, result)
        self.assertEqual(screen.state()["stage"], "returned")
        screen.model_started(previous)
        self.assertEqual(screen.state()["stage"], "answering")
        screen.finish()
        screen.begin("第二问")
        screen.complete_lookup(previous, index, result)
        self.assertIsNone(screen.start_lookup(previous, request))
        screen.request_failed(previous, True)
        self.assertEqual(screen.state()["stage"], "received")
        self.assertEqual(screen.state()["calls"], [])

    def test_timeout_keeps_evidence_and_next_turn_can_succeed(self):
        screen = Showcase("model")
        request, result = (self.screen.calls[0][name] for name in ("request", "result"))
        def ask(question, turn):
            index = screen.start_lookup(turn, request)
            screen.complete_lookup(turn, index, result)
            if question == "超时问":
                raise subprocess.TimeoutExpired("openclaw", 135)
            return Mock(returncode=0, stdout=cli_output("记录显示耳机在杯子旁，见照片 #42。"))
        screen.ask = ask
        for question, stage in (("超时问", "timeout"), ("重试", "done")):
            screen.submit({"question": question})
            screen.worker.join(3)
            self.assertEqual(screen.state()["stage"], stage)
            self.assertEqual(len(screen.state()["calls"]), 1)
            self.assertEqual(bool(screen.state()["answer"]), stage == "done")

    @patch.object(stage, "ready", return_value=True)
    @patch.object(stage.subprocess, "run")
    def test_menu_never_defaults_to_real_records(self, launch, ready):
        stage.launch("6", "invalid")
        ready.assert_not_called()
        self.assertTrue(launch.call_args.args[0][-1].endswith("showcase.py"))
        for option in ("7", "8"):
            stage.launch(option, "10.214.19.1")
            command = launch.call_args.args[0]
            self.assertIn("--screen", command)
            self.assertEqual("--live" in command, option == "8")
