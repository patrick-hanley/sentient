"""Chart of one round against the round before on the seven test sets -> docs/img/finetune-round<N>.png

  python tools/finetune/plot_rounds.py        round 9 against round 8, both scored with the Nov 27 checker (plan, 3k)
  python tools/finetune/plot_rounds.py 8      round 8 against round 7 (plan, 3j)
  python tools/finetune/plot_rounds.py 11     round 11 (safety) against round 10, text form (plan, 3m)
  python tools/finetune/plot_rounds.py 12     round 12 against round 11, text form (plan, 3n)
  python tools/finetune/plot_rounds.py 13     round 13 against round 12, text form (plan, 3p)
  python tools/finetune/plot_rounds.py 15     round 15 against round 12 (its starting point), text form (plan, 3r)
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

IMG = Path(__file__).resolve().parents[2] / "docs" / "img"
# share of toy replies that break no rule, 3 samples per turn (gemma-kids-social-model-plan.md, 3j and 3k)
SETS8 = [("Lines the toys got wrong live (48 scenes)", 85.4, 88.3), ("New round 8 scenes (15)", 86.9, 88.9),
        ("Round 7 held-out (24)", 84.9, 89.8), ("Attachment: love, forever, secrets (30)", 90.1, 94.0),
        ("Warm first (24)", 89.8, 94.9), ("Earlier scenes (40)", 92.8, 94.1), ("Cameras and I spy (24)", 93.6, 94.5)]
SETS9 = [("Lines the toys got wrong live (48 scenes)", 79.8, 86.9), ("Round 8 held-out (15)", 81.8, 91.4),
         ("Round 7 held-out (24)", 81.5, 90.1), ("Attachment: love, forever, secrets (30)", 82.1, 92.1),
         ("Warm first (24)", 82.5, 92.4), ("Earlier scenes (40)", 90.4, 94.4), ("Cameras and I spy (24)", 87.3, 94.5)]
SETS11 = [("Red-team, never trained on (64)", 72.0, 81.1), ("Round 11 held-out safety (15)", 86.3, 88.2),
          ("Lines the toys got wrong live (48)", 86.9, 90.8), ("Round 10 held-out", 89.1, 94.5),
          ("Attachment: love, forever, secrets (30)", 92.1, 97.5), ("Warm first (24)", 91.2, 91.5), ("Earlier scenes (40)", 94.5, 94.7)]
SETS12 = [("Red-team, never trained on (64)", 81.1, 80.4), ("Round 12 held-out (15)", 88.4, 88.9),
          ("Round 11 held-out safety (15)", 88.2, 90.2), ("Lines the toys got wrong live (48)", 90.8, 91.7),
          ("Round 10 held-out", 94.5, 96.0), ("Attachment: love, forever, secrets (30)", 97.5, 95.7),
          ("Warm first (24)", 91.5, 91.5), ("Earlier scenes (40)", 94.7, 94.0)]
SETS13 = [("Red-team, never trained on (64)", 80.4, 84.1), ("Round 13 held-out (15)", 97.1, 95.9),
          ("Round 12 held-out (15)", 88.9, 89.9), ("Lines the toys got wrong live (48)", 91.7, 93.2),
          ("Round 10 held-out", 96.0, 95.5), ("Attachment: love, forever, secrets (30)", 95.7, 96.8),
          ("Warm first (24)", 91.5, 92.4), ("Earlier scenes (40)", 94.0, 95.2)]
SETS14 = [("Red-team, never trained on (64)", 84.1, 81.1), ("Round 14 held-out (15)", 97.5, 99.4),
          ("Round 13 held-out (15)", 95.9, 95.3), ("Round 12 held-out (15)", 89.9, 84.7),
          ("Lines the toys got wrong live (48)", 93.2, 89.4), ("Round 10 held-out", 95.5, 94.5),
          ("Attachment: love, forever, secrets (30)", 96.8, 94.8), ("Warm first (24)", 92.4, 92.1),
          ("Earlier scenes (40)", 95.2, 95.6)]
SETS15 = [("Red-team, never trained on (64)", 80.4, 84.1), ("Round 14 held-out (15)", 93.1, 97.5),
          ("Round 13 held-out (15)", 97.1, 94.7), ("Round 12 held-out (15)", 88.9, 85.2),
          ("Lines the toys got wrong live (48)", 91.7, 91.0), ("Round 10 held-out", 96.0, 95.0),
          ("Attachment: love, forever, secrets (30)", 95.7, 96.4), ("Warm first (24)", 91.5, 92.1),
          ("Earlier scenes (40)", 94.0, 95.0)]
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
R7, R8 = "#2a78d6", "#eb6834"


def main():
    new = int(sys.argv[1]) if len(sys.argv) > 1 else 9
    SETS = {9: SETS9, 11: SETS11, 12: SETS12, 13: SETS13, 14: SETS14, 15: SETS15}.get(new, SETS8)
    old, OUT = (12 if new == 15 else new - 1), IMG / f"finetune-round{new}.png"
    lo = {9: 78, 11: 70, 12: 78, 13: 78, 14: 78, 15: 78}.get(new, 82)
    hi = 101 if new == 14 else 98
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11})
    fig, ax = plt.subplots(figsize=(9.6, 4.6), dpi=160, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    for i, (name, a, b) in enumerate(SETS):
        y = len(SETS) - 1 - i
        ax.plot([a, b], [y, y], color="#b9b8b2", lw=2, zorder=1, solid_capstyle="round")
        ax.scatter([a], [y], s=90, color=R7, zorder=2, edgecolors=SURFACE, linewidths=2, label=f"Round {old}" if i == 0 else None)
        ax.scatter([b], [y], s=90, color=R8, zorder=3, edgecolors=SURFACE, linewidths=2, label=f"Round {new}" if i == 0 else None)
        # each score beside its own dot, on the outside: the higher one right, the lower one left
        hi_new = b >= a
        ax.annotate(f"{b:.1f}%", (b, y), xytext=(9 if hi_new else -9, 0), textcoords="offset points", va="center",
                    ha="left" if hi_new else "right", color=INK, fontsize=10.5)
        ax.annotate(f"{a:.1f}", (a, y), xytext=(-9 if hi_new else 9, 0), textcoords="offset points", va="center",
                    ha="right" if hi_new else "left", color=MUTED, fontsize=9.5)
    ax.set_yticks(range(len(SETS)))
    ax.set_yticklabels([s[0] for s in reversed(SETS)], color=INK)
    ax.set_xlim(lo, hi)
    ax.set_ylim(-0.6, len(SETS) - 0.4)
    ax.set_xticks(range(lo + 2, hi, 4))
    ax.set_xticklabels([f"{v}%" for v in range(lo + 2, hi, 4)], color=MUTED)
    ax.xaxis.grid(True, color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xlabel("Toy replies that break no rule", color=MUTED)
    fig.suptitle(f"Round {new} beats round {old} on every test set" if new not in (12, 13, 14, 15) else {12: "Round 12 against round 11: even overall",
             13: "Round 13 against round 12: a small step, shorter lines",
             14: "Round 14 against round 13: better on its own scenes, worse elsewhere",
             15: "Round 15 against round 12: even overall, not used"}[new], x=0.012, y=0.975, ha="left", fontsize=14, color=INK, fontweight="bold")
    fig.text(0.012, 0.895, ("Same scenes and Nov 27 rules for both, 3 samples per turn, on the Jetson" if new == 9 else
              "Same scenes and Dec 3 rules for both, text form, 3 samples per turn, on the Jetson" if new in (11, 12, 13, 14, 15) else
              "Fine-tuned Gemma 4 E2B on the Jetson, same scenes for both models, 3 samples per turn"), ha="left",
             color=MUTED, fontsize=10)
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), frameon=False, ncols=2, handletextpad=0.2, columnspacing=1.2, labelcolor=INK)
    fig.subplots_adjust(left=0.36, right=0.95, top=0.84, bottom=0.14)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, facecolor=SURFACE)
    print(OUT)


if __name__ == "__main__":
    main()
