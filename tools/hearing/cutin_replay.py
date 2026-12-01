#!/usr/bin/env python3
"""Replay raw canceller dumps of "a toy talks, a child cuts in" through brain/aec.py and score the cut-in, offline.

The dumps come from the live brain run with SENTIENT_AEC_DUMP=/dev/shm: one file per talker, listener and clip, named
<k>-aec_<talker>_<listener>_<dispatch>.npz, holding the listener's raw mic frames, their times and the clip that was sent. A
<tag>.meta file next to them gives the child's line per trial (k|talker|line). Each talker and listener pair gets one canceller
for all its clips, in time order, as in the live brain, so what a clip leaves behind (filter, trust) reaches the next one.

Per clip it reports whether a cut-in fired while the child spoke, whether one fired before (a false stop), and, when the
Parakeet model is on this machine, what the ears would be handed: the frames the cut-in returns (the pre-roll) followed by the
canceller's output for the next seconds. In a dump the toy was never stopped, so it talks on under the child; live it stops.

    python tools/hearing/cutin_replay.py DUMP_DIR [--vol 200] [--ears MODEL_DIR] [--json OUT] [NAME=VALUE ...]

--vol is the toys' speaker volume when the dumps were made, if the dumps hold the clip as sent (made before Nov 29, or with
SENTIENT_AEC_SPK_FULL_VOL=0): the clip is then clipped the way the speaker clips it, as the live brain now does.

NAME=VALUE overrides a brain.config or brain.aec attribute for the run (AEC_PREROLL_FRAMES=60, AEC_MIN_RMS=150 ...).
"""
import collections
import glob
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from brain import aec, config  # noqa: E402

FS, B = 16000, 320
CHILD_AFTER_S = 5.0       # the child never speaks earlier than this into the clip (the rigs wait 4 s, then `say` needs ~2 s)
WINDOW = 125              # frames (2.5 s) taken as the child's stretch: where the canceller's leftover is loudest
HEAR_S = 5.0              # seconds of output after a cut-in handed to the recogniser
FIX = {"dino": "dyno", "dinah": "dyno", "i'm": "im"}


def words(s):
    return [FIX.get(w, w.replace("'", "")) for w in re.findall(r"[a-z0-9']+", s.lower())]


def _edits(r, h):
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1]


def wer(ref, hyp):
    """Share of the child's words that are wrong in the best-matching stretch of what was heard. In a dump the toy talks on
    under the child, so its words around the child's line do not count; a missing first word of the child's does."""
    r, h = words(ref), words(hyp)
    best = len(r)
    for a in range(len(h) + 1):
        for b in range(a, min(len(h), a + 2 * len(r)) + 1):
            best = min(best, _edits(r, h[a:b]))
    return best / max(1, len(r))


def load_ears(model_dir):
    import sherpa_onnx as so
    d = str(model_dir).rstrip("/") + "/"
    rec = so.OfflineRecognizer.from_transducer(encoder=d + "encoder.int8.onnx", decoder=d + "decoder.int8.onnx", joiner=d + "joiner.int8.onnx",
                                               tokens=d + "tokens.txt", model_type="nemo_transducer", num_threads=4)

    def hear(x):
        x = x.astype(np.float32)
        x = np.clip(x / max(1.0, np.percentile(np.abs(x), 99.9)) * 0.7, -1, 1)
        s = rec.create_stream()
        s.accept_waveform(FS, x)
        rec.decode_stream(s)
        return s.result.text.strip()
    return hear


