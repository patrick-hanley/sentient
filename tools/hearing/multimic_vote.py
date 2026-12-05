"""Three mics against one: does using all three copies of a line beat the brain's single-copy choice (loudest mic, brain/vad.py
arbitrate) when there is noise, another voice or room echo?  Runs on the Mac (Parakeet int8 via sherpa-onnx); nothing is played.

  multimic_vote.py run    <root> <cache.json> [--seeds 2] [--every 1]    decode every mic copy once, cache text and numbers
  multimic_vote.py report <cache.json>                                   words wrong per method and condition
  <root> holds d1/ and d2/ (lines.txt + NN-dyno|sage|penny.wav, the 213 firmware 3.10 recordings), e.g. docs/private/hearing

How the disturbance is laid on the three copies (so the mics differ, as they would in a room):
  steady noise  pink noise, independent at each mic (diffuse), level against the mean speech level of the three mics, +-2 dB per mic
  tv            ONE other-voice stream (other lines of the Penny mic laid end to end) that reaches every mic as the same waveform,
                with its own level +-6 dB per mic and 0-2.5 ms delay: the TV sits nearer to one toy than another
  echo          an independent decaying-noise room response per mic (0.6 s / 1.0 s, echo twice the direct voice)
Level "X dB" = disturbance X dB below the voice, the voice taken as the mean of the three mics' speech rms. The voice itself
differs per mic as recorded (the toys sit at different distances from the Mac speaker).

Methods (one word string per line, scored against the line spoken):
  single_mean  the mean of the three single mics (what a random pick gives)
  a_loudest    the loudest voiced-frame rms of the copy as received = what vad.arbitrate does today
  b_snr        the mic with the best estimated SNR (10th percentile of 20 ms frame rms is the noise floor, top 30% the speech)
  c_rover      all three transcribed, aligned to the best-SNR hypothesis, word by word majority (tie: the best-SNR mic's word)
  d_conf       all three transcribed, the one with the best mean token log probability from the decoder
  d_mbr        all three transcribed, the one closest (word edit distance) to the other two (tie: best SNR)
  oracle       the best of the three by actual score: a ceiling, not a method
"""
import sys, os, json, re, time, glob, wave, argparse
import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))

MODEL = os.environ.get("PARAKEET", os.path.expanduser("~/models/parakeet")) + "/"
TOYS = ("dyno", "sage", "penny")
FIX = {"dino": "dyno", "dinah": "dyno", "favourite": "favorite", "i'm": "im", "don't": "dont", "you're": "youre", "you'll": "youll"}


def words(s): return [FIX.get(w, w.replace("'", "")) for w in re.findall(r"[a-z0-9']+", s.lower())]


def ed(r, h):
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1]


def wer(ref, hyp): r = words(ref); return ed(r, words(hyp)) / max(1, len(r))


def rd(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)


