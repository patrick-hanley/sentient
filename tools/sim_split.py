"""What a pause that splits a sentence costs, and what CONT_REUSE_EARS saves: a timeline model, not a measurement.
Times are seconds after the child's LAST word. Assumptions (docs/hearing.md, Nov 28): the ears take 0.2-0.3 s on 2-4 s of speech
(fitted here as 0.12 + 0.04 s per second of audio), they start 0.2 s into the closing pause (EARS_EARLY_MS), the line ends after
END_SILENCE_MS of quiet. The rest of the reply (model, speech, playback) is the same either way and is left out.
Run: .venv/bin/python tools/sim_split.py"""
EARS_EARLY, END = 0.2, 0.4


def stt(audio_s: float) -> float:
    return 0.12 + 0.04 * audio_s


def words_ready(audio_s: float, early: bool) -> float:
    """When the turn has its words, counted from the last word."""
    return max(END, early_ready(audio_s)) if early else END + stt(audio_s)


def early_ready(audio_s: float) -> float:
    return EARS_EARLY + stt(audio_s)


if __name__ == "__main__":
    print(f"{'first':>6} {'rest':>6} | {'one sentence':>12} {'merged now':>11} {'merged, reuse':>14} {'saved':>6}")
    for first, rest in ((1.5, 1.5), (2.0, 2.5), (2.5, 4.0), (3.0, 1.0)):
        single = words_ready(first + rest, early=True)           # the same words with no pause: early ears on the whole line
        now = words_ready(first + rest + 0.25, early=False)      # merged: the early ears are not used, the ears read it all
        new = words_ready(rest, early=True)                      # merged, reuse: the first part is known, the early ears did the rest
        print(f"{first:5.1f}s {rest:5.1f}s | {single:11.2f}s {now:10.2f}s {new:13.2f}s {now - new:5.2f}s")
