"""Words wrong when noise, other talkers or a higher voice is added to the toys' own recordings.  noise.py <dir> <out.json> <model>..."""
import sys, os, json, wave, glob, re, time
import numpy as np, sherpa_onnx as so
sys.argv_keep = sys.argv; root, out = sys.argv[1:3]; models = sys.argv[3:]
sys.argv = ["x", root, "/dev/null", "parakeet"]
D = "/data/asr-trial/"  # nano_noise.py: noise.py plus Cohere Transcribe 2 Nano (model name "nano")
def g(d, pat):
    f = sorted(glob.glob(D + d + "/" + pat)); return f[0] if f else ""
class Nano:
    """Cohere Transcribe 2 Nano behind the sherpa-onnx stream calls noise.py uses"""
    def __init__(self, mid="CohereLabs/cohere-transcribe-2.0-nano"):
        import torch; from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        torch.set_num_threads(int(os.environ.get("TH", "6"))); self.torch = torch
        self.p = AutoProcessor.from_pretrained(mid); self.m = AutoModelForSpeechSeq2Seq.from_pretrained(mid, dtype=torch.float32).eval(); self.t = []
        if os.environ.get("NANO_Q"): torch.backends.quantized.engine = "qnnpack"; self.m = torch.ao.quantization.quantize_dynamic(self.m, {torch.nn.Linear}, dtype=torch.qint8)
        import resource; print("nano loaded, peak RSS MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "int8" if os.environ.get("NANO_Q") else "fp32", flush=True)
    def create_stream(self):
        class S: pass
        st = S(); st.result = S(); return st
    def decode_stream(self, st):
        t0 = time.time()
        with self.torch.inference_mode():
            inp = self.p.apply_transcription_request(st.x, language="en")
            o = self.m.generate(**inp)
            st.result.text = self.p.decode(o, skip_special_tokens=True, audio_chunk_index=inp["audio_chunk_index"])[0]
        self.t.append((time.time() - t0, len(st.x) / 16000))
class NanoOnnx(Nano):
    """the whisperian ONNX build (8-bit encoder, fp32 decoder) through its own transcribe.py"""
    def __init__(self, d="/data/nano/onnx-unpacked"):
        import torch, onnxruntime as ort; from tokenizers import Tokenizer; from pathlib import Path
        sys.path.insert(0, "/data/nano/onnx-src"); import transcribe as tr; self.tr, self.torch = tr, torch
        th = int(os.environ.get("TH", "6")); torch.set_num_threads(th); d = Path(d)
        self.cfg = json.loads((d / "manifest.json").read_text()); self.s = []
        for stage in ("encoder", "cache_init", "decoder"):
            o = ort.SessionOptions(); o.intra_op_num_threads = th; o.inter_op_num_threads = 1
            o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL; o.enable_cpu_mem_arena = stage == "decoder"
            self.s.append(ort.InferenceSession(str(d / stage / "model.onnx"), o, providers=["CPUExecutionProvider"]))
        self.tok = Tokenizer.from_file(str(d / "tokenizer.json")); self.tab = np.fromfile(d / "frontend.f32", dtype="<f4"); self.t = []
        print("nano-onnx loaded, rss kB", [l.split()[1] for l in open("/proc/self/status") if l.startswith("VmRSS")][0], flush=True)
    def decode_stream(self, st):
        with self.torch.inference_mode():
            st.result.text = " ".join(self.tr.transcribe_chunk(c, self.cfg, self.tab, self.s, self.tok, "en", os.environ.get("MODE", "verbatim"))
                                      for c in self.tr.chunks(st.x, self.cfg))
def make(name):
    if name == "nano": return Nano()
    if name == "nanox": return NanoOnnx()
    if name.startswith("moonshine"):
        d = f"sherpa-onnx-{name}-en-int8"
        return so.OfflineRecognizer.from_moonshine(preprocessor=g(d, "preprocess.onnx"), encoder=g(d, "encode.int8.onnx"), uncached_decoder=g(d, "uncached_decode.int8.onnx"), cached_decoder=g(d, "cached_decode.int8.onnx"), tokens=g(d, "tokens.txt"), num_threads=4)
    d = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
    return so.OfflineRecognizer.from_transducer(encoder=g(d, "encoder.int8.onnx"), decoder=g(d, "decoder.int8.onnx"), joiner=g(d, "joiner.int8.onnx"), tokens=g(d, "tokens.txt"), model_type="nemo_transducer", num_threads=4)
FIX = {"dino": "dyno", "dinah": "dyno", "favourite": "favorite", "i'm": "im", "don't": "dont", "you're": "youre", "you'll": "youll"}
def words(s): return [FIX.get(w, w.replace("'", "")) for w in re.findall(r"[a-z0-9']+", s.lower())]
def wer(ref, hyp):
    r, h = words(ref), words(hyp); d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1] / max(1, len(r))
