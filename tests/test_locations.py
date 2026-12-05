import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import memory_store
from voice_memory import placement


class Locations(unittest.TestCase):
    def test_across_sessions(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            def call(item, location=None):
                with closing(memory_store.connect(path)) as db:
                    return placement(db, dict(item=item, location=location, evidence="spoken"),
                                     location is not None)
            call("我的车钥匙", "玄关")
            call("车钥匙", "书房第二个抽屉")
            self.assertEqual(call("车钥匙")["last_known"][0]["location"], "书房第二个抽屉")
            call("家门钥匙", "背包")
            self.assertTrue(call("钥匙")["clarify"])
            self.assertFalse(call("耳机")["last_known"])
            with self.assertRaises(ValueError):
                call("耳机", "这里")
