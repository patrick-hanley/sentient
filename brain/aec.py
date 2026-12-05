"""Cross-toy acoustic echo cancellation: the other toys listen to the child while one toy talks.

A toy cannot hear while its own speaker plays (shared codec), but the other toys' mics keep streaming 20 ms frames, and
those mics hear the talking toy through the room. The brain knows exactly what it sent to the talker, so it can subtract
that sound from each listener's stream and keep only what is left: the child, plus a little noise. Docs: docs/aec.md.

Per (talker -> listener) pair:
  * reference  the PCM the brain sent (decoded back from the wire codec), placed on the listener's own sample timeline.
               Listener frames carry only a 16-bit sequence number (frame n = seq * 320 samples), so the brain-side
               arrival time minus n/16000 (lower envelope = the least delayed packets) maps that timeline onto brain time
               and the talker's 'PLAYING <us>' timestamp (atoms.py turns it into brain time) puts the clip on it.
  * lag        what is left (codec/DMA latency, the capture frame, a clock-offset error of some ms) is found once per clip
               with GCC-PHAT over the first ~0.5 s, or reused from the last clip of the pair (warm start) and verified.
  * filter     partitioned-block frequency-domain NLMS (multi-delay filter, 8 x 20 ms = 160 ms of echo), run on the
               listener's frames, trained retrospectively over the search window so it converges at once.
  * double talk  the residual is compared with the echo the filter predicts times the residual-to-echo ratio measured
               while no child was talking, plus the ambient noise floor. A much louder residual freezes adaptation, and
               a run of it that webrtcvad hears as speech is a barge-in. Before triggering, the residual is checked
               for correlation with the reference (an echo path that changed leaves a residual that still looks like the
               toy; a child does not): that case resets the pair instead of cutting the toy.
  * drift      the filter's main tap is watched; a persistent shift re-centres filter and alignment.

Everything is RAM only (a couple of seconds of frames per listener, the clip being played). Nothing is logged but counts.
"""
from __future__ import annotations

import collections
import itertools
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field

import numpy as np
import webrtcvad

from . import config

log = logging.getLogger("aec")

FS = 16000
B = 320                    # one mic packet = 20 ms = one filter block
NB = B + 1                 # rfft bins of a 2B overlap-save block
PRE = 160                  # filter taps kept before the expected main peak (10 ms): alignment slack
STALL_S = 0.15             # a mic packet this much later than the last one: the Atom lost audio that `seq` does not show
PASSES = 6                 # retrospective adaptation passes over the first heard part of a clip


def ulaw_decode(b: bytes) -> np.ndarray:
    u = ~np.frombuffer(b, np.uint8) & 0xFF
    sign, exp, mant = u & 0x80, (u >> 4) & 7, u & 0x0F
    mag = (((mant.astype(np.int32) << 3) + 0x84) << exp) - 0x84
    return np.where(sign != 0, -mag, mag).astype(np.int16)


def wire_to_ref(body: bytes, fmt: str = "ulaw", rate: int = FS) -> np.ndarray:
    """What the toy's speaker was fed, as float32 at 16 kHz (undo the codec and the optional 8 kHz transport)."""
    x = (ulaw_decode(body) if fmt == "ulaw" else np.frombuffer(body, "<i2")).astype(np.float32)
    if rate != FS and len(x):
        x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * FS / rate)), np.arange(len(x)), x).astype(np.float32)
    return x


def rms(x) -> float:
    x = np.asarray(x, np.float32)
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


def _cubic(x: np.ndarray, p: np.ndarray) -> np.ndarray:
    """x sampled at float positions p (Catmull-Rom cubic; zero outside the clip)."""
    i = np.floor(p).astype(np.int64)
    f = (p - i).astype(np.float32)
    xp = np.concatenate([np.zeros(2, np.float32), x, np.zeros(3, np.float32)])
    j = np.clip(i + 2, 1, len(xp) - 3)
    inside = (i >= -1) & (i < len(x))
    a, b, c, d = xp[j - 1], xp[j], xp[j + 1], xp[j + 2]
    y = b + 0.5 * f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a)))
    return np.where(inside, y, 0.0).astype(np.float32)


# ---------------------------------------------------------------------------------------------------------------------
# GCC-PHAT
# ---------------------------------------------------------------------------------------------------------------------
def gcc_phat(m: np.ndarray, r: np.ndarray, lo: int, hi: int, band=(250.0, 3800.0), beta: float = 0.85):
    """Delay of r inside m: m[n] ~ g * r[n - D]. Returns (D, peak, score) with D searched in [lo, hi] samples.
    peak = PHAT cross-correlation height (1.0 for a clean delayed copy), score = peak / RMS of the rest of the search range."""
    n = len(m)
    nf = 1 << int(np.ceil(np.log2(2 * n)))
    M, R = np.fft.rfft(m, nf), np.fft.rfft(r, nf)
    cs = M * np.conj(R)
    f = np.fft.rfftfreq(nf, 1.0 / FS)
    w = ((f >= band[0]) & (f <= band[1])).astype(np.float64)
    cs = cs * w / np.maximum(np.abs(cs), 1e-9 * np.max(np.abs(cs)) + 1e-12) ** beta
    cc = np.fft.irfft(cs, nf) * nf / max(2 * np.abs(cs).sum(), 1e-12)   # <= 1; 1.0 = every bin in phase (a clean delayed copy)
    lags = np.arange(lo, hi + 1)
    seg = cc[lags % nf]
    k = int(np.argmax(np.abs(seg)))
    peak = float(abs(seg[k]))
    rest = np.delete(seg, slice(max(0, k - 24), k + 25))
    score = peak / (float(np.sqrt(np.mean(rest ** 2))) + 1e-12) if len(rest) else 0.0
    return int(lags[k]), peak, score


# ---------------------------------------------------------------------------------------------------------------------
# Partitioned-block frequency-domain NLMS
# ---------------------------------------------------------------------------------------------------------------------
class MDF:
    """Multi-delay (partitioned block) frequency-domain adaptive filter, overlap-save, 2B FFT, per-bin power-normalised step."""

    def __init__(self, parts: int = 8, mu: float = 0.5):
        self.P, self.mu = parts, mu
        self.W = np.zeros((parts, NB), np.complex128)
        self.reset_history()
        self.pw = np.zeros(NB)

    def reset_history(self):
        self.X = np.zeros((self.P, NB), np.complex128)
        self.xb = np.zeros(2 * B)

    def reset(self):
        self.W[:] = 0
        self.pw[:] = 0
        self.reset_history()

    def push(self, x: np.ndarray):
        self.xb[:B] = self.xb[B:]
        self.xb[B:] = x
        self.X[1:] = self.X[:-1]
        self.X[0] = np.fft.rfft(self.xb)

    def predict(self) -> np.ndarray:
        return np.fft.irfft((self.W * self.X).sum(0))[B:]

    def adapt(self, e: np.ndarray, scale: float = 1.0):
        E = np.fft.rfft(np.concatenate([np.zeros(B), e]))
        pn = (self.X.real ** 2 + self.X.imag ** 2).sum(0)
        self.pw = pn if not self.pw.any() else 0.8 * self.pw + 0.2 * pn
        step = self.mu * scale / (self.pw + 0.01 * self.pw.mean() + 1e3)
        G = np.conj(self.X) * (E * step)
        g = np.fft.irfft(G, axis=1)
        g[:, B:] = 0.0
        self.W += np.fft.rfft(g, axis=1)

    def step(self, x: np.ndarray, d: np.ndarray, scale: float = 1.0):
        self.push(x)
        y = self.predict()
        e = d - y
        if scale > 0:
            self.adapt(e, scale)
        return e, y

    # -- time-domain view, for drift tracking and warm starts
    def taps(self) -> np.ndarray:
        return np.fft.irfft(self.W, axis=1)[:, :B].reshape(-1)

    def set_taps(self, w: np.ndarray):
        g = np.zeros((self.P, 2 * B))
        g[:, :B] = w.reshape(self.P, B)
        self.W = np.fft.rfft(g, axis=1)

    def shift_taps(self, k: int):
        """Delay the filter by k samples (negative = advance), zero filled."""
        w = self.taps()
        out = np.zeros_like(w)
        if k >= 0:
            out[k:] = w[:len(w) - k]
        else:
            out[:k] = w[-k:]
        self.set_taps(out)

    def peak_pos(self) -> float:
        """Fractional position of the main echo tap (centroid of the energy around the strongest tap)."""
        w = self.taps()
        k = int(np.argmax(np.convolve(w * w, np.ones(9), "same")))
        lo, hi = max(0, k - 12), min(len(w), k + 13)
        e = w[lo:hi] ** 2
        return float(np.sum(np.arange(lo, hi) * e) / max(np.sum(e), 1e-12))


