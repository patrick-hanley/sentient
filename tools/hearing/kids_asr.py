"""Parakeet (live ears) against Cohere Transcribe 2 Nano on real children's voices, nothing played.

kids_asr.py <data dir> <out.json> <model>...   (models: parakeet, nanox; runs on the Jetson, brain stopped for memory)

Data (both CC BY 4.0, in <data dir>):
  english_children/  Plymouth children, mean age 4.9 (Zenodo 200495). Transcript = file name. Sets: free speech cut into
                     sentences (picture-book retelling), 5 set sentences and numbers 1-10 on a studio mic, a portable mic
                     and the NAO robot's own mic.
  speechocean762/    read English by Mandarin-first speakers (OpenSLR 101), with spk2age: children 6-8, 9-12, adults.
Conditions (noisy ones on the 4-8-year-olds only): clean, room echo, steady noise, another child talking, six-child babble (CONDS=a,b to choose).
"""
import glob, json, os, re, sys, time, wave
import numpy as np

root, out = sys.argv[1:3]
models = sys.argv[3:]
D = "/data/asr-trial/"
NUM = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen " \
      "eighteen nineteen twenty".split()


def g(d, pat):
    f = sorted(glob.glob(D + d + "/" + pat))
    return f[0] if f else ""


class Parakeet:
    def __init__(self):
        import sherpa_onnx as so
        d = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
        self.r = so.OfflineRecognizer.from_transducer(encoder=g(d, "encoder.int8.onnx"), decoder=g(d, "decoder.int8.onnx"),
                                                      joiner=g(d, "joiner.int8.onnx"), tokens=g(d, "tokens.txt"),
                                                      model_type="nemo_transducer", num_threads=4)

    def __call__(self, x):
        st = self.r.create_stream()
        st.accept_waveform(16000, x)
        self.r.decode_stream(st)
        return st.result.text


class NanoOnnx:
    """the whisperian ONNX build (8-bit encoder) as in nano_noise.py and the brain's nano sidecar"""
    def __init__(self, d="/data/nano/onnx-unpacked"):
        import onnxruntime as ort, torch
        from pathlib import Path
        from tokenizers import Tokenizer
        sys.path.insert(0, "/data/nano/onnx-src")
        import transcribe as tr
        self.tr, self.torch = tr, torch
        th = int(os.environ.get("TH", "6"))
        torch.set_num_threads(th)
        d = Path(d)
        self.cfg = json.loads((d / "manifest.json").read_text())
        self.s = []
        for stage in ("encoder", "cache_init", "decoder"):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads = th, 1
            o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            o.enable_cpu_mem_arena = stage == "decoder"
            self.s.append(ort.InferenceSession(str(d / stage / "model.onnx"), o, providers=["CPUExecutionProvider"]))
        self.tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        self.tab = np.fromfile(d / "frontend.f32", dtype="<f4")

    def __call__(self, x):
        with self.torch.inference_mode():
            return " ".join(self.tr.transcribe_chunk(c, self.cfg, self.tab, self.s, self.tok, "en", "verbatim")
                            for c in self.tr.chunks(x, self.cfg))


def words(s):
    out = []
    for w in re.findall(r"[a-z0-9']+", s.lower()):
        w = w.replace("'", "")
        out.append(NUM[int(w)] if w.isdigit() and int(w) < len(NUM) else w)
    return out


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1] / max(1, len(r))


