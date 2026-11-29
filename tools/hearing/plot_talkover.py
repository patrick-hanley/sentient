"""Sample and chart for the README and docs/aec.md: one toy talks, the Mac speaks a child's line over it, another toy listens.

  python tools/hearing/plot_talkover.py [folder] [trial]
The folder (docs/private/hearing/talkover, git-ignored) holds wav/<trial>-raw.wav (the listener's mic, what the brain gets with
cancellation off) and wav/<trial>-out.wav (the same moment after the canceller), plus rows.json from score.py.
Writes docs/audio/talkover-without-cancellation.wav, docs/audio/talkover-with-cancellation.wav (both with the same gain) and
docs/img/aec-talkover.png. The voices are synthetic: the toy's own voice and the Mac's `say`."""
import sys, json, wave, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
D = sys.argv[1] if len(sys.argv) > 1 else "docs/private/hearing/talkover"; T = sys.argv[2] if len(sys.argv) > 2 else "23-sage-dyno"
def rd(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
def wr(f, x):
    with wave.open(f, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(np.clip(x, -32767, 32767).astype("<i2").tobytes())
raw, out = rd(f"{D}/wav/{T}-raw.wav"), rd(f"{D}/wav/{T}-out.wav")
g = 0.8 * 32767 / np.percentile(abs(raw), 99.95)                     # one gain for both, so the difference heard is the canceller's
wr("docs/audio/talkover-without-cancellation.wav", raw * g); wr("docs/audio/talkover-with-cancellation.wav", out * g)
rows = json.load(open(f"{D}/rows.json")); k, a, b = T.split("-"); r = next(x for x in rows if x["k"] == k and x["listener"] == b)
def sg(x, n=512, h=128):
    i = np.arange(0, len(x) - n, h); S = abs(np.fft.rfft(np.stack([x[j:j+n] for j in i]) * np.hanning(n))); return 20 * np.log10(S.T + 1)
fig, ax = plt.subplots(2, 1, figsize=(11, 5.6), sharex=True)
for a_, x, title, heard in ((ax[0], raw, "Without cancellation: the listening toy's mic", r["raw"]), (ax[1], out, "With cancellation: the same moment", r["out"])):
    S = sg(x); a_.imshow(S, origin="lower", aspect="auto", extent=(0, len(x) / 16000, 0, 8), vmin=25, vmax=85, cmap="magma")
    a_.set_ylabel("kHz"); a_.set_title(title, loc="left", fontsize=11)
    t = heard if len(heard) < 118 else heard[:115] + "..."
    a_.text(0.01, 0.9, f"heard: \"{t}\"", transform=a_.transAxes, color="white", fontsize=9, va="top", bbox=dict(facecolor="black", alpha=.55, lw=0, pad=3))
ax[1].set_xlabel(f"seconds  ({a.capitalize()} talks, the child says \"{r['child']}\", {b.capitalize()} listens)")
plt.tight_layout(); plt.savefig("docs/img/aec-talkover.png", dpi=130); print("docs/img/aec-talkover.png", r["raw"][:60], "|", r["out"])