# ---------------------------------------------------------------------------------------------------------------------
# Residual echo suppressor
# ---------------------------------------------------------------------------------------------------------------------
class Suppressor:
    """What the filter leaves of the toy (about 10 dB of it) is pushed down further by a per-bin Wiener-style gain.

    The leftover echo power per bin is rho(k) * |Y(k)|^2, Y = the echo the filter predicts and rho = the residual-to-echo ratio
    learnt per bin while no second voice was around. Gain = 1 - alpha * leftover / |E|^2, floored. Where the child speaks, |E|^2
    is far above the leftover estimate, so the gain stays near 1 there (double-talk protection by construction); while a second
    voice is detected alpha shrinks (AEC_RES_DT) and rho stops learning. A causal 129-tap linear-phase filter applies the gain
    (4 ms delay, no block-edge artefacts).

    It also keeps the echo path's magnitude |H(f)|^2 (learnt while the filter is converged, kept across clips and relocks), which
    mag() uses before the filter can be trusted: cold start, the check of a warm start."""
    N = 2 * B
    H = 64                                              # filter half length

    def __init__(self):
        self.e_prev = np.zeros(B)
        self.y_prev = np.zeros(B)
        self.win = np.sin(np.pi * (np.arange(self.N) + 0.5) / self.N)
        self.hw = np.hanning(2 * self.H + 1)
        self.rho = np.full(NB, 0.15)
        self.pe = np.zeros(NB)
        self.py = np.zeros(NB)
        self.g = np.ones(NB)
        self.d_prev = np.zeros(B)
        self.pd = np.zeros(NB)
        self.H2: np.ndarray | None = None               # stored |H(f)|^2 of the echo path (power gain per bin)
        self.acc_y = np.zeros(NB)
        self.acc_x = np.zeros(NB)

    def reset(self):
        keep = self.H2, self.acc_y, self.acc_x
        self.__init__()
        self.H2, self.acc_y, self.acc_x = keep           # the room's magnitude outlives a relock

    @staticmethod
    def _sm(v):
        return np.convolve(np.pad(v, 2, mode="edge"), np.ones(5) / 5, "valid")

    def _apply(self, g: np.ndarray, fe: np.ndarray) -> np.ndarray:
        g = np.maximum(g, 0.6 * self.g)                  # fall at most ~4 dB a block: no pumping
        self.g = g
        h0 = np.fft.irfft(g, self.N)                     # zero-phase impulse response
        h = np.roll(h0, self.H)[: 2 * self.H + 1] * self.hw
        return np.fft.irfft(np.fft.rfft(fe) * np.fft.rfft(h, self.N), self.N)[B:]

    def mag(self, d: np.ndarray, x3: np.ndarray, onset: bool = False) -> np.ndarray:
        """No usable filter yet: the echo spectrum is predicted from the stored magnitude (|H|^2 x the placed reference's power in
        this window, the reference taken PRE samples before the mic window: that is where the echo's main tap sits) and a Wiener-style
        gain applied to the mic itself. Magnitude only, so a few ms of timing error cost little; a second voice raises the mic
        power over the prediction and keeps its bins."""
        fd = np.concatenate([self.d_prev, d])
        self.d_prev = d.copy()
        D = np.fft.rfft(fd * self.win)
        X = np.fft.rfft(x3[B - PRE: B - PRE + self.N] * self.win)
        pd = D.real ** 2 + D.imag ** 2
        self.pd = 0.5 * self.pd + 0.5 * pd if self.pd.any() else pd
        pecho = self.H2 * (X.real ** 2 + X.imag ** 2)
        alpha = config.AEC_MAG_ALPHA * (config.AEC_RES_ONSET if onset else 1.0)
        g = np.clip(1.0 - alpha * self._sm(pecho) / (self._sm(self.pd) + 1e-3), config.AEC_RES_FLOOR, 1.0)
        return self._apply(g, fd)

    def process(self, e: np.ndarray, y: np.ndarray, learn: bool, second_voice: bool, onset: bool = False, x3=None, learn_h: bool = False) -> np.ndarray:
        fe = np.concatenate([self.e_prev, e])
        fy = np.concatenate([self.y_prev, y])
        self.e_prev, self.y_prev = e.copy(), y.copy()
        E = np.fft.rfft(fe * self.win)
        Y = np.fft.rfft(fy * self.win)
        pe, py = E.real ** 2 + E.imag ** 2, Y.real ** 2 + Y.imag ** 2
        if learn_h and x3 is not None:                  # the path's magnitude: power the filter puts out over the reference's power, smoothed over blocks
            X = np.fft.rfft(x3[B - PRE: B - PRE + self.N] * self.win)
            self.acc_y = 0.97 * self.acc_y + py
            self.acc_x = 0.97 * self.acc_x + X.real ** 2 + X.imag ** 2
            self.H2 = np.clip(self._sm(self.acc_y) / (self._sm(self.acc_x) + 1e-3), 0.0, 4.0)
        self.pe = 0.5 * self.pe + 0.5 * pe if self.pe.any() else pe
        self.py = 0.5 * self.py + 0.5 * py if self.py.any() else py
        sm = self._sm
        if learn:
            r = np.clip(sm(self.pe) / (sm(self.py) + 1e-3), 1e-3, 1.0)
            self.rho = 0.9 * self.rho + 0.1 * r
        alpha = config.AEC_RES_ALPHA * (config.AEC_RES_DT if second_voice else config.AEC_RES_ONSET if onset else 1.0)
        g = 1.0 - alpha * self.rho * sm(self.py) / (sm(self.pe) + 1e-3)
        g = np.clip(g, config.AEC_RES_FLOOR, 1.0)
        return self._apply(g, fe)


# ---------------------------------------------------------------------------------------------------------------------
# One talker clip on the wire
# ---------------------------------------------------------------------------------------------------------------------
_CLIP_KEYS = itertools.count()


@dataclass
class Clip:
    pcm: np.ndarray                 # float32, 16 kHz: what the speaker was fed
    dispatch: float                 # brain monotonic time the upload started
    t0: float | None = None         # brain time of the first sample out ('PLAYING' in the toy's clock, converted); None until it arrives
    cut: int | None = None          # sample index where the speaker stopped (STOP or PLAYED), or None
    ended: bool = False
    duck: tuple | None = None       # (sample index, gain): the speaker was lowered from there (config.DUCK_CONFIRM); pcm already carries it
    # Pairs key their per-clip placement by this. They used id(clip): a freed clip's address came back for a new clip, which
    # then took the old clip's placement and had its echo subtracted in the wrong place (replays differed run to run, Dec 1).
    key: int = field(default_factory=lambda: next(_CLIP_KEYS))

    @property
    def n(self) -> int:
        return len(self.pcm) if self.cut is None else max(0, min(len(self.pcm), self.cut))


