"""Place the existing app first without changing other launcher entries."""
from pathlib import Path
import re


def pin(path):
    sections = re.split(r"(?m)(?=^\[)", path.read_text())
    entry = next(s for s in sections if s.startswith("[photo_voice_demo]"))
    sections.remove(entry)
    sections.insert(next(i for i,s in enumerate(sections) if s.startswith("[basic]"))+1, entry.rstrip()+"\n\n")
    path.write_text("".join(sections))


if __name__ == "__main__":
    pin(Path("/maixapp/apps/app.info"))
