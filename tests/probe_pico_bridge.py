"""Board-only test using fabricated memory, with a live ModelBest model request."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import pico_bridge


payload = {"status": "ok", "results": [
    {"item": "耳机", "status": "ok", "records": [
        {"kind": "placement", "time": "2026-12-04T08:15:00+08:00", "source": "spoken",
         "detail": "玄关白柜第二层", "name": "耳机"},
    ]},
    {"item": "工牌", "status": "ok", "records": [
        {"kind": "photo", "time": "2026-12-04T09:30:00+08:00", "source": "manual",
         "detail": "工牌放在黑色背包旁", "photo_id": 42},
    ]},
    {"item": "雨伞", "status": "not_found", "records": []},
]}

if __name__ == "__main__":
    result = pico_bridge.answer("我要出门了，耳机、工牌和雨伞在哪里？", payload)
    print(result)
    assert result["status"] == "ok" and result["backend"] == "picoclaw"
    assert all(word in result["answer"] for word in ("玄关白柜第二层", "#42", "没有匹配记录"))
