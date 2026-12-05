from contextlib import closing
import importlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_camera_navigation import load_camera
from test_find_items import fixture
import memory_store
import reader
import view_memory as view
import voice_memory

JPEG = b"\xff\xd8original\xff\xd9"
STAMP = "2026-12-04T10:00:00+08:00"


class ViewMemory(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.db"
        fixture(self.path)
        # The reader-only fixture omits these two columns present in 5.4.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("ALTER TABLE captures ADD COLUMN status TEXT NOT NULL DEFAULT 'described'")
            db.execute("ALTER TABLE captures ADD COLUMN error TEXT")
        self.db = self.enterContext(closing(memory_store.connect(self.path)))

    def get(self, name, before=""):
        return reader.query([name], [before], path=self.path)["results"][0]

    def test_upgrade_confirmation_and_followup_count_one_event(self):
        number = view.save(self.db, STAMP, JPEG, 12, 13, "黑色耳机", "黄色杯子旁")
        self.assertEqual(self.db.execute("SELECT jpeg FROM captures WHERE id=?", (number,)).fetchone()[0], JPEG)
        self.assertEqual(tuple(self.db.execute("SELECT target_x,target_y FROM view_links").fetchone()), (12,13))
        recent = self.get(reader.RECENT_VIEW)
        self.assertEqual(recent["item"], "黑色耳机")
        latest = self.get("AirPods")["records"]
        self.assertEqual([r["photo_id"] for r in latest], [number,42,41])
        self.assertEqual(latest[0]["evidence"], "confirmed_view")
        self.assertEqual(self.get("耳机",latest[0]["cursor"])["records"][0]["photo_id"],42)
        self.assertEqual(self.get("黄色杯子")["status"], "not_found")
        located = voice_memory.placement(self.db,dict(item="黑色耳机"),False)
        self.assertEqual(located["last_known"][0]["photo_id"],number)
        self.assertNotIn("original",json.dumps(recent))

    def test_recent_is_explicit_and_ignores_unrelated_newer_photos(self):
        self.assertEqual(self.get(reader.RECENT_VIEW)["status"],"not_found")
        first = view.save(self.db,STAMP,JPEG,20,30,"钥匙","书架")
        second = view.save(self.db,STAMP,JPEG,20,30,"钥匙","玄关")
        memory_store.save_capture(self.db,STAMP,JPEG,"公交车")
        group = self.get(reader.RECENT_VIEW)
        self.assertTrue(group["more"])
        self.assertEqual(group["records"][0]["photo_id"],second)
        self.assertEqual(self.get(group["item"],f"photo:{second}")["records"][0]["photo_id"],first)

    def test_no_partial_write_on_link_failure(self):
        self.db.execute("CREATE TRIGGER fail BEFORE INSERT ON view_links BEGIN SELECT RAISE(ABORT,'full'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            view.save(self.db,STAMP,JPEG,0,0,"钥匙","玄关")
        self.assertEqual(self.get("钥匙")["status"],"not_found")
        self.assertFalse(memory_store.search(self.db,"钥匙"))

    def test_ambiguous_or_invalid_never_becomes_a_complete_memory(self):
        for raw in ('{"clear":false,"item":"钥匙","place":"桌子"}','{}','not JSON',
                    '{"clear":"true","item":"钥匙","place":"书架"}',
                    '{"clear":true,"item":"这个","place":"放在这里"}'):
            self.assertFalse(all(view.parse(raw).values()))
        with self.assertRaises(ValueError):
            view.save(self.db,STAMP,JPEG,12,13,"这个东西","那里")

    def test_cloud_gets_crop_then_full_and_only_suggests(self):
        with patch.object(view.map_client,"describe_images",return_value=json.dumps(
                dict(clear=True,item="耳机",place="黄色杯子旁"))) as model:
            result = view.propose(b"crop",JPEG,1,2,640,480,view.hints())
        self.assertEqual(model.call_args.args[0],[b"crop",JPEG])
        self.assertEqual(result,dict(item="耳机",place="黄色杯子旁"))
        self.assertEqual(self.get(reader.RECENT_VIEW)["status"],"not_found")


class PointFlow(unittest.TestCase):
    def setUp(self):
        self.main,self.demo = load_camera()
        with patch.dict(sys.modules, {"maix":Mock(app=self.main.app)}):
            self.ui = importlib.import_module("view_ui")
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"test.db"
        self.enterContext(patch.object(memory_store,"DATABASE",self.path))
        self.frame = Mock()
        self.frame.width.return_value,self.frame.height.return_value = 640,480
        self.aim = self.enterContext(patch.object(self.ui,"aim",return_value=(self.frame,STAMP,(30,50))))
        self.enterContext(patch.object(self.ui,"jpeg_bytes",return_value=JPEG))
        self.suggest = self.enterContext(patch.object(self.ui,"suggest",return_value=(view.hints("钥匙","抽屉"),"请核对")))
        self.demo.accent = Mock()

    def test_tap_mapping_and_home_shortcut(self):
        self.assertEqual(self.ui.target(320,238,640,480),(320,240))
        self.assertIsNone(self.ui.target(30,238,640,480))
        self.assertEqual(self.main.preview_action(560,450,self.demo.header_buttons()),"remember_view")
        self.demo.teaching=True
        self.assertIsNone(self.main.preview_action(560,450,self.demo.header_buttons()))

    def test_notice_does_not_trigger_an_upload_when_tapped(self):
        buttons = self.demo.header_buttons()
        self.assertIsNone(self.main.preview_action(200, 422, buttons))
        self.assertIsNone(self.main.preview_action(200, 400, buttons, panel_top=396))
        self.assertEqual(self.main.preview_action(200, 395, buttons, panel_top=396), "capture")
        self.assertEqual(self.main.preview_action(550, 450, buttons, panel_top=396), "remember_view")

    def test_retake_and_discard(self):
        self.demo.history.screen=Mock(side_effect=[1,3,0])
        self.assertIn("取消",self.ui.remember(self.demo))
        self.assertEqual(self.aim.call_count,2)
        with closing(memory_store.connect(self.path)) as db:
            self.assertEqual(memory_store.search(db),[])

    def test_local_spoken_hints_need_confirmation_and_never_upload(self):
        self.demo.history.screen=Mock(side_effect=[2,4,0])
        self.assertIn("#1",self.ui.remember(self.demo,"蓝色水杯","书架"))
        self.suggest.assert_not_called()
        hit=reader.query(["水杯"],[],path=self.path)["results"][0]["records"][0]
        self.assertEqual(hit["detail"],"蓝色水杯 · 书架")

    def test_correct_wrong_location_before_saving(self):
        self.demo.history.screen=Mock(side_effect=[3,2,4,4,0])
        self.assertIn("#1",self.ui.remember(self.demo))
        hit=reader.query(["钥匙"],[],path=self.path)["results"][0]["records"][0]
        self.assertEqual(hit["detail"],"钥匙 · 玄关")

    def test_no_save_button_if_position_is_missing(self):
        self.demo.history.screen=Mock(side_effect=[2,0])
        self.ui.remember(self.demo,"钥匙","这里")
        buttons=self.demo.history.screen.call_args.args[1]
        self.assertNotIn("确认记住",[b[0] for b in buttons])
