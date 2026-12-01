#!/usr/bin/env python3
"""Count cut-ins in raw canceller dumps from a run where nobody spoke (docs/private/hearing/cutin/quiet.sh with
SENTIENT_AEC_DUMP): every cut-in there is a false one. Replays each listener's mic as the hub fed it: one canceller per
listener, every talker's clips in time order on the same timeline, so trigger changes can be scored offline. Each clip's
replayed output is compared with the output the live canceller dumped (how close the replay is to what really ran).

    python tools/hearing/false_cuts.py DUMP_DIR [NAME=VALUE ...] [-v]
"""
import collections
import glob
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from brain import aec, config  # noqa: E402

B, FS = 320, 16000
COH = []         # (clip, seconds into it, aec.echo_share) per cut-in
NOISE = 5.0      # int16 RMS of the quiet room between clips (the live logs say 4-7)


def load(d):
    by = collections.defaultdict(list)          # listener -> clips
    for f in glob.glob(d + "/*.npz"):
        m = re.search(r"aec_([a-z]+)_([a-z]+)_(\d+)\.npz$", f)
        z = np.load(f)
        by[m.group(2)].append(dict(talker=m.group(1), name=Path(f).name, ns=z["ns"].astype(np.int64), arr=z["arr"], cap=z["cap"],
                                   mic=z["mic"], out=z["out"], ref=z["ref"], t0=float(z["t0"]), dispatch=float(z["dispatch"])))
    for v in by.values():
        v.sort(key=lambda c: c["dispatch"])
    return by


def replay(listener, clips, verbose=False):
    m = aec.AecManager(paths=None)
    m.dump_dir = None
    # every frame any dump holds for this mic, once, in time order; the clip events at their times
    ev = []
    for i, c in enumerate(clips):
        ev.append((c["dispatch"], 0, i, "begin"))
        if c["t0"] > 0:
            ev.append((c["t0"], 1, i, "playing"))
        ev.append((float(c["arr"][-1]) + 0.01, 1, i, "played"))
        for j in range(len(c["ns"])):
            ev.append((float(c["arr"][j]), 2, i, j))
    ev.sort(key=lambda e: (e[0], e[1]))
    rng = np.random.default_rng(0)
    seen, res, last, seq = set(), collections.defaultdict(list), None, 0
    for t, _, i, what in ev:
        c = clips[i]
        if what == "begin":
            m.begin(c["talker"], c["ref"], c["dispatch"])
        elif what == "playing":
            m.playing(c["talker"], c["t0"])
        elif what == "played":
            m.played(c["talker"], c["t0"] + len(c["ref"]) / FS if c["t0"] > 0 else t)
            m.finish(c["talker"])
        else:
            key = round(t, 4)                               # two talkers' dumps can hold the same mic frame
            if key in seen:
                continue
            seen.add(key)
            n = int(c["ns"][what])
            if last is None or n <= last:                   # the live timeline started over here (a resync): make the seq jump too
                seq += 1000
            elif n > last + B:
                gap = (n - last) // B - 1
                if gap > 40:                                # frames between dumps (no clip playing): a quiet room, not lost packets
                    cap0 = float(c["cap"][what])
                    for k in range(gap):
                        seq += 1
                        dt_k = (gap - k) * 0.02
                        m.feed(listener, rng.normal(0, NOISE, B).astype("<i2"), seq & 0xFFFF, t - dt_k, cap0 - dt_k if cap0 > 0 else None)
                    seq += 1
                else:
                    seq += gap + 1
            else:
                seq += 1
            last = n
            fr = c["mic"][what * B:(what + 1) * B]
            cap = float(c["cap"][what])
            o = m.feed(listener, fr, seq & 0xFFFF, t, cap if cap > 0 else None)
            res[i].append((what, o.pcm, bool(o.barge), t))
            if o.barge:
                COH.append((c["name"], round(t - c["t0"], 2), m.listeners[listener].pairs[c["talker"]].stats.get("coh", [None])[-1]))
    replay.res = res
    rows = []
    for i, c in enumerate(clips):
        r = res[i]
        cuts = [round(t - c["t0"], 2) for _, _, b, t in r if b]
        got = np.concatenate([p for _, p, _, _ in r]).astype(float) if r else np.zeros(0)
        want = np.concatenate([c["out"][j * B:(j + 1) * B] for j, _, _, _ in r]).astype(float) if r else np.zeros(0)
        err = float(np.sqrt(np.mean((got - want) ** 2)) / (np.sqrt(np.mean(want ** 2)) + 1)) if len(r) else 0.0
        rows.append((c["name"], c["talker"], cuts, err))
    return rows


def main(argv):
    verbose = "-v" in argv
    argv = [a for a in argv if a != "-v"]
    d = argv[0]
    for a in argv[1:]:
        name, v = a.split("=", 1)
        mod = aec if hasattr(aec, name) and not hasattr(config, name) else config
        setattr(mod, name, type(getattr(mod, name))(float(v)))
    total = 0
    for listener, clips in sorted(load(d).items()):
        rows = replay(listener, clips, verbose)
        for talker in sorted({r[1] for r in rows}):
            v = [r for r in rows if r[1] == talker]
            hits = [r for r in v if r[2]]
            total += len(hits)
            print(f"{talker}>{listener}: clips {len(v)}, clips with a cut-in {len(hits)}, output off live by median "
                  f"{np.median([r[3] for r in v]):.2f}  " + " ".join(f"{r[0]}@{r[2]}" for r in hits))
            if verbose:
                for r in v:
                    print(f"   {r[0]:32} off {r[3]:.2f} cuts {r[2]}")
    print(f"all: clips with a false cut-in {total}")
    print("echo share at each cut-in:", COH)


if __name__ == "__main__":
    main(sys.argv[1:])
