"""Echo canceller, cut-in side: a pair that gives up on its filter must start learning again, and the reference is clipped the
way the toy's speaker clips it."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brain import aec, config, dsp  # noqa: E402

B = 320


class RelearnTests(unittest.TestCase):
    def test_learning_resumes_after_the_filter_is_given_up(self):
        """Half a second of loud leftover that never became a cut-in makes the pair distrust its filter and learn again. A cut-in
        that was half counted at that moment must not keep the pair frozen (it did: the pair stayed deaf until a restart)."""
        rng = np.random.default_rng(3)
        m = aec.AecManager(paths=None)
        lst = aec.Listener("penny")
        lst.noise2 = 5.0 ** 2
        pair = aec.Pair("dyno", lst)
        pair.qn, pair.qd = 0.1, 1.0                       # a filter the pair trusts
        pair.run, pair.voiced = 2, 0                      # two loud blocks counted towards a cut-in, not speech to the VAD
        x = rng.normal(0, 3000, B).astype(np.float32)
        for _ in range(25):                               # loud sound the filter cannot explain, for half a second
            m._block(pair, x, rng.normal(0, 2000, B).astype(np.float32))
        self.assertEqual(pair.q, 1.0, "the pair should have stopped trusting its filter")
        echo = 0.2 * x
        for _ in range(6):                                # past the hold-off, then the toy alone again
            m._block(pair, x, echo)
        self.assertTrue(pair.learn_ok, "the pair is still frozen: it will never trust its filter again")


class OnsetTests(unittest.TestCase):
    """What a cut-in hands to the ears starts at the child's first sound, not a fixed time before the loud run."""

    def frames_from(self, louder_blocks, run_start=120, n=128):
        m = aec.AecManager(paths=None)
        pair = aec.Pair("dyno", aec.Listener("penny"))
        for i in range(n):
            pair.res_ring.append((i * B, np.full(B, i, "<i2"), i in louder_blocks))
        pair.run_start = run_start * B
        return [int(f[0]) for f in m._from_onset(pair)]

    def test_no_earlier_sound_keeps_the_fixed_preroll(self):
        got = self.frames_from(set())
        self.assertEqual(got[0], 120 - config.AEC_PREROLL_FRAMES)
        self.assertEqual(got[-1], 127)

    def test_a_late_cut_reaches_back_to_the_first_sound(self):
        got = self.frames_from(set(range(60, 70)) | set(range(85, 100)))      # two words with a pause, then the loud run at 120
        self.assertEqual(got[0], 60 - config.AEC_ONSET_LEAD_FRAMES)

    def test_sound_before_a_long_pause_is_not_the_child(self):
        got = self.frames_from(set(range(40, 50)))                            # 70 blocks (1.4 s) of quiet before the run
        self.assertEqual(got[0], 120 - config.AEC_PREROLL_FRAMES)

    def test_never_further_back_than_the_limit(self):
        old, config.AEC_ONSET_MAX_FRAMES = config.AEC_ONSET_MAX_FRAMES, 50
        try:
            got = self.frames_from(set(range(0, 120)), run_start=125, n=130)      # louder all the way back
        finally:
            config.AEC_ONSET_MAX_FRAMES = old
        self.assertEqual(got[0], 125 - 50 - config.AEC_ONSET_LEAD_FRAMES)

    def test_never_back_into_an_earlier_clip(self):
        """The ring still holds the end of the talker's previous clip (blocks 0-79), then nothing until this clip (from 500)."""
        m = aec.AecManager(paths=None)
        pair = aec.Pair("dyno", aec.Listener("penny"))
        for i in list(range(0, 80)) + list(range(500, 530)):
            pair.res_ring.append((i * B, np.full(B, i % 1000, "<i2"), True))
        pair.run_start = 525 * B
        got = [int(f[0]) for f in m._from_onset(pair)]
        self.assertEqual(got[0], 500)

    def test_switched_off(self):
        old, config.AEC_ONSET_MAX_FRAMES = config.AEC_ONSET_MAX_FRAMES, 0
        try:
            got = self.frames_from(set(range(60, 100)))
        finally:
            config.AEC_ONSET_MAX_FRAMES = old
        self.assertEqual(got[0], 120 - config.AEC_PREROLL_FRAMES)


