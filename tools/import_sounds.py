"""Bring the sounds people like from the sound picker (github.com/patrick-hanley/sound-picker) into the toys.

The picker's library.json is the list: "keep" means Patrick, or two players of the public game, liked that recording.
 - every kept recording is added, at the length it was kept at: owl.wav, owl2.wav, owl3.wav take turns in stories
 - a recording marked bad is replaced by a kept one; it stays only while nothing better has been kept
 - a noise the stories have no words for yet (brain/story.py CUES) is added and named at the end

Usage: .venv/bin/python tools/import_sounds.py [path to the sound-picker folder]
Running it twice changes nothing the second time.
"""
from __future__ import annotations

import json
import re
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from brain.story import CUES  # noqa: E402

ALIAS = {"bridge_creak2": "bridge_creak"}       # the picker lists two kinds of creak, the toys have one


def plan(index: dict, library: dict) -> tuple[dict, list[str], list[str]]:
    """({sound name: kept recording id}, names to remove, bad ones nothing can replace yet)."""
    kept: dict[str, list[str]] = {}
    for id, r in library.items():
        if r["verdict"] == "keep":
            kept.setdefault(ALIAS.get(r["name"], r["name"]), []).append(id)
    put, remove, stuck = {}, [], []
    for root in sorted({re.sub(r"\d+$", "", n) for n in index} | set(kept)):
        have = sorted((n for n in index if re.fullmatch(root + r"\d*", n)), key=lambda n: (len(n), n))
        new = [id for id in kept.get(root, []) if id not in {index[n]["freesound_id"] for n in have}]
        for n in have:
            id = index[n]["freesound_id"]
            verdict = library.get(id, {}).get("verdict")
            if verdict == "keep":
                put[n] = id
            elif verdict == "bad" and new:
                put[n] = new.pop(0)
            elif verdict == "bad" and kept.get(root) and n != root:
                remove.append(n)
            elif verdict == "bad":
                stuck.append(n)
        number = 1
        for id in new:
            while (name := root + (str(number) if number > 1 else "")) in index or name in put:
                number += 1
            put[name] = id
    return put, remove, stuck


def main():
    picker = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "sound-picker")
    out = ROOT / "offline" / "sfx"
    library = json.loads((picker / "library.json").read_text())
    index = json.loads((out / "index.json").read_text())
    put, remove, stuck = plan(index, library)
    for name, id in put.items():
        r, old = library[id], index.get(name, {})
        wav = (picker / "library" / f"{r['name']}-{id}.wav").read_bytes()
        was = old.get("freesound_id")
        if was != id or (out / f"{name}.wav").read_bytes() != wav:
            print(f"{name:16} {'new' if not was else 'longer or shorter' if was == id else 'replaces ' + was}: '{r['title']}' by {r['author']}, {r['seconds']:.1f} s")
        (out / f"{name}.wav").write_bytes(wav)
        root = index.get(re.sub(r"\d+$", "", name), {})
        with wave.open(str(out / f"{name}.wav")) as w:
            seconds = round(w.getnframes() / w.getframerate(), 2)
        index[name] = {"desc": old.get("desc") or r["desc"], "toy": old.get("toy", root.get("toy")), "seconds": seconds, "query": r["query"], "freesound_id": id,
                       "title": r["title"], "author": r["author"], "license": r["license"], "url": r["url"], "set": old.get("set") or root.get("set", "story")}
    for name in remove:
        print(f"{name:16} removed (marked bad)")
        index.pop(name)
        (out / f"{name}.wav").unlink()
    (out / "index.json").write_text(json.dumps(index, indent=2))
    print(f"{len(index)} recordings of {len({re.sub(r'[0-9]+$', '', n) for n in index})} sounds, {sum(v['seconds'] for v in index.values()):.0f} s")
    if stuck:
        print("Marked bad, nothing kept to replace them: " + ", ".join(stuck))
    silent = sorted({re.sub(r"\d+$", "", n) for n in index} - set(CUES) - {"penguin", "snore_cat", "snore_dog"})
    if silent:
        print("No story words yet in brain/story.py CUES: " + ", ".join(silent))


if __name__ == "__main__":
    main()
