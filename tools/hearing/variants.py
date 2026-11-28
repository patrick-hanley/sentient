"""From the three mics' raw recordings of each line (record.sh): the utterance as the brain would cut it, in several processed
variants (one mic or the three combined by delay-and-sum, level, noise filter, a restart click added).

  python tools/hearing/variants.py <tag> <out dir>      then score the out dir on the Jetson with hear_eval.py / asr_eval.py
"""
import wave, sys, os, json, numpy as np
from scipy import signal
SR = 16000
def rd(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
def wr(f, x):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with wave.open(f, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(np.clip(x, -32768, 32767).astype("<i2").tobytes())
def frames(x, n=320): return x[:len(x)//n*n].reshape(-1, n)
def frms(x): return np.sqrt((frames(x)**2).mean(1)) + 1e-3
def speech_mask(x):
    r = frms(x); return r > max(60.0, 4 * np.percentile(r, 20))
def gcc(a, b, maxlag=8000):
    """lag (samples) by which b is late against a"""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    A, B = np.fft.rfft(a, n), np.fft.rfft(b, n); R = B * np.conj(A); R /= np.abs(R) + 1e-9
    c = np.fft.irfft(R, n); c = np.concatenate([c[-maxlag:], c[:maxlag + 1]])
    return int(c.argmax()) - maxlag, float(c.max() / (np.abs(c).mean() + 1e-12))
def shift(x, k):       # advance x by k samples (k>0: x was late)
    return np.concatenate([x[k:], np.zeros(k, x.dtype)]) if k >= 0 else np.concatenate([np.zeros(-k, x.dtype), x[:k]])
def norm_peak(x, peak=0.7): return x * (peak * 32767 / (np.abs(x).max() or 1.0))
def norm_rms(x, target=3000.0):
    m = speech_mask(x); r = frms(x); lv = np.sqrt((r[m]**2).mean()) if m.any() else r.max()
    y = x * (target / lv); return np.tanh(y / 30000.0) * 30000.0
HP = signal.butter(2, 100, "hp", fs=SR, output="sos")
def hp(x): return signal.sosfilt(HP, x)
def wiener(x, pre=0.6, floor=0.15, over=1.5):
    f, t, Z = signal.stft(x, SR, nperseg=512, noverlap=384)
    N = (np.abs(Z[:, : max(4, int(pre * SR / 128))])**2).mean(1, keepdims=True)
    P = np.abs(Z)**2; G = np.maximum(1 - over * N / (P + 1e-9), floor**2)**0.5
    G = signal.medfilt2d(G, (3, 3))
    return signal.istft(Z * G, SR, nperseg=512, noverlap=384)[1][:len(x)]
CLICK = None
def click(n=3200):
    t = np.arange(n) / SR
    return -9400 * (0.72 * np.exp(-t / 0.0015) + 0.14 * np.exp(-t / 0.012)) 
def cut(tag, k):
    mics = {t: rd(f"{tag}/{k:02d}-{t}.wav") for t in ("dyno", "sage", "penny")}
    n = min(len(v) for v in mics.values()); mics = {t: v[-n:] for t, v in mics.items()}
    ref = mics["penny"]; lags = {}
    for t in ("dyno", "sage"):
        lg, sc = gcc(ref, mics[t]); lags[t] = (lg, round(sc, 1)); mics[t] = shift(mics[t], lg)
    m = speech_mask(ref); idx = np.where(m)[0]
    # the longest run of speech frames, small gaps bridged (the line itself, not a stray noise)
    runs, s, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - p > 40: runs.append((s, p)); s = i
        p = i
    runs.append((s, p)); s, e = [r for r in runs if r[1] - r[0] >= 10][-1]
    a, b = max(0, (s - 50) * 320), min(n, (e + 11) * 320)
    return {t: v[a:b] for t, v in mics.items()}, lags, (s * 320 - a) / SR
def das(ms):
    """Delay-and-sum with fine alignment and weights amplitude / noise power (maximum-ratio)."""
    ref = ms[0]; out = np.zeros_like(ref); wsum = 0
    for x in ms:
        lg, sc = gcc(ref, x, 64) if x is not ref else (0, 99)
        x = shift(x, lg) if sc > 4 else x
        r = frms(x); m = speech_mask(x); sp = np.sqrt((r[m]**2).mean()) if m.any() else 0; nz = np.percentile(r, 20)
        w = sp / nz**2; out += w * x * (1.0 / max(sp, 1)) ; wsum += w
    return out / wsum * 1000
if __name__ == "__main__":
    tag = sys.argv[1]; out = sys.argv[2]
    lines = open(f"{tag}/lines.txt").read().splitlines(); meta = []
    for k, l in enumerate(lines, 1):
        try: u, lags, pre = cut(tag, k)
        except Exception as ex: print("skip", k, ex); continue
        st = {t: (round(float(np.sqrt((frms(v)[speech_mask(v)]**2).mean())) if speech_mask(v).any() else 0), round(float(np.percentile(frms(v), 20)), 1)) for t, v in u.items()}
        meta.append({"id": f"{tag}-{k:02d}", "line": l, "lags": lags, "level_noise": st, "dur": round(len(u["penny"]) / SR, 2)})
        i = f"{tag}-{k:02d}.wav"; p, d, s = u["penny"], u["dyno"], u["sage"]
        wr(f"{out}/A_penny_peak/{i}", norm_peak(p)); wr(f"{out}/A_dyno_peak/{i}", norm_peak(d)); wr(f"{out}/A_sage_peak/{i}", norm_peak(s))
        c = p.copy(); c[1600:1600 + 3200] += click(); wr(f"{out}/B_penny_click_peak/{i}", norm_peak(c))
        for tg in (800, 3000, 8000): wr(f"{out}/C_penny_rms{tg}/{i}", norm_rms(p, tg))
        wr(f"{out}/D_das3_rms3000/{i}", norm_rms(das([p, d, s])))
        wr(f"{out}/D_das_ds_rms3000/{i}", norm_rms(das([d, s])))
        wr(f"{out}/E_penny_hpwiener/{i}", norm_rms(wiener(hp(p))))
        wr(f"{out}/E_sage_hpwiener/{i}", norm_rms(wiener(hp(s))))
        wr(f"{out}/G_penny_trim/{i}", norm_rms(p[int(max(0, pre - 0.3) * SR):]))
        wr(f"{out}/raw_penny/{i}", p); wr(f"{out}/raw_dyno/{i}", d); wr(f"{out}/raw_sage/{i}", s)
    json.dump(meta, open(f"{out}/{tag}-meta.json", "w"), indent=0)
    for m in meta[:60]: print(m["id"], m["dur"], m["lags"], m["level_noise"], m["line"][:30])