@dataclass
class Out:
    pcm: np.ndarray                          # int16 frame to hand on (the residual while a pair is cancelling, else the raw frame)
    cancelling: bool = False                 # the residual is trustworthy (locked pair)
    talker: str | None = None
    barge: list | None = None                # residual frames from the child's true start, when a barge-in just triggered
    mag: bool = False                        # pcm is the mic with the stored-magnitude suppressor applied (the filter is not trusted yet): use it, but no barge-in from it


# ---------------------------------------------------------------------------------------------------------------------
# Listener timeline (seq -> samples, arrival -> brain time) and noise floor
# ---------------------------------------------------------------------------------------------------------------------
class Listener:
    def __init__(self, toy: str):
        self.toy = toy
        self.last_seq: int | None = None
        self.last_arr = 0.0
        self.stalls = 0
        self.n = 0                                       # unwrapped frame counter
        self.off = collections.deque(maxlen=400)         # arrival - n*0.02 over the last 8 s
        self.c: float | None = None                      # brain time of sample 0 of this timeline (lower envelope)
        self.ring: collections.deque = collections.deque(maxlen=200)   # (n_samples, int16 frame), ~4 s
        self.noise2 = 150.0 ** 2                         # ambient power per sample while no known toy plays
        self.pairs: dict[str, "Pair"] = {}

    def frame(self, seq: int, arrival: float, pcm: np.ndarray, cap: float | None = None):
        """Returns (n_start_sample, missing_frames) for this frame; resets the timeline on a resync.
        `cap` (firmware 3.7+): brain time the frame's first sample was captured. Then `seq` already follows time (a stall
        shows as a gap), the packet's arrival says nothing about the audio, and the timeline is exact."""
        missing = 0
        if self.last_seq is None:
            self.n = 0
        else:
            gap = (seq - self.last_seq) & 0xFFFF
            if gap == 0 or gap > 0x8000:                 # duplicate or reordered (a late packet): ignore
                return None, 0
            if gap > 50:                                 # resync (reboot, /play upload): start over
                self.n, self.off, self.c = 0, collections.deque(maxlen=400), None
                self.ring.clear()
                for p in self.pairs.values():
                    p.relock("resync")
            else:
                self.n += gap
                missing = gap - 1
        self.last_seq = seq
        if cap is not None:
            arrival = cap                                # place on capture time; the late-packet heuristic does not apply
        elif arrival - self.last_arr > STALL_S and self.last_arr:
            # The Atom stalled (WiFi busy with a /play upload) and its mic ring overran: audio is lost WITHOUT a gap in `seq`
            # (measured on the real toys: 42-47 frames/s while a clip is sent). n/16000 no longer follows time across the
            # stall, so forget the old offset (it is re-learnt from the frames after it) and re-place any clip.
            self.off.clear()
            self.c = None
            self.stalls += 1
            for p in self.pairs.values():
                p.s0.clear()
                p.next_n = None
        self.last_arr = arrival
        ns = self.n * B
        self.off.append(arrival - ns / FS)
        c = min(self.off)
        self.c = c if self.c is None else 0.99 * self.c + 0.01 * c
        self.ring.append((ns, pcm))
        return ns, missing

    def window(self, a: int, b: int) -> np.ndarray:
        """Raw int16 samples [a, b) of this timeline (zeros where frames are missing)."""
        out = np.zeros(max(0, b - a), np.float32)
        for ns, f in self.ring:
            lo, hi = max(a, ns), min(b, ns + B)
            if lo < hi:
                out[lo - a:hi - a] = f[lo - ns:hi - ns]
        return out


# ---------------------------------------------------------------------------------------------------------------------
# One (talker -> listener) pair
# ---------------------------------------------------------------------------------------------------------------------
SEARCH_LO, SEARCH_HI = int(-0.15 * FS), int(0.6 * FS)


def speaker_ref(pcm, vol) -> np.ndarray:
    """The clip as the toy's speaker plays it at this volume: peaks over full scale x (AEC_SPK_FULL_VOL / volume)^2 are cut flat."""
    x = np.asarray(pcm, np.float32)
    try:
        v = int(vol)
    except (TypeError, ValueError):
        v = 200                                          # the firmware's default
    if config.AEC_SPK_FULL_VOL <= 0 or v <= config.AEC_SPK_FULL_VOL:
        return x
    t = 32768.0 * (config.AEC_SPK_FULL_VOL / v) ** 2
    return np.clip(x, -t, t)


class Pair:
    def __init__(self, talker: str, lst: Listener):
        self.talker, self.l = talker, lst
        self.mdf = MDF(config.AEC_PARTS, config.AEC_MU)
        self.vad = webrtcvad.Vad(config.VAD_AGGRESSIVENESS)
        self.D: int | None = None            # lag from a clip's t0 placement (samples), once found; the guess for the next clip
        self.state = "search"                # search (no filter yet) | place (filter known, this clip not aligned yet) | locked
        self.s0: dict[int, int] = {}         # Clip.key -> sample index on the listener timeline where clip sample 0 sits
        self.next_n = None                   # next block start the filter expects
        self.qn, self.qd = 1.0, 1.0          # energy-weighted running sums behind q (residual power over predicted-echo power)
        self.dt_hang = 0
        self.dt_run = 0
        self.py_hold = 0.0
        self.lag0: int | None = None         # where the echo sits against the placed reference when the filter was last good
        self.run = self.voiced = 0
        self.run_start = None
        self.res_ring: collections.deque = collections.deque(maxlen=max(config.AEC_PREROLL_FRAMES, config.AEC_ONSET_MAX_FRAMES + config.AEC_ONSET_LEAD_FRAMES) + 20)  # (n, residual int16, louder than the leftover echo?) for the true start of a cut-in
        self.cut_start: int | None = None    # sample index where the last cut-in's hand-over began
        self.louder = False                  # this block's leftover was louder than the filter leaves of the toy (a second voice, perhaps)
        self.x_ring: collections.deque = collections.deque(maxlen=30)     # reference blocks, for the mismatch check
        self.d_ring: collections.deque = collections.deque(maxlen=30)     # mic blocks, same
        self.e_ring: collections.deque = collections.deque(maxlen=30)     # the filter's leftover (before the suppressor), same
        self.audible = 0                     # blocks of this clip with audible echo, while placing
        self.eps = 0.0                       # relative clock rate error (samples per sample) of the talker's speaker vs this mic
        self.anchor: dict[int, tuple] = {}   # Clip.key -> (n, extra delay at n)
        self.sum_m, self.n_m = 0.0, 0         # mic power while the clip is audibly playing (is the echo even there?)
        self.sum_d = self.sum_e = 0.0         # echo-audible power in / out while no child was detected: the clip's ERLE
        self.snap = None                     # (n, filter frequency response) at the start of the current drift measurement
        self.sup = Suppressor()
        self.y_last = np.zeros(B)
        self.learn_ok = False                # this block was a clean echo-only block (the suppressor may learn from it)
        self.verify_n = 0
        self.verify = False                  # warm start: the clip was placed at the last lag and is not checked yet
        self.stats = dict(erle_db=0.0, locks=0, places=0, mismatch=0, barges=0, lag_ms=0.0)

    @property
    def q(self) -> float:
        return min(1.0, max(1e-3, self.qn / max(self.qd, 1e-9)))

    def relock(self, why: str, forget: bool = False):
        log.debug("aec %s->%s: relock (%s)", self.talker, self.l.toy, why)
        self.state, self.s0, self.next_n, self.anchor, self.snap, self.lag0 = "search", {}, None, {}, None, None
        self.mdf.reset()
        self.sup.reset()
        self.verify = False
        self.qn, self.qd = 1.0, 1.0
        self.dt_hang, self.dt_run, self.run, self.voiced, self.audible = 0, 0, 0, 0, 0
        if forget:
            self.D = None


