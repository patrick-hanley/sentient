#!/usr/bin/env python3
"""Offline harness for VoxLock (target-speaker extraction): words wrong, CPU time and memory, nothing is played.

Child lines are the toys' own mic recordings (docs/private/hearing/c1, a Mac `say` voice played near the toys; 47 lines x 3 toys).
Enrolment = 3+ s of the same toy's mic from OTHER lines. Interference ("TV") = a Mac voice reading news, put through an estimated
toy-mic channel and mixed under the child. Extraction runs batch (whole line) and streaming (80 ms chunks, as while a child talks),
then Parakeet through brain/hear.py trim + level, then words wrong. Mismatch conditions use other `say` voices put through the same
channel. Gate numbers use brain/voiceid.py (TitaNet-small, cosine to the enrolled print) and an output/input energy ratio.

  python tools/hearing/voxlock_eval.py run  --toy penny --out res.json          # all conditions, resumable
  python tools/hearing/voxlock_eval.py harm --toy dyno  --out res_dyno.json     # clean lines only (plain vs extracted)
  python tools/hearing/voxlock_eval.py rss                                      # peak memory of the streaming extractor alone
  python tools/hearing/voxlock_eval.py table res.json [res2.json ...]          # print the tables
  python tools/hearing/voxlock_eval.py gate  res.json [res2.json ...]          # gate sweep, harm check

Models: ~/models/parakeet, ~/models/spk/titanet.onnx (nemo_en_titanet_small), VoxLock int8 from `voxlock.download('int8')`
(arbazsiddiqui/voxlock rev 2413b292, onnx/v2/enroll.onnx + chunk_int8.onnx). `pip install --no-deps voxlock`; onnxruntime CPU.
Needs the private recordings (docs/private is not in git) and macOS `say`.
"""
import argparse, json, os, re, resource, subprocess, sys, tempfile, time, wave, zlib
from pathlib import Path
import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
SR = 16000
HEAR = ROOT / "docs/private/hearing"
CACHE = Path(os.environ.get("VOXLOCK_EVAL_CACHE", tempfile.gettempdir())) / "voxlock_eval_cache"
NEWS = ("The prime minister told reporters on Tuesday that talks over the new budget would continue through the weekend, "
        "while opposition leaders said the proposal does not go far enough to protect hospitals and schools. In other news, "
        "heavy rain across the north of the country caused flooding on several major roads, and engineers warned that rivers "
        "could rise again by Thursday evening. Meanwhile the central bank held interest rates steady, saying inflation had "
        "eased but remained above its target. Stock markets ended the day slightly lower, led by falls in energy and shipping "
        "companies, and the national football team announced its squad for next month's qualifying match against Portugal. "
        "The weather tomorrow will be cloudy with outbreaks of rain spreading from the west, turning colder overnight.")
CHUNK_MS = 80


# ---------------------------------------------------------------- audio helpers
def rd(f):
    with wave.open(str(f)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32)


def say(text, voice=None, rate=165):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{voice}_{rate}_{zlib.crc32(text.encode()):08x}.wav"
    if not f.exists():
        cmd = ["say"] + (["-v", voice] if voice else []) + ["-r", str(rate), "-o", str(f), "--data-format=LEI16@16000", text]
        subprocess.run(cmd, check=True)
    return rd(f)


