"""A pause that splits one sentence in two turns: the cheaper join (CONT_REUSE_EARS), the hold for words that end open
(UNFINISHED_HOLD_S), the wait before the first sound (REPLY_GRACE_S). Fakes only (no model, no devices)."""
from __future__ import annotations

import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brain import config  # noqa: E402
from brain.director import looks_unfinished  # noqa: E402
from test_childleads import director  # noqa: E402
from test_vision import Model, utt  # noqa: E402


class LooksUnfinishedTests(unittest.TestCase):
    OPEN = ["I went to the park and", "I like it because", "I went to the park and,", "We went to the", "I was playing with my...",
            "I want to", "Dad said that my", "Um", "so then I went, and", "my friend and I played with"]
    WHOLE = ["My tower fell down.", "I don't want to.", "I think so.", "Can we play?", "Yes!", "I like that.", "Come on.", "What is it for?",
             "I worked on it all morning.", "", "Penny"]

    def test_open_endings(self):
        self.assertEqual([t for t in self.OPEN if not looks_unfinished(t)], [])

    def test_whole_sentences(self):
        self.assertEqual([t for t in self.WHOLE if looks_unfinished(t)], [])


class SplitTests(unittest.TestCase):
    def setUp(self):
        for name, val in (("PLAY_FILLERS", False), ("CONTINUE", True), ("CONT_REUSE_EARS", True)):
            p = patch.object(config, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.d, self.hub, self.voices = director(Model([]))
        self.heard = []
        self.d.stt = types.SimpleNamespace(ok=True, transcribe=lambda pcm: (self.heard.append(len(pcm)), "I worked on it all morning.")[1])
        self.first, self.rest = utt("penny"), utt("dyno")
        self.first.pcm = np.ones(24000, np.int16)
        self.rest.pcm = np.ones(40000, np.int16)
        self.rest.start, self.rest.end = self.first.end + 0.3, self.first.end + 2.5       # more than a second after the first part: nothing of it again
        self.first.ears_said = "My tower fell down."

    def join(self):
        self.d._cont = (self.first, time.time())
        return self.d._continued(self.rest)

    def test_the_joined_line_writes_down_only_the_rest(self):
        u = self.join()
        self.assertEqual(self.d._ears_text(u), "My tower fell down. I worked on it all morning.")
        self.assertEqual(self.heard, [len(u.rest_pcm)])                    # the ears saw the second part alone
        self.assertLess(self.heard[0], len(u.pcm))

    def test_without_the_flag_the_whole_line_is_written_down_again(self):
        with patch.object(config, "CONT_REUSE_EARS", False):
            u = self.join()
            self.d._ears_text(u)
        self.assertEqual(self.heard, [len(u.pcm)])
        self.assertFalse(hasattr(u, "first_said"))

    def test_the_early_ears_of_the_second_part_are_used(self):
        self.d._cont = (self.first, time.time())
        e = {"toy": "dyno", "start": self.rest.start, "voiced": self.rest.last_voiced_received, "done": threading.Event(),
             "text": "I worked on it all morning.", "cropped": True}
        e["done"].set()
        self.d._early = e
        u = self.d._continued(self.rest)
        self.assertEqual(self.d._ears_text(u), "My tower fell down. I worked on it all morning.")
        self.assertEqual(self.heard, [])                                    # nothing left for the ears to do

    def test_an_early_text_that_is_not_the_rest_is_not_used(self):
        self.d._cont = (self.first, time.time())
        e = {"toy": "dyno", "start": self.rest.start, "voiced": self.rest.last_voiced_received, "done": threading.Event(),
             "text": "My tower fell down. I worked", "cropped": False}      # started before the first part was held: has the first part in it
        e["done"].set()
        self.d._early = e
        u = self.d._continued(self.rest)
        self.assertEqual(self.d._ears_text(u), "My tower fell down. I worked on it all morning.")
        self.assertEqual(len(self.heard), 1)

    def test_a_cropped_early_text_never_stands_for_a_whole_line(self):
        e = {"toy": "penny", "start": self.first.start, "voiced": self.first.last_voiced_received, "done": threading.Event(),
             "text": "only the end", "cropped": True}
        e["done"].set()
        self.d._early = e
        self.assertEqual(self.d._ears_text(self.first), "I worked on it all morning.")      # fell back to the ears
        self.assertEqual(self.heard, [len(self.first.pcm)])

    def test_the_early_ears_crop_the_second_part_at_the_end_of_the_first(self):
        self.d.stt = types.SimpleNamespace(ok=True, transcribe=lambda pcm: (self.heard.append(len(pcm)), "x")[1])
        self.first.end = time.time()
        self.d._cont = (self.first, time.time())
        seg = types.SimpleNamespace(toy="dyno", start=self.first.end - 0.5, last_voiced_received=time.monotonic(), active=True,
                                    voiced_rms=1000.0, voiced=40, buf=[np.ones(16000, np.int16)], take=None)
        self.d.segs = {"dyno": seg}
        self.d.ears_pause(seg)
        self.assertTrue(self.d._early["cropped"])
        self.d._early["done"].wait(2)
        self.assertEqual(self.heard, [16000 - 8000])                         # half a second of the first part dropped


class HoldTests(unittest.TestCase):
    def setUp(self):
        for name, val in (("PLAY_FILLERS", False), ("CONTINUE", True), ("CONT_REUSE_EARS", True), ("UNFINISHED_HOLD_S", 1.2)):
            p = patch.object(config, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.d, self.hub, self.voices = director(Model([]))
        self.u = utt("penny")

    def early(self, text):
        e = {"toy": "penny", "start": self.u.start, "voiced": self.u.last_voiced_received, "done": threading.Event(), "text": text, "cropped": False}
        e["done"].set()
        self.d._early = e

    def test_words_that_end_open_are_held_and_joined_with_the_rest(self):
        self.early("I built a tower and")
        self.assertTrue(self.d._hold_unfinished(self.u))
        self.assertEqual(self.d._cont[2], 1.2)
        rest = utt("penny")
        rest.start = self.u.end + 0.3
        self.d.stt = types.SimpleNamespace(ok=True, transcribe=lambda pcm: "it fell down.")
        j = self.d._continued(rest)
        self.assertEqual(self.d._ears_text(j), "I built a tower and it fell down.")

    def test_a_whole_sentence_is_not_held(self):
        self.early("My tower fell down.")
        self.assertFalse(self.d._hold_unfinished(self.u))
        self.assertIsNone(self.d._cont)

    def test_no_early_words_no_hold(self):
        self.d._early = None
        self.assertFalse(self.d._hold_unfinished(self.u))

    def test_off_by_default_means_off(self):
        self.early("I built a tower and")
        with patch.object(config, "UNFINISHED_HOLD_S", 0.0):
            self.assertFalse(self.d._hold_unfinished(self.u))


class GraceTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(config, "PLAY_FILLERS", False)
        p.start()
        self.addCleanup(p.stop)
        self.d, self.hub, self.voices = director(Model([]))
        self.u = utt("penny")
        self.u.last_voiced_received = time.monotonic() - config.END_SILENCE_MS / 1000      # the pause has just ended

    def test_off_is_instant(self):
        t = time.monotonic()
        self.assertFalse(self.d._grace_wait(self.u, self.d._gen))
        self.assertLess(time.monotonic() - t, 0.05)

    def test_waits_out_the_grace_and_a_quiet_room_lets_the_reply_go(self):
        with patch.object(config, "REPLY_GRACE_S", 0.2):
            t = time.monotonic()
            self.assertFalse(self.d._grace_wait(self.u, self.d._gen))
            self.assertGreaterEqual(time.monotonic() - t, 0.18)

    def test_a_reply_later_than_the_grace_is_not_held_at_all(self):
        self.u.last_voiced_received = time.monotonic() - 1.5
        with patch.object(config, "REPLY_GRACE_S", 0.5):
            t = time.monotonic()
            self.assertFalse(self.d._grace_wait(self.u, self.d._gen))
            self.assertLess(time.monotonic() - t, 0.05)

    def test_the_child_going_on_inside_the_grace_drops_the_reply(self):
        seg = types.SimpleNamespace(active=True, start=self.u.end + 0.1)
        self.d.segs = {"penny": seg}
        gen = self.d._gen
        with patch.object(config, "REPLY_GRACE_S", 0.5):
            self.assertTrue(self.d._grace_wait(self.u, gen))
        self.assertEqual(self.d._gen, gen + 1)
        self.assertIs(self.d._cont[0], self.u)

    def test_an_early_turn_holds_its_first_sound_until_the_pause_is_long_enough(self):
        """TURN_START_MS: the turn starts 0.2 s into the pause; nothing plays before END_SILENCE_MS, with no grace set."""
        self.u.last_voiced_received = time.monotonic() - 0.2
        with patch.object(config, "TURN_START_MS", 200), patch.object(config, "REPLY_GRACE_S", 0.0):
            t = time.monotonic()
            self.assertFalse(self.d._grace_wait(self.u, self.d._gen))
            self.assertGreaterEqual(time.monotonic() - t, (config.END_SILENCE_MS - 200) / 1000 - 0.03)

    def test_an_early_turn_is_dropped_when_the_child_goes_on(self):
        self.u.last_voiced_received = time.monotonic() - 0.2
        self.d.segs = {"penny": types.SimpleNamespace(active=True, start=self.u.end + 0.05)}
        gen = self.d._gen
        with patch.object(config, "TURN_START_MS", 200):
            self.assertTrue(self.d._grace_wait(self.u, gen))
        self.assertIs(self.d._cont[0], self.u)


class TurnStartTests(unittest.TestCase):
    def feed(self, quiet_frames):
        import queue
        from brain.vad import Segmenter
        out = queue.Queue()
        seg = Segmenter("penny", out)
        seg.vad = types.SimpleNamespace(is_speech=lambda pcm, _: np.frombuffer(pcm, np.int16).any())
        for n, loud in ((40, True), (quiet_frames, False)):
            for _ in range(n):
                seg.feed(np.full(320, 4000 if loud else 0, np.int16))
        return out

    def test_the_words_go_to_a_turn_at_turn_start(self):
        with patch.object(config, "TURN_START_MS", 200):
            self.assertTrue(self.feed(9).empty())
            self.assertFalse(self.feed(10).empty())

    def test_off_means_end_silence(self):
        with patch.object(config, "TURN_START_MS", 0):
            self.assertTrue(self.feed(config.END_SILENCE_MS // 20 - 1).empty())
            self.assertFalse(self.feed(config.END_SILENCE_MS // 20).empty())
            self.assertEqual(config.turn_start_ms(), config.END_SILENCE_MS)


class PendingMicTests(unittest.TestCase):
    def test_a_much_quieter_mic_is_not_waited_for(self):
        d, _hub, _v = director(Model([]))
        seg = lambda rms, start=0.0: types.SimpleNamespace(active=True, start=start, voiced=10, voiced_rms=10 * rms)
        d.segs = {"sage": seg(160), "penny": seg(450), "dyno": seg(300, start=5.0)}
        self.assertEqual(d._pending_mics(1.0, 320), {"penny"})      # dyno opened after these words ended
        self.assertEqual(d._pending_mics(1.0, 200), {"sage", "penny"})


if __name__ == "__main__":
    unittest.main()