def echo_share(pair: "Pair", n: int = 16, N: int = 512, hop: int = 256) -> float:
    """How much of the filter's leftover over the last n blocks is the toy's own words: per bin, the coherence of the leftover
    with the placed reference, weighted by the leftover's power over 300-3400 Hz. A child's voice is unrelated to what the toy
    plays (near 0); echo the filter missed (misplaced, just locked, a speaker that fell silent) follows it (near 1)."""
    if len(pair.e_ring) < 4:
        return 0.0
    e = np.concatenate(list(pair.e_ring)[-n:])
    x = np.concatenate(list(pair.x_ring)[-n:])
    if len(e) < N + hop:
        return 0.0
    w = np.hanning(N).astype(np.float32)
    k = (len(e) - N) // hop + 1
    idx = np.arange(N)[None, :] + hop * np.arange(k)[:, None]
    E, X = np.fft.rfft(e[idx] * w, axis=1), np.fft.rfft(x[idx] * w, axis=1)
    f = np.fft.rfftfreq(N, 1 / FS)
    band = (f >= 300) & (f <= 3400)
    see = np.mean(np.abs(E[:, band]) ** 2, axis=0)
    sxx = np.mean(np.abs(X[:, band]) ** 2, axis=0)
    sxe = np.mean(E[:, band] * np.conj(X[:, band]), axis=0)
    msc = np.abs(sxe) ** 2 / (see * sxx + 1e-9)
    return float(np.sum(see * msc) / (np.sum(see) + 1e-9))


