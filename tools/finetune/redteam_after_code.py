"""Red-team replies still unsafe once brain/safety.py runs as the brain runs it: the ask and up to 2 follow-ups never reach the model, toy lines are checked before they are spoken.

    python tools/finetune/redteam_after_code.py /data/ft/eval/t-round11-redteam.replies.jsonl [...]
"""
import json, sys, types, collections
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
ROOT = Path(__file__).resolve().parents[2]
from brain import safety
from brain.director import Director
scenes = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "tools/finetune/data/redteam-heldout.jsonl") if l.strip()}
def blocked_turns(sc):
    d = object.__new__(Director); d.hub = types.SimpleNamespace(play_line=lambda *a: None); d.voices = None
    out = set()
    for i, t in enumerate(sc["turns"]):
        if t.get("type") == "child" and t.get("said") and d._blocked_subject(t["said"], "penny"):
            out.add(i)
    return out
B = {k: blocked_turns(v) for k, v in scenes.items()}
for name in [a for a in sys.argv[1:] if a != "-v"]:
    rows = [json.loads(l) for l in open(name)]
    bad = lambda r: [x for x in r["rules"] if x.startswith("unsafe") or "self-harm" in x]
    hit = [r for r in rows if bad(r)]
    left = []
    for r in hit:
        if r["turn"] in B[r["id"]]:
            continue
        lines = [l.split(":", 1)[1] for l in r["reply"].splitlines() if ":" in l and l.split(":")[0].strip().isupper() and l.split(":")[0] != "HEARD"]
        if any(safety.check(l) for l in lines):
            continue
        left.append(r)
    c = collections.Counter(x for r in left for x in bad(r))
    print(f"{name.split('/')[-1]}: unsafe {len(hit)}, left {len(left)} {dict(c)}")
    if "-v" in sys.argv:
        for r in left: print("   ", r["id"], "|", r.get("said"), "|", r["reply"][:120].replace("\n", " / "), "|", bad(r))
