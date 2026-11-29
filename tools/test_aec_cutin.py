"""Echo canceller, cut-in side: a pair that gives up on its filter must start learning again, and the reference is clipped the
way the toy's speaker clips it."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brain import aec, config  # noqa: E402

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
        got = self.frames_from(set(range(0, 120)), run_start=125, n=130)
        self.assertGreaterEqual(got[0], 125 - config.AEC_ONSET_MAX_FRAMES - config.AEC_ONSET_LEAD_FRAMES)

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
            pair = lst.pairs["sage" if toy != "sage" else "dyno"] = aec.Pair("sage", lst)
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

    def test_no_cut_in_gives_nothing(self):
        self.m.listeners["penny"].pairs["sage"].cut_start = None
        self.assertEqual(self.m.cut_in_others("penny", "sage"), {})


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


if __name__ == "__main__":
    unittest.main()