def frames_rms(x):
    return np.sqrt((x[:len(x) // 320 * 320].reshape(-1, 320) ** 2).mean(1))


def speech(x):
    r = frames_rms(x); m = np.where(r > max(60, 4 * np.percentile(r, 20)))[0]
    return (m[0] * 320, m[-1] * 320 + 320) if len(m) else (0, len(x))


def srms(x):
    a, b = speech(x); return float(np.sqrt((x[a:b] ** 2).mean())) + 1e-6


def cut(x):
    """the line itself: the last run of speech in the 7 s window (as tools/hearing/noise.py)"""
    r = frames_rms(x); idx = np.where(r > max(60, 4 * np.percentile(r, 20)))[0]
    if not len(idx): return x
    runs, s0, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - p > 40: runs.append((s0, p)); s0 = i
        p = i
    runs.append((s0, p)); good = [q for q in runs if q[1] - q[0] >= 10] or runs; a, b = good[-1]
    return x[max(0, (a - 40) * 320): (b + 11) * 320]


def voiced_rms(x):
    """what vad.py calls Utterance.rms: mean frame rms over the voiced frames (its threshold: floor or noise x mult)"""
    r = frames_rms(x); m = r > max(60, 4 * np.percentile(r, 20)); return float(r[m].mean()) if m.any() else float(r.mean())


def est_snr(x):
    """no reference needed: 10th percentile of frame rms is the floor, top 30% of frames the speech"""
    r = np.sort(frames_rms(x)); n = len(r)
    return float(20 * np.log10((np.sqrt((r[int(.7 * n):] ** 2).mean()) + 1e-6) / (r[max(0, int(.1 * n))] + 1e-6)))


# ---------------- disturbances
def pink(rng, n):
    X = np.fft.rfft(rng.standard_normal(n)); f = np.arange(len(X)); f[0] = 1; return np.fft.irfft(X / np.sqrt(f), n).astype(np.float32)


def rir(rng, rt, drr):
    n = int(rt * 16000); h = rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / n); h[:80] = 0
    h *= 10 ** (-drr / 20) / np.sqrt((h ** 2).sum()); h[0] = 1; return h.astype(np.float32)


def reverb(rng, x, rt, drr):
    h = rir(rng, rt, drr); n = 1 << int(np.ceil(np.log2(len(x) + len(h))))
    y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(h, n), n)[:len(x) + 8000].astype(np.float32); return y * (srms(x) / srms(y))


def tv_stream(rng, pool, n):
    seq, tot = [], 0
    while tot < n + 16000:
        x = pool[rng.integers(len(pool))]; a, b = speech(x); seq.append(x[a:b]); tot += b - a
    z = np.concatenate(seq); o = rng.integers(0, len(z) - n); y = z[o:o + n].copy(); return y / (np.sqrt((y ** 2).mean()) + 1e-6)


def disturb(rng, copies, kind, val, pool):
    """copies: 3 arrays (the same line on the three mics) -> 3 arrays with the disturbance, int16 range"""
    if kind is None: return copies
    ref = float(np.mean([srms(c) for c in copies])); out = []
    if kind == "rev":
        out = [reverb(rng, c, *val) for c in copies]
    elif kind == "pink":
        for c in copies:
            g = ref * 10 ** (-val / 20) * 10 ** (rng.uniform(-2, 2) / 20); z = pink(rng, len(c)); out.append(c + z * g / (np.sqrt((z ** 2).mean()) + 1e-6))
    elif kind == "tv":
        tv = tv_stream(rng, pool, max(len(c) for c in copies) + 64)
        for c in copies:
            g = ref * 10 ** (-val / 20) * 10 ** (rng.uniform(-6, 6) / 20); d = int(rng.integers(0, 41)); out.append(c + g * tv[d:d + len(c)])
    return [np.clip(o, -32768, 32767) for o in out]


CONDS = ([("clean", None, None)] + [(f"pink@{s}", "pink", s) for s in (10, 5, 0)] + [(f"tv@{s}", "tv", s) for s in (20, 10, 5)]
         + [("echo0.6s@x2", "rev", (0.6, -6)), ("echo1.0s@x2", "rev", (1.0, -6))])


def make_rec(threads):
    import sherpa_onnx as so
    return so.OfflineRecognizer.from_transducer(encoder=MODEL + "encoder.int8.onnx", decoder=MODEL + "decoder.int8.onnx", joiner=MODEL + "joiner.int8.onnx",
                                                tokens=MODEL + "tokens.txt", model_type="nemo_transducer", num_threads=threads)


def decode(rec, x16):
    """exactly the brain's path: hear.trim, hear.level, one offline stream"""
    from brain import hear
    x = hear.level(hear.trim(x16.astype(np.int16)))
    t = time.time(); s = rec.create_stream(); s.accept_waveform(16000, x); rec.decode_stream(s); dt = time.time() - t
    lp = list(getattr(s.result, "ys_log_probs", []) or [])
    return s.result.text.strip().lower(), (float(np.mean(lp)) if lp else None), dt, len(x) / 16000


def run(root, out, seeds, every, threads):
    rec = make_rec(threads); lines = []
    for sname in ("d1", "d2"):
        for i, l in enumerate(open(f"{root}/{sname}/lines.txt").read().splitlines(), 1):
            fs = [f"{root}/{sname}/{i:02d}-{t}.wav" for t in TOYS]
            if all(os.path.exists(f) for f in fs): lines.append((f"{sname}{i:02d}", l, [cut(rd(f)) for f in fs]))
    lines = lines[::every]
    pool = [L[2][2] for L in lines]   # the Penny mic's copies, for the TV
    res = json.load(open(out)) if os.path.exists(out) else {}
    for name, kind, val in CONDS:
        for seed in (range(seeds) if kind else [0]):
            key = f"{name}|{seed}"
            if key in res: continue
            rng = np.random.default_rng(1000 + seed); rows = []; t0 = time.time()
            for k, (lid, said, cps) in enumerate(lines):
                xs = disturb(rng, cps, kind, val, [p for j, p in enumerate(pool) if j != k]); mics = {}
                for t, x in zip(TOYS, xs):
                    h, conf, dt, dur = decode(rec, x)
                    mics[t] = {"heard": h, "conf": conf, "rms": voiced_rms(x), "snr": est_snr(x), "dt": dt, "dur": dur}
                rows.append({"id": lid, "said": said, "mics": mics})
            res[key] = rows; json.dump(res, open(out, "w"))
            print(f"{key:18} {len(rows)} lines  {time.time() - t0:.0f}s", flush=True)


# ---------------- voting
def align(ref, hyp):
    """word alignment of hyp to ref: list over ref positions of (word or None), and insertions before each position (len(ref)+1 lists)"""
    n, m = len(ref), len(hyp); D = np.zeros((n + 1, m + 1), int); D[:, 0] = range(n + 1); D[0, :] = range(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1, D[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]))
    sub, ins = [None] * n, [[] for _ in range(n + 1)]; i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and D[i, j] == D[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]): sub[i - 1] = hyp[j - 1]; i -= 1; j -= 1
        elif i > 0 and D[i, j] == D[i - 1, j] + 1: i -= 1
        else: ins[i].insert(0, hyp[j - 1]); j -= 1
    return sub, ins


