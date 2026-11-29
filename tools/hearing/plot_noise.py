"""Chart for docs/hearing.md -> docs/img/hearing-noise.png, from tools/hearing/noise.py's out.json (Parakeet rows).
  python tools/hearing/plot_noise.py [docs/private/hearing/noise/out.json]"""
import sys, json, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
R = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "docs/private/hearing/noise/out.json"))
w = lambda c: np.mean([r["wer"] for r in R[f"parakeet|{c}"]]) * 100
fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw=dict(width_ratios=[1.25, 1]))
snr = [20, 10, 5, 0]
for k, lab, c in (("pink", "steady noise", "#1f77b4"), ("babble6", "six other voices", "#ff7f0e"), ("talker1", "one other voice", "#d62728")):
    v = [w(f"{k}@{s}") for s in snr]; a.plot(range(4), v, "o-", color=c, label=lab)
    for i, y in enumerate(v): a.text(i, y + 2.5, f"{y:.0f}", ha="center", color=c, fontsize=9)
a.axhline(w("clean"), color="#888", ls="--", lw=1); a.text(3.05, w("clean") + 2, "nothing added: 2.6", ha="right", color="#666", fontsize=9)
a.set_xticks(range(4)); a.set_xticklabels(["20 dB quieter", "10 dB quieter", "5 dB quieter", "as loud"]); a.set_ylim(0, 125)
a.set_xlabel("the added sound against the child's voice"); a.set_ylabel("words wrong, % (extra words count)"); a.set_title("Noise and other voices"); a.legend(frameon=False, loc="upper left"); a.grid(alpha=.3)
bars = [("nothing\nadded", "clean", "#b0b0b0"), ("echo\n0.3 s", "echo0.3s@0", "#1f77b4"), ("echo\n0.6 s", "echo0.6s@0", "#1f77b4"), ("echo\n1.0 s", "echo1.0s@0", "#1f77b4"),
        ("0.6 s,\nfar", "echo0.6s@-6", "#1f77b4"), ("1.0 s,\nfar", "echo1.0s@-6", "#1f77b4"), ("voice\n+15%", "higher1.15", "#2ca02c"), ("voice\n+30%", "higher1.3", "#2ca02c")]
for i, (lab, k, c) in enumerate(bars):
    b.bar(i, w(k), color=c); b.text(i, w(k) + .4, f"{w(k):.1f}", ha="center", fontsize=9)
b.set_xticks(range(len(bars))); b.set_xticklabels([x[0] for x in bars], fontsize=8); b.set_ylim(0, 20); b.set_ylabel("words wrong, %"); b.set_title("Room echo and a higher voice"); b.grid(axis="y", alpha=.3)
plt.tight_layout(); plt.savefig("docs/img/hearing-noise.png", dpi=130); print("docs/img/hearing-noise.png")
