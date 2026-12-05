"""Voice lock (brain/voxlock_ears.py): no model needed, a fake extractor stands in for VoxLock."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from brain import config
from brain.director import Director
from brain.vad import Segmenter, Utterance, arbitrate
from brain.voxlock_ears import VoxLockEars


class FakeSession:
    def __init__(self, eng):
        self.eng, self.n = eng, 0

    def reset(self): pass

    def push(self, x):
        self.eng.pushed += len(x)
        if self.eng.fail:
            raise RuntimeError("boom")
        if self.eng.delay:
            time.sleep(self.eng.delay)
        self.n += len(x)
        return np.asarray(x, np.float32) * self.eng.gain

    def flush(self):
        n, self.n = self.n, 0
        return np.zeros(0, np.float32)


class FakeEngine:
    def __init__(self, gain=1.0, fail=False, delay=0.0):
        self.gain, self.fail, self.delay, self.pushed, self.enrolled_with = gain, fail, delay, 0, None

    def enroll_voice(self, sample):
        self.enrolled_with = len(sample)
        return {"enroll_n": np.ones((2, 2), np.float32)}

    def new_stream(self, voice):
        return FakeSession(self)


def tone(n, amp=3000, f=200):
    return (amp * np.sin(2 * np.pi * f * np.arange(n) / 16000)).astype(np.int16)


def make(eng, enabled=True, voice=True, tmp=None):
    with patch.object(config, "VOXLOCK", enabled):
        vl = VoxLockEars(engine_factory=lambda: eng, voice_file=tmp or "")
    if voice:
        vl.voice = {"enroll_n": np.ones((2, 2), np.float32)}
        vl.session = eng.new_stream(vl.voice)
        vl._load_async()
        for _ in range(100):
            if vl.engine is not None:
                break
            time.sleep(0.01)
    return vl


def speak(seg, frames=40, quiet=60, pace=0.003):
    """Drive a Segmenter with loud 20 ms frames, patching the VAD so tone counts as speech."""
    for i in range(frames):
        seg.feed(tone(320, 4000, 200 + i))
        time.sleep(pace)
    for _ in range(quiet):
        seg.feed(np.zeros(320, np.int16))
        time.sleep(pace)


def seg_for(vl, toy="dyno"):
    q = queue.Queue()
    s = Segmenter(toy, q)
    s.vad.is_speech = lambda b, sr: np.abs(np.frombuffer(b, np.int16)).max() > 500
    if vl is not None:
        vl.attach(s)
    return s, q


class VoxLockTests(unittest.TestCase):
    def test_flag_off_never_imports_voxlock(self):
        code = ("import sys; sys.path.insert(0, %r)\nfrom brain import config, vad, director\n"
                "import numpy as np, queue\ns = vad.Segmenter('dyno', queue.Queue())\n"
                "assert config.VOXLOCK is False and s.lock is None\n"
                "assert 'voxlock' not in sys.modules and 'brain.voxlock_ears' not in sys.modules, 'imported'\n") % str(Path(__file__).resolve().parent.parent)
        env = {**os.environ, "SENTIENT_VOXLOCK": "0"}
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_flag_off_segmenter_is_unchanged(self):
        seg, q = seg_for(None)
        speak(seg)
        u = q.get_nowait()
        self.assertIsNone(u.extraction)
        self.assertIs(Director._locked(u.extraction, u.pcm), u.pcm)

    def test_disabled_or_not_enrolled_gives_no_take(self):
        for kw in ({"enabled": False}, {"voice": False}):
            eng = FakeEngine()
            vl = make(eng, **kw)
            seg, q = seg_for(vl)
            speak(seg)
            self.assertIsNone(q.get_nowait().extraction)
            self.assertEqual(eng.pushed, 0)

    def test_extracted_audio_used(self):
        eng = FakeEngine(gain=0.5)
        vl = make(eng)
        seg, q = seg_for(vl)
        speak(seg)
        u = q.get_nowait()
        self.assertIsNotNone(u.extraction)
        y = Director._locked(u.extraction, u.pcm)
        self.assertIsNot(y, u.pcm)
        self.assertEqual(len(y), len(u.pcm))
        self.assertAlmostEqual(float(np.abs(y).max()) / float(np.abs(u.pcm).max()), 0.5, delta=0.02)

    def test_fallback_on_error(self):
        vl = make(FakeEngine(fail=True))
        seg, q = seg_for(vl)
        speak(seg)
        u = q.get_nowait()
        self.assertIs(Director._locked(u.extraction, u.pcm), u.pcm)

    def test_fallback_when_late(self):
        vl = make(FakeEngine(delay=0.5))
        seg, q = seg_for(vl)
        speak(seg)
        u = q.get_nowait()
        with patch.object(config, "VOXLOCK_WAIT_S", 0.05):
            self.assertIs(Director._locked(u.extraction, u.pcm), u.pcm)

    def test_fallback_on_near_silence(self):
        vl = make(FakeEngine(gain=0.01))
        seg, q = seg_for(vl)
        speak(seg)
        u = q.get_nowait()
        self.assertIs(Director._locked(u.extraction, u.pcm), u.pcm)

    def test_broken_take_never_raises(self):
        class Bad:
            def audio(self, pcm): raise RuntimeError("x")
        pcm = tone(1600)
        self.assertIs(Director._locked(Bad(), pcm), pcm)

    def test_no_extraction_while_no_segmenter_active(self):
        eng = FakeEngine()
        vl = make(eng)
        seg, q = seg_for(vl)
        for _ in range(100):
            seg.feed(np.zeros(320, np.int16))
        time.sleep(0.1)
        self.assertEqual(eng.pushed, 0)
        self.assertIsNone(vl._owner)
        speak(seg)
        time.sleep(0.1)
        self.assertGreater(eng.pushed, 0)
        n = eng.pushed
        for _ in range(100):
            seg.feed(np.zeros(320, np.int16))
        time.sleep(0.1)
        self.assertEqual(eng.pushed, n)       # idle again: nothing more is extracted
        self.assertIsNone(vl._owner)

    def test_only_one_mic_extracted_and_copy_borrowed(self):
        eng = FakeEngine()
        vl = make(eng)
        a, qa = seg_for(vl, "dyno")
        b, qb = seg_for(vl, "sage")
        for i in range(40):
            a.feed(tone(320, 4000, 200 + i)); b.feed(tone(320, 3000, 200 + i))
        self.assertIsNotNone(a.take)
        self.assertIsNone(b.take)
        for _ in range(60):
            a.feed(np.zeros(320, np.int16)); b.feed(np.zeros(320, np.int16))
        ua, ub = qa.get_nowait(), qb.get_nowait()
        self.assertIsNotNone(ua.extraction)
        self.assertIsNone(ub.extraction)
        ub.rms, ua.rms = 9000, 100          # sage is the louder copy and wins; it uses dyno's extraction
        q = queue.Queue(); q.put(ua)
        with patch.object(config, "ARBITRATE_BY_SNR", False):     # same tone on both mics: the levels set above decide
            best = arbitrate(ub, q, expected_toys=["dyno", "sage"])
        self.assertIs(best, ub)
        self.assertIs(best.extraction, ua.extraction)

    def test_abandoned_line_frees_the_extractor(self):
        vl = make(FakeEngine())
        seg, q = seg_for(vl)
        for i in range(10):
            seg.feed(tone(320, 4000, 200 + i))
        self.assertIsNotNone(vl._owner)
        seg.reset()
        self.assertIsNone(vl._owner)

    def test_backlog_gives_up_not_blocks(self):
        vl = make(FakeEngine(delay=0.3))
        seg, q = seg_for(vl)
        t0 = time.monotonic()
        speak(seg, frames=100, quiet=60, pace=0)
        self.assertLess(time.monotonic() - t0, 1.0)     # the mic thread never waits for the extractor
        u = q.get_nowait()
        self.assertIs(Director._locked(u.extraction, u.pcm), u.pcm)

    def test_continued_utterance_uses_plain_audio(self):
        import dataclasses
        u = Utterance("dyno", 0, 1, tone(1600), 100.0, extraction=object())
        self.assertIsNone(dataclasses.replace(u, extraction=None).extraction)

    def test_enrolment_keeps_no_audio(self):
        eng = FakeEngine()
        with tempfile.TemporaryDirectory() as d, patch.object(config, "VOXLOCK_PERSIST", True):
            f = os.path.join(d, "voice.npz")
            vl = make(eng, voice=False, tmp=f)
            vl.enrol_next("dyno")
            u = Utterance("dyno", 0, 4, tone(16000 * 4), 3000.0)
            self.assertTrue(vl.offer(Utterance("sage", 0, 1, tone(8000), 1.0)))   # swallowed, not gathered
            self.assertTrue(vl.offer(u))
            for _ in range(100):
                if vl.enrolled:
                    break
                time.sleep(0.02)
            self.assertTrue(vl.enrolled)
            self.assertFalse(vl.offer(u))                      # done: utterances are turns again
            self.assertGreaterEqual(eng.enrolled_with, 3 * 16000)
            with np.load(f) as z:
                self.assertEqual(set(z.files), {"enroll_n"})   # derived tensors only
                self.assertLess(sum(z[k].size for k in z.files), 16000 * 3)   # nothing audio-sized
            self.assertEqual(os.stat(f).st_mode & 0o777, 0o600)
            vl.wipe()
            self.assertFalse(os.path.exists(f))
            self.assertFalse(vl.enrolled)
            self.assertEqual(vl._enrol, None)

    def test_the_voice_is_kept_on_disk_by_default(self):
        self.assertTrue(config.VOXLOCK_PERSIST)

    def test_persist_off_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d, patch.object(config, "VOXLOCK_PERSIST", False):
            f = os.path.join(d, "voice.npz")
            vl = make(FakeEngine(), voice=False, tmp=f)
            self.assertTrue(vl.enrol_audio(np.zeros(48000, np.float32)))
            self.assertFalse(os.path.exists(f))

    def test_voice_reloaded_after_restart(self):
        with tempfile.TemporaryDirectory() as d, patch.object(config, "VOXLOCK_PERSIST", True):
            f = os.path.join(d, "voice.npz")
            make(FakeEngine(), voice=False, tmp=f).enrol_audio(np.zeros(48000, np.float32))
            vl = make(FakeEngine(), voice=False, tmp=f)
            self.assertTrue(vl.enrolled)


if __name__ == "__main__":
    unittest.main()