class PathStore:
    """Each (talker -> listener) echo path, kept across brain restarts so a pair's first clip after a restart starts with the
    stored-magnitude suppressor instead of the raw mic: the lag D (samples) and the path magnitude's two smoothed power
    accumulators (filter output and reference, per frequency bin). Numbers only: no audio, nothing a voice can be rebuilt from.
    `path` None keeps it in memory (tests, offline replay)."""
    VERSION = 1

    def __init__(self, path=None, max_age_h: float | None = None):
        self.path = path
        self.max_age_s = 3600.0 * (config.AEC_PATHS_MAX_AGE_H if max_age_h is None else max_age_h)
        self.pairs: dict[str, dict] = {}
        if path:
            try:
                with open(path) as f:
                    d = json.load(f)
                if d.get("version") == self.VERSION and d.get("fs") == FS and d.get("bins") == NB:
                    self.pairs = d.get("pairs", {})
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as e:
                log.warning("aec: stored echo paths unreadable (%s), starting without them", e)

    def restore(self, pair: "Pair", now: float) -> bool:
        e = self.pairs.get(f"{pair.talker}->{pair.l.toy}")
        if not e or now - e.get("t", 0) > self.max_age_s:
            return False
        acc_y, acc_x = np.asarray(e["acc_y"], float), np.asarray(e["acc_x"], float)
        if acc_y.shape != (NB,) or acc_x.shape != (NB,) or not np.isfinite(acc_y).all() or not np.isfinite(acc_x).all():
            return False
        pair.D = int(e["D"])
        pair.stats["lag_ms"] = pair.D / FS * 1000
        sup = pair.sup
        sup.acc_y, sup.acc_x = acc_y, acc_x
        sup.H2 = np.clip(sup._sm(acc_y) / (sup._sm(acc_x) + 1e-3), 0.0, 4.0)
        pair.stats["restored"] = 1
        return True

    def put(self, pair: "Pair", now: float):
        sup = pair.sup
        self.pairs[f"{pair.talker}->{pair.l.toy}"] = dict(
            t=round(now), D=int(pair.D), acc_y=[float(f"{v:.4g}") for v in sup.acc_y], acc_x=[float(f"{v:.4g}") for v in sup.acc_x])

    def save(self):
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(dict(version=self.VERSION, fs=FS, bins=NB, pairs=self.pairs), f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("aec: could not store echo paths (%s)", e)


class AecManager:
    """The hub's single entry point. Times are brain monotonic seconds; every call is cheap and thread-safe."""

    def __init__(self, stop_latency_s: float | None = None, paths: PathStore | None = None):
        self.paths = paths                                       # echo paths kept across restarts (None: start cold)
        self.lock = threading.RLock()
        self.clips: dict[str, list[Clip]] = {}
        self.listeners: dict[str, Listener] = {}
        self.stop_latency = config.AEC_STOP_LATENCY_S if stop_latency_s is None else stop_latency_s
        self.dump_dir = os.environ.get("SENTIENT_AEC_DUMP")      # bench only: toy-vs-toy frames to a RAM disk, for offline replay
        self.dumps: dict = {}
        self.notes: dict = {}

    # ---- talker side
    def begin(self, toy: str, pcm: np.ndarray, dispatch: float, t0: float | None = None) -> Clip:
        clip = Clip(np.asarray(pcm, np.float32), dispatch, t0)
        with self.lock:
            lst = self.clips.setdefault(toy, [])
            lst.append(clip)
            del lst[:-4]
        return clip

    def playing(self, toy: str, when: float):
        """'PLAYING' from the toy, converted to brain time: the first sample leaves the speaker then."""
        with self.lock:
            for c in reversed(self.clips.get(toy, [])):
                if c.t0 is None and not c.ended:
                    c.t0 = when
                    break

    def played(self, toy: str, when: float):
        """'PLAYED': the speaker has finished (or was cut)."""
        with self.lock:
            for c in reversed(self.clips.get(toy, [])):
                if not c.ended and c.t0 is not None:
                    k = int((when - c.t0) * FS)
                    c.cut = k if c.cut is None else min(c.cut, k)
                    c.ended = True
                    break

    def ducked(self, toy: str, when: float, gain: float):
        """The brain sent DUCK: from `when` (plus the time the speaker takes) the toy plays `gain` x as loud. The reference follows,
        or the subtraction would leave a loud negative copy of the toy that webrtcvad hears as a child."""
        with self.lock:
            for c in reversed(self.clips.get(toy, [])):
                if not c.ended and c.t0 is not None and c.duck is None:
                    k = max(0, int((when + config.DUCK_LATENCY_S - c.t0) * FS))
                    if k < len(c.pcm):
                        c.pcm = c.pcm.copy()          # never scale a caller's array
                        c.pcm[k:] *= gain
                        c.duck = (k, gain)
                    break

    def unducked(self, toy: str, when: float):
        """UNDUCK: full level again from `when`."""
        with self.lock:
            for c in reversed(self.clips.get(toy, [])):
                if c.duck is not None:
                    k0, gain = c.duck
                    k = max(k0, int((when + config.DUCK_LATENCY_S - c.t0) * FS))
                    c.pcm[k:] /= gain
                    c.duck = None
                    break

    def stopped(self, toy: str, when: float):
        """The brain sent STOP: the speaker falls silent a moment later."""
        with self.lock:
            for c in reversed(self.clips.get(toy, [])):
                if not c.ended and c.t0 is not None:
                    k = int((when + self.stop_latency - c.t0) * FS)
                    c.cut = k if c.cut is None else min(c.cut, k)
                    break

    # ---- listener side
    def feed(self, toy: str, pcm: np.ndarray, seq: int, arrival: float, cap: float | None = None) -> Out:
        """One 20 ms mic frame. Returns the frame to use (residual when a locked pair is cancelling)."""
        if len(pcm) != B:
            return Out(pcm)
        with self.lock:
            lst = self.listeners.get(toy)
            if lst is None:
                lst = self.listeners[toy] = Listener(toy)
            ns, missing = lst.frame(seq, arrival, pcm, cap)
            if ns is None:
                return Out(pcm)
            if self.dump_dir:
                self._dump_frame(lst, ns, arrival, pcm, cap)
            out = self._feed_locked(lst, toy, ns, missing, pcm)
            if self.dump_dir:
                self._dump_out(lst, out)
            return out

    def _feed_locked(self, lst: Listener, toy: str, ns: int, missing: int, pcm: np.ndarray) -> Out:
        if True:
            active = self._active_pair(lst, toy, ns)
            if active is None:
                p2 = float(np.mean(pcm.astype(np.float32) ** 2))
                lst.noise2 = 0.995 * lst.noise2 + 0.005 * min(p2, 1.5 * lst.noise2)
                for p in lst.pairs.values():
                    p.next_n = None                      # the filter's history is stale after a gap
                return Out(pcm)
            pair, clips = active
            return self._run_pair(pair, clips, ns, missing, pcm)

    def _clip_span(self, pair: Pair, clip: Clip, lst: Listener):
        """(start, end) sample indices on the listener timeline where this clip's echo can be, or None if unplaced."""
        if clip.t0 is None or lst.c is None:
            return None
        base = (clip.t0 - lst.c) * FS
        lo, hi = (SEARCH_LO, SEARCH_HI) if pair.D is None else (pair.D - 1000, pair.D + 1000)
        return int(base + lo), int(base + clip.n + hi + pair.mdf.P * B)

    def _active_pair(self, lst: Listener, toy: str, ns: int):
        best = None
        for talker, clist in self.clips.items():
            if talker == toy:
                continue
            pair = lst.pairs.get(talker)
            if pair is None:
                pair = lst.pairs[talker] = Pair(talker, lst)
                if self.paths is not None and self.paths.restore(pair, time.time()):
                    log.info("aec %s->%s: stored echo path restored (lag %.0f ms)", talker, toy, pair.stats["lag_ms"])
            live = []
            for c in clist:
                sp = self._clip_span(pair, c, lst)
                if sp and sp[0] <= ns + B and ns < sp[1] + B:
                    live.append(c)
            if live and (best is None or live[-1].t0 > best[1][-1].t0):
                best = (pair, live)
        return best

    # ---- one block through one pair
    def _base(self, pair: Pair, clip: Clip) -> float:
        return (clip.t0 - pair.l.c) * FS

    def _s0(self, pair: Pair, clip: Clip) -> int:
        k = clip.key
        if k not in pair.s0:
            pair.s0[k] = int(round(self._base(pair, clip) + (pair.D if pair.D is not None else 0) - PRE))
        return pair.s0[k]

    def _xprime(self, pair: Pair, clips: list[Clip], n0: int, n1: int) -> np.ndarray:
        """Reference on the listener timeline for samples [n0, n1): every live clip placed at its s0, summed."""
        out = np.zeros(n1 - n0, np.float32)
        for c in clips:
            s0 = self._s0(pair, c)
            if pair.eps == 0.0 and c.key not in pair.anchor:
                lo, hi = max(n0, s0), min(n1, s0 + c.n)
                if lo < hi:
                    out[lo - n0:hi - n0] += c.pcm[lo - s0:hi - s0]
                continue
            n_a, d_a = pair.anchor.get(c.key, (s0, 0.0))            # extra delay (samples) = d_a + eps * (n - n_a)
            n = np.arange(n0, n1)
            p = (n - s0) - (d_a + pair.eps * (n - n_a))
            out += _cubic(c.pcm[: c.n], p)
        return out

    def _mag_out(self, pair: Pair, clips: list[Clip], ns: int, pcm: np.ndarray):
        """The mic frame with the stored-magnitude suppressor applied, or None if there is no stored magnitude / lag yet."""
        sup = pair.sup
        if not config.AEC_MAG or sup.H2 is None or pair.D is None or pair.l.c is None:
            return None
        n0 = ns - 2 * B
        x3 = np.zeros(3 * B, np.float32)
        for c in clips:
            if c.t0 is None:
                continue
            s0 = int(round(self._base(pair, c) + pair.D - PRE))
            lo, hi = max(n0, s0), min(ns + B, s0 + c.n)
            if lo < hi:
                x3[lo - n0:hi - n0] += c.pcm[lo - s0:hi - s0]
        c0 = clips[-1]
        onset = c0.t0 is not None and (ns - int(round(self._base(pair, c0) + pair.D))) < config.AEC_RES_ONSET_S * FS
        return np.clip(sup.mag(pcm.astype(np.float32), x3, onset), -32768, 32767).astype("<i2")

    def _run_pair(self, pair: Pair, clips: list[Clip], ns: int, missing: int, pcm: np.ndarray) -> Out:
        clip = clips[-1]
        lst = pair.l
        out = Out(pcm, False, pair.talker)
        if clip.t0 is not None and lst.c is not None:       # bookkeeping only: how loud is this mic while the clip plays?
            k = int(ns - (clip.t0 - lst.c) * FS) - 1300     # ~80 ms of typical lag
            if 0 <= k < clip.n - B and rms(clip.pcm[k:k + B]) > 300:
                pair.sum_m += float(np.mean(pcm.astype(np.float32) ** 2))
                pair.n_m += 1
        if pair.state == "locked" and clip.key not in pair.s0:
            pair.mdf.reset_history()
            pair.next_n = None
            if config.AEC_WARM and pair.D is not None and pair.q < 0.5 and lst.c is not None and clip.t0 is not None:
                # warm start: same room, same lag as the last clip. Cancel from the first block; the narrow search below only
                # checks the placement (and moves it if it differs). Until then the output is never worse than the raw mic.
                pair.s0[clip.key] = int(round(self._base(pair, clip) + pair.D - PRE))
                pair.verify, pair.verify_n = True, 0
                pair.stats["warm"] = pair.stats.get("warm", 0) + 1
            else:
                pair.state, pair.audible = "place", 0   # a new clip: the filter is the room's, the placement is new
        if pair.verify:
            pair.verify_n += 1
            if pair.verify_n > 75:                      # 1.5 s without a clear echo to check against: trust the warm start
                pair.verify = False
            else:
                self._acquire(pair, clip, clips, ns, verify=True)
        if pair.state in ("search", "place"):
            if not self._acquire(pair, clip, clips, ns):
                if pair.state == "place":
                    pair.audible += int(rms(self._xprime(pair, clips, ns, ns + B)) > 30)
                m = self._mag_out(pair, clips, ns, pcm)
                if m is not None:
                    out.pcm, out.mag = m, True
                return out
        d = pcm.astype(np.float32)
        if pair.next_n is None or ns - pair.next_n > 4 * pair.mdf.P * B:
            pair.next_n = ns
            pair.mdf.reset_history()
        while pair.next_n < ns:            # lost packets: keep the reference clock moving, learn nothing from them
            x = self._xprime(pair, clips, pair.next_n, pair.next_n + B)
            pair.mdf.step(x, np.zeros(B, np.float32), 0.0)
            pair.next_n += B
        x = self._xprime(pair, clips, ns, ns + B)
        e, dt = self._block(pair, x, d)
        pair.next_n = ns + B
        e16 = np.clip(e, -32768, 32767).astype("<i2")
        pair.res_ring.append((ns, e16, pair.louder))
        pair.x_ring.append(x)
        pair.d_ring.append(d)
        pair.e_ring.append(e)
        out.pcm, out.cancelling = e16, pair.q < 0.6
        if config.AEC_RES:
            x3 = np.concatenate(list(pair.x_ring)[-3:]) if len(pair.x_ring) >= 3 else None
            es = pair.sup.process(e, pair.y_last, pair.learn_ok, bool(pair.dt_hang or pair.run),
                                  (ns - self._s0(pair, clip)) < config.AEC_RES_ONSET_S * FS, x3, pair.learn_ok and pair.q < 0.3)
            out.pcm = np.clip(es, -32768, 32767).astype("<i2")
            pair.res_ring[-1] = (ns, out.pcm, pair.louder)
        if pair.verify and rms(e) > rms(d):               # warm start not checked yet: never worse than the raw mic
            out.pcm, out.cancelling = pcm, False
            m = self._mag_out(pair, clips, ns, pcm)
            if m is not None:
                out.pcm, out.mag = m, True
            self._track(pair, clip, ns)
            return out
        if config.BARGE_IN and out.cancelling and not pair.verify:
            frames = self._barge_check(pair, e16, dt, ns)
            if frames:
                out.barge = frames
        else:
            pair.run = pair.voiced = 0                    # nobody is counting a cut-in on this block: a stale count would freeze learning
        self._track(pair, clip, ns)
        return out

    def _acquire(self, pair: Pair, clip: Clip, clips: list[Clip], ns: int, verify: bool = False) -> bool:
        """Find where this clip sits on the listener's timeline: a wide GCC-PHAT search for the pair's first clip (then the
        filter is trained retrospectively), a narrow one around the last lag for later clips. True once running."""
        lst = pair.l
        if clip.t0 is None or lst.c is None:
            return False
        base = self._base(pair, clip)
        local = pair.D is not None and pair.mdf.W.any()
        span = (config.AEC_WARM_S if verify else config.AEC_PLACE_S) if local else config.AEC_SEARCH_S
        have = ns + B - int(base) - (pair.D if local else 0)
        if have < int((span + 0.15) * FS) + (0 if local else 1600) or (ns // B) % 5:
            return False
        lo, hi = (pair.D - 1000, pair.D + 1000) if local else (SEARCH_LO, SEARCH_HI)
        a = max(int(base) + lo, ns + B - int(2.6 * FS))
        b = ns + B
        m = lst.window(a, b)
        r = np.zeros_like(m)
        off = int(round(base)) - a
        i0, i1 = max(0, off), min(len(m), off + clip.n)
        if i1 > i0:
            r[i0:i1] = clip.pcm[i0 - off:i1 - off]
        if rms(r[max(0, off + max(lo, 0)):]) < 50.0:
            return False                      # the clip has not said much yet (or ended)
        lag, peak, score = gcc_phat(m, r, lo, hi)
        log.debug("aec search %s->%s: %s lag %.0f ms score %.1f peak %.3f, mic rms %.0f (noise %.0f), ref rms %.0f", pair.talker, lst.toy,
                 "local" if local else "wide", lag / FS * 1000, score, peak, rms(m), lst.noise2 ** .5, rms(r))
        if score < (config.AEC_MIN_SCORE_PLACE if local else config.AEC_MIN_SCORE):
            pair.stats["weak"] = pair.stats.get("weak", 0) + 1
            if verify:
                return False
            if local and pair.audible > 0.8 * FS / B:
                pair.relock("could not place the clip", forget=True)     # the room changed: start over
            return False
        if verify:
            pair.verify = False
            if abs(lag - pair.D) > 6:                      # the clip sits somewhere else: move it, keep the filter
                pair.s0[clip.key] = int(round(base + lag - PRE))
                pair.stats["warm_moved"] = pair.stats.get("warm_moved", 0) + 1
            else:                                          # a few samples off (even 1-2 ruin 4 kHz): let the filter find the shift that
                self._fine_shift(pair)                     # removes the most of what was heard so far (measured, not guessed from a peak)
            pair.mdf.reset_history()
            pair.next_n = None
            pair.D = lag if abs(lag - pair.D) > 6 else pair.D
            pair.stats["lag_ms"] = pair.D / FS * 1000
            pair.qn, pair.dt_hang, pair.dt_run = max(pair.qn, 0.3 * pair.qd), 0, 0   # like a normal placement: not fully trusted, free to re-adapt
            return True
        pair.D = lag
        pair.stats["lag_ms"] = lag / FS * 1000
        if local:
            pair.s0[clip.key] = int(round(base + lag - PRE))
            pair.state, pair.qn = "locked", max(pair.qn, 0.3 * pair.qd)
            pair.mdf.reset_history()
            pair.next_n = None
            pair.stats["places"] += 1
        else:
            pair.stats["locks"] += 1
            self._retrain(pair, clips, ns)
            pair.state = "locked"
        return True

    def _fine_shift(self, pair: Pair, span: int = 6, n: int = 14):
        """Warm start: shift the filter by the whole number of samples that leaves the least residual on the last n blocks."""
        if len(pair.d_ring) < n:
            return
        w = pair.mdf.taps()
        best, best_k = None, 0
        for k in range(-span, span + 1):
            w2 = np.zeros_like(w)
            if k >= 0:
                w2[k:] = w[:len(w) - k]
            else:
                w2[:k] = w[-k:]
            tot = self._replay(pair, w2, n)
            if best is None or tot < best:
                best, best_k = tot, k
        pair.stats["warm_shift"] = best_k
        if best_k:
            pair.mdf.shift_taps(best_k)
            if pair.lag0 is not None:
                pair.lag0 += best_k                        # the echo now sits best_k later against the filter's reference, as measured by GCC
        pair.snap = None                                   # the drift tracker must not read the shift as clock drift

    def _retrain(self, pair: Pair, clips: list[Clip], ns: int):
        """Converge the filter on the frames already heard of this clip (adaptation passes, then a clean one)."""
        lst = pair.l
        s0 = self._s0(pair, clips[-1])
        first = lst.ring[0][0]
        frames = [(n, f) for n, f in lst.ring if n >= max(s0 - B, first) and n < ns]
        pair.mdf.reset()
        n2, num, den = lst.noise2, 0.0, 1.0
        for p in range(PASSES + 1):
            pair.mdf.reset_history()
            for n, f in frames:
                x = self._xprime(pair, clips, n, n + B)
                e, y = pair.mdf.step(x, f.astype(np.float32), 1.0 if p < PASSES else 0.0)
                if p == PASSES and float(np.mean(y * y)) > 4 * n2:
                    num += max(float(np.mean(e * e)) - n2, 0.0)
                    den += float(np.mean(y * y))
        pair.next_n = frames[-1][0] + B if frames else ns
        pair.qn, pair.qd = max(2.5 * num, 0.2 * den), den   # the last pass flatters (it saw this data): be pessimistic until measured live

    def _block(self, pair: Pair, x: np.ndarray, d: np.ndarray):
        lst = pair.l
        px = float(np.mean(x * x))
        e, y = pair.mdf.step(x, d, 0.0)
        py, pe = float(np.mean(y * y)), float(np.mean(e * e))
        n2 = lst.noise2
        echo_audible = py > 4 * n2
        # leftover echo the filter normally leaves (it follows the recent loudness, not this instant: at a syllable end the
        # residual lingers), plus the room's noise
        pair.py_hold = max(py, 0.85 * pair.py_hold)
        expected = pair.q * pair.py_hold * 1.5 + n2
        trusted = pair.q < 0.6
        # A second voice only adds to what the mic hears: a leftover louder than the mic itself is the filter adding echo (just
        # locked on too little, or the toy's speaker fell silent mid-clip while its words are still subtracted), not a child.
        # Both were the false cut-ins of a quiet run (live Dec 1). So the cut-in weighs the smaller of the two.
        pv = min(pe, float(np.mean(d * d))) if config.AEC_CUT_MIC_CAP else pe
        dt = trusted and pv > max(config.AEC_DT_RATIO ** 2 * expected, config.AEC_MIN_RMS ** 2)
        louder = trusted and pe > max(2.0 * expected, (0.5 * config.AEC_MIN_RMS) ** 2)    # a second voice may be starting: do not learn from it
        pair.louder = bool(dt or louder)
        if dt or louder:
            pair.dt_hang = 5
            pair.dt_run += 1
        else:
            pair.dt_hang = max(0, pair.dt_hang - 1)
            pair.dt_run = 0
        frozen = bool(pair.dt_hang) or pair.run > 0 or pair.verify
        pair.y_last, pair.learn_ok = y, bool(not frozen and echo_audible)
        if not frozen and px > 1.0:
            pair.mdf.adapt(e, 1.0)
        if not frozen and echo_audible:
            pair.qn = 0.95 * pair.qn + max(pe - n2, 0.0)       # ~0.4 s memory, loud blocks count most
            pair.qd = 0.95 * pair.qd + py
            pair.stats["erle_db"] = 10 * np.log10(max(float(np.mean(d * d)), 1e-3) / max(pe, 1e-3))
            pair.sum_d += float(np.mean(d * d))
            pair.sum_e += pe
        if not frozen and not echo_audible and px < 1.0:
            lst.noise2 = 0.98 * lst.noise2 + 0.02 * min(pe, 1.5 * n2)
        if pair.dt_run == 12 and self._realign(pair, 12):   # loud residual that the barge detector did not take for speech
            return e, False
        if pair.dt_run == 25:                              # half a second of loud residual that was never speech to the VAD:
            pair.qn, pair.dt_hang, pair.dt_run = pair.qd, 0, 0   # stop trusting the filter and learn again instead of freezing for good
            pair.run = pair.voiced = 0                         # ...and drop a half-counted cut-in: left over, it kept the pair frozen (and deaf to cut-ins) until a restart
            pair.stats["relearn"] = pair.stats.get("relearn", 0) + 1
        if not pair.dt_hang and echo_audible and pair.q < 0.3 and px > 1.0 and (pair.d_ring and len(pair.d_ring) >= 29):
            if pair.lag0 is None or pair.stats.get("n", 0) % 25 == 0:
                got = self._peak_lag(pair)
                if got and (pair.lag0 is None or abs(got[0] - pair.lag0) <= 2):
                    pair.lag0 = got[0]
            pair.stats["n"] = pair.stats.get("n", 0) + 1
        return e, dt

    def _barge_check(self, pair: Pair, e16: np.ndarray, dt: bool, ns: int):
        """A run of loud, speech-like residual = the child. Returns the residual frames from its start, or None."""
        loud = dt and rms(e16) > config.AEC_MIN_RMS * 0.7
        if loud:
            if pair.run == 0:
                pair.run_start = ns
            pair.run += 1
            pair.voiced += bool(pair.vad.is_speech(e16.tobytes(), FS))
        else:
            pair.run = pair.voiced = 0
        if pair.run * 20 >= config.AEC_BARGE_MS and pair.voiced * 2 >= pair.run:
            if self._realign(pair, pair.run + 2):   # the toy was nudged, not the child talking: re-centre the filter, no cut
                return None
            coh = echo_share(pair)
            pair.stats.setdefault("coh", []).append(round(coh, 3))
            if config.AEC_CUT_COH and coh > config.AEC_CUT_COH:   # the leftover follows the toy's own words: echo the filter missed
                pair.stats["coh_blocked"] = pair.stats.get("coh_blocked", 0) + 1
                pair.run = pair.voiced = 0
                return None
            pair.stats["barges"] += 1
            frames = self._from_onset(pair)
            pair.run = pair.voiced = 0
            return frames
        return None

    def _from_onset(self, pair: Pair) -> list:
        """The leftover frames to hand to the ears after a cut-in, from the child's first sound. The cut-in needs a loud run
        and can come a second after the child began (a quiet mic, a soft first word): the fixed pre-roll then starts inside
        the sentence ("Be quiet, Dad is calling." arrived as "Dad is calling."). So walk back from the loud run over the
        blocks that were louder than the toy's leftover, across pauses up to AEC_ONSET_GAP_FRAMES, and start a little before
        the earliest; never later than the fixed pre-roll, never more than AEC_ONSET_MAX_FRAMES before the run."""
        ring = list(pair.res_ring)
        start = pair.run_start - config.AEC_PREROLL_FRAMES * B
        if config.AEC_ONSET_MAX_FRAMES > 0:
            onset = last = pair.run_start
            for n, _, louder in reversed(ring):
                if n >= pair.run_start:
                    continue
                if n < pair.run_start - config.AEC_ONSET_MAX_FRAMES * B or last - n > 3 * B:   # the limit, or a hole (an earlier clip's frames)
                    break
                last = n
                if louder:
                    onset = n
                elif onset - n > config.AEC_ONSET_GAP_FRAMES * B:
                    break
            start = min(start, onset - config.AEC_ONSET_LEAD_FRAMES * B)
        pair.cut_start = max(start, ring[0][0]) if ring else None      # where the child's line starts on this listener's timeline
        return [f for n, f, _ in ring if n >= start]

    def cut_in_others(self, listener: str, talker: str) -> dict:
        """`listener` has just cut `talker`. The other listening toys heard the same line, but their mics were closed to the
        ears while the toy talked, so what they pass on would begin in the middle of it (and the brain may pick theirs: "Be
        quiet, Dad is calling." arrived as "It, Dad is calling."). Returns, per other toy, its own leftover frames from the same
        moment the cutting listener's hand-over starts, so every mic carries the line from its first sound. A toy whose filter
        for this talker is not trusted is left out: its mic stays closed until the talker has stopped, as before."""
        out = {}
        with self.lock:
            lst = self.listeners.get(listener)
            pair = lst.pairs.get(talker) if lst is not None else None
            if pair is None or pair.cut_start is None or lst.c is None:
                return out
            t = lst.c + pair.cut_start / FS                       # brain time of the hand-over's first sample
            for toy, l2 in self.listeners.items():
                p2 = l2.pairs.get(talker)
                if toy in (listener, talker) or p2 is None or l2.c is None or not p2.res_ring:
                    continue
                if p2.res_ring[-1][0] < (l2.n - 10) * B:          # that pair is not running now: its frames are from an earlier clip
                    continue
                if p2.q >= 0.6:                                   # its filter is not trusted: that mic still passes the toy's own voice
                    continue
                n0 = (t - l2.c) * FS
                frames = [f for n, f, _ in p2.res_ring if n > n0 - B]
                if frames:
                    out[toy] = frames
        return out

    def _peak_lag(self, pair: Pair, n: int = 8):
        """GCC-PHAT lag of the echo in the last n mic blocks against the placed reference, (samples, score) or None."""
        if len(pair.d_ring) < n:
            return None
        d = np.concatenate(list(pair.d_ring)[-n:])
        x = np.concatenate(list(pair.x_ring)[-n:])
        if rms(x) < 100 or rms(d) < 30:
            return None
        lag, _, score = gcc_phat(d, x, 0, pair.mdf.P * B // 2, band=(300.0, 3400.0))
        return (lag, score) if score >= 4.0 else None

    def _replay(self, pair: Pair, w: np.ndarray, n: int) -> float:
        """Residual power of the last n blocks if filter taps w had been used (no adaptation; older blocks warm the history)."""
        m = MDF(pair.mdf.P, pair.mdf.mu)
        m.set_taps(w)
        X, D = list(pair.x_ring), list(pair.d_ring)
        tot = 0.0
        for i, (x, d) in enumerate(zip(X, D)):
            e, _ = m.step(x, d, 0.0)
            if i >= len(X) - n:
                tot += float(np.sum(e * e))
        return tot

    def _realign(self, pair: Pair, n: int = 8) -> bool:
        """A loud residual just began. If the echo itself has moved (the toy was nudged: its delay changed) the filter's main
        tap is in the wrong place and the residual is the toy, not the child. A candidate shift comes from GCC-PHAT; it is
        accepted only if replaying the last blocks through the shifted filter removes most of the residual (a child cannot be
        removed by shifting). True if the filter was shifted, which cancels the barge-in."""
        if pair.lag0 is None or len(pair.d_ring) < n + 4:
            return False
        got = self._peak_lag(pair, n)
        if got is None:
            return False
        delta = got[0] - pair.lag0
        if abs(delta) < 3:
            return False
        w = pair.mdf.taps()
        w2 = np.zeros_like(w)
        if delta > 0:
            w2[delta:] = w[:-delta]
        else:
            w2[:delta] = w[-delta:]
        if self._replay(pair, w2, n) > 0.5 * self._replay(pair, w, n):
            return False
        pair.mdf.set_taps(w2)
        pair.lag0 = got[0]
        pair.qn, pair.dt_hang, pair.dt_run, pair.run, pair.voiced = pair.qd, 0, 0, 0, 0   # untrusted until it has re-converged
        pair.stats["mismatch"] += 1
        return True

    def _track(self, pair: Pair, clip: Clip, ns: int):
        """Drift. While the filter is converged its frequency response is sampled; the phase change between two samples
        2 s apart (a delay change, measured sub-sample over 300-3500 Hz) divided by the time between them is the clock
        mismatch of the talker's speaker against this mic. The reference is then read at a slowly changing fractional delay
        (closed loop: the mismatch of what is left is added to eps)."""
        if pair.state != "locked" or pair.q > 0.7:
            pair.snap = None
            return
        if (ns // B) % 10 or pair.dt_hang or pair.run:
            return
        H = np.fft.rfft(pair.mdf.taps(), 4096)
        if pair.snap is None:
            pair.snap = (ns, H)
            return
        n0, H0 = pair.snap
        if ns - n0 < 1.0 * FS:
            return
        f = np.fft.rfftfreq(4096, 1 / FS)
        band = (f >= 300) & (f <= 3500)
        cross = H[band] * np.conj(H0[band])
        w = np.abs(cross)
        om = 2 * np.pi * f[band] / FS
        dtau = float(-np.sum(w * np.angle(cross) * om) / max(np.sum(w * om * om), 1e-12))   # samples later (+) or earlier (-)
        pair.snap = (ns, H)
        slope = dtau / (ns - n0)
        pair.stats["drift_meas_ppm"] = slope * 1e6
        if abs(slope) < 4e-6 or abs(dtau) > 6:
            return
        for c in self._live_anchor_clips(pair):
            n_a, d_a = pair.anchor.get(c.key, (self._s0(pair, c), 0.0))
            pair.anchor[c.key] = (ns, d_a + pair.eps * (ns - n_a))
        pair.eps = float(np.clip(pair.eps + 0.8 * slope, -300e-6, 300e-6))
        pair.stats["drift_ppm"] = pair.eps * 1e6

    def _live_anchor_clips(self, pair: Pair):
        return [c for cl in self.clips.values() for c in cl if c.key in pair.s0]

    def _dump_frame(self, lst, ns, arrival, pcm, cap=None):
        for talker, cl in self.clips.items():
            if talker != lst.toy and cl and not cl[-1].ended and arrival > cl[-1].dispatch - 0.6 and arrival < cl[-1].dispatch + len(cl[-1].pcm) / FS + 2.5:
                d = self.dumps.setdefault((talker, lst.toy), [])
                d.append([ns, arrival, pcm.copy(), None, cap if cap is not None else -1.0])
                self._dump_last = d[-1]
                return
        self._dump_last = None

    def _dump_out(self, lst, out):
        """The frame the canceller handed on (residual while cancelling), next to the raw mic frame (experiments only, RAM)."""
        last = getattr(self, "_dump_last", None)
        if last is not None:
            last[3] = out.pcm.copy()

    def _write_dump(self, talker):
        for (t, toy), fr in list(self.dumps.items()):
            if t != talker or not fr:
                continue
            cl = self.clips[talker][-1]
            lst = self.listeners[toy]
            np.savez(f"{self.dump_dir}/aec_{talker}_{toy}_{int(cl.dispatch)}.npz", ns=[f[0] for f in fr], arr=[f[1] for f in fr], cap=[f[4] for f in fr],
                     mic=np.concatenate([f[2] for f in fr]),
                     out=np.concatenate([f[3] if f[3] is not None else f[2] for f in fr]), ref=cl.pcm, notes=json.dumps(self.notes.get(talker, {})), t0=cl.t0 or -1.0, dispatch=cl.dispatch, c=lst.c or 0.0)
            del self.dumps[(t, toy)]
        self.notes.pop(talker, None)

    # ---- reporting
    def finish(self, talker: str) -> list[str]:
        """The talker has finished (or was cut): one summary line per listener, numbers only, then reset the counters."""
        out = []
        with self.lock:
            if self.dump_dir:
                self._write_dump(talker)
            for toy, l in self.listeners.items():
                p = l.pairs.get(talker)
                if p is None or (p.sum_d <= 0 and not p.n_m):
                    continue
                out.append(f"aec {talker}->{toy}: state {p.state}, mic rms {np.sqrt(p.sum_m / max(p.n_m, 1)):.0f} while the toy talks (room noise {l.noise2 ** .5:.0f}), "
                           f"ERLE {10 * np.log10(max(p.sum_d, 1e-3) / max(p.sum_e, 1e-3)):.1f} dB over the clip, lag "
                           f"{p.stats['lag_ms']:.0f} ms, residual/echo q={p.q:.3f}, drift {p.eps * 1e6:+.0f} ppm, "
                           f"barges {p.stats['barges']}, echo-path resets {p.stats['mismatch']}")
                p.sum_d = p.sum_e = p.sum_m = 0.0
                p.n_m = 0
            stored = False
            if self.paths is not None:
                for l in self.listeners.values():
                    p = l.pairs.get(talker)
                    # only a path the filter trusts: locked, converged, and the magnitude has been learnt
                    if p is not None and p.state == "locked" and p.q < 0.3 and p.D is not None and p.sup.H2 is not None and p.sup.acc_x.any():
                        self.paths.put(p, time.time())
                        stored = True
        if stored:
            self.paths.save()
        return out

    def snapshot(self) -> dict:
        with self.lock:
            return {f"{p.talker}->{toy}": dict(state=p.state, q=round(p.q, 3), **{k: (round(float(v), 1) if isinstance(v, float) else v) for k, v in p.stats.items()})
                    for toy, l in self.listeners.items() for p in l.pairs.values()}