def replay_pair(talker, listener, files, lines, hear=None, vol=None):
    """One canceller for every clip of this pair, in time order. Returns one row per clip."""
    m = aec.AecManager(paths=None)
    m.dump_dir = None
    rows, seq, last_arr, fill = [], 0, None, None
    for k, path in files:
        z = np.load(path)
        ns, mic, ref, arr = z["ns"], z["mic"], z["ref"], z["arr"]
        cap = z["cap"] if "cap" in z.files else np.full(len(ns), -1.0)
        t0, dispatch = float(z["t0"]), float(z["dispatch"])
        if fill is None:
            fill = mic[:15 * B]                                   # room sound from before the first clip
        # the time between clips (the dumps only hold frames around a clip): room sound, so the timeline and the noise floor carry on
        gap = int(round((arr[0] - last_arr) / 0.02)) - 1 if last_arr is not None else 1500
        for j in range(max(gap, 0)):
            seq += 1
            m.feed(listener, fill[(j % 15) * B:(j % 15 + 1) * B], seq & 0xFFFF, float(arr[0]) - (gap - j) * 0.02,
                   float(cap[0]) - (gap - j) * 0.02 if cap[0] > 0 else None)
        m.begin(talker, aec.speaker_ref(ref, vol) if vol else ref, dispatch)
        playing = played = False
        end = t0 + len(ref) / FS
        T, outs, level, barges, cohs = [], [], [], [], {}
        for i in range(len(ns)):
            t = cap[i] if cap[i] > 0 else arr[i]
            if not playing and t0 > 0 and t >= t0:
                m.playing(talker, t0)
                playing = True
            if not played and t >= end:
                m.played(talker, end)
                played = True
            fr = mic[i * B:(i + 1) * B]
            o = m.feed(listener, fr, (seq + 1 + int((ns[i] - ns[0]) // B)) & 0xFFFF, float(arr[i]), float(cap[i]) if cap[i] > 0 else None)
            out = o.pcm if (o.cancelling or o.mag) else fr
            T.append(float(arr[i] - dispatch))
            outs.append(out)
            level.append(float(np.sqrt(np.mean(out.astype(np.float32) ** 2))) if o.cancelling else 0.0)
            if o.barge:
                barges.append((i, list(o.barge)))
                cohs[i] = m.listeners[listener].pairs[talker].stats.get("coh", [None])[-1]
        seq += 1 + int((ns[-1] - ns[0]) // B)
        last_arr = float(arr[-1])
        if not played:
            m.played(talker, end)
        m.finish(talker)
        T, level = np.array(T), np.array(level)
        cand = [i for i in range(len(T)) if T[i] > CHILD_AFTER_S and i + WINDOW < len(T)]
        if not cand:
            continue
        c0 = max(cand, key=lambda i: level[i:i + WINDOW].mean())    # where the child's stretch starts, roughly
        early = [i for i, _ in barges if T[i] < T[c0] - 0.3]
        hit = [(i, f) for i, f in barges if T[c0] - 0.3 <= T[i] <= T[c0] + 3.0]
        p = m.listeners[listener].pairs[talker]
        row = dict(k=k, talker=talker, listener=listener, line=lines.get(k, ""), child_s=round(float(T[c0]), 2), cut=bool(hit), early=len(early),
                   cut_s=round(float(T[hit[0][0]]), 2) if hit else None, preroll=len(hit[0][1]) if hit else 0, q_end=round(float(p.q), 3),
                   coh_cut=cohs.get(hit[0][0]) if hit else None, coh_early=[cohs.get(i) for i in early])
        if hit and hear is not None and row["line"]:
            i, frames = hit[0]
            got = np.concatenate(frames + outs[i + 1:i + 1 + int(HEAR_S * 50)])
            row["heard"] = hear(got)
            row["wrong"] = round(wer(row["line"], row["heard"]), 3)
        rows.append(row)
    return rows


def main(argv):
    args = [a for a in argv if "=" not in a and not a.startswith("--")]
    opts = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
    args = [a for a in args if a not in opts.values()]
    if not args:
        raise SystemExit(__doc__)
    for a in argv:
        if "=" in a and not a.startswith("--"):
            name, v = a.split("=", 1)
            mod = aec if hasattr(aec, name) and not hasattr(config, name) else config
            setattr(mod, name, type(getattr(mod, name))(float(v)))
    d = args[0]
    lines = {}
    for mf in glob.glob(d + "/*.meta"):
        for ln in open(mf):
            k, _, line = ln.rstrip("\n").split("|", 2)
            lines[k] = line
    files = collections.defaultdict(list)
    for f in sorted(glob.glob(d + "/*.npz"), key=lambda f: int(re.search(r"_(\d+)\.npz$", f).group(1))):
        k, _, a, b, _ = Path(f).stem.replace("-", "_").split("_")
        files[(a, b)].append((k, f))
    hear = load_ears(opts["--ears"]) if "--ears" in opts else None
    rows = []
    for (a, b), fl in sorted(files.items()):
        rows += replay_pair(a, b, fl, lines, hear, opts.get("--vol"))
        v = [r for r in rows if (r["talker"], r["listener"]) == (a, b)]
        w = [r["wrong"] for r in v if "wrong" in r]
        print(f"{a:5}>{b:5} clips {len(v):2}  cut {sum(r['cut'] for r in v):2}  clips with a cut before the child {sum(bool(r['early']) for r in v)}"
              + (f"  child's words wrong after the cut {100 * np.mean(w):3.0f}%  word for word {sum(x == 0 for x in w)}/{len(w)}" if w else ""), flush=True)
    # per trial, as live: the first listener to cut is the one whose audio the ears get
    trials = collections.defaultdict(list)
    for r in rows:
        trials[r["k"]].append(r)
    by = collections.defaultdict(lambda: dict(n=0, cut=0, exact=0, wrong=[], early=0))
    for k, v in sorted(trials.items()):
        s = by[v[0]["talker"]]
        s["n"] += 1
        s["early"] += any(r["early"] for r in v)
        first = min((r for r in v if r["cut"]), key=lambda r: r["cut_s"], default=None)
        s["cut"] += first is not None
        if hear is not None and v[0]["line"]:
            wv = first["wrong"] if first else 1.0
            s["wrong"].append(wv)
            s["exact"] += wv == 0
    tot = dict(n=0, cut=0, exact=0, early=0, wrong=[])
    for a, s in sorted(by.items()):
        for key in tot:
            tot[key] += s[key]
        print(f"{a} talking: cut {s['cut']}/{s['n']}, false stop in {s['early']}" + (f", word for word {s['exact']}, words wrong {100 * np.mean(s['wrong']):.0f}%" if s["wrong"] else ""))
    print(f"all: cut {tot['cut']}/{tot['n']}, false stop in {tot['early']}" + (f", word for word {tot['exact']}, words wrong {100 * np.mean(tot['wrong']):.0f}%" if tot["wrong"] else ""))
    if "--json" in opts:
        json.dump(rows, open(opts["--json"], "w"), indent=0)
    return rows


if __name__ == "__main__":
    main(sys.argv[1:])
