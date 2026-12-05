"""Duck, then confirm: a suspected cut-in lowers the talking toy; the child going on stops it, quiet restores it. Fakes only."""
from __future__ import annotations

import sys
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brain import aec, atoms, config  # noqa: E402

B = 320


class DuckHubTests(unittest.TestCase):
    def setUp(self):
        for name, v in (("DUCK_CONFIRM", True), ("DUCK_MISS_MS", 100), ("DUCK_WINDOW_MS", 300)):   # the timings the tests were written for
            p = patch.object(config, name, v)
            p.start()
            self.addCleanup(p.stop)
        hub = atoms.AtomHub.__new__(atoms.AtomHub)
        hub.atoms, hub.by_ip, hub.by_addr = {}, {}, {}
        hub.monitor = None
        hub.mute_until, hub.force_mute, hub.talking, hub.play_id = 1e18, False, "dyno", 1
        hub.barge = atoms.BargeDetector()
        hub._barged, hub._barge_toy, hub._barge_frames, hub._barge_live = False, None, [], set()
        self.heard, self.cut, self.sent, self.aec_calls = [], [], [], []
        hub.on_audio = lambda toy, pcm: self.heard.append((toy, int(pcm[0])))
        hub.on_barge = lambda toy: self.cut.append(toy)
        hub.on_playback = None
        hub.on_button = lambda *a: None
        hub.sock = types.SimpleNamespace(sendto=lambda msg, addr: self.sent.append((msg, addr)))
        for toy, ip in (("dyno", "10.0.0.1"), ("sage", "10.0.0.2"), ("penny", "10.0.0.3")):
            a = atoms.Atom(mac=toy, ip=ip, toy=toy, last_seen=time.time())
            a.flags = {"duck": "1"}
            hub.atoms[toy], hub.by_ip[ip] = a, a
        hub.floor.human_start = lambda: None
        self.fire = False
        start = [np.full(B, 700, "<i2"), np.full(B, 800, "<i2")]

        def feed(toy, pcm, seq, now, cap=None):
            if toy == "penny" and self.fire:
                self.fire = False
                return aec.Out(pcm, cancelling=True, talker="dyno", barge=start)
            return aec.Out(pcm, cancelling=True, talker="dyno")
        hub.aec = types.SimpleNamespace(feed=feed, cut_in_others=lambda l, t: {}, stopped=lambda *a: None,
                                        ducked=lambda *a: self.aec_calls.append(("duck",) + a[:1] + (round(a[2], 3),)),
                                        unducked=lambda *a: self.aec_calls.append(("unduck", a[0])))
        self.speech = True
        hub._duck_vad = types.SimpleNamespace(is_speech=lambda b, r: self.speech)
        self.hub, self.seq = hub, 0

    def mic(self, toy, value=900):
        self.seq += 1
        self.hub._handle(b"M" + self.seq.to_bytes(2, "little") + np.full(B, value, "<i2").tobytes(), self.hub.atoms[toy].ip, 0)

    def suspect(self):
        self.fire = True
        self.mic("penny")

    def test_a_suspected_cut_in_lowers_the_toy_and_does_not_stop_it(self):
        self.suspect()
        self.assertEqual(self.cut, [])
        self.assertEqual(self.sent, [(b"DUCK 50", ("10.0.0.1", config.ATOM_PORT))])        # -12 dB is half the volume setting (amplitude ~ volume^2)
        self.assertEqual(self.aec_calls, [("duck", "dyno", 0.251)])                           # the echo reference follows
        self.assertEqual(self.heard, [])                                                       # mics stay closed while it is checked

    def test_the_child_going_on_confirms_and_the_line_is_handed_on_whole(self):
        self.suspect()
        for _ in range(5):                                                                     # DUCK_CONFIRM_MS = 100 ms
            self.mic("penny", 900)
        self.assertEqual(self.cut, ["penny"])
        self.assertIsNone(self.hub._suspect)
        self.assertEqual([v for t, v in self.heard], [700, 800] + [900] * 5)                  # the start, then every frame since, in order
        self.assertEqual(sum(m.startswith(b"UNDUCK") for m, _ in self.sent), 0)                # restored when the line ends (_send), after the stop

    def test_a_noise_that_stops_restores_the_level_and_nobody_is_cut(self):
        self.suspect()
        self.speech = False
        for _ in range(5):                                                                     # DUCK_MISS_MS = 100 ms
            self.mic("penny", 900)
        self.assertEqual(self.cut, [])
        self.assertIsNone(self.hub._suspect)
        self.assertEqual(self.sent[-1][0], b"UNDUCK")
        self.assertEqual(self.aec_calls[-1], ("unduck", "dyno"))
        self.speech = True
        self.suspect()                                                                         # and the next suspicion starts afresh
        self.assertEqual(self.sent[-1][0], b"DUCK 50")

    def test_the_window_ends_it_when_speech_comes_in_dribs(self):
        self.suspect()
        with patch.object(config, "DUCK_CONFIRM_MS", 1000):
            for i in range(config.DUCK_WINDOW_MS // 20 + 2):
                self.speech = i % 3 == 0                                                       # never two quiet frames in a row: no early drop
                self.mic("penny", 900)
        self.assertEqual(self.cut, [])
        self.assertEqual(self.sent[-1][0], b"UNDUCK")

    def test_a_toy_without_the_firmware_is_stopped_at_once_as_before(self):
        self.hub.atoms["dyno"].flags = {}
        self.suspect()
        self.assertEqual(self.cut, ["penny"])
        self.assertEqual(self.sent, [])

    def test_off_by_default_means_stopped_at_once(self):
        with patch.object(config, "DUCK_CONFIRM", False):
            self.suspect()
        self.assertEqual(self.cut, ["penny"])
        self.assertEqual(self.sent, [])

    def test_the_default_is_off(self):
        import os, subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith("SENTIENT_")}
        out = subprocess.run([sys.executable, "-c", "from brain import config as c; print(c.DUCK_CONFIRM, c.CONT_REUSE_EARS, c.UNFINISHED_HOLD_S, c.REPLY_GRACE_S)"],
                             cwd=str(Path(__file__).resolve().parent.parent), env=env, capture_output=True, text=True).stdout.split()
        self.assertEqual(out, ["False", "True", "0.0", "0.0"])   # CONT_REUSE_EARS on since Dec 5

    def test_the_end_of_a_line_always_restores_the_level(self):
        self.suspect()
        self.hub._suspect = None
        self.hub.unduck("dyno")                                                                # what _send's finally does
        self.assertEqual(self.sent[-1][0], b"UNDUCK")
        n = len(self.sent)
        self.hub.unduck("dyno")                                                                # nothing to restore: no packet
        self.assertEqual(len(self.sent), n)

    def test_the_loudness_path_hands_on_every_frame_too(self):
        self.hub.aec = None
        fed = []
        self.hub.barge = types.SimpleNamespace(feed=lambda toy, pcm, pid: ([np.full(B, 5, "<i2")] if not fed and not fed.append(1) else None), max_ratio=0)
        self.mic("penny", 900)                                                                 # suspicion from the loudness detector
        for _ in range(5):
            self.mic("penny", 900)
        self.assertEqual(self.cut, ["penny"])
        self.mic("penny", 901)                                                                 # the mic is live now
        self.assertEqual([v for t, v in self.heard if t == "penny"], [5] + [900] * 5 + [901])


class DuckReferenceTests(unittest.TestCase):
    def test_the_reference_follows_the_lowered_speaker_and_back(self):
        m = aec.AecManager()
        pcm = np.full(16000, 1000.0, np.float32)
        clip = m.begin("dyno", pcm, 0.0, t0=10.0)
        m.ducked("dyno", 10.2, 0.25)
        k = int((10.2 + config.DUCK_LATENCY_S - 10.0) * aec.FS)
        np.testing.assert_allclose(clip.pcm[:k], 1000)
        np.testing.assert_allclose(clip.pcm[k:], 250)
        np.testing.assert_allclose(pcm, 1000)                                                  # the caller's array is untouched
        m.unducked("dyno", 10.5)
        k2 = int((10.5 + config.DUCK_LATENCY_S - 10.0) * aec.FS)
        np.testing.assert_allclose(clip.pcm[k:k2], 250)
        np.testing.assert_allclose(clip.pcm[k2:], 1000)
        self.assertIsNone(clip.duck)


if __name__ == "__main__":
    unittest.main()
