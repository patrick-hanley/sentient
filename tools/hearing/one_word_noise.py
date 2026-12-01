#!/usr/bin/env python3
"""The price of a lower MIN_SPEECH_MS: short non-speech bursts (knock, clap, cough-like, chair scrape, toy bump) in room noise
through brain.vad.Segmenter, offline. Reports how many open an utterance and what Parakeet writes for them.
    python tools/hearing/one_word_noise.py [--barge] [NAME=VALUE ...]"""
import sys, queue, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
import one_word as ow
from brain import config, hear, vad

FS = 16000
def burst(kind, rng, level):
    t = np.arange(int({"knock": .15, "clap": .08, "cough": .3, "scrape": .4, "bump": .2, "hum": .3}[kind] * FS)) / FS
    if kind == "knock": x = np.sin(2 * np.pi * 180 * t) * np.exp(-t * 25)
    elif kind == "clap": x = rng.standard_normal(len(t)) * np.exp(-t * 60)
    elif kind == "cough": x = rng.standard_normal(len(t)) * np.hanning(len(t))
    elif kind == "scrape": x = rng.standard_normal(len(t)) * (0.5 + 0.5 * np.sin(2 * np.pi * 9 * t))
    elif kind == "bump": x = np.sin(2 * np.pi * 90 * t) * np.exp(-t * 15) + 0.2 * rng.standard_normal(len(t)) * np.exp(-t * 30)
    else: x = np.sin(2 * np.pi * 220 * t) * np.hanning(len(t))   # a hummed note
    return x / (np.sqrt((x ** 2).mean()) or 1) * level

def main():
    args = sys.argv[1:]; barge = "--barge" in args
    for o in [a for a in args if "=" in a]:
        k, v = o.split("="); setattr(config, k, type(getattr(config, k))(float(v)))
    import sherpa_onnx
    d = str(ow.MODEL) + "/"
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=d + "encoder.int8.onnx", decoder=d + "decoder.int8.onnx", joiner=d + "joiner.int8.onnx", tokens=d + "tokens.txt", model_type="nemo_transducer", num_threads=4)
    rng = np.random.default_rng(3); res = {}
    for kind in ["knock", "clap", "cough", "scrape", "bump", "hum"]:
        for rep in range(10):
            pcm = np.concatenate([ow.noise(3 * FS, 30, rng), burst(kind, rng, 1200) + ow.noise(int({"knock": .15, "clap": .08, "cough": .3, "scrape": .4, "bump": .2, "hum": .3}[kind] * FS), 30, rng), ow.noise(int(1.6 * FS), 30, rng)]).astype(np.int16)
            utts, _ = ow.run_seg(pcm, barge)
            txt = ""
            if utts:
                x = hear.level(hear.trim(utts[0].pcm))
                if len(x) >= .2 * FS:
                    s = rec.create_stream(); s.accept_waveform(FS, x); rec.decode_stream(s); txt = s.result.text.strip()
            r = res.setdefault(kind, [0, []]); r[0] += bool(utts); r[1] += [txt] if txt else []
    print(f"MIN_SPEECH_MS={config.MIN_SPEECH_MS} barge={barge}")
    for k, (n, t) in res.items(): print(f"  {k:7s} opened {n}/10  words: {t[:4]}")
main()