class OtherMicsTests(unittest.TestCase):
    """After a cut-in the other listening toys hand over the same stretch of time, each from its own mic."""

    def setUp(self):
        self.m = aec.AecManager(paths=None)
        for toy, c in (("penny", 100.0), ("dyno", 100.5), ("sage", 99.0)):
            lst = self.m.listeners[toy] = aec.Listener(toy)
            lst.c, lst.n = c, 200                             # brain time of each timeline's sample 0; 200 blocks heard so far
            if toy == "sage":
                continue                                      # the talker: it has no pair for its own voice
            pair = lst.pairs["sage"] = aec.Pair("sage", lst)
            pair.qn, pair.qd = 0.1, 1.0                       # a filter the pair trusts
            for i in range(100, 200):
                pair.res_ring.append((i * B, np.full(B, i, "<i2"), False))
        self.m.listeners["penny"].pairs["sage"].cut_start = 150 * B      # Penny cut Sage; her hand-over starts at her block 150

    def test_the_other_listener_starts_at_the_same_moment(self):
        got = self.m.cut_in_others("penny", "sage")
        self.assertEqual(list(got), ["dyno"])                 # not the cutter, not the talker
        # Penny's block 150 is at brain time 103.0 s, which is Dyno's sample (103.0 - 100.5) x 16000 = block 125
        self.assertEqual(int(got["dyno"][0][0]), 125)
        self.assertEqual(int(got["dyno"][-1][0]), 199)

    def test_a_pair_that_is_not_running_gives_nothing(self):
        self.m.listeners["dyno"].n = 400                      # Dyno's frames for this talker are 4 s old: an earlier clip
        self.assertEqual(self.m.cut_in_others("penny", "sage"), {})

    def test_a_listener_whose_filter_is_not_trusted_is_left_out(self):
        p = self.m.listeners["dyno"].pairs["sage"]
        p.qn, p.qd = 1.0, 1.0                                 # its mic still passes Sage's own voice: it must stay closed
        self.assertEqual(self.m.cut_in_others("penny", "sage"), {})

    def test_no_cut_in_gives_nothing(self):
        self.m.listeners["penny"].pairs["sage"].cut_start = None
        self.assertEqual(self.m.cut_in_others("penny", "sage"), {})


class HubHandOverTests(unittest.TestCase):
    """AtomHub with a stand-in canceller: Penny cuts Dyno; which mics reach the ears, and with what."""

    def make_hub(self, others):
        from brain import atoms
        import time as _time
        import types
        hub = atoms.AtomHub.__new__(atoms.AtomHub)
        hub.atoms, hub.by_ip, hub.by_addr = {}, {}, {}
        hub.monitor = None
        hub.mute_until, hub.force_mute, hub.talking, hub.play_id = 1e18, False, "dyno", 1      # Dyno is talking: mics gated
        hub.barge = atoms.BargeDetector()
        hub._barged, hub._barge_toy, hub._barge_frames = False, None, []
        self.heard, self.cut = [], []
        hub.on_audio = lambda toy, pcm: self.heard.append((toy, int(pcm[0])))
        hub.on_barge = lambda toy: self.cut.append(toy)
        hub.on_playback = None
        hub.on_button = lambda *a: None
        hub.sock = types.SimpleNamespace(sendto=lambda *a: None)
        for toy, ip in (("dyno", "10.0.0.1"), ("sage", "10.0.0.2"), ("penny", "10.0.0.3")):
            a = atoms.Atom(mac=toy, ip=ip, toy=toy, last_seen=_time.time())
            hub.atoms[toy], hub.by_ip[ip] = a, a
        hub.floor.human_start = lambda: None
        start = [np.full(B, 7, "<i2"), np.full(B, 8, "<i2")]

        def feed(toy, pcm, seq, now, cap=None):               # Penny's first frame is the cut-in, with the line's start
            return aec.Out(pcm, cancelling=True, talker="dyno", barge=start if toy == "penny" and not self.cut else None)
        hub.aec = types.SimpleNamespace(feed=feed, cut_in_others=others, stopped=lambda *a: None)
        self.hub, self.seq = hub, 0
        return hub

    def mic(self, toy, value):
        self.seq += 1
        ip = self.hub.atoms[toy].ip
        self.hub._handle(b"M" + self.seq.to_bytes(2, "little") + np.full(B, value, "<i2").tobytes(), ip, 0)

    def test_the_other_listener_gets_its_own_start_and_goes_live_the_talker_stays_closed(self):
        self.make_hub(lambda listener, talker: {"sage": [np.full(B, 21, "<i2"), np.full(B, 22, "<i2")]})
        self.mic("sage", 1)                                    # before the cut: gated
        self.mic("penny", 2)                                   # the cut
        self.mic("sage", 3)
        self.mic("dyno", 4)                                    # the talking toy's own mic
        self.mic("penny", 5)
        self.assertEqual(self.cut, ["penny"])
        self.assertEqual(self.heard, [("penny", 7), ("penny", 8), ("sage", 21), ("sage", 22), ("sage", 3), ("penny", 5)])

    def test_a_listener_that_was_not_handed_its_start_stays_closed(self):
        self.make_hub(lambda listener, talker: {})
        self.mic("penny", 2)
        self.mic("sage", 3)
        self.assertEqual(self.heard, [("penny", 7), ("penny", 8)])

    def test_a_failing_hand_over_still_cuts_and_hears_the_cutting_mic(self):
        def boom(listener, talker):
            raise RuntimeError("canceller state gone")
        self.make_hub(boom)
        with self.assertLogs("atoms", level="ERROR"):
            self.mic("penny", 2)
        self.mic("penny", 5)
        self.assertEqual(self.cut, ["penny"])
        self.assertEqual(self.heard, [("penny", 7), ("penny", 8), ("penny", 5)])

    def test_the_next_line_starts_with_every_mic_gated_again(self):
        hub = self.make_hub(lambda listener, talker: {"sage": [np.full(B, 21, "<i2")]})
        self.mic("penny", 2)
        self.assertEqual(hub._barge_live, {"penny", "sage"})
        hub._barged, hub._barge_live = False, set()            # what _send does when the next clip starts
        self.heard.clear()
        self.mic("sage", 3)
        self.assertEqual([t for t, _ in self.heard if t == "sage"], [])


