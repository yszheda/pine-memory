"""Opt-in board probe. Only sends synthetic crops and full scenes to the vision model."""
import argparse
from contextlib import closing
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "photo_voice_demo"))
sys.path.insert(0, str(ROOT / "skills/pine-memory"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    parser.parse_args()
    from maix import image
    import memory_store, view_memory, view_ui, reader
    from observation import jpeg_bytes
    scene = image.load(str(ROOT / "integrations/openclaw/screen/scene.png"))
    w, h = scene.width()//2, scene.height()
    frame = scene.crop(w, (h-w*3//4)//2, w, w*3//4).resize(640,480)
    original = jpeg_bytes(frame)
    proposals = []
    for x, y in [(155,290),(418,194),(439,338)]:
        marked = view_ui.marked_copy(frame,x,y,image.Color.from_rgb(93,233,183))
        assert jpeg_bytes(frame) == original
        proposal = view_memory.propose(jpeg_bytes(view_ui.focus(frame,x,y)),original,x,y,640,480,view_memory.hints())
        print("Synthetic target",x,y,proposal,flush=True)
        proposals.append(proposal)
    assert "耳" in proposals[0]["item"] and all("杯" in p["item"] for p in proposals[1:]), "Check target grounding"
    assert all(p["place"] for p in proposals), "Missing landmark"
    assert "杯" in proposals[0]["place"] and "耳" in proposals[2]["place"], "Missing cross-reference"
    blank = image.Image(640,480)
    blank.draw_rect(0,0,640,480,image.Color.from_rgb(65,65,65),-1)
    uncertain = view_memory.propose(jpeg_bytes(view_ui.focus(blank,320,240)),jpeg_bytes(blank),
                                    320,240,640,480,view_memory.hints())
    print("Blank", uncertain, flush=True)
    assert not all(uncertain.values()), "Blank frame should not produce a complete memory"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"sample.db"
        with closing(memory_store.connect(path)) as db:
            number = view_memory.save(db,"2026-12-04T10:00:00+08:00",original,155,290,**proposals[0])
            assert db.execute("SELECT jpeg FROM captures WHERE id=?",(number,)).fetchone()[0] == original
        hit = reader.query([reader.RECENT_VIEW],[],path=path)["results"][0]["records"][0]
        assert hit["photo_id"] == number and hit["evidence"] == "confirmed_view"
        print("Synthetic confirmation and recall passed")


if __name__ == "__main__":
    main()