def speech_idx(x):
    fr = x[:len(x) // 320 * 320].reshape(-1, 320)
    r = np.sqrt((fr ** 2).mean(1))
    return np.where(r > max(60, 4 * np.percentile(r, 20)))[0]


def srms(x):
    """RMS of the speech frames only"""
    fr = x[:len(x) // 320 * 320].reshape(-1, 320)
    idx = speech_idx(x)
    r = (fr ** 2).mean(1)
    return float(np.sqrt(r[idx].mean())) if len(idx) else float(np.sqrt(r.mean())) + 1e-6


def cut(x):
    """the line itself: the last run of speech in the 7 s window, with 0.8 s before and 0.2 s after (as tools/hearing/noise.py)"""
    idx = speech_idx(x)
    if not len(idx):
        return x
    runs, s0, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - p > 40:
            runs.append((s0, p)); s0 = i
        p = i
    runs.append((s0, p))
    a, b = ([q for q in runs if q[1] - q[0] >= 10] or runs)[-1]
    return x[max(0, (a - 40) * 320): (b + 11) * 320]


def voiced(x):
    """just the voiced stretches, joined (for an enrolment sample)"""
    fr = x[:len(x) // 320 * 320].reshape(-1, 320)
    idx = speech_idx(x)
    return fr[idx].reshape(-1) if len(idx) else x


def channel_fir():
    """Toy-mic channel: long-term spectrum of the toy recordings over the clean `say` references (12 lines), smoothed, linear-phase FIR."""
    num = den = 0
    for k in range(1, 13):
        m = voiced(cut(rd(HEAR / "a" / f"{k:02d}-penny.wav"))); r = voiced(rd(HEAR / f"ref{k:02d}.wav"))
        f, pm = signal.welch(m, SR, nperseg=512); f, pr = signal.welch(r, SR, nperseg=512)
        num = num + pm / pm.sum(); den = den + pr / pr.sum()
    g = signal.savgol_filter(np.sqrt(num / den), 9, 2).clip(0.03, 8)
    return signal.firwin2(255, f / (SR / 2), g)


def through(fir, x):
    return signal.lfilter(fir, 1, x)[127:]   # linear phase: drop the group delay


# ---------------------------------------------------------------- scoring
FIX = {"dino": "dyno", "dinah": "dyno", "favourite": "favorite", "i'm": "im", "don't": "dont", "you're": "youre", "you'll": "youll"}


def words(s):
    return [FIX.get(w, w.replace("'", "")) for w in re.findall(r"[a-z0-9']+", s.lower())]


def edits(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1], len(r), len(h)


def pct(rows):
    return 100.0 * sum(r["e"] for r in rows) / max(1, sum(r["n"] for r in rows))


# ---------------------------------------------------------------- engines
class Engines:
    def __init__(self):
        import voxlock, sherpa_onnx
        from brain import hear, voiceid
        self.hear, self.vx = hear, voxlock
        d = voxlock.download("int8")
        self.vl1 = voxlock.VoxLock(model_dir=d, threads=1)    # streaming: one thread, as it would be on the Jetson
        self.vl4 = voxlock.VoxLock(model_dir=d, threads=4)    # batch
        m = str(Path.home() / "models/parakeet") + "/"
        self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=m + "encoder.int8.onnx", decoder=m + "decoder.int8.onnx",
                                                                 joiner=m + "joiner.int8.onnx", tokens=m + "tokens.txt",
                                                                 model_type="nemo_transducer", num_threads=4)
        self.vid = voiceid.VoiceID(str(Path.home() / "models/spk/titanet.onnx"))
        assert self.vid, "TitaNet model missing"

    def asr(self, pcm):
        """pcm: int16-scale floats like the brain's utterances; trim + level exactly as brain/hear.py"""
        x = self.hear.level(self.hear.trim(np.asarray(pcm, np.float32)))
        if len(x) < 0.2 * SR:
            return ""
        s = self.rec.create_stream(); s.accept_waveform(SR, x); self.rec.decode_stream(s)
        return s.result.text.strip()

    def sample(self, enrol):
        return self.vx.core.fit_sample(np.asarray(enrol, np.float32) / 32768.0)   # loudest 3 s of the enrolment

    def batch(self, mix, enrol):
        t0, c0 = time.perf_counter(), time.process_time()
        y = self.vl4.isolate(np.asarray(mix, np.float32) / 32768.0, sample=self.sample(enrol))
        return np.clip(y, -1, 1) * 32768.0, {"wall": time.perf_counter() - t0, "cpu": time.process_time() - c0, "dur": len(mix) / SR}

    def stream(self, mix, enrol):
        """80 ms chunks through a 1-thread session. The enrolment vector is made before the line starts (cached in the brain)."""
        st = self.vl1.stream(self.sample(enrol))
        x = np.asarray(mix, np.float32) / 32768.0
        n = int(SR * CHUNK_MS / 1000)
        out, pt, cpu = [], [], 0.0
        for i in range(0, len(x), n):
            t0, c0 = time.perf_counter(), time.process_time()
            out.append(st.push(x[i:i + n], frames_per_run=n // 128))
            pt.append(time.perf_counter() - t0); cpu += time.process_time() - c0
        t0, c0 = time.perf_counter(), time.process_time()
        out.append(st.flush())
        fl = time.perf_counter() - t0; cpu += time.process_time() - c0
        free = 0.0                      # real-time replay: chunk i arrives at (i+1)*80 ms, worked through in order
        for i, p in enumerate(pt):
            free = max(free, (i + 1) * CHUNK_MS / 1000) + p
        lag = free + fl - len(pt) * CHUNK_MS / 1000
        y = np.concatenate(out)[:len(x)]
        return np.clip(y, -1, 1) * 32768.0, {"cpu": cpu, "dur": len(x) / SR, "lag_after_last_chunk": lag, "max_push": max(pt)}

    def cos(self, audio, vec):
        v = self.vid.embed(audio)
        return None if v is None else float(np.dot(v, vec))


# ---------------------------------------------------------------- material
def tv_clip(n, rng, voice="Daniel"):
    t = say(NEWS * 2, voice, 175)
    s = int(rng.integers(0, max(1, len(t) - n)))
    return t[s:s + n]


def lay(child, tv, db_under, fir):
    """child (toy-mic recording) + TV through the channel; TV speech `db_under` dB below the child's speech RMS"""
    tvc = through(fir, tv)
    tvc = np.pad(tvc, (0, max(0, len(child) - len(tvc))))[:len(child)]
    return child + tvc * (srms(child) * 10 ** (-db_under / 20) / (srms(tvc) or 1))


def quiet_noise(x):
    """the mic's own non-speech frames of recording x, as a noise bed"""
    fr = x[:len(x) // 320 * 320].reshape(-1, 320)
    r = np.sqrt((fr ** 2).mean(1))
    return fr[r <= np.percentile(r, 30)].reshape(-1)


def sim_voice(text, voice, like, fir, noise):
    """a line in another voice as the toy mic would hear it: channel filter, the child's level, the mic's quiet noise"""
    y = through(fir, say(text, voice))
    y = y * (srms(like) / (srms(y) or 1))
    y = np.concatenate([np.zeros(int(0.8 * SR)), y, np.zeros(3200)])
    return y + np.resize(noise, len(y))


def enrol_from(toy, lines, k, voice=None, fir=None, direct=False, secs=4.0):
    """>= 3 s of voiced speech from lines other than k: the same toy's mic, the same lines in another voice, or direct `say`"""
    out = []
    for j in range(1, len(lines)):
        kk = (k + 3 * j) % len(lines)
        if kk == k:
            continue
        rec = rd(HEAR / "c1" / f"{kk + 1:02d}-{toy}.wav")
        if direct:
            v = say(lines[kk], None, 165)
        elif voice:
            v = voiced(sim_voice(lines[kk], voice, cut(rec), fir, quiet_noise(rec)))
        else:
            v = voiced(cut(rec))
        out.append(v)
        if sum(len(o) for o in out) >= secs * SR:
            break
    return np.concatenate(out)


# ---------------------------------------------------------------- experiments
def score(E, ref, pcm):
    hyp = E.asr(pcm)
    e, n, h = edits(ref, hyp)
    return {"e": e, "n": n, "h": h, "hyp": hyp}


def one(E, ref, mix, enrol, mode="both"):
    """plain / batch / stream for one mix, energy ratio extracted:raw (speech frames), TitaNet cosine of the raw line to the enrolled voice"""
    r = {"plain": score(E, ref, mix)}
    vec = E.vid.embed(enrol)
    r["cos"] = E.cos(mix, vec)
    if mode in ("both", "stream"):
        y, t = E.stream(mix, enrol)
        r["stream"] = score(E, ref, y) | t
        r["ratio_stream"] = srms(y) / srms(mix)
    if mode in ("both", "batch"):
        y, t = E.batch(mix, enrol)
        r["batch"] = score(E, ref, y) | t
        r["ratio_batch"] = srms(y) / srms(mix)
    return r


def run(a):
    E = Engines()
    rng = np.random.default_rng(11)
    fir = channel_fir()
    lines = (HEAR / "c1/lines.txt").read_text().splitlines()
    toy = a.toy
    res = json.load(open(a.out)) if os.path.exists(a.out) else {}
    for cond in a.conds.split(","):
        res.setdefault(cond, {})
        for k in range(min(a.n, len(lines))):
            if str(k) in res[cond]:
                continue
            ref = lines[k]
            raw = rd(HEAR / "c1" / f"{k + 1:02d}-{toy}.wav")
            child, noise = cut(raw), quiet_noise(raw)
            enrol = enrol_from(toy, lines, k)
            if cond == "clean":
                r = one(E, ref, child, enrol)
            elif cond in ("tv10", "tv5", "tv0"):
                r = one(E, ref, lay(child, tv_clip(len(child), rng), int(cond[2:]), fir), enrol)
            elif cond == "tvonly":      # the child is silent, a TV talks: nothing should come out (words heard = leak)
                tv = through(fir, tv_clip(len(child) + 255, rng))[:len(child)]
                r = one(E, "", tv * (srms(child) / srms(tv)) + np.resize(noise, len(child)), enrol)
            elif cond in ("mm_karen", "mm_moira", "mm_daniel"):   # enrolled = the toys' voice, child = another voice
                r = one(E, ref, sim_voice(ref, cond.split("_")[1].capitalize(), child, fir, noise), enrol)
            elif cond == "mm_rev":      # enrolled = Karen, child = the toys' voice
                r = one(E, ref, child, enrol_from(toy, lines, k, voice="Karen", fir=fir), mode="stream")
            elif cond == "enrol_say":   # enrolled from clean `say` files, not a toy mic (the offline wreck)
                r = one(E, ref, child, enrol_from(toy, lines, k, direct=True), mode="stream")
            elif cond.startswith("enrol_toy_"):   # enrolled through another toy's mic
                r = one(E, ref, child, enrol_from(cond.split("_")[2], lines, k), mode="stream")
            else:
                raise SystemExit("unknown condition " + cond)
            res[cond][str(k)] = r
            if len(res[cond]) % 5 == 0:
                json.dump(res, open(a.out, "w"))
                print(cond, len(res[cond]), flush=True)
        json.dump(res, open(a.out, "w"))
    print("saved", a.out)


def rss(a):
    """Peak memory the streaming extractor adds. Run in a fresh process: baseline after the imports, then models, then 6 lines."""
    import voxlock
    mb = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6   # bytes on macOS
    d = voxlock.download(a.prec)
    base = mb()
    t0 = time.perf_counter()
    vl = voxlock.VoxLock(model_dir=d, precision=a.prec, threads=a.threads)
    load, after = time.perf_counter() - t0, mb()
    lines = (HEAR / "c1/lines.txt").read_text().splitlines()
    st = vl.stream(np.asarray(enrol_from("penny", lines, 0), np.float32) / 32768)
    n = int(SR * CHUNK_MS / 1000)
    for k in range(6):
        x = cut(rd(HEAR / "c1" / f"{k + 4:02d}-penny.wav")).astype(np.float32) / 32768
        for i in range(0, len(x), n):
            st.push(x[i:i + n], frames_per_run=n // 128)
        st.flush()
    print(json.dumps({"precision": a.prec, "threads": a.threads, "base_MB": round(base), "after_load_MB": round(after),
                      "peak_MB": round(mb()), "added_MB": round(mb() - base), "load_s": round(load, 2)}))


# ---------------------------------------------------------------- tables
def table(a):
    res = {}
    for f in a.files:
        for c, d in json.load(open(f)).items():
            res.setdefault(c, {}).update({f"{os.path.basename(f)}:{k}": v for k, v in d.items()})
    print(f"{'condition':15} {'lines':>5} {'plain%':>7} {'batch%':>7} {'stream%':>8}  {'RTF':>5}  lag_ms med/p95  cos med")
    for c, d in res.items():
        rows = list(d.values())
        cell = lambda key: f"{pct([r[key] for r in rows if key in r]):7.1f}" if any(key in r for r in rows) else "      -"
        cp = [r["stream"]["cpu"] / r["stream"]["dur"] for r in rows if "stream" in r]
        lag = [r["stream"]["lag_after_last_chunk"] * 1000 for r in rows if "stream" in r]
        cs = [r["cos"] for r in rows if r.get("cos") is not None]
        print(f"{c:15} {len(rows):5} {cell('plain')} {cell('batch')} {cell('stream'):>8}  {np.mean(cp):5.2f}  "
              f"{np.median(lag):6.0f}/{np.percentile(lag, 95):<6.0f}  {np.median(cs) if cs else float('nan'):.2f}")


def gate(a):
    """Gate sweep: extraction used only when the TitaNet cosine of the raw line to the enrolled voice is below T (a second voice or
    TV under the child pulls it down); otherwise the raw line. Also: harm on clean lines and the energy-ratio fallback."""
    res = {}
    for f in a.files:
        for c, d in json.load(open(f)).items():
            res.setdefault(c, {}).update({f"{os.path.basename(f)}:{k}": v for k, v in d.items()})
    show = [c for c in ("clean", "tv10", "tv0", "tvonly", "mm_karen", "mm_moira", "mm_rev", "enrol_say", "enrol_toy_dyno") if c in res]
    print("cosine of the raw line to the enrolled voice (median, p10, p90):")
    for c in show:
        v = [r["cos"] for r in res[c].values() if r.get("cos") is not None]
        print(f"  {c:15} {np.median(v):.2f}  {np.percentile(v, 10):.2f}  {np.percentile(v, 90):.2f}  (n={len(v)})")
    print("\nGate fires (extraction used) when cos < T. fire% per condition; gated words wrong% (stream)")
    print(f"{'T':>5}" + "".join(f"{c:>15}" for c in show))
    for T in (0.35, 0.45, 0.55, 0.65, 0.69, 0.75, 1.01):
        fire, wer = [], []
        for c in show:
            rows = [r for r in res[c].values() if "stream" in r and r.get("cos") is not None]
            f = [r["cos"] < T for r in rows]
            fire.append(100 * np.mean(f))
            wer.append(pct([r["stream"] if g else r["plain"] for r, g in zip(rows, f)]) if c != "tvonly" else
                       100 * sum((r["stream"] if g else r["plain"])["h"] for r, g in zip(rows, f)) / max(1, sum(r["plain"]["h"] for r in rows)))
        print(f"{T:5.2f}" + "".join(f"{x:8.0f}%/{y:4.0f}%" for x, y in zip(fire, wer)))
    print("   (tvonly column: share of the TV's words still heard; the others words wrong)")
    for c in ("clean",):
        if c in res:
            rows = [r for r in res[c].values() if "stream" in r]
            dl = [r["stream"]["e"] - r["plain"]["e"] for r in rows]
            print(f"\nharm check, {c}: {len(rows)} lines; extraction better on {sum(d < 0 for d in dl)}, same {sum(d == 0 for d in dl)}, "
                  f"worse {sum(d > 0 for d in dl)}; worst +{max(dl)} words; plain {pct([r['plain'] for r in rows]):.1f}%, stream {pct([r['stream'] for r in rows]):.1f}%")
            lo = [r["ratio_stream"] for r in rows]
            print(f"  energy ratio out/in speech: median {np.median(lo):.2f}, min {min(lo):.2f}")
    for c in show:
        rows = [r for r in res[c].values() if "ratio_stream" in r]
        if rows and c != "tvonly":
            ok = [r["ratio_stream"] >= 0.25 for r in rows]
            print(f"  {c:15} energy-fallback (ratio<0.25 -> raw): used extracted on {100 * np.mean(ok):.0f}%, "
                  f"words wrong {pct([r['stream'] if o else r['plain'] for r, o in zip(rows, ok)]):.1f}%")


def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--toy", default="penny"); r.add_argument("--out", required=True)
    r.add_argument("--n", type=int, default=47)
    r.add_argument("--conds", default="clean,tv10,tv0,tvonly,mm_karen,mm_moira,mm_rev,enrol_say,enrol_toy_dyno")
    h = sub.add_parser("harm"); h.add_argument("--toy", default="dyno"); h.add_argument("--out", required=True); h.add_argument("--n", type=int, default=47)
    s = sub.add_parser("rss"); s.add_argument("--prec", default="int8"); s.add_argument("--threads", type=int, default=1)
    t = sub.add_parser("table"); t.add_argument("files", nargs="+")
    g = sub.add_parser("gate"); g.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd == "harm":
        a.conds = "clean"; run(a)
    elif a.cmd == "run":
        run(a)
    elif a.cmd == "rss":
        rss(a)
    elif a.cmd == "gate":
        gate(a)
    else:
        table(a)


if __name__ == "__main__":
    main()