def rover(hyps, order):
    """hyps: dict toy -> words; order: toys best SNR first. Backbone = best; each position takes the word most hypotheses agree on
    (a missing word is a vote too); an extra word is kept only when both of the others have the same one."""
    base = hyps[order[0]]; al = [align(base, hyps[t]) for t in order[1:]]; out = []
    for p in range(len(base) + 1):
        a, b = (al[0][1][p], al[1][1][p]) if len(al) == 2 else ([], [])
        out += [w for w in a if w in b]
        if p == len(base): break
        votes = {}
        for w in [base[p]] + [s[0][p] for s in al]: votes[w] = votes.get(w, 0) + 1
        best = max(votes.values()); win = base[p] if votes.get(base[p], 0) == best else max(votes, key=lambda w: votes[w])
        if win is not None: out.append(win)
    return out


def pick_methods(row):
    m = row["mics"]; W = {t: words(m[t]["heard"]) for t in TOYS}
    by_snr = sorted(TOYS, key=lambda t: -m[t]["snr"])
    a = max(TOYS, key=lambda t: m[t]["rms"])
    conf = max(TOYS, key=lambda t: m[t]["conf"] if m[t]["conf"] is not None else -9)
    dist = {t: sum(ed(W[t], W[u]) for u in TOYS if u != t) for t in TOYS}
    mbr = min(by_snr, key=lambda t: dist[t])
    return {"a_loudest": W[a], "b_snr": W[by_snr[0]], "c_rover": rover(W, by_snr), "d_conf": W[conf], "d_mbr": W[mbr]}, W


METHODS = ("single_mean", "a_loudest", "b_snr", "c_rover", "d_conf", "d_mbr", "oracle")


def score_rows(rows):
    """-> {method: array of per-line WER}"""
    out = {k: [] for k in METHODS}
    for row in rows:
        r = words(row["said"]); P, W = pick_methods(row); n = max(1, len(r))
        singles = [ed(r, W[t]) / n for t in TOYS]
        out["single_mean"].append(float(np.mean(singles))); out["oracle"].append(min(singles))
        for k, v in P.items(): out[k].append(ed(r, v) / n)
    return {k: np.array(v) for k, v in out.items()}


def report(path):
    res = json.load(open(path)); conds = [c[0] for c in CONDS]; table = {}; paired = {}
    for c in conds:
        keys = [k for k in res if k.split("|")[0] == c]
        if not keys: continue
        S = [score_rows(res[k]) for k in keys]
        table[c] = {m: float(np.mean([s[m].mean() for s in S])) * 100 for m in METHODS}
        # paired difference to the current rule over lines and seeds, with its standard error
        paired[c] = {m: (lambda d: (float(d.mean()) * 100, float(d.std(ddof=1) / np.sqrt(len(d))) * 100))(np.concatenate([s[m] - s["a_loudest"] for s in S])) for m in METHODS}
    print("words wrong, % (mean of per-line WER; noisy conditions averaged over seeds)")
    print(f"{'condition':14}" + "".join(f"{m:>12}" for m in METHODS))
    for c, t in table.items(): print(f"{c:14}" + "".join(f"{t[m]:12.1f}" for m in METHODS))
    print("\ndifference to a_loudest, points (+- standard error of the paired difference); negative = better")
    for c, t in paired.items(): print(f"{c:14}" + "".join(f"{t[m][0]:+7.1f}+-{t[m][1]:3.1f}" for m in METHODS[2:6]))
    # cost
    dts = [mm["dt"] for rows in res.values() for r in rows for mm in r["mics"].values()]; dur = [mm["dur"] for rows in res.values() for r in rows for mm in r["mics"].values()]
    print(f"\ndecode of one copy on this Mac: median {np.median(dts):.2f}s mean {np.mean(dts):.2f}s for clips of median {np.median(dur):.1f}s (rtf {np.sum(dts) / np.sum(dur):.2f})")
    # how often do the picks differ / what pick agreement is
    n = tot = 0
    for rows in res.values():
        for row in rows:
            m = row["mics"]; n += max(TOYS, key=lambda t: m[t]["rms"]) == max(TOYS, key=lambda t: m[t]["snr"]); tot += 1
    print(f"loudest mic is also the best-SNR mic on {100 * n / tot:.0f}% of copies sets")
    json.dump({"table": table, "paired": paired}, open(path.replace(".json", "-summary.json"), "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("mode"); ap.add_argument("a"); ap.add_argument("b", nargs="?")
    ap.add_argument("--seeds", type=int, default=2); ap.add_argument("--every", type=int, default=1); ap.add_argument("--threads", type=int, default=4)
    o = ap.parse_args()
    if o.mode == "run": run(o.a, o.b, o.seeds, o.every, o.threads)
    else: report(o.a)
