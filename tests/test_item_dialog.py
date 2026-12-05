import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_find_items import fixture

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"photo_voice_demo"))
import item_dialog as tool


class ItemDialog(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"demo.db"
        fixture(path)
        self.enterContext(patch.object(tool.memory_store,"DATABASE",path))
        self.answer = Mock()
        self.enterContext(patch.dict(sys.modules,{"pico_bridge":SimpleNamespace(answer=self.answer)}))
        self.args = dict(items=["耳机","工牌","雨伞"],question="我要出门了，这三件东西在哪？")

    def test_private_and_fallback(self):
        self.assertEqual(tool.find(self.args)["backend"],"local")
        self.answer.assert_not_called()
        self.answer.return_value = dict(status="timeout",backend="none")
        result=tool.find(dict(self.args,delegate_confirmed=True))
        self.assertEqual((result["backend"],result["delegation"]),("local","timeout"))
        self.assertEqual(result["results"][2]["status"],"not_found")

    def test_previous(self):
        self.answer.return_value = dict(status="ok",backend="picoclaw",answer="耳机在书桌上")
        result=tool.find(dict(items=["耳机"],before=["photo:42"],question="耳机上一次呢？",delegate_confirmed=True))
        self.assertEqual(result["backend"],"picoclaw")
        self.assertEqual(result["results"][0]["records"][0]["photo_id"],41)

    def test_conflict_and_actual_anchor(self):
        self.answer.side_effect=lambda q,d:dict(status="ok",backend="picoclaw",answer="有两条线索",
            selected=[g.get("records",[]) for g in d["results"]])
        result=tool.find(dict(self.args,delegate_confirmed=True))
        group=result["results"][0]
        self.assertEqual(group["cited"],["photo:42","placement:2"])
        earlier=tool.find(dict(items=["耳机"],question="上一次呢",before=group["cited"][:1]))
        self.assertEqual(earlier["results"][0]["records"][0]["cursor"],"photo:41")

    def test_six_large_results(self):
        import json
        groups=[dict(item=str(i),records=[dict(cursor=f"photo:{n}",detail='"'*180,name="中文"*32,
            time="2026-12-04",source="manual",photo_id=n,kind="photo") for n in (41,42)]) for i in range(6)]
        with patch.object(tool.reader,"safe_query",return_value=dict(status="ok",results=groups)):
            result=tool.find(dict(items=[str(i) for i in range(6)],question="都在哪里"))
        self.assertLess(len(json.dumps(result,ensure_ascii=False)),9000)
        self.assertEqual(result["results"][-1]["records"][-1]["cursor"],"photo:42")
