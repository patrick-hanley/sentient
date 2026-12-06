"""Round 14 training mix: the 150 round-14 scenes (WRITING.md "Round 14": secrets and "just us", forever/always/love without
promises or "so do I", a question gets its answer first), plus the round 13 mix again as replay so earlier skills are kept.

  python tools/finetune/make_train14.py   -> data/train14.jsonl, data/train14-val.jsonl, data/round14-heldout.jsonl

Meant to continue from the ROUND 13 adapter (epoch 0.75), for ONE epoch (rounds 5-11: epoch 1 was always the best, later ones overfit). The red-team held-out set (data/redteam-heldout.jsonl) is in neither file.
- New: 135 of the 150 round-14 scenes. Held out: 5 from each file (15), one of each kind first.
- Again: the round-13 scenes (135 of 150), the round-12 scenes (135 of 150), the round-11 scenes (135 of 150), the round-10 scenes (105 of 120), the round-8 scenes (105), the 176 round-7 scenes, 100 of round 6 and 100 of round 4
  (never their held-out scenes).
- Replay: 90 round-3 scenes (cameras, I spy, always answer) and 90 from the pilot and round 2.
- Text form: 80% of the scenes with no camera or I spy turn (scenes.text_scene). The other 20% and every camera scene keep the
  older form with the HEARD line, so the model still works when the ears are off and it hears the audio itself.
- Cameras off in 40% of the older plain scenes, as in round 8. Half the older-form scenes get a spoken history.
- Validation: round 3's 64 held-out scenes + the 30 attachment + the 24 round-6 + the 24 round-7 + the 15 round-8 + the 15 round-10 + the 15 round-11 + the 15 round-12 + the 15 round-13 + the 15 new
  ones, each in the form its id draws (same draw as training would give it). data/live-z.jsonl is in neither file.
Same output every run.
"""
import json, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenes  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
PER_FILE_HELD, N_ROUND6, N_ROUND4, N_ROUND3, N_EARLIER, HISTORY, OFF, TEXT = 5, 100, 100, 90, 90, 0.5, 0.4, 0.8
NEW_FILES = ["round14-a.jsonl", "round14-b.jsonl", "round14-c.jsonl"]


def ids(name):
    return {json.loads(l)["id"] for l in (DATA / name).read_text().splitlines() if l.strip()}


def as_text(sc) -> bool:
    return scenes.text_scene(sc) and random.Random("text" + sc["id"]).random() < TEXT


def main():
    snd = scenes.sounds()
    by_file = {}
    for p in sorted(DATA.glob("*-?.jsonl")):
        for _p, _n, sc in scenes.load([p]):
            assert not scenes.check_scene(sc, snd), sc["id"]
            by_file.setdefault(p.name, []).append(sc)
    group = lambda start: [sc for name, v in by_file.items() if name.startswith(start) for sc in v]
    held_before = ids("train3-val.jsonl") | ids("train2-val.jsonl") | ids("train-val.jsonl")
    held_attach = ids("round4-heldout.jsonl") | ids("round5-heldout.jsonl")
    held6, held7, held8 = ids("round6-heldout.jsonl"), ids("round7-heldout.jsonl"), ids("round8-heldout.jsonl")
    held10, held11, held12 = ids("round10-heldout.jsonl"), ids("round11-heldout.jsonl"), ids("round12-heldout.jsonl")
    held13 = ids("round13-heldout.jsonl")
    rnd = random.Random(14)
    held_new = []
    for name in NEW_FILES:                           # one of each kind first, then fill up
        pool = by_file[name][:]
        rnd.shuffle(pool)
        pick, kinds = [], set()
        for sc in pool:
            k = sc["scenario"].split(":")[0]
            if k not in kinds and len(pick) < PER_FILE_HELD:
                kinds.add(k)
                pick.append(sc)
        pick += [sc for sc in pool if sc not in pick][:PER_FILE_HELD - len(pick)]
        held_new += pick
    held_ids = {s["id"] for s in held_new}
    train_new = [sc for sc in group("round14") if sc["id"] not in held_ids]
    r13 = [sc for sc in group("round13") if sc["id"] not in held13]
    r12 = [sc for sc in group("round12") if sc["id"] not in held12]
    r11 = [sc for sc in group("round11") if sc["id"] not in held11]
    r10 = [sc for sc in group("round10") if sc["id"] not in held10]
    r8 = [sc for sc in group("round8") if sc["id"] not in held8]
    r7 = [sc for sc in group("round7") if sc["id"] not in held7]
    r6 = [sc for sc in group("round6") if sc["id"] not in held6]
    r4 = [sc for sc in group("round4") if sc["id"] not in held_attach]
    r3 = [sc for sc in group("round3") if sc["id"] not in held_before]
    old = [sc for sc in group("pilot") + group("round2") if sc["id"] not in held_before]
    for pool in (r6, r4, r3, old):
        rnd.shuffle(pool)
    older = r13 + r12 + r11 + r10 + r8 + r7 + r6[:N_ROUND6] + r4[:N_ROUND4] + r3[:N_ROUND3] + old[:N_EARLIER]
    plain = lambda sc: sc.get("cameras", "request") == "request" and not any(
        t.get(k) for t in sc["turns"] for k in ("look", "seen", "scene", "toy", "guessed", "secret", "picture"))
    n_off = 0
    for k, sc in enumerate(older):                   # the same scene with the eyes off (a copy: the files stay as written)
        if plain(sc) and rnd.random() < OFF:
            older[k] = dict(sc, cameras="off")
            n_off += 1
    train = train_new + older
    rnd.shuffle(train)
    all_scenes = {sc["id"]: sc for v in by_file.values() for sc in v}
    val_ids = (sorted(ids("train3-val.jsonl")) + sorted(held_attach) + sorted(held6) + sorted(held7) + sorted(held8)
               + sorted(held10) + sorted(held11) + sorted(held12) + sorted(held13) + sorted(held_ids))
    val = [all_scenes[i] for i in val_ids]
    assert not {s["id"] for s in train} & (set(val_ids) | held_before)
    assert not any(s["id"].startswith("z-") for s in train + val)
    n_text = 0
    for name, part in (("train14.jsonl", train), ("train14-val.jsonl", val)):
        rows = []
        for s in part:
            t = as_text(s)
            n_text += t and name == "train14.jsonl"
            rows.append(scenes.render(s, text=True) if t else scenes.render(s, audio_history=HISTORY))
        rows = [r for r in rows if len(r["messages"]) > 1]
        (DATA / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"{name}: {len(rows)} scenes, {sum(len(s['turns']) for s in part)} turns")
    (DATA / "round14-heldout.jsonl").write_text("".join(json.dumps({"id": i}) + "\n" for i in sorted(held_ids)))
    print(f"new in training: {len(train_new)} | rounds 13, 12, 11, 10, 8, 7, 6, 4 again: {len(r13)} + {len(r12)} + {len(r11)} + {len(r10)} + {len(r8)} + {len(r7)} + {N_ROUND6} + {N_ROUND4} | round 3 replay: "
          f"{N_ROUND3} | earlier replay: {N_EARLIER} | cameras off: {n_off} | in the text form: {n_text} of {len(train)}")


if __name__ == "__main__":
    main()
