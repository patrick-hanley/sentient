# Story mode: the child reads, the toys add the sounds (Nov 21-24)

![Six sentences of Billy Goats Gruff as a child reads them, each followed by the sound the toys play](img/story-mode.png)

Redraw with `python tools/plot_story.py` (it reads `tools/story_lines.py`).

Code: `brain/story.py` (which sound fits which words), `brain/storyears.py` (the fast recogniser), hooks in `brain/director.py`.
Settings: `STORY_*` in `brain/config.py`. On by default (`SENTIENT_STORY_MODE=0` turns it off).

## What it does
- "I'm going to read you a story" turns it on. While it is on, no toy speaks over the reading.
- After each sentence the brain plays the recorded sounds that fit the words ("the rain fell" plays rain), or nothing.
  A sentence that calls for several ("brayed, barked, mewed and crowed", or "a swim in the pond in the meadow") gets up to
  four, one after another. Named things count as well as sound words (Dec 18).
- A "not" silences what follows it to the end of its clause: "the dog did not bark" and "she did not see the wolf" play nothing.
- "The end" turns it off and one toy says one kind thing about the story.
- "Stop" quiets the toys as always. A question to a toy by name gets one short answer.
- No reading for 60 s returns the toys to normal talk.

The sound is chosen in code from the child's words; the model only reports the words. Nothing is logged or stored.

## The same sounds on a phone

[Storybook Ears](https://patrick-hanley.github.io/storybook-ears/) is a web page that does this on a phone, with no toys and no brain: it listens on the phone itself and plays the same recordings. Its code is in its own repo, [patrick-hanley/storybook-ears](https://github.com/patrick-hanley/storybook-ears).

The sounds and the words for them are still edited only here, in `brain/story.py` and `offline/sfx`. After a change, run `tools/sync.py` in that repo: it copies the recordings and the rules across and checks 615 sentences against this repo's own answers.

Measured on one iPhone on Dec 18 2026 (iOS 27.2.1, 2.3 minutes, 11 sentences): the words arrived 579 ms after the last word, in the middle case.

## How it stays within a second
(Before Nov 28; kept as the fallback. See "Nov 28" below.)

Gemma takes 1.4 s just to write down what it heard, so a small streaming recogniser (sherpa-onnx zipformer, 20M, on the CPU)
listens to the same microphone and hands over its words at each 0.45 s pause. The sound starts from those words; Gemma's
transcript only adds a sound when the fast recogniser started none.

The fast recogniser listens all the time (idle while a mic is quiet), so the opener starts story mode even when Gemma returns
no transcript, and "the end" is still seen.

## Stories with a word table
The Bremen Town Musicians, Billy Goats Gruff, Three Little Pigs, Three Bears, Henny Penny, The Emperor's New Clothes (the cards
in `Sentient sound-scene cards.md`). `tools/story_lines.py` has each story with the sounds expected after each sentence.

One word plays one sound: troll is a roar, bear a growl, whack a thump, "fast asleep" a snore; a honk is the goose's unless a
penguin is named. The table also holds the fast recogniser's spellings of nursery names and of "trip, trap".

## Measured (Mac voice reading, Mac microphone next to the toys)
| Check | Result |
|---|---|
| Expected sounds played, six stories | 46 of 49 |
| Delay after the sentence | about 0.7 s |
| Openers that started story mode (Nov 24) | 10 of 10 |

## Nov 28: story mode on the new ears
The toys now have a recogniser that gets the words right (Parakeet, `docs/hearing.md`), so story mode takes its words from
the turn's own transcript and the small streaming recogniser rests (`SENTIENT_STORY_EARS_STT=0` brings it back; it is also
the fallback when the new ears are missing). While the child reads, a sentence ends after a 0.6 s pause, not 0.4 s.

Six stories read by the Mac, Mac microphone, one run each, 58 sounds expected:

| | Sounds played | The right sound, by the Mac's matcher | Extra sounds | Delay after the sentence (median / 9 in 10) |
|---|---|---|---|---|
| Streaming recogniser (as before) | 46 | 19 | 6 | 0.65 / 0.83 s |
| New ears beside the turn (first try) | 42 | 20 | 13 | 0.60 / 0.98 s |
| New ears, turn only, 0.4 s pause | 38 | 16 | 3 | 0.62 / 0.85 s |
| ...and pieces of a sentence read together | 38 | 15 | 4 | 0.65 / 0.89 s |
| **New ears, turn only, 0.6 s pause (as it runs)** | **44** | **23** | **3** | **0.85 / 0.95 s** |

So: about level on sounds played, fewer stray sounds, 0.2 s slower. The words are now right (the brain's log has "She went
along until she met Cockilocky" where the old recogniser had "khaki lockie"), but the sounds played were never limited by
the words: the word table already held the old recogniser's misspellings. What was learned:
- Two listeners for one sentence make two sounds, seconds apart (13 extra). One path only.
- At a 0.4 s pause a reader's commas cut the sentence into turns ("Trip," / "trap,"), and a sound then starts in the middle of
  the sentence, over the next words. 0.6 s keeps the sentence whole; pieces that still arrive apart are read together
  (`STORY_JOIN_S`).
- The check only listens in the pause after each sentence and a quiet toy (Sage) is sometimes not heard by the Mac, so a few
  "missed" sounds were played (the brain's log shows them). Both rows have that error.
- Still missed in the last run: a second sound for one sentence when the first is still inside its 10 s no-repeat time
  ("pig" twice in a row), and the bears' voices.

## What went wrong on the way
- Asking Gemma "the child is reading, do not answer" still produced three toy lines (3-5 s, thrown away). Asking for "the HEARD
  line only" made it stop after the transcript (1.4 s).
- The speakers swallow the first 0.1 s of a clip: a bark arrived at a third of its level until 150 ms of silence was put first.
- The toys heard their own sounds as reading. Anything heard during a sound at under a third of the reader's level is ignored.
- A sound that outlasts the next sentence is cut: 2.5 s at most, and it gives way after 1.2 s when the next sound is due.

Check it: `tools/mac_story_check.py --story <name>` (live, from the Mac) and the story tests in `tools/test_harness.py`.
