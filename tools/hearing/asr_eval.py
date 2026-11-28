"""Word error rate and speed of local recognisers on the recorded lines.  asr_eval.py <root> <out.json> <model> <variant> [...]"""
import sys, os, json, time, wave, glob, re
import numpy as np, sherpa_onnx as so
D = os.environ.get("ASR_DIR", "/data/asr-trial") + "/"      # where the sherpa-onnx model folders were unpacked; TH = int(os.environ.get("TH", "2")); PRE = float(os.environ.get("PRE", "-1")); POST = float(os.environ.get("POST", "0.2")); GAIN = float(os.environ.get("GAIN", "0"))
def g(d, pat):
    f = sorted(glob.glob(D + d + "/" + pat)); return f[0] if f else ""
def make(name):
    if name.startswith("moonshine"):
        d = f"sherpa-onnx-{name}-en-int8"
        return so.OfflineRecognizer.from_moonshine(preprocessor=g(d, "preprocess.onnx"), encoder=g(d, "encode.int8.onnx"), uncached_decoder=g(d, "uncached_decode.int8.onnx"),
                                                   cached_decoder=g(d, "cached_decode.int8.onnx"), tokens=g(d, "tokens.txt"), num_threads=TH), False
    if name.startswith("whisper"):
        d = f"sherpa-onnx-{name}"; m = name.split("-")[1]
        return so.OfflineRecognizer.from_whisper(encoder=g(d, f"{m}-encoder.int8.onnx"), decoder=g(d, f"{m}-decoder.int8.onnx"), tokens=g(d, f"{m}-tokens.txt"), language="en", task="transcribe", num_threads=TH), False
    if name == "parakeet":
        d = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
        return so.OfflineRecognizer.from_transducer(encoder=g(d, "encoder.int8.onnx"), decoder=g(d, "decoder.int8.onnx"), joiner=g(d, "joiner.int8.onnx"), tokens=g(d, "tokens.txt"), model_type="nemo_transducer", num_threads=TH), False
    d = {"zip20": "/data/sentient/offline/asr/sherpa-onnx-streaming-zipformer-en-20M-2023-02-17", "zip0626": D + "sherpa-onnx-streaming-zipformer-en-2023-06-26",
         "kroko": D + "sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06", "fastconf": D + "sherpa-onnx-nemo-streaming-fast-conformer-transducer-en-80ms"}[name]
    pick = lambda k: (sorted(glob.glob(f"{d}/{k}*.int8.onnx")) or sorted(glob.glob(f"{d}/{k}*.onnx")))[0]
    enc, dec, joi = pick("encoder"), (sorted(glob.glob(f"{d}/decoder*.onnx")))[0], pick("joiner")
    return so.OnlineRecognizer.from_transducer(tokens=d + "/tokens.txt", encoder=enc, decoder=dec, joiner=joi, num_threads=TH, sample_rate=16000, feature_dim=80, decoding_method="greedy_search"), True
import re
FIX = {"dino": "dyno", "dinah": "dyno", "favourite": "favorite", "i'm": "im", "don't": "dont", "you're": "youre", "you'll": "youll"}
def words(s): return [FIX.get(w, w.replace("'", "")) for w in re.findall(r"[a-z0-9']+", s.lower())]
def wer(ref, hyp):
    r, h = words(ref), words(hyp); d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[-1] / max(1, len(r))
def load(root):
    L = {}
    for f in glob.glob(f"{root}/*-meta.json"):
        for m in json.load(open(f)): L[m["id"]] = m["line"]
    return L
root, out, model = sys.argv[1:4]; variants = sys.argv[4:]
L = load(root); ids = sorted(L); res = json.load(open(out)) if os.path.exists(out) else {}
rec, streaming = make(model)
for v in variants:
    rows = []
    for i in ids:
        w = wave.open(f"{root}/{v}/{i}.wav"); x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        if PRE >= 0:
            fr = x[:len(x)//320*320].reshape(-1, 320); r = np.sqrt((fr**2).mean(1)); m = np.where(r > max(60 / 32768, 4 * np.percentile(r, 20)))[0]
            if len(m): x = x[max(0, int(m[0] * 320 - PRE * 16000)): int(m[-1] * 320 + 320 + POST * 16000)]
        if GAIN: x = np.clip(x * GAIN / (np.abs(x).max() + 1e-9), -1, 1)
        t = time.time()
        if streaming:
            s = rec.create_stream(); x2 = np.concatenate([x, np.tile(x[:8000], 2)]); late = 0
            for k in range(0, len(x2) - 319, 320):
                s.accept_waveform(16000, x2[k:k+320])
                while rec.is_ready(s): rec.decode_stream(s)
            h = rec.get_result(s)
        else:
            s = rec.create_stream(); s.accept_waveform(16000, x); rec.decode_stream(s); h = s.result.text
        rows.append({"id": i, "said": L[i], "heard": h.lower().strip(), "wer": round(wer(L[i], h), 3), "t": round(time.time() - t, 3), "dur": round(len(x) / 16000, 2)})
    v = v + (f"~pre{PRE}" if PRE >= 0 else "") + (f"~g{GAIN}" if GAIN else ""); res[f"{model}|{v}"] = rows; json.dump(res, open(out, "w"))
    ww = [r["wer"] for r in rows]
    print(f"{model:16} {v:18} n={len(rows)} WER {np.mean(ww)*100:5.1f}%  exact {np.mean([a == 0 for a in ww])*100:4.0f}%  empty {sum(not r['heard'] for r in rows):2}  time {np.median([r['t'] for r in rows]):.2f}s (audio {np.median([r['dur'] for r in rows]):.1f}s)", flush=True)
