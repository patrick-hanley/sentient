"""Chart for docs/hearing.md -> docs/img/hearing-micgain.png: each toy's mic with firmware 3.9 gain and 3.10 gain.

  python tools/hearing/plot_micgain.py [folder with p0-<toy>.wav (3.9 gain) and new-<toy>.wav (3.10 gain)]
The recordings are the same clip played from the Mac: 5 s of speech, then quiet. They stay in docs/private (git-ignored).
"""
import sys, wave, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
D = sys.argv[1] if len(sys.argv) > 1 else "docs/private/hearing/fw"
def rd(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
def spec(x, n=1024):
    fr = x[:len(x)//n*n].reshape(-1, n) * np.hanning(n); P = (abs(np.fft.rfft(fr))**2).mean(0) / (n * n / 4)
    return np.fft.rfftfreq(n, 1/16000), 10 * np.log10(P + 1e-12)
def lv(x):
    fr = x[:len(x)//320*320].reshape(-1, 320); r = np.sqrt(((fr - fr.mean(1, keepdims=True))**2).mean(1)); r.sort()
    return r[-len(r)//4:].mean(), r[:len(r)//5].mean()
fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2))
OLD, NEW = "#b0b0b0", "#1f77b4"
f, p = spec(rd(f"{D}/p0-penny.wav")[-40000:]); a.semilogx(f[2:], p[2:], color=OLD, label="3.9: all gain digital")
f, p = spec(rd(f"{D}/new-penny.wav")[-40000:]); a.semilogx(f[2:], p[2:], color=NEW, label="3.10: 24 dB analog, rumble filter")
a.set_title("Penny's mic in a quiet room: noise by frequency"); a.set_xlabel("Hz"); a.set_ylabel("dB (per bin, 16-bit counts)"); a.legend(frameon=False); a.grid(alpha=.3)
toys = ["penny", "dyno", "sage"]; w = 0.38
for i, t in enumerate(toys):
    for k, (tag, c) in enumerate((("p0", OLD), ("new", NEW))):
        s, n = lv(rd(f"{D}/{tag}-{t}.wav")); v = 20 * np.log10(s / n)
        b.bar(i + (k - .5) * w, v, w, color=c); b.text(i + (k - .5) * w, v + .5, f"{v:.0f}", ha="center")
b.set_xticks(range(3)); b.set_xticklabels([t.capitalize() for t in toys]); b.set_ylabel("speech over noise floor, dB"); b.set_ylim(0, 55)
b.set_title("Same clip, same loudness: speech over noise"); b.grid(axis="y", alpha=.3)
plt.tight_layout(); plt.savefig("docs/img/hearing-micgain.png", dpi=130); print("docs/img/hearing-micgain.png")
