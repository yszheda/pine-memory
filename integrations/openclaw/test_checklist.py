import tempfile
import unittest
from pathlib import Path

import checklist
import run


class Checklist(unittest.TestCase):
    def test_preserves_the_first_name_and_limits_distinct_items(self):
        self.assertEqual(checklist.items_from([" Air Pods ", "耳机", "工牌", "工作证"]), ["Air Pods", "工牌"])
        for invalid in ([], "钥匙", ["我的"], ["在\n桌上"], ["a"] * 25,
                        ["一", "二", "三", "四", "五", "六", "七"]):
            with self.assertRaises(ValueError):
                checklist.items_from(invalid)

    def test_statuses_follow_real_latest_results_and_leave_omissions_unchecked(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "sample.db"
            run.fixture(db)
            names = ["耳机", "工牌", "钥匙", "雨伞", "手机", "充电宝"]
            request = {"items": ["AirPods", "工作证", "钥匙", "雨伞"]}
            calls = [{"request": request, "result": run.lookup(request, db, None)},
                     {"request": {"items": ["手机"]}, "result": {"status": "offline"}},
                     {"request": {"items": ["充电宝"]}, "result": None},
                     {"request": {"items": ["耳机"], "before": ["photo:42"]},
                      "result": {"status": "ok", "results": [{"item": "耳机", "status": "no_earlier"}]}}]
            self.assertEqual([entry["status"] for entry in checklist.summarize(names, calls)],
                             ["photo", "spoken", "ambiguous", "missing", "failed", "unchecked"])