def rd(f):
    w = wave.open(f)
    sr, ch = w.getframerate(), w.getnchannels()
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(1)
    if sr != 16000:
        n = int(len(x) * 16000 / sr)
        X = np.fft.rfft(x)[: n // 2 + 1]  # band-limit, then resample
        x = np.fft.irfft(X, n) * n / len(x)
    return x.astype(np.float32)


def load():
    items = []  # (set, speaker/group, said, samples)
    ec = f"{root}/english_children"
    for f in sorted(glob.glob(f"{ec}/english_free_speech/files_cut_by_sentences/*/*.wav")):
        said = os.path.basename(f)[:-4].strip()
        if re.search(r"[a-z]", said) and not said.startswith("x"):
            items.append(("kids5-story", os.path.basename(os.path.dirname(f)), said, f))
    for f in sorted(glob.glob(f"{ec}/english_words_sentences/*/*/*/*.wav")):
        p = f.split("/")
        kind = "sentences" if p[-2] == "sentences" else "numbers"
        items.append((f"kids5-{kind}-{p[-3]}", p[-4], p[-1][:-4].replace("_", " "), f))
    so = f"{root}/speechocean762"
    for part in ("train", "test"):
        age = dict(l.split() for l in open(f"{so}/{part}/spk2age"))
        u2s = dict(l.split() for l in open(f"{so}/{part}/utt2spk"))
        wav = dict(l.split(None, 1) for l in open(f"{so}/{part}/wav.scp"))
        for l in open(f"{so}/{part}/text"):
            u, said = l.rstrip("\n").split("\t", 1) if "\t" in l else l.rstrip("\n").split(None, 1)
            a = int(age[u2s[u]])
            grp = "so-age6-8" if a <= 8 else "so-age9-12" if a <= 12 else "so-age13-18" if a < 19 else "so-adult"
            if grp == "so-age13-18" or grp == "so-adult" and int(u) % 5:  # a fifth of the adults is enough
                continue
            w = wav[u].strip()
            items.append((grp, u2s[u], said, w if w.startswith("/") else f"{so}/{w}"))
    return items


items = load()
rng = np.random.default_rng(7)


def speech(x):
    fr = x[: len(x) // 320 * 320].reshape(-1, 320)
    r = np.sqrt((fr ** 2).mean(1))
    m = np.where(r > max(60, 4 * np.percentile(r, 20)))[0]
    return (m[0] * 320, m[-1] * 320 + 320) if len(m) else (0, len(x))


def srms(x):
    a, b = speech(x)
    return float(np.sqrt((x[a:b] ** 2).mean())) + 1e-6


_cache = {}


def audio(j):
    """read on use; only the story clips (the other-children pool) stay in memory"""
    if j in _cache:
        return _cache[j]
    x = rd(items[j][3])
    if items[j][0] == "kids5-story":
        _cache[j] = x
    return x


KIDS = [j for j, it in enumerate(items) if it[0] == "kids5-story"]


def others(k, n, me):
    """k other children (the story clips of other speakers) talking end to end"""
    y = np.zeros(n, np.float32)
    spk = items[me][1]
    pool = [j for j in KIDS if items[j][1] != spk]
    for _ in range(k):
        seq, tot = [], 0
        while tot < n + 16000:
            x = audio(pool[rng.integers(len(pool))])
            a, b = speech(x)
            seq.append(x[a:b])
            tot += b - a
        z = np.concatenate(seq)
        o = rng.integers(0, len(z) - n)
        y += z[o:o + n]
    return y


def pink(n):
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(len(X), dtype=float)
    f[0] = 1
    return np.fft.irfft(X / np.sqrt(f), n).astype(np.float32)


def rir(rt):
    n = int(rt * 16000)
    h = rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / n)
    h[:80] = 0
    h /= np.sqrt((h ** 2).sum())
    h[0] = 1
    return h.astype(np.float32)


CONDS = {"clean": None, "echo0.6s": ("rev", 0.6), "pink@10": ("pink", 10), "pink@0": ("pink", 0),
         "child1@10": ("talk", 1, 10), "babble6@10": ("talk", 6, 10)}


def mix(j, c):
    x = audio(j)
    if c is None:
        return x
    if c[0] == "rev":
        h = rir(c[1])
        n = 1 << int(np.ceil(np.log2(len(x) + len(h))))
        y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(h, n), n)[: len(x) + 8000].astype(np.float32)
        return y * (srms(x) / srms(y))
    nz, snr = (pink(len(x)), c[1]) if c[0] == "pink" else (others(c[1], len(x), j), c[2])
    nz *= srms(x) / 10 ** (snr / 20) / (np.sqrt((nz ** 2).mean()) + 1e-6)
    return x + nz


def group(s):
    return re.sub(r"-(studio|port|nao)_mic$", "", s)


def report(m, name, rows, dt):
    print(f"{m:9} {name:11} n={len(rows)} WER {np.mean([r['wer'] for r in rows]) * 100:5.1f}%  "
          f"{np.median(dt):.2f} s/line", flush=True)
    for gname in sorted({group(r["set"]) for r in rows}) + ["studio_mic", "port_mic", "nao_mic"]:
        sel = [r for r in rows if group(r["set"]) == gname or r["set"].endswith(gname)]
        if sel:
            print(f"    {gname:18} n={len(sel):4} WER {np.mean([r['wer'] for r in sel]) * 100:5.1f}%  exact "
                  f"{np.mean([r['wer'] == 0 for r in sel]) * 100:3.0f}%", flush=True)


print(f"{len(items)} clips: " + ", ".join(f"{s} {sum(1 for i in items if i[0] == s)}" for s in sorted({i[0] for i in items})),
      flush=True)
res = json.load(open(out)) if os.path.exists(out) else {}
want = os.environ.get("CONDS", ",".join(CONDS)).split(",")
for m in models:
    rec = NanoOnnx() if m == "nanox" else Parakeet()
    for name in want:
        rng = np.random.default_rng(7)
        rows, dt = [], []
        for j, (s, spk, said, _) in enumerate(items):
            if name != "clean" and not (s.startswith("kids5") or s == "so-age6-8"):
                continue  # noise only on the youngest children; older children and adults are the clean baseline
            x = np.clip(mix(j, CONDS[name]), -32768, 32767) / 32768.0
            t0 = time.time()
            h = rec(x.astype(np.float32))
            dt.append(time.time() - t0)
            rows.append({"set": s, "spk": spk, "said": said, "heard": h.lower().strip(), "wer": round(wer(said, h), 3)})
        res[f"{m}|{name}"] = rows
        json.dump(res, open(out, "w"))
        report(m, name, rows, dt)
