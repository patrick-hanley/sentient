"""Charts for docs/hearing.md -> docs/img/hearing-words.png and docs/img/hearing-lag.png

  python tools/hearing/plot_hearing.py

Numbers: 71 lines spoken by the Mac to the three toys and recorded from each mic (tools/hearing/record.sh), scored on the
Jetson (asr_eval.py, hear_eval.py); reply lag from the brain's log over the 38-line spoken test (latsum.py), Nov 28.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

IMG = Path(__file__).resolve().parents[2] / "docs" / "img"
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, GREY = "#2a78d6", "#eb6834", "#b9b8b2"

# words wrong, %: (Penny's mic, Dyno's, Sage's); seconds per sentence on the Jetson CPU (Gemma: extra time to its first word)
EARS = [("Small streaming recogniser\n(the old check on Gemma)", (72.8, 75.2, 75.7), "as it speaks"),
        ("Gemma 4 E2B hearing the audio\n(how the toys heard until now)", (20.8, 26.0, 28.5), "0.6 s"),
        ("Whisper tiny.en", (12.0, None, None), "0.4 s"),
        ("Moonshine tiny", (13.0, 16.3, 18.6), "0.1 s"),
        ("Moonshine base", (8.6, 7.6, 8.9), "0.2 s"),
        ("Whisper base.en", (6.2, None, None), "0.7 s"),
        ("Parakeet TDT 0.6b v2\n(the toys' ears now)", (3.0, 1.3, 3.0), "0.2 s")]

# milliseconds from the child's last word to the toy's first word, medians over the spoken test
STAGES = ["Waiting to be sure the child has stopped", "Writing the words down", "Model: to its first word", "Model: to the end of its first sentence",
          "Making the voice", "A \"Hmm!\" plays first (answer came after 2.5 s)", "To the toy's speaker"]
COLORS = ["#b9b8b2", "#7a5cd6", "#2a78d6", "#6aa7ea", "#eb6834", "#d9c15a", "#52514e"]
LAG = {}      # filled in below: name -> list of ms per stage


def style(ax):
    ax.set_facecolor(SURFACE)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_axisbelow(True)


def words():
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11})
    fig, ax = plt.subplots(figsize=(9.6, 5.2), dpi=160, facecolor=SURFACE)
    style(ax)
    n = len(EARS)
    for i, (name, mics, secs) in enumerate(EARS):
        y = n - 1 - i
        got = [m for m in mics if m is not None]
        ax.plot([min(got), max(got)], [y, y], color=GREY, lw=2, zorder=1, solid_capstyle="round")
        for m, c, lab in zip(mics, (ORANGE, BLUE, "#3d9a6b"), ("Penny's mic (loudest)", "Dyno's mic", "Sage's mic (quietest)")):
            if m is not None:
                ax.scatter([m], [y], s=80, color=c, zorder=3, edgecolors=SURFACE, linewidths=1.5, label=lab if i == 1 else None)
        ax.annotate(f"{min(got):.0f}-{max(got):.0f}%" if len(got) > 1 and max(got) - min(got) >= 1 else f"{got[0]:.0f}%", (max(got), y),
                    xytext=(10, 0), textcoords="offset points", va="center", color=INK, fontsize=10.5)
        ax.annotate(secs, (100, y), xytext=(0, 0), textcoords="offset points", va="center", ha="right", color=MUTED, fontsize=9.5)
    ax.set_yticks(range(n))
    ax.set_yticklabels([e[0] for e in reversed(EARS)], color=INK)
    ax.set_xlim(0, 100)
    ax.set_ylim(-0.6, n - 0.2)
    ax.set_xticks(range(0, 81, 20))
    ax.set_xticklabels([f"{v}%" for v in range(0, 81, 20)], color=MUTED)
    ax.xaxis.grid(True, color=GRID, lw=1)
    ax.set_xlabel("Words heard wrong (lower is better)", color=MUTED)
    ax.annotate("time per\nsentence", (100, n - 0.45), ha="right", va="center", color=MUTED, fontsize=9)
    fig.suptitle("A dedicated recogniser hears the toys' mics far better than the language model", x=0.012, y=0.975, ha="left",
                 fontsize=13.5, color=INK, fontweight="bold")
    fig.text(0.012, 0.905, "71 lines spoken by the Mac to the three toys, each mic scored by itself, on the Jetson (Gemma: 36 of the lines)",
             ha="left", color=MUTED, fontsize=10)
    ax.legend(loc="lower right", bbox_to_anchor=(0.9, 0.3), frameon=False, labelcolor=INK, handletextpad=0.2)
    fig.subplots_adjust(left=0.30, right=0.97, top=0.85, bottom=0.12)
    fig.savefig(IMG / "hearing-words.png", facecolor=SURFACE)
    print(IMG / "hearing-words.png")


def lag():
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11})
    fig, ax = plt.subplots(figsize=(9.6, 3.9), dpi=160, facecolor=SURFACE)
    style(ax)
    names = list(LAG)
    for i, name in enumerate(names):
        y, left = len(names) - 1 - i, 0
        for j, ms in enumerate(LAG[name]):
            if ms:
                ax.barh(y, ms, left=left, height=0.5, color=COLORS[j], edgecolor=SURFACE, linewidth=2, label=STAGES[j] if STAGES[j] not in ax.get_legend_handles_labels()[1] else None)
                if ms >= 190:
                    ax.text(left + ms / 2, y, f"{ms / 1000:.1f}", ha="center", va="center", color=SURFACE if j not in (0, 5) else INK, fontsize=9.5)
                left += ms
        ax.annotate(f"{left / 1000:.1f} s", (left, y), xytext=(8, 0), textcoords="offset points", va="center", color=INK, fontsize=11, fontweight="bold")
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(list(reversed(names)), color=INK)
    ax.set_xlim(0, 4600)
    ax.set_ylim(-0.6, len(names) - 0.4)
    ax.set_xticks(range(0, 4001, 1000))
    ax.set_xticklabels([f"{v // 1000} s" for v in range(0, 4001, 1000)], color=MUTED)
    ax.xaxis.grid(True, color=GRID, lw=1)
    ax.set_xlabel("From the child's last word to the toy's first word (median of the spoken test)", color=MUTED)
    fig.suptitle("The toys now start their answer about two seconds sooner", x=0.012, y=0.975, ha="left", fontsize=13.5, color=INK, fontweight="bold")
    fig.text(0.012, 0.895, "Same 38 spoken lines, same day, same language model (stock Gemma 4 E2B on the Jetson)", ha="left", color=MUTED, fontsize=10)
    ax.legend(loc="upper center", bbox_to_anchor=(0.42, -0.26), frameon=False, ncols=2, labelcolor=INK, fontsize=9.5, handlelength=1.2, columnspacing=1.4)
    fig.subplots_adjust(left=0.20, right=0.97, top=0.82, bottom=0.42)
    fig.savefig(IMG / "hearing-lag.png", facecolor=SURFACE)
    print(IMG / "hearing-lag.png")


LAG.update({
    # run L0 (SENTIENT_EARS=0, 0.5 s wait) and run L5 (the defaults after Nov 28); differences of the median milestones
    "Before: Gemma hears\nthe audio itself": [505, 0, 1445, 443, 704, 914, 150],
    "After: ears first,\ntext to Gemma": [439, 88, 301, 362, 544, 0, 160],
})

if __name__ == "__main__":
    words()
    lag()
