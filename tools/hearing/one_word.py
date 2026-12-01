#!/usr/bin/env python3
"""One-word child answers ("yes", "five", "Penny") through the brain's segmenter and the ears, offline. Nothing is played.

Each answer is made with Mac `say -o` (to a file, silent) in several voices, scaled to a toy-mic level (voiced RMS ~VOICE), put
between room noise (NOISE RMS), and fed to brain.vad.Segmenter 20 ms at a time with the brain's thresholds, as the brain does. A
clip the segmenter emits is handed to Parakeet the way brain/hear.py does (trim, level, decode). Reported per setting: clips
dropped by the segmenter, emitted, words right / wrong. Run: python tools/hearing/one_word.py [--noise 30] [--voice 700]
[NAME=VALUE ...] where NAME is a brain.config attribute (MIN_SPEECH_MS=250 ...). --barge sets the 'just cut a toy off' window.
"""
import argparse, json, queue, re, subprocess, sys, tempfile, time, wave
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from brain import config, hear, vad  # noqa: E402

FS = 16000
WORDS = ["yes", "no", "yeah", "yep", "nope", "uh-huh", "nah", "okay", "five", "ten", "seven", "two", "twelve", "blue", "red", "green",
         "Penny", "Dyno", "Sage", "cat", "dog", "pizza", "maybe", "sure", "me", "I do", "I don't", "not really", "no thanks", "I know",
         "me too", "a dog", "it's blue", "forty two", "true", "false", "hello", "bye", "stop", "why", "more", "again"]
VOICES = [("Samantha", 170), ("Daniel", 175), ("Karen", 165), ("Moira", 160)]
MODEL = Path.home() / "models/parakeet"
CACHE = Path(tempfile.gettempdir()) / "one_word_cache"


def synth(text, voice, rate):
    CACHE.mkdir(exist_ok=True)
    f = CACHE / (re.sub(r"\W+", "_", f"{voice}_{rate}_{text}") + ".wav")
    if not f.exists():
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(f), "--data-format=LEI16@16000", text], check=True)
    with wave.open(str(f)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32)


def noise(n, rms, rng):
    x = rng.standard_normal(n).astype(np.float32)
    from scipy.signal import lfilter
    y = lfilter([0.15], [1, -0.85], x)   # one-pole low-pass: room rumble, not white hiss
    return y / (y.std() or 1) * rms


def scene(word_pcm, voice_rms, noise_rms, rng):
    w = word_pcm.copy()
    on = np.abs(w) > 0.02 * np.abs(w).max()
    w *= voice_rms / (np.sqrt((w[on] ** 2).mean()) or 1)
    lead, tail = noise(int(3.0 * FS), noise_rms, rng), noise(int(1.6 * FS), noise_rms, rng)
    mid = w + noise(len(w), noise_rms, rng)
    return np.clip(np.concatenate([lead, mid, tail]), -32768, 32767).astype(np.int16), int(on.sum() / 320)


def run_seg(pcm, barge):
    q = queue.Queue(); s = vad.Segmenter("t", q)
    if barge:
        s.short_until = time.monotonic() + 3600
    peak = 0
    for i in range(0, len(pcm) - 319, 320):
        s.feed(pcm[i:i + 320])
        if s.active:
            peak = max(peak, s.voiced)
    out = []
    while not q.empty():
        out.append(q.get())
    return out, peak * 20


def norm(t):
    return re.sub(r"[^a-z0-9 ]", "", t.lower().replace("-", " ").replace("uh huh", "uhhuh")).strip()


NUM = {"5": "five", "10": "ten", "7": "seven", "2": "two", "12": "twelve", "42": "forty two", "40": "forty"}


def right(ref, hyp):
    r, h = norm(ref), norm(hyp)
    h = " ".join(NUM.get(w, w) for w in h.split())
    if r == h:
        return True
    alt = {"okay": {"ok"}, "uhhuh": {"uhhuh", "uh huh", "mhm", "mm hmm"}, "nope": {"nope", "no"}, "yeah": {"yeah", "yes", "yea"},
           "yep": {"yep", "yup", "yes"}, "nah": {"nah", "no", "na"}, "penny": {"penny"}, "dyno": {"dino", "dyno", "dinah"},
           "sage": {"sage"}, "forty two": {"forty two", "42"}}
    return h in alt.get(r, set()) or h.replace(" ", "") == r.replace(" ", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise", type=float, default=30.0); ap.add_argument("--voice", type=float, default=700.0)
    ap.add_argument("--barge", action="store_true"); ap.add_argument("--json"); ap.add_argument("--noise-only", action="store_true")
    ap.add_argument("overrides", nargs="*")
    a = ap.parse_args()
    for o in a.overrides:
        k, v = o.split("="); setattr(config, k, type(getattr(config, k))(float(v)) if not isinstance(getattr(config, k), bool) else v == "1")
    import sherpa_onnx
    d = str(MODEL) + "/"
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=d + "encoder.int8.onnx", decoder=d + "decoder.int8.onnx",
                                                        joiner=d + "joiner.int8.onnx", tokens=d + "tokens.txt", model_type="nemo_transducer", num_threads=4)

    def asr(pcm):
        x = hear.level(hear.trim(pcm))
        if len(x) < 0.2 * FS:
            return ""
        s = rec.create_stream(); s.accept_waveform(FS, x); rec.decode_stream(s)
        return s.result.text.strip()

    rng = np.random.default_rng(7)
    rows = []
    for text in WORDS:
        for voice, rate in VOICES:
            pcm, vframes = scene(synth(text, voice, rate), a.voice, a.noise, rng)
            utts, peak_ms = run_seg(pcm, a.barge)
            hyp = asr(utts[0].pcm) if utts else None
            rows.append({"word": text, "voice": voice, "voiced_ms": vframes * 20, "seg_ms": peak_ms, "emitted": bool(utts), "heard": hyp,
                         "ok": bool(utts) and right(text, hyp or "")})
    n = len(rows); em = sum(r["emitted"] for r in rows); ok = sum(r["ok"] for r in rows)
    print(f"noise={a.noise} voice={a.voice} barge={a.barge} {a.overrides}")
    print(f"clips {n}  dropped by segmenter {n - em}  emitted {em}  emitted but wrong/empty {em - ok}  right {ok}")
    drop = sorted({r['word'] for r in rows if not r['emitted']}); print("dropped words:", drop)
    wrong = [(r['word'], r['voice'], r['heard']) for r in rows if r['emitted'] and not r['ok']]
    print("wrong:", wrong)
    ms = [r["seg_ms"] for r in rows]; print("segmenter-voiced ms: median %d  p10 %d  p90 %d" % (np.median(ms), *np.percentile(ms, [10, 90])))
    if a.json:
        json.dump(rows, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
