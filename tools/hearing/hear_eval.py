"""Hearing score of processed mic audio: Gemma (the brain's own backend and prompt) and the fast recogniser. Jetson, brain stopped.
  hear_eval.py gemma <root> <out.json> <variant> [...]   [EVERY=2] [AUDIO=gpu]
  hear_eval.py ears  <root> <out.json> <variant> [...]   [GAIN=target rms]"""
import sys, os, re, json, time, wave, glob
import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
from brain import config
TURN = ("[TOYS HERE] DYNO, SAGE, PENNY (only these toys may speak)\n[SCENE] All cameras are off; a toy looks only when the child asks.\n"
        "[HEARD BY] PENNY (closest to the child).\nThe child just spoke (audio attached). Reply.")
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
mode, root, out = sys.argv[1:4]; variants = sys.argv[4:]
L = load(root); ids = sorted(L)[::int(os.environ.get("EVERY", "1"))]
res = json.load(open(out)) if os.path.exists(out) else {}
if mode == "gemma":
    from brain import llm
    from brain.director import system_prompt
    if os.environ.get("AUDIO") == "gpu":
        import litert_lm as lm
        _E = lm.Engine
        def E(path, **kw): kw["audio_backend"] = lm.Backend.GPU(); return _E(path, **kw)
        lm.Engine = E
    b = llm.LiteRTBackend(system_prompt()); b.warm()
    for v in variants:
        rows = []
        for i in ids:
            f = os.path.abspath(f"{root}/{v}/{i}.wav")
            if not os.path.exists(f): continue
            b.warm(); t = time.time(); t1 = None; o = ""
            for d in b.stream(TURN, wav=f):
                t1 = t1 or time.time() - t; o += d
            m = re.search(r"HEARD:\s*(.*)", o); h = m.group(1).strip() if m else ""
            rows.append({"id": i, "said": L[i], "heard": h, "wer": round(wer(L[i], h), 3), "t1": round(t1 or 0, 3), "tt": round(time.time() - t, 3)})
        key = v + os.environ.get("TAG", "")
        res[key] = rows; json.dump(res, open(out, "w"))
        w = [r["wer"] for r in rows]
        print(f"{key:26} n={len(rows)} WER {np.mean(w)*100:5.1f}%  exact {np.mean([x == 0 for x in w])*100:4.0f}%  empty {sum(not r['heard'] for r in rows):2}  first token {np.median([r['t1'] for r in rows]):.2f}s  all {np.median([r['tt'] for r in rows]):.2f}s", flush=True)
else:
    from brain import storyears
    E = storyears.StoryEars(lambda *a: None, lambda: False)
    gain = float(os.environ.get("GAIN", "0"))
    for v in variants:
        rows = []
        for i in ids:
            f = f"{root}/{v}/{i}.wav"
            if not os.path.exists(f): continue
            w = wave.open(f); x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
            if gain:
                fr = x[:len(x)//320*320].reshape(-1, 320); r = np.sqrt((fr**2).mean(1)); m = r > max(60, 4 * np.percentile(r, 20))
                x = np.clip(x * gain / (np.sqrt((r[m]**2).mean()) if m.any() else 1), -32768, 32767)
            x = np.concatenate([x, np.tile(x[:8000], 3)[:20000]])      # the room's own quiet after the line
            s = E.rec.create_stream()
            for k in range(0, len(x) - 319, 320):
                s.accept_waveform(16000, x[k:k+320] / 32768.0)
                while E.rec.is_ready(s): E.rec.decode_stream(s)
            h = E.rec.get_result(s).lower()
            rows.append({"id": i, "said": L[i], "heard": h, "wer": round(wer(L[i], h), 3)})
        key = v + (f"@{gain:.0f}" if gain else "")
        res[key] = rows; json.dump(res, open(out, "w"))
        w = [r["wer"] for r in rows]; rec = np.mean([np.mean([a in words(r["heard"]) for a in words(r["said"])]) for r in rows])
        print(f"{key:26} n={len(rows)} WER {np.mean(w)*100:5.1f}%  words found {rec*100:4.0f}%  empty {sum(not r['heard'] for r in rows):2}", flush=True)
