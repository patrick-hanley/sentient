"""The toys' ears: a local speech recogniser writes down what the child said, and the language model gets the words as text.

Measured Nov 28 on 71 lines spoken to the three toys (docs/hearing.md): Gemma's own hearing got 21-29% of the words wrong,
depending on the mic, and its first line came 1.6 s after the audio went in. Parakeet (NVIDIA parakeet-tdt-0.6b-v2, int8, through
sherpa-onnx on the CPU) got 1-3% wrong on any of the three mics in 0.2-0.3 s, and Gemma's first line from text comes after 0.5 s.

Model: offline/asr/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 (k2-fsa/sherpa-onnx releases, asr-models). Missing model or
library: the ears are off and the language model hears the audio itself, as before. Audio stays in RAM; no words are logged here.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from . import config

log = logging.getLogger("hear")


def trim(pcm: np.ndarray, pre_s: float = 0.15, post_s: float = 0.25) -> np.ndarray:
    """The spoken part of an utterance, with a little quiet around it (the segmenter keeps a whole second before the first word)."""
    x = np.asarray(pcm, dtype=np.float32)
    n = len(x) // 320
    if n < 3:
        return x
    r = np.sqrt((x[:n * 320].reshape(n, 320) ** 2).mean(1))
    loud = np.where(r > max(60.0, 4.0 * float(np.percentile(r, 20))))[0]
    if not len(loud):
        return x
    return x[max(0, int(loud[0] * 320 - pre_s * config.SAMPLE_RATE)): int(loud[-1] * 320 + 320 + post_s * config.SAMPLE_RATE)]


def level(x: np.ndarray, peak: float = 0.7) -> np.ndarray:
    """Float audio in -1..1 at a steady level. The 99.9th percentile sets it, not the single loudest sample: a mic's restart
    click is twenty times a voice, and scaling to it left the voice nine times too quiet (live Nov 28)."""
    x = np.asarray(x, dtype=np.float32)
    if not len(x):
        return x
    top = float(np.percentile(np.abs(x), 99.9)) or 1.0
    return np.clip(x * (peak / top), -1.0, 1.0)


class Ears:
    def __init__(self):
        self.ok, self.rec, self.name = False, None, ""
        self.lock = threading.Lock()
        self.last_s = 0.0
        d = config.EARS_MODEL
        try:
            if not config.EARS or not (d / "tokens.txt").exists():
                return
            import sherpa_onnx
            self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(d / "encoder.int8.onnx"), decoder=str(d / "decoder.int8.onnx"), joiner=str(d / "joiner.int8.onnx"),
                tokens=str(d / "tokens.txt"), model_type="nemo_transducer", num_threads=config.EARS_THREADS)
            self.ok, self.name = True, d.name
            self.transcribe(np.zeros(config.SAMPLE_RATE, dtype=np.int16))      # the first run loads everything: not on a child's turn
            log.info("ears ready (%s)", d.name)
        except Exception as exc:  # noqa: BLE001
            self.ok = False
            log.warning("ears off, the language model hears the audio itself (%s)", exc)

    def transcribe(self, pcm: np.ndarray) -> str:
        """The words in this utterance (int16, 16 kHz), or "" when there are none."""
        x = level(trim(pcm))
        if len(x) < 0.2 * config.SAMPLE_RATE:
            return ""
        t = time.time()
        with self.lock:
            s = self.rec.create_stream()
            s.accept_waveform(config.SAMPLE_RATE, x)
            self.rec.decode_stream(s)
            text = s.result.text.strip()
        self.last_s = time.time() - t
        return text