class SpeakerRefTests(unittest.TestCase):
    def test_clip_level_follows_the_volume_squared(self):
        x = np.array([0, 4000, -30000, 20000], np.float32)
        np.testing.assert_array_equal(aec.speaker_ref(x, 100), x)                      # full scale is reached at 100: nothing clips
        np.testing.assert_array_equal(aec.speaker_ref(x, 60), x)
        np.testing.assert_allclose(aec.speaker_ref(x, 200), [0, 4000, -8192, 8192])    # a quarter of full scale
        np.testing.assert_allclose(aec.speaker_ref(x, "255"), np.clip(x, -5039.3, 5039.3), rtol=1e-4)

    def test_unknown_volume_is_the_firmware_default(self):
        x = np.array([20000.0], np.float32)
        np.testing.assert_allclose(aec.speaker_ref(x, None), [8192])

    def test_switched_off(self):
        x = np.array([20000.0], np.float32)
        old, config.AEC_SPK_FULL_VOL = config.AEC_SPK_FULL_VOL, 0
        try:
            np.testing.assert_array_equal(aec.speaker_ref(x, 255), x)
        finally:
            config.AEC_SPK_FULL_VOL = old




class PeakLimitTests(unittest.TestCase):
    def test_speech_stays_under_the_speakers_clip_point_and_quiet_parts_are_untouched(self):
        t = 8192.0
        n = np.arange(16000 * 2)
        x = (np.sin(n / 5) * np.where(n < 16000, 2000, 30000)).astype(np.float32)   # 1 s quiet, then 1 s far over the clip point
        y = dsp.peak_limit(x, t)
        self.assertLessEqual(float(np.abs(y).max()), t)
        np.testing.assert_allclose(y[:15000], x[:15000], rtol=1e-6)              # a quiet second well before the peak: unchanged
        self.assertGreater(float(np.abs(y[17000:]).max()), 0.9 * t)              # loud part is held at the limit, not crushed


class FalseCutGuardTests(unittest.TestCase):
    """The two false cut-ins of a quiet run (live Dec 1): leftover that is the toy's own echo must not count as a child."""

    def trusted_pair(self):
        m = aec.AecManager(paths=None)
        lst = aec.Listener("penny")
        lst.noise2 = 5.0 ** 2
        pair = aec.Pair("dyno", lst)
        pair.qn, pair.qd = 0.1, 1.0
        return m, pair

    def test_a_leftover_louder_than_the_mic_is_not_a_second_voice(self):
        """The toy's speaker fell silent mid-clip while its words were still subtracted: the leftover is the subtraction."""
        rng = np.random.default_rng(5)
        m, pair = self.trusted_pair()
        pair.mdf.set_taps(np.r_[np.zeros(aec.PRE), 0.5, np.zeros(len(pair.mdf.taps()) - aec.PRE - 1)].astype(np.float32))
        x = rng.normal(0, 3000, B).astype(np.float32)
        quiet_mic = rng.normal(0, 5, B).astype(np.float32)
        _, dt = m._block(pair, x, quiet_mic)
        self.assertFalse(dt)
        config.AEC_CUT_MIC_CAP = 0
        try:
            m2, pair2 = self.trusted_pair()
            pair2.mdf.set_taps(pair.mdf.taps())
            _, dt2 = m2._block(pair2, x, quiet_mic)
            self.assertTrue(dt2, "without the guard the subtraction alone looks like a child")
        finally:
            config.AEC_CUT_MIC_CAP = 1

    def test_echo_share_tells_missed_echo_from_a_child(self):
        rng = np.random.default_rng(6)
        _, pair = self.trusted_pair()
        for _ in range(16):
            x = rng.normal(0, 3000, B).astype(np.float32)
            pair.x_ring.append(x)
            pair.e_ring.append(0.4 * x + rng.normal(0, 50, B).astype(np.float32))   # a misplaced filter: the toy's words, left over
        self.assertGreater(aec.echo_share(pair), 0.8)
        for _ in range(16):
            pair.x_ring.append(rng.normal(0, 3000, B).astype(np.float32))
            pair.e_ring.append(rng.normal(0, 1000, B).astype(np.float32))            # something unrelated to what the toy plays
        self.assertLess(aec.echo_share(pair), 0.2)


class ClipKeyTests(unittest.TestCase):
    def test_a_new_clip_never_takes_an_old_clips_placement(self):
        """Placements were keyed by id(clip); a freed clip's id came back for the next one, which took its placement."""
        m = aec.AecManager(paths=None)
        keys = set()
        for i in range(50):
            c = m.begin("dyno", np.zeros(320, np.float32), float(i))
            keys.add(c.key)
        self.assertEqual(len(keys), 50)


if __name__ == "__main__":
    unittest.main()
