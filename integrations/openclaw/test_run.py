from io import BytesIO
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

import run


class Demo(unittest.TestCase):
    def test_fixture_and_followup_never_read_camera(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(run.find_items, "remote") as remote:
            db = Path(folder) / "demo.db"
            run.fixture(db)
            def ask(**args):
                return run.lookup(args, db, "unused")
            a, b, c = ask(items=["耳机", "工牌", "雨伞"])["results"]
            self.assertEqual(a["records"][0]["photo_id"], 42)
            self.assertEqual(a["records"][0]["point"], {"x": 160, "y": 244, "width": 640, "height": 480})
            self.assertEqual(b["records"][0]["source"], "spoken")
            self.assertEqual(c["status"], "not_found")
            prev = ask(items=["耳机"], before=[a["records"][0]["cursor"]])
            self.assertEqual(prev["results"][0]["records"][0]["photo_id"], 41)
            mixed = ask(items=["工牌", "耳机"], before=["", a["records"][0]["cursor"]])
            self.assertEqual(mixed["results"][0]["records"][0]["source"], "spoken")
            self.assertEqual(mixed["results"][1]["records"][0]["photo_id"], 41)
            self.assertEqual(ask(items=["耳机"], before=["photo:41"])["results"][0]["status"], "no_earlier")
            remote.assert_not_called()

    def test_optional_point_is_returned_for_named_and_recent_records_only_with_valid_coordinates(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "demo.db"
            run.fixture(db)
            recent, = run.lookup({"items": [run.reader.RECENT_VIEW]}, db, None)["results"]
            self.assertEqual(recent["records"][0]["point"]["x"], 160)
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE view_links SET target_x = 640")
            for item in ("耳机", run.reader.RECENT_VIEW):
                evidence, = run.lookup({"items": [item]}, db, None)["results"]
                self.assertNotIn("point", evidence["records"][0])
            with sqlite3.connect(db) as conn:
                conn.execute("ALTER TABLE view_links DROP COLUMN target_x")
                conn.execute("ALTER TABLE view_links DROP COLUMN target_y")
            evidence, = run.lookup({"items": ["耳机"]}, db, None)["results"]
            self.assertEqual(evidence["records"][0]["photo_id"], 42)
            self.assertNotIn("point", evidence["records"][0])

    def test_live_routes_only_named_items(self):
        with patch.object(run.find_items, "remote", return_value={"status": "offline"}) as remote:
            self.assertEqual(run.lookup({"items": ["钥匙"]}, None, "board")["status"], "offline")
            args, host = remote.call_args.args
            self.assertEqual(host, "board")
            self.assertEqual(args["items"], ["钥匙"])
            for items in ([], [None], "钥匙", [" "], ["a"] * 7):
                self.assertEqual(run.lookup({"items": items}, None, host)["status"], "invalid_request")
            remote.assert_called_once()

    def test_tool_scope(self):
        cfg = run.config(Path("."), "http://127.0.0.1:1", "temporary")
        self.assertEqual(cfg["tools"]["allow"], ["pine_recall"])
        self.assertFalse(cfg["tools"]["toolSearch"])
        self.assertEqual(cfg["agents"]["defaults"]["skills"], [])
        enabled = run.config(Path("."), "http://127.0.0.1:1", "temporary", note_allowed=True)
        self.assertEqual(enabled["tools"]["allow"], ["pine_recall", "pine_note_memory"])
        manifest = json.loads((run.HERE / "plugin/openclaw.plugin.json").read_text())
        self.assertIn("pine_note_memory", manifest["contracts"]["tools"])

    def test_relay_rejects_a_previous_turn_ticket(self):
        with tempfile.TemporaryDirectory() as folder:
            previous, active = run.Turn(), run.Turn()
            server = SimpleNamespace(turn=active, db=Path(folder) / "demo.db", host="unused")
            run.fixture(server.db)
            def lookup(ticket):
                body = json.dumps({"items": ["耳机"]}).encode()
                handler = object.__new__(run.Relay)
                handler.server, handler.path = server, "/lookup"
                handler.headers = {"Authorization": f"Bearer {ticket}", "Content-Length": str(len(body))}
                handler.rfile, handler.wfile = BytesIO(body), BytesIO()
                handler.send_error, handler.send_response = Mock(), Mock()
                handler.send_header, handler.end_headers = Mock(), Mock()
                handler.do_POST()
                return handler
            lookup(previous.ticket).send_error.assert_called_once_with(403)
            self.assertEqual(json.loads(lookup(active.ticket).wfile.getvalue())["status"], "ok")
            self.assertEqual(previous.results, [])
            self.assertEqual(len(active.results), 1)

    def test_no_unsupported_location_when_lookup_skipped_or_empty(self):
        self.assertIn("没有查询", run.answer_text([]))
        self.assertIn("没有可引用", run.answer_text([{"status": "offline"}]))
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "demo.db"
            run.fixture(db)
            result = run.lookup({"items": ["耳机", "工牌"]}, db, "unused")
            summary = run.answer_text([result, result])
            self.assertEqual(summary.count("照片 #42"), 1)
            self.assertIn("口述", summary)

    def test_preview_needs_live_and_cited_id_and_cleans_up(self):
        with patch.object(run.subprocess, "run", return_value=Mock(stdout=b"\xff\xd8test")) as call:
            run.preview(42, {42}, False, "board")
            run.preview(41, {42}, True, "board")
            call.assert_not_called()
            run.preview(42, {42}, True, "board")
            self.assertEqual(call.call_count, 2)
            self.assertEqual(call.call_args_list[0].args[0][-1], "python3 - 42")
            command = call.call_args.args[0]
            self.assertEqual(command[:2], ["qlmanage", "-p"])
            self.assertFalse(Path(command[2]).exists())


if __name__ == "__main__":
    unittest.main()
