import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import notes
import run
from remote_notes import RemoteNotes
from showcase import Showcase


class RemoteNotesTest(unittest.TestCase):
    def test_an_unavailable_rehearsal_cannot_fall_back_to_the_production_lookup(self):
        target = Mock()
        target.lookup.return_value = {"status": "offline"}
        with patch.object(run.find_items, "remote") as production:
            result = run.lookup({"items": ["演练夹子"]}, None, "board", target)
            self.assertEqual(result["status"], "offline")
            production.assert_not_called()

    def test_rehearsal_binds_operations_to_its_owned_path(self):
        folder = "/maixapp/tmp/pine-mac-note-test/captures.sqlite3"
        with patch("remote_notes.subprocess.run") as ssh:
            ssh.side_effect = [Mock(stdout=json.dumps({"path": folder}).encode()),
                               Mock(stdout=b'{"status":"ok","results":[]}')]
            target = RemoteNotes("192.0.2.8", rehearsal=True)
            target.lookup({"items": ["演练夹子"]})
        call = ssh.call_args
        self.assertEqual(call.args[0][-1], "python3 -")
        self.assertIn(folder.encode(), call.kwargs["input"])
        self.assertIn(target.proof.encode(), call.kwargs["input"])
        self.assertIn(b"scratch_db(target, proof) if proof is not None", call.kwargs["input"])

    def test_lost_ack_can_be_checked_with_the_same_token_without_rewriting(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.sqlite3"
            run.fixture(db)
            store = notes.SampleNotes(db)
            real_append = store.append

            def drop_ack(proposal):
                real_append(proposal)
                raise ConnectionError("lost transport after commit")

            store.append = Mock(side_effect=drop_ack)
            screen = Showcase("live", note_store=store)
            with self.assertRaises(ValueError):
                screen.submit({"request_note": {"item": "合成钥匙", "place": "展台木盘"}})
            screen.toggle_notes(True)

            def model(_question, turn):
                screen.propose_note(turn, {"item": "合成钥匙", "place": "展台木盘"})
                return Mock(returncode=0, stdout=b"{}")

            screen.ask = model
            screen.submit({"request_note": {"item": "合成钥匙", "place": "展台木盘"}})
            screen.worker.join(3)
            token = screen.state()["note"]["pending"]["token"]
            screen.complete_note(token, True)
            self.assertIsNone(screen.state()["note"]["receipt"])
            self.assertTrue(screen.state()["note"]["attempted"])
            screen.verify_note(token)
            self.assertEqual(screen.state()["note"]["receipt"]["place"], "展台木盘")
            store.append.assert_called_once()

    def test_device_writes_use_current_clock_without_incrementing_same_second(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "clock.sqlite3"
            run.fixture(db)
            now = datetime(2027, 1, 1, tzinfo=timezone.utc)
            with patch.object(notes, "datetime", wraps=datetime) as clock:
                clock.now.return_value = now
                for token in ("one", "two"):
                    notes.append(db, {"token": token, "item": "耳机", "place": "试验木盘"}, sample_timeline=False)
                with sqlite3.connect(db) as connection:
                    times = [datetime.fromisoformat(row[0]) for row in connection.execute(
                        "SELECT recorded_at FROM placements WHERE item='耳机' AND location='试验木盘'")]
                    connection.execute("INSERT INTO placements VALUES(99,'2099-01-01T00:00:00Z','工牌','抽屉','spoken')")
                self.assertEqual(times, [now, now])
                with self.assertRaises(notes.DeviceClockError):
                    notes.append(db, {"token": "three", "item": "耳机", "place": "试验木盘"}, sample_timeline=False)
                self.assertIsNone(notes.read_receipt(db, "three"))

    def test_uncertain_attempt_remains_visible_after_stopping_disabling_or_changing_turns(self):
        def test(action):
            store = Mock(label="相机设备记忆库", correction=False)
            store.append.side_effect = ConnectionError()
            screen = Showcase("live", note_store=store)
            screen.toggle_notes(True)
            screen.begin("申请")
            screen.note_intent = dict(item="夹子", place="木盘", prior=None, expires=10**12)
            screen.propose_note(screen.turn, {"item": "夹子", "place": "木盘"})
            screen.finish()
            token = screen.state()["note"]["pending"]["token"]
            screen.complete_note(token, True)
            if action == "stop":
                screen.complete_note(token, False)
                self.assertNotIn("没有写入", screen.state()["note"]["notice"])
            elif action == "disable":
                screen.toggle_notes(False)
            else:
                screen.begin("另一轮")
            self.assertIn("尚未核实", screen.state()["note"]["warning"])
            self.assertIsNone(screen.state()["note"]["pending"])
        for action in ("stop", "disable", "rotate"):
            with self.subTest(action=action):
                test(action)
