from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

import notes
import run
from showcase import Showcase


class Notes(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fixture.sqlite"
        run.fixture(self.db)
        self.screen = Showcase("model", note_db=self.db)
        self.original = self.count()

    def count(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute("SELECT count(*) FROM placements").fetchone()[0]

    def request(self, prior=""):
        self.screen.toggle_notes(True)
        def ask(question, turn):
            self.assertTrue(self.screen.may_propose(turn))
            self.assertEqual(self.screen.propose_note(turn, {"item": "耳机", "place": "蓝色箱子"})["status"],
                             "invalid")
            self.assertEqual(self.screen.propose_note(turn, dict(item="耳机", place="展台木盘"))["status"],
                             "pending_confirmation")
            return Mock(returncode=0, stdout=b"{}")
        self.screen.ask = ask
        self.screen.submit({"request_note": {"item": "耳机", "place": "展台木盘", "prior": prior}})
        self.screen.worker.join(3)
        self.assertEqual(self.screen.state()["stage"], "note_pending")
        self.assertEqual(self.count(), self.original)
        return self.screen.state()["note"]["pending"]

    def test_unavailable_modes_and_normal_questions_cannot_authorize_a_write(self):
        for mode in ("offline", "live"):
            blocked = Showcase(mode, self.db, note_db=self.db)
            with self.assertRaises(ValueError):
                blocked.toggle_notes(True)
        with self.assertRaises(ValueError):
            self.screen.submit({"request_note": {"item": "耳机", "place": "展台木盘"}})
        self.screen.toggle_notes(True)
        def ask(_question, turn):
            self.assertFalse(self.screen.may_propose(turn))
            self.assertEqual(self.screen.propose_note(turn, dict(item="耳机", place="展台木盘"))["status"],
                             "unavailable")
            return Mock(returncode=0, stdout=b"{}")
        self.screen.ask = ask
        for data in ({"question": "帮我记住耳机在展台木盘"}, {"checklist": ["帮我记住耳机在展台木盘"]}):
            self.screen.submit(data)
            self.screen.worker.join(3)
            self.assertIsNone(self.screen.state()["note"]["pending"])
        self.assertEqual(self.count(), self.original)

    def test_confirmation_is_idempotent_and_correction_keeps_old_evidence(self):
        request = {"items": ["耳机"]}
        self.screen.record(request, run.lookup(request, self.db, None))
        proposal = self.request("photo:42")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: self.screen.complete_note(proposal["token"], True), range(2)))
        first = self.screen.state()["note"]["receipt"].copy()
        self.screen.verify_note(proposal["token"])
        self.assertIn("独立查回", self.screen.state()["note"]["notice"])
        self.assertEqual(notes.append(self.db, proposal), {k: v for k, v in first.items() if k != "token"})
        for change in ({"item": "工牌"}, {"place": "另一只箱子"}, {"prior": {"cursor": "photo:41"}}):
            with self.assertRaisesRegex(ValueError, "不同"):
                notes.append(self.db, {**proposal, **change})
        self.assertEqual(self.count(), self.original + 1)
        records = run.reader.query(["耳机"], [], path=self.db)["results"][0]["records"]
        self.assertEqual(records[0]["source"], "spoken")
        self.assertEqual(records[0]["detail"], "展台木盘")
        self.assertEqual(records[1]["photo_id"], 42)
        self.assertTrue(records[1]["corrected"])
        self.assertIn("黄色杯子旁", records[1]["detail"])

    def test_punctuation_only_cannot_produce_an_unsearchable_note(self):
        for item, place in (("？！", "展台木盘"), ("耳机", "……")):
            with self.assertRaises(ValueError):
                notes.fields(item, place)

    def test_cancel_expiry_and_new_turn_invalidate_pending_notes(self):
        for action in ("cancel", "expire", "next", "off"):
            pending = self.request()
            if action == "cancel":
                self.screen.complete_note(pending["token"], False)
            elif action == "expire":
                self.screen.note_pending["expires"] = 0
                self.assertIsNone(self.screen.state()["note"]["pending"])
            elif action == "next":
                self.screen.begin("下一轮")
                self.screen.finish()
            else:
                self.screen.toggle_notes(False)
            with self.assertRaises(ValueError):
                self.screen.complete_note(pending["token"], True)
        self.assertEqual(self.count(), self.original)

    def test_failed_receipt_insert_rolls_back_the_placement(self):
        proposal = self.request()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON note_receipts "
                       "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END;")
        with self.assertRaises(sqlite3.Error):
            self.screen.complete_note(proposal["token"], True)
        self.assertEqual(self.count(), self.original)
        self.assertIsNone(self.screen.state()["note"]["receipt"])
