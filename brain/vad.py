"""Per-toy voice activity detection -> whole utterances."""
from __future__ import annotations

import collections
import logging
import queue
import time
from dataclasses import dataclass

import numpy as np
import webrtcvad

from . import config

FRAME_MS = 20


@dataclass
class Utterance:
    toy: str
    start: float
    end: float
    pcm: np.ndarray       # int16 mono 16 kHz
    rms: float            # mean RMS over voiced frames: loudest mic = closest toy
    last_voiced_received: float | None = None  # monotonic host receipt time, not sensor time
    emitted: float | None = None
    arbitrated: float | None = None
    speech_ms: float = 0.0   # first voiced pre-roll to last voiced frame, host clock
    start_mono: float | None = None   # monotonic onset of the first voiced frame; the metrics' response latency starts here
    extraction: object = None         # voxlock_ears.Take: this line with other voices taken out (voice lock, off by default)


class Segmenter:
    def __init__(self, toy: str, out: "queue.Queue[Utterance]"):
        self.toy, self.out = toy, out
        self.vad = webrtcvad.Vad(config.VAD_AGGRESSIVENESS)
        self.noise = 150.0
        self.level = 0.0
        self.story_until = 0.0    # monotonic: until then the child is reading a story (a longer pause ends a sentence)
        self.short_until = 0.0    # monotonic: until then (the child just cut a toy off) a very short utterance counts
        self.lock = None          # voxlock_ears.VoxLockEars (voice lock), or None
        self.take = None          # its Take for the utterance in progress
        self.on_pause = None      # called once when the speaker pauses (config.EARS_EARLY_MS): the ears start on the words so far
        self.reset()

    def reset(self):
        self.pre = collections.deque(maxlen=config.VAD_PREROLL_FRAMES)
        self.hist = collections.deque(maxlen=10)
        self.active = False
        self.buf: list[np.ndarray] = []
        self.voiced = 0
        self.voiced_rms = 0.0
        self.silence = 0
        if getattr(self, "take", None) is not None:    # a line abandoned half way: the extractor is free for the next one
            try:
                self.take.abort()
            except Exception:  # noqa: BLE001
                pass
        self.take = None

    def feed(self, pcm: np.ndarray):
        if len(pcm) != 320:
            return
        rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
        self.level = rms
        speech = (rms > max(config.ENERGY_FLOOR, self.noise * config.NOISE_MULT)
                  and self.vad.is_speech(pcm.tobytes(), config.SAMPLE_RATE))
        if not speech:
            self.noise = 0.98 * self.noise + 0.02 * rms
        if not self.active:
            self.pre.append(pcm)
            self.hist.append(speech)
            if sum(self.hist) >= config.START_FRAMES:
                self.active = True
                self.start = time.time() - len(self.pre) * FRAME_MS / 1000
                self.buf = list(self.pre)
                self.voiced, self.voiced_rms, self.silence = sum(self.hist), rms * sum(self.hist), 0
                self.last_voiced_received = time.monotonic()
                self.start_mono = self.last_voiced_received - len(self.pre) * FRAME_MS / 1000
                h = list(self.hist)   # onset = first voiced frame still in the detection window (the pre-roll also holds silence)
                self.onset_mono = self.last_voiced_received - (len(h) - h.index(True)) * FRAME_MS / 1000 if True in h else self.start_mono
                if self.lock is not None:   # voice lock: extraction runs only while a line is being heard
                    self.take = self.lock.begin(self.toy, self.buf)
            return
        self.buf.append(pcm)
        if self.take is not None:
            try:
                self.take.push(pcm)
            except Exception:  # noqa: BLE001 - a head start only: never in the way of the utterance itself
                self.take = None
        if speech:
            self.last_voiced_received = time.monotonic()
            self.voiced += 1
            self.voiced_rms += rms
            self.silence = 0
        else:
            self.silence += 1
            if (self.on_pause and self.silence * FRAME_MS == config.EARS_EARLY_MS
                    and self.voiced * FRAME_MS >= config.MIN_SPEECH_MS):
                try:
                    self.on_pause(self)
                except Exception:  # noqa: BLE001 - a head start only: never in the way of the utterance itself
                    pass
        short = self.start_mono <= self.short_until          # began while / just after the child talked over a toy
        enough = self.voiced * FRAME_MS >= (config.MIN_SPEECH_BARGE_MS if short else config.MIN_SPEECH_MS)
        quiet_ms = self.silence * FRAME_MS
        # too little speech for a line yet: a toy's name before a comma ("Penny, how do you spell friend?") is under the minimum
        # on its own and was thrown away on every mic, so no toy was ever named (live Nov 30). It waits SHORT_HOLD_MS for the rest.
        if ((quiet_ms >= (config.STORY_END_SILENCE_MS if time.monotonic() < self.story_until else config.turn_start_ms())
                and (enough or quiet_ms >= config.SHORT_HOLD_MS))
                or len(self.buf) * FRAME_MS >= config.MAX_UTTER_MS):
            ext = None
            if self.take is not None:
                try:
                    ext = self.take.finish() if enough else self.take.abort()
                except Exception:  # noqa: BLE001
                    ext = None
                if not enough:
                    ext = None
                self.take = None
            if enough:
                pcm_all = np.concatenate(self.buf[: len(self.buf) - max(0, self.silence - 10)])
                self.out.put(Utterance(self.toy, self.start, time.time(), pcm_all,
                                       self.voiced_rms / max(1, self.voiced),
                                       self.last_voiced_received, time.monotonic(), None,
                                       (self.last_voiced_received - self.start_mono) * 1000, self.onset_mono, ext))
            self.reset()

