"""Has the child finished? Pipecat's Smart Turn v3 (8 MB int8 ONNX, Whisper-tiny encoder) reads the last 8 s of a line and
gives the chance that the speaker is done. The features are Whisper's log-mel in numpy (match transformers' extractor to 4e-6),
so the Jetson needs no transformers package. Offline check for now (docs/hearing.md, Nov 30):

    python tools/hearing/smart_turn.py MODEL.onnx a.wav [b.wav ...]"""
from __future__ import annotations

import logging
import threading

import numpy as np


log = logging.getLogger("turnend")
SR, N_FFT, HOP, N_MELS, SECONDS = 16000, 400, 160, 80, 8


def _mel_filters() -> np.ndarray:
    """librosa.filters.mel(sr=16000, n_fft=400, n_mels=80): Slaney scale and area normalisation, as Whisper uses."""
    def hz_to_mel(f):
        f = np.asarray(f, dtype=np.float64)
        m = f / (200.0 / 3)
        log_t = f >= 1000.0
        return np.where(log_t, 15.0 + np.log(np.maximum(f, 1e-10) / 1000.0) / (np.log(6.4) / 27.0), m)

    def mel_to_hz(m):
        m = np.asarray(m, dtype=np.float64)
        f = m * (200.0 / 3)
        log_t = m >= 15.0
        return np.where(log_t, 1000.0 * np.exp((np.log(6.4) / 27.0) * (m - 15.0)), f)

    fft_f = np.linspace(0, SR / 2, 1 + N_FFT // 2)
    mel_f = mel_to_hz(np.linspace(hz_to_mel(0.0), hz_to_mel(SR / 2), N_MELS + 2))
    fdiff = np.diff(mel_f)
    ramps = mel_f[:, None] - fft_f[None, :]
    w = np.maximum(0, np.minimum(-ramps[:-2] / fdiff[:-1, None], ramps[2:] / fdiff[1:, None]))
    return (w * (2.0 / (mel_f[2:N_MELS + 2] - mel_f[:N_MELS]))[:, None]).astype(np.float32)


_MEL = _mel_filters()
_WIN = np.hanning(N_FFT + 1)[:-1].astype(np.float32)


def features(audio: np.ndarray) -> np.ndarray:
    """WhisperFeatureExtractor(chunk_length=8) with do_normalize=True, padding to 8 s at the end: (1, 80, 800)."""
    x = np.asarray(audio, dtype=np.float32)
    if x.dtype != np.float32 or np.abs(x).max(initial=0) > 1.5:
        x = x / 32768.0
    x = x[-SECONDS * SR:]
    x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
    x = np.concatenate([x, np.zeros(SECONDS * SR - len(x), np.float32)])
    p = np.pad(x, N_FFT // 2, mode="reflect")
    n = 1 + (len(p) - N_FFT) // HOP
    frames = np.lib.stride_tricks.as_strided(p, (n, N_FFT), (p.strides[0] * HOP, p.strides[0]))
    power = np.abs(np.fft.rfft(frames * _WIN, axis=1)) ** 2
    mel = _MEL @ power[:-1].T
    logm = np.log10(np.maximum(mel, 1e-10))
    logm = np.maximum(logm, logm.max() - 8.0)
    return ((logm + 4.0) / 4.0)[None].astype(np.float32)


class TurnEnd:
    def __init__(self, path):
        self.ok, self.sess = False, None
        self.lock = threading.Lock()
        p = path
        try:
            if not p or not p.exists():
                return
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.inter_op_num_threads, so.intra_op_num_threads = 1, 1
            self.sess = ort.InferenceSession(str(p), sess_options=so, providers=["CPUExecutionProvider"])
            self.ok = True
            log.info("turn-end model ready (%s)", p.name)
        except Exception:  # noqa: BLE001 - a missing model must never stop the brain: the silence rule stays
            log.exception("turn-end model failed to load")

    def done(self, pcm: np.ndarray) -> float:
        """Chance (0..1) that the speaker has finished, from the last 8 s of this line."""
        with self.lock:
            return float(self.sess.run(None, {"input_features": features(pcm)})[0].reshape(-1)[0])


if __name__ == "__main__":
    import sys
    import wave
    from pathlib import Path
    t = TurnEnd(Path(sys.argv[1]))
    for f in sys.argv[2:]:
        w = wave.open(f)
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        print(f"{t.done(np.concatenate([x, np.zeros(SR // 5, np.int16)])):.3f}  {f}")