def rd(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
def speech(x):
    fr = x[:len(x)//320*320].reshape(-1, 320); r = np.sqrt((fr**2).mean(1)); m = np.where(r > max(60, 4 * np.percentile(r, 20)))[0]
    return (m[0]*320, m[-1]*320+320) if len(m) else (0, len(x))
def srms(x):
    a, b = speech(x); return float(np.sqrt((x[a:b]**2).mean())) + 1e-6
def cut(x):
    """the line itself: the last run of speech in the 7 s window (the window's start can hold the end of the line before)"""
    fr = x[:len(x)//320*320].reshape(-1, 320); r = np.sqrt((fr**2).mean(1)); idx = np.where(r > max(60, 4 * np.percentile(r, 20)))[0]
    if not len(idx): return x
    runs, s0, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - p > 40: runs.append((s0, p)); s0 = i
        p = i
    runs.append((s0, p)); good = [q for q in runs if q[1] - q[0] >= 10] or runs; a, b = good[-1]
    return x[max(0, (a - 40) * 320): (b + 11) * 320]
items = []           # (set, id, toy, line, samples)
for s in ("d1", "d2"):
    L = open(f"{root}/{s}/lines.txt").read().splitlines()
    for i, l in enumerate(L, 1):
        for t in ("dyno", "sage", "penny"):
            f = f"{root}/{s}/{i:02d}-{t}.wav"
            if os.path.exists(f): items.append((s, i, t, l, cut(rd(f))))
rng = np.random.default_rng(7)
def pink(n):
    X = np.fft.rfft(rng.standard_normal(n)); f = np.arange(len(X)); f[0] = 1; return np.fft.irfft(X / np.sqrt(f), n).astype(np.float32)
def others(k, toy, n, me):
    """k other lines from the same toy's mic, speech parts only, laid end to end from a random point"""
    y = np.zeros(n, np.float32); pool = [j for j, it in enumerate(items) if it[2] == toy and j != me]
    for _ in range(k):
        seq = []; tot = 0
        while tot < n + 16000:
            x = items[pool[rng.integers(len(pool))]][4]; a, b = speech(x); seq.append(x[a:b]); tot += b - a
        z = np.concatenate(seq); o = rng.integers(0, len(z) - n); y += z[o:o+n]
    return y
def faster(x, r):
    n = int(len(x) / r); return np.interp(np.arange(n) * r, np.arange(len(x)), x).astype(np.float32)
def rir(rt, drr):
    n = int(rt * 16000); h = rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / n); h[:80] = 0
    h *= 10 ** (-drr / 20) / np.sqrt((h**2).sum()); h[0] = 1; return h.astype(np.float32)
conds = [("clean", None, None)] + [(f"echo{rt}s@{d}", "rev", (rt, d)) for rt, d in ((0.3, 0), (0.6, 0), (1.0, 0), (0.6, -6), (1.0, -6))] + [(f"{k}@{s}", k, s) for k in ("pink", "talker1", "babble6") for s in (20, 10, 5, 0)] + [("higher1.15", "up", 1.15), ("higher1.3", "up", 1.3)]
def mix(j, kind, val):
    x = items[j][4]
    if kind is None: return x
    if kind == "up": return faster(x, val)
    if kind == "rev":
        h = rir(*val); n = 1 << int(np.ceil(np.log2(len(x) + len(h)))); y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(h, n), n)[:len(x) + 8000].astype(np.float32); return y * (srms(x) / srms(y))
    nz = pink(len(x)) if kind == "pink" else others(1 if kind == "talker1" else 6, items[j][2], len(x), j)
    nz *= srms(x) / 10 ** (val / 20) / (np.sqrt((nz**2).mean()) + 1e-6)
    return x + nz
res = json.load(open(out)) if os.path.exists(out) else {}
for m in models:
    rec = make(m)
    for name, kind, val in [c for c in conds if not os.environ.get('CONDS') or c[0] in os.environ['CONDS'].split(',')]:
        rng = np.random.default_rng(7); rows = []; dt = []
        for j, (s, i, t, l, _) in enumerate(items):
            x = mix(j, kind, val); x = np.clip(x, -32768, 32767) / 32768.0
            st = rec.create_stream(); t0 = time.time(); (setattr(st, 'x', x.astype(np.float32)) if m.startswith('nano') else st.accept_waveform(16000, x.astype(np.float32))); rec.decode_stream(st); dt.append(time.time() - t0); h = st.result.text
            rows.append({"set": s, "id": i, "toy": t, "said": l, "heard": h.lower().strip(), "wer": round(wer(l, h), 3)})
        res[f"{m}|{name}"] = rows; json.dump(res, open(out, "w"))
        by = {t: np.mean([r["wer"] for r in rows if r["toy"] == t]) * 100 for t in ("penny", "dyno", "sage")}
        import resource; print(f"rss now {[l.split()[1] for l in open('/proc/self/status') if l.startswith('VmRSS')][0] } kB  {m + os.environ.get('NANO_Q', ''):15} {name:12} n={len(rows)} WER {np.mean([r['wer'] for r in rows])*100:5.1f}%  exact {np.mean([r['wer']==0 for r in rows])*100:3.0f}%  empty {sum(not r['heard'] for r in rows):3}  penny {by['penny']:5.1f} dyno {by['dyno']:5.1f} sage {by['sage']:5.1f}  {np.median(dt):.2f} s median / {np.percentile(dt, 90):.2f} p90 per line", flush=True)
