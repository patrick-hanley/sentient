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