log = logging.getLogger("vad")


def arbitrate(first: Utterance, q: "queue.Queue[Utterance]", expected_toys=None, cut=None, pending=None) -> Utterance:
    """The same voice reaches every toy's mic: keep the loudest copy that holds the whole line. A mic that opened late (the
    talking toy's own after a cut-in, or one the cut-in could not hand the start of the line to) has only the end of it and is
    often the loudest: a copy more than ARBITRATE_SHORT_S shorter than the longest is left out.

    cut = (cutter, talker) when the child has just talked over a toy. The mic that made the cut was handed the line from its
    first sound, the talker's own mic only opened when it stopped: the wait is then up to ARBITRATE_CUT_S for the cutter's copy,
    and the talker's copy is picked only when there is no other.

    pending() = the toys whose mics are still inside these words. The quietest mic ends a line first (its floor is closest to
    the voice); the louder ones hear the room a little longer, and their copies were left out after ARBITRATE_S and answered
    again as a second turn (live Nov 30). They are waited for up to ARBITRATE_PENDING_S."""
    copies = [first]
    expected = set(expected_toys) if expected_toys is not None else None
    seen = {first.toy}
    cutter, talker = cut if cut else (None, None)
    t0 = time.monotonic()
    while True:
        waiting = cutter is not None and cutter not in seen
        late = bool(pending) and bool((set(pending()) & (expected if expected is not None else set(pending()))) - seen)
        wait = max(config.ARBITRATE_S, config.ARBITRATE_CUT_S if waiting else 0.0, config.ARBITRATE_PENDING_S if late else 0.0)
        left = t0 + wait - time.monotonic()
        if left <= 0 or (expected is not None and expected <= seen):
            break
        try:
            u = q.get(timeout=min(left, 0.05) if late else left)
        except queue.Empty:
            if late:
                continue
            break
        if u.start < first.end + 1.0 and u.end > first.start - 1.0:   # overlapping speech
            seen.add(u.toy)
            copies.append(u)
        else:
            q.put(u)   # a genuinely separate utterance: leave it for the next turn
            break
    if not cut and len(copies) > 1:
        log.info("copies: %s (waited %.2fs)", ", ".join(f"{u.toy} {len(u.pcm) / config.SAMPLE_RATE:.1f}s rms={u.rms:.0f}" for u in copies),
                 time.monotonic() - t0)
    if cut:
        log.info("cut-in copies: %s (cut by %s over %s, waited %.2fs)", ", ".join(
            f"{u.toy} {len(u.pcm) / config.SAMPLE_RATE:.1f}s rms={u.rms:.0f}" for u in copies), cutter, talker, time.monotonic() - t0)
    pool = [u for u in copies if u.toy != talker] or copies
    need = max(len(u.pcm) for u in pool) - int(config.ARBITRATE_SHORT_S * config.SAMPLE_RATE)
    best = None
    by_snr = config.ARBITRATE_BY_SNR and len(pool) > 1
    score = (lambda u: (round(est_snr(u.pcm), 1), u.rms)) if by_snr else (lambda u: u.rms)
    for u in pool:   # the first of equally good copies, as before
        if len(u.pcm) >= need and (best is None or score(u) > score(best)):
            best = u
    if best is not None and best.extraction is None:   # the extractor ran on one mic only: its copy of the same line serves
        best.extraction = next((u.extraction for u in copies if u.extraction is not None), None)
    return best


def est_snr(pcm) -> float:
    """Speech over noise in one copy, with no reference (tools/hearing/multimic_vote.py): the 10th percentile of 20 ms frame
    levels is the floor, the top 30% of frames the speech. Under noise the loudest copy is often the mic nearest the noise;
    the cleanest copy cut words wrong 16.3% -> 7.8% with noise 5 dB under the voice, and 27.6% -> 25.2% with a TV 10 dB under
    (213 recordings, Dec 5). Same in a quiet room (2.9%)."""
    x = np.frombuffer(pcm, "<i2").astype(np.float32) if isinstance(pcm, (bytes, bytearray)) else np.asarray(pcm, np.float32)
    n = len(x) // 320
    if n < 5:
        return 0.0
    r = np.sort(np.sqrt((x[:n * 320].reshape(n, 320) ** 2).mean(1)))
    return float(20 * np.log10((np.sqrt((r[int(.7 * n):] ** 2).mean()) + 1e-6) / (r[max(0, int(.1 * n))] + 1e-6)))


def normalize(pcm: np.ndarray, peak: float = 0.7) -> np.ndarray:
    """A steady level for the model. The 99.9th percentile sets it, not the loudest sample: one restart click of a mic (twenty
    times a voice) in the clip left the child's words three to nine times too quiet (live Nov 28)."""
    x = pcm.astype(np.float32)
    m = (float(np.percentile(np.abs(x), 99.9)) if len(x) else 0.0) or 1.0
    return np.clip(x * (peak * 32767 / m), -32768, 32767).astype("<i2")
