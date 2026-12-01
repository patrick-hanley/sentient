"""Voice lock (VoxLock target-speaker extraction) in front of the ears. OFF unless SENTIENT_VOXLOCK=1 and a voice is enrolled.

While a mic's Segmenter is active its frames also go, 80 ms at a time, through the extractor on one worker thread, so the extracted
audio of an utterance is ready ~50 ms after it ends (Jetson, int8, 3 threads: 57 ms per chunk, +111 MB). Nothing runs while no
Segmenter is active. The three mics hear the same voice: only ONE mic is extracted at a time (the first to open); another copy of
the line that wins the arbitration borrows that extraction (vad.arbitrate). Any failure, lag or near-silent output -> the plain audio
is used, exactly as with the flag off. `voxlock` is imported only inside _RealEngine, i.e. never with the flag off.

Enrolment and privacy. The extractor needs a 3 s sample of the child; its encoder turns it into (enroll_n 257x376, k, v) tensors and
the extractor takes those, not the audio. The audio is RAM-only and dropped as soon as they are made. `enroll_n` looks like a
magnitude spectrogram of the sample (no phase) - not audio, but not a compact embedding either, and it cannot be dropped (the
extractor model takes it as input). Stored on disk only when VOXLOCK_PERSIST (default), file mode 600, in brain/data (git-ignored),
removed by wipe(); never logged. Treat it like a voice print: Parent Board consent rules apply before this goes beyond testing.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import wave

import time

import numpy as np

from . import config

log = logging.getLogger("voxlock")
CHUNK = 1280            # 80 ms at 16 kHz
SAMPLE_S = 3.2          # voiced audio gathered for an enrolment (the model uses its loudest 3 s)


class _RealEngine:
    """The voxlock package. Imported here and only here."""
    def __init__(self, model_dir, threads):
        import voxlock
        from voxlock import core
        self.core = core
        self.vl = voxlock.VoxLock(model_dir=model_dir, precision="int8", threads=threads)

    def enroll_voice(self, sample) -> dict:
        s = self.core.fit_sample(sample)
        return dict(zip(("enroll_n", "k", "v"), self.vl.enroll.run(None, {"enroll": s[None]})))

    def new_stream(self, voice):
        st = object.__new__(self.core.Stream)     # Stream.__init__ would run the encoder again, on audio we no longer have
        st.vl, st.voice = self.vl, voice
        st.h = np.zeros(self.vl.state, np.float32)
        st.c = np.zeros_like(st.h)
        st._start()
        return _Session(st)


class _Session:
    def __init__(self, st):
        self.st = st

    def reset(self):
        self.st.h[:] = 0
        self.st.c[:] = 0

    def push(self, x):
        return self.st.push(x, frames_per_run=len(x) // 128)

    def flush(self):
        return self.st.flush()


class Take:
    """One utterance on one mic going through the extractor. Created by VoxLockEars.begin; fed with every frame the Segmenter keeps."""
    def __init__(self, owner, toy):
        self.owner, self.toy = owner, toy
        self.ok = True
        self.parts: list = []          # extracted audio, one array per flush (a pause checkpoint and the end)
        self._events: list = []
        self._pending: list = []
        self._n = 0
        self.queued = 0                # chunks waiting for the worker
        self._out: list = []           # extracted audio since the last flush (worker thread only)
        self.closed = False
        self.ms: list = []             # worker time per 80 ms chunk (numbers only, for the log)

    def push(self, pcm):
        if self.closed or not self.ok:
            return
        self._pending.append(np.asarray(pcm, np.float32) / 32768.0)
        self._n += len(pcm)
        if self._n >= CHUNK:
            x, self._pending, self._n = np.concatenate(self._pending), [], 0
            if self.queued >= config.VOXLOCK_BACKLOG:
                self.ok = False        # the worker cannot keep up: plain audio for this one
                log.warning("voice lock behind, plain audio for this utterance (%d chunks done, %.0f ms each on average, %.0f max)",
                            len(self.ms), float(np.mean(self.ms)) if self.ms else 0.0, max(self.ms, default=0.0))
                return
            self.queued += 1
            self.owner._q.put(("chunk", self, x))

    def checkpoint(self):
        """Extract what has been heard so far (a pause): the ears can start on it. Later frames continue the same stream."""
        return self._flush(final=False)

    def finish(self):
        r = self._flush(final=True)
        if self.ms:
            log.info("voice lock: %d chunks, %.0f ms each on average, %.0f max (80 ms of audio each)", len(self.ms), float(np.mean(self.ms)), max(self.ms))
        self.closed = True
        self.owner._release(self)
        return r

    def abort(self):
        if self.closed:
            return
        self.closed = True
        self.ok = False
        self.owner._release(self)
        self.owner._q.put(("drop", self, None))

    def _flush(self, final):
        if self.closed:
            return self
        x = np.concatenate(self._pending) if self._pending else np.zeros(0, np.float32)
        self._pending, self._n = [], 0
        ev = threading.Event()
        self._events.append(ev)
        self.owner._q.put(("flush", self, (x, ev)))
        return self

    def audio(self, plain, wait=None):
        """The extracted audio (int16 scale, as long as `plain`), or None when the plain audio should be used."""
        try:
            wait = config.VOXLOCK_WAIT_S if wait is None else wait
            for ev in list(self._events):
                if not ev.wait(wait):
                    log.warning("voice lock late, plain audio")
                    return None
            if not self.ok or not self.parts:
                return None
            y = np.concatenate(self.parts) * 32768.0
            plain = np.asarray(plain, np.float32)
            n = min(len(y), len(plain))
            if n < 3 * 320 or len(y) < 0.9 * len(plain):
                return None
            y = y[:len(plain)]
            fp = plain[:n // 320 * 320].reshape(-1, 320)
            fy = y[:n // 320 * 320].reshape(-1, 320)
            rp = np.sqrt((fp ** 2).mean(1))
            idx = np.where(rp > max(60.0, min(4.0 * float(np.percentile(rp, 20)), 0.5 * float(rp.max()))))[0]
            if not len(idx):
                return None
            if np.sqrt((fy[idx] ** 2).mean()) < config.VOXLOCK_MIN_RATIO * np.sqrt((fp[idx] ** 2).mean()):
                log.info("voice lock found no voice, plain audio")
                return None
            return y
        except Exception:  # noqa: BLE001 - never costs a turn
            log.exception("voice lock audio failed, plain audio")
            return None


class VoxLockEars:
    def __init__(self, engine_factory=None, voice_file=None):
        self.enabled = config.VOXLOCK
        self.factory = engine_factory or (lambda: _RealEngine(config.VOXLOCK_DIR, config.VOXLOCK_THREADS))
        self.voice_file = voice_file if voice_file is not None else config.VOXLOCK_VOICE
        self.voice = None              # the enrolled tensors; None = not enrolled
        self.engine = None
        self.session = None
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._owner = None
        self._worker = None
        self._loading = False
        self._enrol = None             # {"toy": str|None, "pcm": [arrays], "n": samples, "t": deadline}
        if self.enabled:
            self._read_voice()
            if self.voice is not None:
                self._load_async()

    # ---- state
    @property
    def enrolled(self):
        return self.voice is not None

    def status(self) -> dict:
        return {"on": self.enabled, "enrolled": self.enrolled, "loaded": self.session is not None,
                "enrolling": None if self._enrol is None else (self._enrol["toy"] or "any")}

    # ---- loading (lazy, once, only with the flag on and a voice enrolled)
    def _load_async(self):
        with self._lock:
            if self._loading or self.engine is not None or not self.enabled:
                return
            self._loading = True
        threading.Thread(target=self._load, daemon=True, name="voxlock-load").start()

    def _load(self):
        try:
            eng = self.factory()
            if self.voice is not None:
                self.session = eng.new_stream(self.voice)
            self.engine = eng
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True, name="voxlock")
                self._worker.start()
            log.info("voice lock ready")
        except Exception:  # noqa: BLE001
            log.exception("voice lock off (model not loaded)")
            self.enabled = False
        finally:
            self._loading = False

    # ---- the Segmenter side
    def attach(self, seg):
        seg.lock = self

    def begin(self, toy, frames):
        """A Segmenter opened: a Take that is fed from now on, or None (off, not enrolled, not loaded yet, another mic is being extracted)."""
        try:
            if not (self.enabled and self.voice is not None):
                return None
            if self.session is None:
                self._load_async()
                return None
            with self._lock:
                if self._owner is not None:
                    return None
                t = self._owner = Take(self, toy)
            self._q.put(("begin", t, None))
            for f in frames:
                t.push(f)
            return t
        except Exception:  # noqa: BLE001
            log.exception("voice lock begin failed")
            return None

    def _release(self, take):
        with self._lock:
            if self._owner is take:
                self._owner = None

    # ---- worker
    def _run(self):
        while True:
            kind, take, arg = self._q.get()
            try:
                if kind == "begin":
                    self.session.flush()          # leftovers of a take that failed half way
                    self.session.reset()
                elif kind == "chunk":
                    take.queued -= 1
                    if take.ok:
                        t0 = time.perf_counter()
                        y = self.session.push(arg)
                        take.ms.append((time.perf_counter() - t0) * 1000)
                        if len(y):
                            take._out.append(y)
                elif kind == "flush":
                    x, ev = arg
                    try:
                        out, take._out = take._out, []
                        if take.ok and len(x):
                            out.append(self.session.push(x))
                        out.append(self.session.flush())      # always: the next take starts clean
                        if take.ok:
                            take.parts.append(np.concatenate(out))
                    finally:
                        ev.set()
                elif kind == "drop":
                    self.session.flush()
            except Exception:  # noqa: BLE001
                log.exception("voice lock failed, plain audio")
                take.ok = False
                if kind == "flush":
                    arg[1].set()

    # ---- enrolment
    def enrol_next(self, toy=None, seconds=60.0):
        """The next speech heard on this toy's mic (any mic if None) is the child: the toys stay silent while it is gathered."""
        import time
        self._enrol = {"toy": toy or None, "pcm": [], "n": 0, "t": time.monotonic() + seconds}

    def cancel_enrol(self):
        self._enrol = None

    def offer(self, utt) -> bool:
        """Director loop: True = this utterance went to the enrolment (not a turn). Audio is kept in RAM only until the voice is made."""
        import time
        e = self._enrol
        if e is None:
            return False
        if time.monotonic() > e["t"]:
            self._enrol = None
            return False
        if e["toy"] is None or utt.toy == e["toy"]:
            from . import hear
            x = hear.trim(utt.pcm)
            e["pcm"].append(x)
            e["n"] += len(x)
            if e["n"] >= SAMPLE_S * config.SAMPLE_RATE:
                self._enrol = None
                sample = np.concatenate(e["pcm"]).astype(np.float32) / 32768.0
                threading.Thread(target=self.enrol_audio, args=(sample,), daemon=True, name="voxlock-enrol").start()
        return True

    def enrol_wav(self, path) -> bool:
        """Enrol from a 16 kHz mono 16-bit WAV on the brain (testing). The file is only read."""
        with wave.open(str(path)) as w:
            assert w.getframerate() == config.SAMPLE_RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, "need 16 kHz mono 16-bit"
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
        return self.enrol_audio(x)

    def enrol_audio(self, sample) -> bool:
        try:
            if not self.enabled:
                return False
            if self.engine is None:
                self.engine = self.factory()
                if self._worker is None:
                    self._worker = threading.Thread(target=self._run, daemon=True, name="voxlock")
                    self._worker.start()
            voice = self.engine.enroll_voice(np.asarray(sample, np.float32))
            self._write_voice(voice)
            self.session = self.engine.new_stream(voice)
            self.voice = voice
            log.info("voice lock: voice enrolled")
            return True
        except Exception:  # noqa: BLE001
            log.exception("voice lock enrolment failed")
            return False

    def wipe(self):
        self.voice, self.session, self._enrol = None, None, None
        try:
            if self.voice_file and os.path.exists(self.voice_file):
                os.remove(self.voice_file)
        except OSError:
            log.exception("could not remove the voice lock file")

    def _write_voice(self, voice):
        if not (config.VOXLOCK_PERSIST and self.voice_file):
            return
        tmp = f"{self.voice_file}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            np.savez(f, **voice)
        os.replace(tmp, self.voice_file)

    def _read_voice(self):
        try:
            if self.voice_file and os.path.exists(self.voice_file):
                with np.load(self.voice_file) as z:
                    self.voice = {k: z[k] for k in z.files}
        except Exception:  # noqa: BLE001
            log.exception("voice lock file unreadable, not enrolled")
            self.voice = None
