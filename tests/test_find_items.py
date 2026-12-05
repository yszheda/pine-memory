import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"skills"/"pine-memory"))
import reader, find_items


def fixture(path):
    if path.exists():
        raise FileExistsError(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE captures(id INTEGER PRIMARY KEY,captured_at TEXT,description TEXT,tags TEXT,source TEXT,jpeg BLOB);
        CREATE TABLE placements(id INTEGER PRIMARY KEY,item TEXT,location TEXT,recorded_at TEXT,evidence TEXT);
        INSERT INTO captures VALUES
          (41,'2026-12-04T08:00:00+08:00','耳机在书桌上','','manual',X'FF00'),
          (42,'2026-12-04T08:00:00+08:00','耳机在黄杯旁','','manual',X'FF00');
        INSERT INTO placements VALUES
          (1,'工牌','玄关白柜','2026-12-04T07:50:00+08:00','spoken'),
          (2,'耳机','通勤包','2026-12-03T23:00:00Z','spoken');
        """)


class FindItems(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"demo.db"
        fixture(self.path)

    def test_many_previous_and_no_history(self):
        before = self.path.read_bytes()
        results = reader.query(["耳机","工牌","雨伞"],[],path=self.path)["results"]
        self.assertEqual([r["photo_id"] for r in results[0]["records"]],[42,41,None])
        self.assertEqual(results[1]["records"][0]["source"],"spoken")
        self.assertEqual(results[2]["status"],"not_found")
        self.assertNotIn("jpeg",json.dumps(results))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO captures VALUES(43,'2026-12-05','耳机','','manual',NULL)")
        new = self.path.read_bytes()
        self.assertNotEqual(before,new)
        older = reader.query(["耳机","工牌"],["photo:42","placement:1"],path=self.path)["results"]
        self.assertEqual(older[0]["records"][0]["photo_id"],41)
        self.assertEqual(older[1]["status"],"no_earlier")
        self.assertEqual(self.path.read_bytes(),new)

    def test_missing_and_offline(self):
        ask = dict(items=["耳机"],cursors=["photo:404"])
        self.assertEqual(reader.safe_query(ask,self.path)["results"][0]["status"],"anchor_missing")
        self.assertEqual(reader.safe_query(ask,self.path.parent/"missing")["status"],"unavailable")
        with patch.object(find_items.subprocess,"run",side_effect=OSError):
            self.assertEqual(find_items.remote(ask,"10.214.19.1")["status"],"offline")

    def test_literal_and_bounds(self):
        self.assertEqual(reader.query(["%"],[],path=self.path)["results"][0]["status"],"not_found")
        self.assertEqual(reader.safe_query(dict(items=[""],cursors=[]),self.path)["status"],"invalid_request")
        self.assertTrue(reader.query(["耳机"],[],1,self.path)["results"][0]["more"])

    def test_english_names_and_chinese_aliases_reach_the_same_records(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO placements VALUES(?,?,?,'2026-12-05','spoken')", [
                (3, "家门钥匙", "entry"), (4, "car keys", "pocket"),
                (5, "移动电源", "bag"), (6, "coffee mug", "desk"),
                (7, "keyboard", "office"), (8, "mugshot", "album"),
            ])
        def find(*items):
            return reader.query(items, [], path=self.path)["results"]
        keys, house, car, power, mug, badge = find(
            "my keys", "House Keys", "车钥匙", "POWER BANK", "水杯", "badge")
        self.assertEqual(keys["status"], "ambiguous")
        self.assertCountEqual(keys["choices"], ["家门钥匙", "car keys"])
        for result, index in zip((house, car, power, mug, badge), (3, 4, 5, 6, 1)):
            self.assertEqual([r["cursor"] for r in result["records"]], [f"placement:{index}"])
        self.assertEqual(find("充电宝", "mug"), [
            dict(power, item="充电宝"), dict(mug, item="mug")])
        recent, = find("Recent Photo Item")
        self.assertEqual(recent["status"], "not_found")
        self.assertEqual(recent["item"], "Recent Photo Item")

    def test_aliases_work_in_both_directions_with_case_and_spacing(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO placements VALUES(3,'ＡＩＲ　Ｐｏｄｓ','床头柜','2026-12-05','spoken')")
            db.execute("INSERT INTO placements VALUES(4,'工作 证','抽屉','2026-12-05','spoken')")
        items = ["Air   Pods", "耳 机", "工作证", "工 牌"]
        results = reader.query(items, [], 5, self.path)["results"]
        self.assertTrue(all(group["status"] == "ok" for group in results))
        cursors = [[row["cursor"] for row in group["records"]] for group in results]
        self.assertEqual(cursors[0], ["placement:3", "photo:42", "photo:41", "placement:2"])
        self.assertEqual(cursors[1], cursors[0])
        self.assertEqual(cursors[2], ["placement:4", "placement:1"])
        self.assertEqual(cursors[3], cursors[2])
        self.assertEqual(results[0]["records"][1]["evidence"], "photo_mention")

    def test_fields_and_names_do_not_create_false_matches(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE object_samples(id INTEGER PRIMARY KEY, capture_id INTEGER, name TEXT);
                INSERT INTO captures VALUES
                  (50,'2026-12-06','repairPods case','', 'manual',NULL),
                  (51,'2026-12-06','air',' pods','manual',NULL),
                  (52,'2026-12-06','','','teach',NULL),
                  (53,'2026-12-06','AirPodsCase','', 'manual',NULL),
                  (54,'2026-12-06','White','AirPods','manual',NULL),
                  (55,'2026-12-06','whiteboard','', 'manual',NULL),
                  (56,'2026-12-06','WHITE   BOARD','', 'manual',NULL);
                INSERT INTO object_samples VALUES(1,52,'air'),(2,52,'pods');
            """)
        results = reader.query(["AirPods", "White Air Pods", "white board"], [], 5, self.path)["results"]
        self.assertEqual([row["photo_id"] for row in results[0]["records"]], [54, 42, 41, None])
        self.assertEqual(results[1]["status"], "not_found")
        self.assertEqual([row["photo_id"] for row in results[2]["records"]], [56])

    def test_ambiguous_names_are_explicit_and_a_choice_keeps_old_cursors(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE object_samples(id INTEGER PRIMARY KEY, capture_id INTEGER, name TEXT);
                INSERT INTO captures VALUES
                  (50,'2026-12-08','说黑色耳机没在原处','', 'manual',NULL),
                  (51,'2026-12-07','学习样本','', 'teach',NULL),
                  (52,'2026-12-08','照片文字提到蓝色耳机','', 'manual',NULL);
                INSERT INTO object_samples VALUES(1,51,'白色 Air Pods');
                INSERT INTO placements VALUES
                  (3,'黑 色耳机','通勤包内袋','2026-12-05','spoken'),
                  (4,'黑色 AIRPODS','卧室','2026-12-04','spoken');
            """)
        latest = reader.query(["AIRPODS", "工作证"], [], 1, self.path)["results"]
        ambiguous = latest[0]
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertEqual(ambiguous["choices"], ["白色 Air Pods", "黑 色耳机"])
        self.assertEqual(ambiguous["records"], [])
        self.assertFalse(ambiguous["more"])
        self.assertFalse(ambiguous["more_choices"])
        self.assertEqual(latest[1]["records"][0]["cursor"], "placement:1")
        white, black = reader.query(ambiguous["choices"], [], 1, self.path)["results"]
        self.assertEqual(white["records"][0]["evidence"], "photo_mention")
        self.assertEqual(black["records"][0]["cursor"], "photo:50")
        self.assertTrue(black["more"])
        earlier = reader.query(["黑色耳机"], ["photo:50"], 1, self.path)["results"][0]
        self.assertEqual(earlier["records"][0]["cursor"], "placement:3")
        earlier = reader.query(["黑 色 A I R P O D S"], ["placement:3"], 1, self.path)["results"][0]
        self.assertEqual(earlier["records"][0]["cursor"], "placement:4")

    def test_only_photo_mentions_do_not_claim_explicit_choices(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO captures VALUES(50,'2026-12-05','黑色耳机和白色耳机','','manual',NULL)")
        result = reader.query(["耳机"], [], 1, self.path)["results"][0]
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["records"][0]["evidence"], "photo_mention")
        self.assertNotIn("choices", result)

    def test_choices_are_bounded_and_keep_umbrella_subtypes(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO placements VALUES(?,?,'记录位置',?,'spoken')", [
                (3, "折叠伞", "2026-12-03"), (4, "长柄伞", "2026-12-04"),
                (5, "蓝雨伞", "2026-12-05"), (6, "红雨伞", "2026-12-06"),
                (7, "白雨伞", "2026-12-07"), (8, "绿雨伞", "2026-12-08"),
                (9, "雨伞", "2026-12-09"),
            ])
        result = reader.query(["伞"], [], 1, self.path)["results"][0]
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["choices"], ["绿雨伞", "白雨伞", "红雨伞", "蓝雨伞", "长柄伞"])
        self.assertTrue(result["more_choices"])
        specific = reader.query(["折叠雨伞"], [], 1, self.path)["results"][0]
        self.assertEqual(specific["records"][0]["cursor"], "placement:3")

    def test_partial_custom_name_and_legacy_schema(self):
        path = self.path.parent/"legacy.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE captures(id INTEGER PRIMARY KEY, captured_at TEXT, description TEXT, jpeg BLOB);
                CREATE TABLE placements(id INTEGER PRIMARY KEY, item TEXT, location TEXT, recorded_at TEXT, evidence TEXT);
                INSERT INTO captures VALUES(17,'2026-12-06','在收拾蓝色马克杯',NULL);
                INSERT INTO placements VALUES
                  (1,'蓝色马克杯','桌上','2026-12-05','confirmed_view'),
                  (2,'红色马克杯','橱柜','2026-12-04','spoken');
            """)
        result = reader.query(["马克杯"], [], 1, path)["results"][0]
        self.assertEqual(result["choices"], ["蓝色马克杯", "红色马克杯"])
        latest = reader.query([result["choices"][0]], [], 1, path, diverse=True)["results"][0]
        self.assertEqual(latest["records"][0]["cursor"], "photo:17")
        self.assertEqual(latest["records"][0]["source"], "photo")
        earlier = reader.query(["蓝色马克杯"], ["photo:17"], 2, path)["results"][0]
        self.assertEqual([row["cursor"] for row in earlier["records"]], ["placement:1"])
        self.assertEqual(earlier["records"][0]["source"], "confirmed_view")

    def test_generic_record_does_not_override_distinct_custom_names(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                INSERT INTO placements VALUES
                  (8,'家门钥匙','玄关','2026-12-07','spoken'),
                  (9,'车钥匙','口袋','2026-12-06','spoken'),
                  (10,'钥匙','桌上','2026-12-08','spoken');
            """)
        result = reader.query(["钥匙"], [], 3, self.path)["results"][0]
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["choices"], ["家门钥匙", "车钥匙"])
        self.assertTrue(result["generic_record_present"])
        self.assertEqual(result["records"], [])
        for choice, cursor in zip(result["choices"], ["placement:8", "placement:9"]):
            exact = reader.query([choice], [], 3, self.path)["results"][0]
            self.assertEqual(exact["status"], "ok")
            self.assertEqual([row["cursor"] for row in exact["records"]], [cursor])


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--fixture":
        fixture(Path(sys.argv[2]))
    else:
        unittest.main()
