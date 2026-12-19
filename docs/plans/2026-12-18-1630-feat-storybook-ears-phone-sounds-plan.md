---
title: Storybook Ears - Plan
type: feat
date: 2026-12-18
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Storybook Ears - Plan

**Target repos:** `sentient` (this repo, units U1-U2) and a new repo `storybook-ears` (units U3-U8). File paths in each unit are relative to that unit's repo.

## Goal Capsule

- **Objective:** Anyone with a phone can read a story aloud and hear the toys' approved sounds come in after the sentences, with nothing to set up. A sentence that calls for several sounds gets them all, on the phone and on the toys.
- **Means:** A static web page that hears on the phone and chooses sounds with the toys' own word table (KTD2, KTD3). The toys' turn path adopts the several-sounds rule first (KTD1).
- **Authority:** This plan's Requirements, then `brain/story.py` and `docs/story-mode.md` for existing behaviour, then `.claude/skills/patrick-mode/SKILL.md` for how work is verified and recorded in `sentient`.
- **Execution profile:** Two deliveries, one per repo. `sentient` first, then `storybook-ears`, which copies from it.
- **Stop conditions:**
  - The device proof (U3) fails on iPhone for on-phone hearing. Stop and ask Patrick before making dictation the default there, because it changes the privacy promise in R9.
  - The six-story check (U2) shows more stray sounds than before and no setting brings them back down. Stop and report the numbers.
- **Who finishes:** The implementing agent builds and publishes. Patrick opens the proof page and the finished page on a real phone, answers impeccable's interview, and judges new sound behaviour by ear.

---

## Product Contract

### Summary

Build `storybook-ears`, a public web page for iPhone and Android that listens while someone reads and plays the toys' approved sounds. Change the sound-choosing rule so one sentence can play several sounds, counting named things as well as sound words, and ship that rule to the toys too. One command copies the approved sounds and the word table from the toys' repo into the page.

### Problem Frame

Story sounds exist only where the three toys and the Jetson are. The brain needs a GPU, a hotspot and three Atoms, so nobody outside Patrick's house has heard a story with its sounds. The approved recordings (219, all CC0) and the word table in `brain/story.py` are the valuable part, and neither depends on the toys.

Separately, the toys' turn path (`story.pick_all`) gives a sentence several sounds only when it has two or more sound words ("brayed, barked, mewed and crowed"). A sentence that names two things gets one sound. Patrick's example from Peter and the Wolf, "She was glad that Peter had not closed the gate and decided to take a nice swim in the deep pond in the meadow", plays at most one today.

### Key Decisions

- **Own repo, `storybook-ears`.** (session-settled: user-directed — chosen over a folder in the toys' repo: Patrick wants the phone page separate, with the toys and sound picker as context only.) Governs R5, R14.
- **Several sounds per sentence, on the toys too.** (session-settled: user-directed — chosen over a phone-only rule: Patrick asked for "same thing for the toys".) Governs R1.
- **A "not" silences named things as well as sound words.** (session-settled: user-directed — chosen over letting a named thing play after a "not": "if there is a not, it shouldn't do it".) Governs R2.
- **Hearing on the phone, dictation only as a fallback.** (session-settled: user-approved — chosen over the phone's built-in dictation first: dictation sends a child's voice to Apple or Google.) Governs R9, R10.
- **Sounds only, started by a tap, public.** (session-settled: user-approved — chosen over toy voices and a spoken opener: voices need the brain, and phones play nothing before a tap.) Governs R5, R6, R11.
- **Look starts as a sibling of "Who's That on My Bridge?".** (session-settled: user-approved — chosen over an unrelated look: the storybook family already exists.) Governs R16.

### Requirements

**Sounds per sentence (toys and phone)**

- R1. A sentence plays every sound its words call for, in reading order, up to four. Named things ("the meadow") count as well as sound words ("barked").
- R2. A "not" word silences the sound words and named things that follow it in the same clause. A clause ends at a comma, a semicolon, "and", "but", "so" or "then". A silenced sound word also silences its own named thing anywhere in the sentence, as today ("The dog did not bark" plays no dog).
- R3. The existing limits stay: one word makes one sound, one name makes one sound, a sound does not repeat within 10 s, and within 45 s only its sound word brings it back.
- R4. Swim words ("swim", "swam", "swimming") play the small splash until a swimming recording is approved.

**The phone page**

- R5. The page opens from a public link on iPhone Safari and Android Chrome with no account and no install.
- R6. After one tap it listens to the reader and plays sounds by R1-R4, using the toys' approved recordings and word table.
- R7. Recordings of one sound take turns, as on the toys.
- R8. The page shows the words it heard and the name of the sound it is playing.
- R9. On the default path the reader's voice never leaves the phone, and nothing heard is stored or sent.
- R10. On a phone that cannot hear on its own, the page offers dictation, says plainly that the voice goes to Apple or Google, and uses it only after the reader agrees.
- R11. "The end" stops listening. "Stop", or the Stop button, silences the sound and stops listening. Sixty seconds with no reading stops listening.
- R12. After the first visit the page works with no connection, and the screen stays awake while it listens.
- R13. Every recording is credited with its title, author, licence and link.

**Keeping one list**

- R14. One command in `storybook-ears` rebuilds its sounds and word table from a checkout of the toys' repo. Running it twice changes nothing the second time.
- R15. For every checked sentence the phone chooses the same sounds as the toys.

**Design**

- R16. Layout and look are made with the impeccable skill, which records `PRODUCT.md` and `DESIGN.md` in `storybook-ears`.

### Acceptance Examples

- AE1. **Covers R1, R2, R4.** Given no sound played lately, when the sentence is "She was glad that Peter had not closed the gate and decided to take a nice swim in the deep pond in the meadow", then no gate sound plays, and the splash plays, then the grass.
- AE2. **Covers R2.** Given "The dog did not bark.", then nothing plays.
- AE3. **Covers R1.** Given "The dog barked at the cat.", then the dog plays, then the cat.
- AE4. **Covers R2.** Given "The wolf huffed and puffed, but he could not get the house down.", then the wolf and the puff play as they do today.
- AE5. **Covers R3.** Given the goat sound played 20 s ago, when the sentence is "The little Billy Goat reached the bridge.", then nothing plays.
- AE6. **Covers R10.** Given on-phone hearing fails to load, when the reader has not agreed to dictation, then the page does not listen.

### Success Criteria

- On Patrick's iPhone the first sound starts within 1.0 s of the end of the sentence at the median, measured on the six stories in `tools/story_lines.py`. The toys measure 0.85 s.
- On the toys, the six-story check plays at least as many expected sounds as before (44 of 58) with no more than 3 extra sounds.
- Patrick reads Billy Goats Gruff to the phone and calls the sounds right by ear.

### Scope Boundaries

- No toy voices, no chat at "the end", and no answering questions. Those need the brain.
- No accounts, analytics or voting. The sound picker stays the place where sounds are judged.
- No new sounds are chosen here. A swimming recording comes through the sound picker as usual.
- No native iOS or Android app.
- Not built: turning the page's volume down while a sound plays to stop the phone hearing itself. Echo cancellation is tried first (KTD7). Evidence that would change this: U3 shows the phone's own sounds turning into words.
- Not built: a persistent-storage request and an Add to Home Screen hint against Safari clearing a page's files after 7 days unused. The reader sees the model download again and loses nothing. Evidence that would change this: readers report the download repeating.
- Not built: a spoken opener ("I'm going to read you a story"). A tap is required anyway.

#### Deferred to Follow-Up Work

- A swimming recording and its own entry in the word table, once Patrick approves one in the sound picker.
- Lengthening the two or more sounds of one sentence past 1.3 s each, if Patrick finds them too short by ear.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **The toys' turn path uses the same collection rule as the streaming path.** `story.heard_so_far` already counts named things and already applies "one word, one sound" and "one name, one sound". `story.pick_all`, which the Parakeet turn path calls from `brain/director.py`, counts only sound words. Making `pick_all` collect the way `heard_so_far` does at a pause gives R1 with rules that the six-story expectations in `tools/story_lines.py` already describe.
- KTD2. **The word table is copied as data and the choosing logic is ported once, checked by parity vectors.** The sync command exports `CUES`, `BORROWS` and the timing constants from the toys' Python as JSON, and writes a file of sentences with the Python's answers. The JavaScript port must give the same answers or the sync fails. Rejected: running the Python in the browser (a download of 10 MB or more for 400 lines) and a server (the voice would leave the phone and the page would stop being static).
- KTD3. **First engine: sherpa-onnx built to WebAssembly, single thread, with the streaming zipformer en-20M int8 model (about 43.6 MB).** It is the recogniser the toys' word table was first written against, so the table already holds its misspellings of nursery names ("honey penny" for Henny Penny, "billy goff" for Billy Goat Gruff). A single-thread build needs no cross-origin isolation, which GitHub Pages cannot provide. Second choice: Moonshine v2. Fallback: the browser's `SpeechRecognition`, under R10.
- KTD4. **A device proof gates the build.** Three risks cannot be settled from a desk: iOS Safari killing the page for WebAssembly memory (WebKit bug 304810), audio crackling or dropping to the earpiece while the microphone is open (WebKit bug 326286), and recognition speed on a phone. U3 measures them on real phones before U5-U8 are built.
- KTD5. **Recordings ship as mono MP3, with the quiet lead cut at sync time.** The toys' 219 WAV files are 29 MB and 606 s. MP3 brings that to about 4 MB, small enough to fetch every recording in the background on the first visit, so R12 holds for sounds not yet heard. The sync's encoder is a pip wheel such as `lameenc`, because this Mac has no `ffmpeg` or `lame`; it and `numpy` are sync-only dependencies named in the README. `story.trim_lead` runs in the sync command so the page does no signal processing.
- KTD6. **Static files, no framework, no bundler, GitHub Pages from `docs/` on `main`.** This matches `sound-picker`, where a push publishes the page.
- KTD7. **The microphone opens with echo cancellation on, and the toys' level-ratio echo rule is not ported.** The phone's own canceller replaces `STORY_ECHO_RATIO`. U3 checks whether a played sound leaks into the words.
- KTD8. **The page has a typed-sentence entry for checking.** With `?type=1` a text box feeds sentences into the same path the recogniser feeds, so the words-to-sound flow can be driven in a desktop browser and by screenshot tools with no microphone.
- KTD9. **A clause boundary is found before punctuation is stripped, and the phone's words have none.** `story._norm` removes commas, so the "not" rule in R2 marks clause ends first and then matches against the cleaned text. The streaming recogniser returns lowercase words with no punctuation (`brain/storyears.py`), so on the phone a clause ends only at "and", "but", "so" or "then". The parity vectors therefore carry each sentence twice, as written and stripped, and R15 is checked on both. A sentence whose only clause mark is a comma can differ between the toys and the phone; the README says so.
- KTD10. **Stop is decided as on the toys: `camera.wants_stop` and `story.is_command` together.** The stop pattern lives in `brain/camera.py`, not `brain/story.py`, and keeps "the bus stop" from stopping the story.
- KTD11. **The worker feeds quiet to the recogniser once the microphone has been quiet for the pause.** The recogniser shows a word about 0.5 s late and waits for its own pause on top; `brain/storyears.py` flushes it this way, and without the flush the 1.0 s target cannot be met.

### High-Level Technical Design

How a spoken sentence becomes a sound on the phone:

```mermaid
flowchart TB
  tap[Reader taps Start] --> mic[Microphone, echo cancellation on]
  tap --> unlock[Audio output unlocked]
  mic --> worklet[Audio worklet: 16 kHz mono frames]
  worklet --> worker[Worker: sherpa-onnx streaming recogniser]
  worker --> pause{Pause of 0.6 s?}
  pause -->|no| worker
  pause -->|yes| words[Words of the sentence]
  words --> ends{The end, or stop?}
  ends -->|yes| idle[Stop listening]
  ends -->|no| choose[Choose sounds: word table, not rule, repeat limits]
  choose --> queue[Queue: variants take turns, cut and fade rules]
  queue --> speaker[Phone speaker]
  typed[Typed sentence, check mode] --> words
```

How the phone stays on the toys' list:

```mermaid
flowchart TB
  picker[sound-picker: Patrick approves by ear] --> importer[sentient: tools/import_sounds.py]
  importer --> sfx[sentient: offline/sfx and index.json]
  table[sentient: brain/story.py word table] --> sync
  sfx --> sync[storybook-ears: sync command]
  lines[sentient: tools/story_lines.py and harness sentences] --> sync
  sync --> mp3[docs/snd MP3 files]
  sync --> rules[docs/rules.json]
  sync --> vectors[tests/parity.json: sentence and the Python's answer]
  vectors --> check[JavaScript rules run against the vectors]
  check -->|all equal| publish[Push publishes the page]
  check -->|any differ| fail[Sync fails and names the sentence]
```

### Output Structure

Expected layout of `storybook-ears`. The per-unit file lists are authoritative.

```text
storybook-ears/
  PRODUCT.md
  DESIGN.md
  README.md
  docs/
    index.html
    app.js
    rules.js
    player.js
    hear.js
    hear-worker.js
    mic-worklet.js
    sw.js
    manifest.webmanifest
    rules.json
    sounds.json
    credits.html
    snd/
    asr/
    fonts/
    proof/
  tools/
    sync.py
    export_rules.py
  tests/
    parity.json
    rules.test.js
    player.test.js
    test_sync.py
```

### Sequencing

U1 and U2 land in `sentient` first, because U4 copies the rule they change. U3 can run alongside U1. U5-U8 wait on U3's result.

### Risks & Dependencies

| Risk | What it would do | How the plan handles it |
|---|---|---|
| iOS Safari kills the page for WebAssembly memory | No on-phone hearing on iPhone | U3 runs 10 minutes on a real iPhone, loading one recogniser module and no threads |
| Sound crackles or goes to the earpiece while the microphone is open on iOS 27.0 | Sounds inaudible or ugly | U3 tries echo cancellation on and off and `navigator.audioSession.type`; one report says iOS 27.2 fixes the crackle |
| Recognition slower than speech on mid-range phones | Sounds arrive late | U3 measures real-time factor; Moonshine v2 is the second engine |
| Named things counting makes the toys play too much | Sounds land on the next sentence | U2 compares stray sounds before and after; the 10 s and 45 s limits and the cap of four still apply |
| No prebuilt single-thread sherpa-onnx WebAssembly build for this model | Extra build work | U3 builds it with the project's own WebAssembly build script if no prebuilt one fits |
| The iPhone's silent switch mutes web audio | The page listens and nothing is heard | U3 checks it with the switch on; U6 shows a notice when output is muted or suspended |
| The word table uses regex lookbehind, which iOS Safari before 16.4 rejects | Rules fail to load on old iPhones | The page checks at load and says the phone is too old; the README states iOS 16.4 as the minimum |
| The model's licence does not allow republishing it in a public repo | Model cannot be hosted in `docs/asr/` | U3 reads the model's licence before it is committed |

### Open Questions

- **Deferred, not blocking:** whether an Android phone is on hand for U3 and U8. Desktop Chrome's phone emulation is not proof. Without a device, Android ships checked only in emulation and the README says so.

### Sources & Research

- `brain/story.py`: `CUES`, `pick`, `pick_all`, `heard_so_far`, `variant`, `troll_story`, `trim_lead`, `ends`, `fast_end`, `is_command`.
- `brain/director.py`: `_story_turn` (calls `pick_all`), `story_words`, `_story_play`, `_story_sounds` (queue, cut, fade, twice-under).
- `brain/config.py`: the `STORY_*` constants, lines 343-420.
- `brain/camera.py`: `wants_stop` and `_STOP`.
- `brain/storyears.py`: the quiet flush and the recogniser's unpunctuated output.
- `tools/test_harness.py` (story tests, run with `python tools/test_harness.py`), `tools/story_lines.py`, `tools/mac_story_check.py`.
- `tools/import_sounds.py` and `offline/sfx/index.json`: the approved list and its credits.
- `docs/story-mode.md`: measured results and what went wrong before.
- Sound picker at `~/sound-picker` (github.com/patrick-hanley/sound-picker): `PRODUCT.md`, `DESIGN.md`, and the `docs/` static-site pattern.
- External research, Dec 18 2026, machine-local and best effort: `/private/tmp/claude-501/-Users-patrickhanley-Downloads-sentient/78f893bb-07bd-4751-aa5f-993f79d2b464/scratchpad/web.md`. A missing file is not a blocker; this plan's decisions govern.
- WebKit bugs 304810 (WebAssembly memory), 326286 (audio with microphone open), 322883 (cross-origin isolation workaround).

---

## Implementation Units

### PR1: Several sounds per sentence on the toys (`sentient`)

Waits on: nothing.

### U1. One sentence, several sounds, and a "not" that covers named things

- **Goal:** `story.pick_all` returns every sound a sentence calls for under R1-R4, and `story.heard_so_far` applies the same "not" rule.
- **Requirements:** R1, R2, R3, R4; AE1-AE5.
- **Dependencies:** none.
- **Files:** `brain/story.py`, `tools/test_harness.py`, `tools/story_lines.py`.
- **Approach:**
  1. Make `pick_all` collect sound words and named things the way `heard_so_far` does at a pause, keeping `available`, `skip`, `rest` and `most` (KTD1).
  2. Add the clause-scoped "not" rule to both functions (KTD9). Keep today's rule that a negated sound word also silences that sound's named thing anywhere in the sentence.
  3. Add swim words to the splash entry in `CUES` (R4).
  4. Leave `pick` as the single-best chooser for its other callers.
- **Execution note:** Add the acceptance examples as failing tests first. Then run the existing story tests and list every expectation that changes, with the sentence, before editing any of them.
- **Patterns to follow:** the one-word and one-name resolution at the end of `heard_so_far`; the `_NOT` and `_LIKE` guards.
- **Test scenarios:**
  - Covers AE1. The Peter and the Wolf sentence gives splash then grass, and no gate sound.
  - Covers AE2. "The dog did not bark." gives nothing.
  - Covers AE3. "The dog barked at the cat." gives dog then cat.
  - Covers AE4. "The wolf huffed and puffed, but he could not get the house down." gives wolf then puff.
  - Covers AE5. "The little Billy Goat reached the bridge." with goat resting gives nothing; "The goat bleated loudly." with goat resting gives goat.
  - "There was no dog, and the cat mewed." gives cat only.
  - "A face like three rainy days." gives nothing.
  - "The donkey brayed, the dog barked, the cat mewed and the rooster crowed." still gives those four in order.
  - A sentence naming five things gives four.
  - "The penguin honked." gives the penguin's honk only, and "The goose honked." the goose's.
  - Every sentence in `tools/story_lines.py` gives the same answer from `pick_all` as from `heard_so_far` at a pause.
- **Verification:** `python tools/test_harness.py` passes, and the commit message lists each existing expectation that changed and why.

### U2. Measure on the toys, deploy, record

- **Goal:** The new rule runs on the toys with numbers that do not regress.
- **Requirements:** R1, R3; Success Criteria.
- **Dependencies:** U1.
- **Files:** `docs/story-mode.md`, `EXPERIMENTS.md`, `brain/config.py` only if a limit needs changing.
- **Approach:** Follow `.claude/skills/patrick-mode/SKILL.md`. Run `tools/mac_story_check.py` for the six stories before and after on the same volume, with the Mac microphone as judge. Add a dated section to `docs/story-mode.md` with both rows.
- **Execution note:** This is a live measurement. If the Jetson is off, land U1 behind its tests, say plainly that the toys have not heard it, and do the measurement when the brain is next up.
- **Test scenarios:** Test expectation: none -- measurement and documentation; behaviour is covered in U1.
- **Verification:** Sounds played is at least 44 of 58 and extra sounds are at most 3, or the stop condition in the Goal Capsule is followed.

### PR2: The phone page (`storybook-ears`)

Waits on: PR1, needed before U4 can start because the sync copies the changed rule. U3 does not wait. This is a separate delivery because it is a different repository.

### U3. New repo and the device proof

- **Goal:** The repo exists and is published, and the three risks in KTD4 are measured on real phones.
- **Requirements:** R5, R9, R12; KTD3, KTD4.
- **Dependencies:** none.
- **Files:** `README.md`, `docs/proof/index.html`, `docs/proof/proof.js`, `docs/asr/` (recogniser build and model).
- **Approach:**
  1. Create the public repo `patrick-hanley/storybook-ears` at `~/storybook-ears`, with GitHub Pages serving `docs/` on `main`. Do not put the checkout under `~/Downloads`.
  2. Obtain or build a single-thread sherpa-onnx WebAssembly recogniser with the en-20M int8 model. Read the model's licence before committing it.
  3. Build a proof page that, after one tap, opens the microphone, recognises for 10 minutes, plays a test sound from the toys' set every 20 s, and shows on screen: real-time factor, lag from pause to words, whether the page was reloaded, the words heard during each test sound, whether the test sound is heard with the silent switch on, and the echo-cancellation setting in use. Measure lag with the quiet flush (KTD11) on and off.
  4. Add switches for echo cancellation on and off and for `navigator.audioSession.type`.
  5. Patrick opens it on his iPhone and on an Android phone if one is on hand, and reads the numbers back or sends a screenshot.
  6. If the first engine fails a threshold on a phone, repeat with Moonshine v2 before concluding.
- **Execution note:** This is a throwaway proof. Prefer the fastest path to numbers on a real phone over tidy code. The proof page stays in the repo as the rig for later checks.
- **Test scenarios:** Test expectation: none -- a measurement rig; its results decide KTD3 and are recorded in `README.md`.
- **Verification:** `README.md` records, per phone and OS version: survived 10 minutes or not, real-time factor (pass under 0.7), pause-to-words lag (pass under 0.3 s at the median, so a 0.6 s pause plus lag fits the 1.0 s target), whether the test sound was clean and from the loudspeaker, and whether it leaked into the words. A fail on iPhone triggers the Goal Capsule stop condition.

### U4. Sync from the toys, with parity vectors

- **Goal:** One command rebuilds the page's sounds, word table and parity vectors from a toys checkout.
- **Requirements:** R13, R14, R15; KTD2, KTD5.
- **Dependencies:** U1 landed in `sentient`.
- **Files:** `tools/sync.py`, `tools/export_rules.py`, `tests/test_sync.py`, `docs/sounds.json`, `docs/rules.json`, `docs/version.js`, `docs/snd/`, `docs/credits.html`, `tests/parity.json`.
- **Approach:**
  1. Take the toys checkout path as an argument, defaulting to `~/Downloads/sentient`.
  2. Read `offline/sfx/index.json`. For each recording apply `story.trim_lead`, encode mono MP3, and write `docs/snd/<name>.mp3` only when its content changed.
  3. Write `docs/sounds.json` with name, seconds and credits, and regenerate `docs/credits.html` from it. `seconds` is the length of the encoded file after the trim, because the player's plays-twice rule reads it.
  4. Write `docs/version.js` holding a hash of the synced content, which the service worker uses as its cache name. An unchanged sync writes the same hash.
  5. Import `brain.story`, `brain.camera` and `brain.config` from the checkout and write `docs/rules.json`: `CUES`, `BORROWS`, the troll and dinosaur words, the end patterns, the stop pattern (KTD10), and the `STORY_*` timing constants the player needs.
  6. Write `tests/parity.json`: every sentence in `tools/story_lines.py`, every story sentence in `tools/test_harness.py`, and the acceptance examples, each as written and again lowercased with punctuation removed (KTD9), with the Python's `pick_all` answer under fresh state and under a stated `skip` and `rest`. Add stop vectors: "stop", "be quiet", "the bus stop", "Stop! cried the wolf.", each with the Python's stop decision.
  7. Remove files for recordings no longer in the index.
  8. Run the JavaScript parity test at the end and fail if any sentence differs.
- **Patterns to follow:** `tools/import_sounds.py` in `sentient` for an idempotent import that prints what changed.
- **Test scenarios:**
  - Given a small fixture checkout with three recordings, the sync writes three MP3 files, a `sounds.json` with their credits, and a `rules.json` holding the fixture's cues.
  - A second run on the same fixture changes no file.
  - Removing a recording from the fixture index removes its MP3 and its credit.
  - A recording with 0.5 s of quiet at the start comes out with the quiet cut.
  - A fixture path with no `offline/sfx/index.json` fails with a message naming the missing file.
  - A cue pattern that JavaScript cannot compile fails the sync and names the cue.
- **Verification:** After a sync from the real toys checkout, `docs/sounds.json` lists the same names as `offline/sfx/index.json`, and the parity test passes.

### U5. The rules and the player in JavaScript

- **Goal:** Given a sentence's words, the page chooses the toys' sounds and plays them by the toys' timing rules.
- **Requirements:** R1-R4, R6, R7, R11, R15; KTD2, KTD8.
- **Dependencies:** U4.
- **Files:** `docs/rules.js`, `docs/player.js`, `tests/rules.test.js`, `tests/player.test.js`.
- **Approach:**
  1. `rules.js` ports `_norm`, the clause-scoped "not", `pick_all`, `variant`, `troll_story`, `ends`, `fast_end`, `is_command` and `wants_stop` (KTD10), reading patterns from `docs/rules.json`.
  2. `player.js` keeps the last-played time per sound for the 10 s and 45 s limits, rotates variants, and queues sounds with the toys' rules: a playing sound gives way after 1.2 s when the next is due, several sounds for one sentence are cut to 1.3 s each, a long sound fades over its last 0.8 s, and a sound under 0.7 s plays twice.
  3. The toys' 150 ms lead silence is not ported; it fixes the Atom speakers.
  4. Take time and audio output as injected dependencies so the tests run in Node with no browser.
- **Execution note:** Implement test-first against `tests/parity.json`.
- **Patterns to follow:** `_story_play` and `_story_sounds` in `sentient`'s `brain/director.py`.
- **Test scenarios:**
  - Covers AE1-AE5. Every entry in `tests/parity.json` gives the Python's answer.
  - The same sentence twice within 10 s plays its sound once.
  - Three plays of owl with three recordings use `owl`, `owl2`, `owl3`, then `owl` again.
  - Troll with one troll recording and one dinosaur roar alternates between them.
  - A second sound asked for 0.5 s into a 3 s sound starts once the first has played 1.2 s.
  - A sentence with three sounds plays each for at most 1.3 s, in order.
  - A 0.5 s recording plays twice with a short gap.
  - "The end." reports the story over; "They walked to the end of the road." does not.
  - "Stop!" stops the story; "Stop! cried the wolf." and "They waited at the bus stop." do not.
  - A roar in a story that has named a troll and no dinosaur plays the troll.
- **Verification:** `node --test tests/` passes with no dependencies installed.

### U6. Hearing on the phone

- **Goal:** After a tap, the reader's speech arrives as sentences of words, on the phone, and feeds U5.
- **Requirements:** R6, R9, R10, R11, R12; KTD3, KTD7.
- **Dependencies:** U3 (engine choice), U5.
- **Files:** `docs/hear.js`, `docs/hear-worker.js`, `docs/mic-worklet.js`, `docs/app.js`.
- **Approach:**
  1. One tap opens the microphone with echo cancellation as U3 settled, unlocks audio output, and takes a screen wake lock.
  2. A worklet sends 16 kHz mono frames to a worker running the recogniser. The worker hands over the words at each 0.6 s pause, the toys' `STORY_END_SILENCE_MS`, flushing the recogniser with quiet as in KTD11.
  3. `app.js` passes each sentence to the rules and player, and handles "the end", "stop" and 60 s of quiet (R11).
  4. If the engine fails to load or runs slower than speech, show the dictation offer (R10). Use `SpeechRecognition` with `continuous` off and a restart on end, only after the reader agrees.
  5. If the reader declines dictation, say nothing is listening and offer the choice again. If the browser has no `SpeechRecognition` either, say this browser cannot hear and suggest opening the link in Safari or Chrome. Neither state opens a microphone.
  6. If listening is interrupted (the page goes to the background, the microphone track ends, the wake lock is lost, or audio output is suspended or muted), show that it paused and why, with one Resume tap.
  7. When listening stops, show which of the four causes in R11 stopped it. A restart begins with fresh repeat memory.
  8. In check mode, show the time from the end of each sentence to the start of its first sound, and the median so far.
  9. Nothing heard is written to storage, logged or sent.
- **Patterns to follow:** the U3 proof page's capture and recogniser wiring.
- **Test scenarios:**
  - In check mode (KTD8), typing AE1's sentence plays splash then grass and shows both names.
  - Typing "The end." stops listening and returns to the start state.
  - Covers AE6. With the engine file made unreachable, the page shows the dictation offer and opens no microphone until the reader agrees.
  - With microphone permission refused, the page says so and offers to try again.
  - After 60 s with no words, listening stops, the screen lock is released, and the page says it stopped for quiet.
  - With dictation declined, the page says nothing is listening and opens no microphone.
  - With the page sent to the background while listening and brought back, the page shows the paused state and Resume starts listening again.
  - Integration, on a real phone: reading the first five sentences of Billy Goats Gruff plays the sounds `tools/story_lines.py` expects.
  - Integration, on a real phone: the network tab shows no request carrying audio or words while listening.
- **Verification:** Patrick reads a story to his iPhone and the sounds come in. The six stories are read to the phone with the delay readout on, and the median is recorded in `README.md` against the Success Criteria.

### U7. Design and screens with impeccable

- **Goal:** The page has a finished layout and look, recorded as `PRODUCT.md` and `DESIGN.md`.
- **Requirements:** R5, R8, R10, R13, R16.
- **Dependencies:** U5; runs alongside U6.
- **Files:** `PRODUCT.md`, `DESIGN.md`, `docs/index.html`, `docs/app.css`, `docs/fonts/`. The sync owns `docs/credits.html`; this unit styles it through `docs/app.css` and the sync's template.
- **Approach:**
  1. Run impeccable's init interview with Patrick, then its new-work flow, in `storybook-ears`. Pass `~/sound-picker/DESIGN.md` as the sibling look to start from.
  2. Design these states: first visit with the download size and progress, ready, listening with the words heard and the sound playing, microphone refused, dictation offer, dictation declined, this browser cannot hear, paused with Resume, sound is off, no connection before the first download, and stopped with its reason.
  3. Phone portrait is the primary size. Fonts are self-hosted so the page works offline.
  4. Give impeccable these behaviours as inputs: the phone lies beside a book, so Start, Stop and Resume are the largest targets and the sound's name reads from arm's length; state changes and the sound's name are announced to screen readers, the running words are not; motion respects the reduced-motion setting.
  5. Check the rendered page at phone sizes with impeccable's screenshot command, using check mode (KTD8) to reach the listening state, and run its detector once at the end.
- **Test scenarios:** Test expectation: none -- layout and styling; behaviour is covered in U5 and U6. Each state above is captured as a screenshot at 390 px wide.
- **Verification:** impeccable's finish review returns no material fixes, and Patrick has seen the page on his phone.

### U8. Works offline, published, documented

- **Goal:** The page is live, works again with no connection, and both repos say how the two fit together.
- **Requirements:** R5, R12, R13, R14.
- **Dependencies:** U6, U7.
- **Files:** `docs/sw.js`, `docs/manifest.webmanifest`, `README.md`; in `sentient`: `docs/story-mode.md`, `README.md`.
- **Approach:**
  1. A service worker caches the page, the recogniser and model, and every sound, fetching the sounds in the background after the page is ready. Its cache name is the hash in `docs/version.js`, so a sync that changes anything makes phones fetch the new set.
  2. `README.md` covers what the page is, the sync command, the proof rig and its numbers, and what was and was not checked on real phones.
  3. In `sentient`, add a short section pointing to the page and stating that sounds and words are edited there and copied by the sync.
- **Test scenarios:**
  - After one full visit, with the network off, the page loads and check mode plays a sound never heard on that phone.
  - After a sync that adds a recording, a reload fetches the new `sounds.json` and plays the new recording.
  - With the model download interrupted, the next visit resumes or restarts it and reaches the ready state.
- **Verification:** The public link opens on Patrick's phone over mobile data, then again in aeroplane mode.

---

## Verification Contract

| Check | Where | Command or method | Proves |
|---|---|---|---|
| Story rule tests | `sentient` | `python tools/test_harness.py` | R1-R4, AE1-AE5 |
| Live six-story check | `sentient`, toys near the Mac | `python tools/mac_story_check.py out.json --story <name>` for each of the six | Toys' Success Criteria |
| Sync tests | `storybook-ears` | `python -m unittest tests/test_sync.py` | R14 |
| Rules and player tests, with parity | `storybook-ears` | `node --test tests/` | R15, R1-R4, R7, R11 |
| Device proof | real iPhone, Android if on hand | `docs/proof/` page, numbers recorded in `README.md` | KTD3, KTD4 |
| Screens | `storybook-ears` | impeccable `shot` at 390 px in check mode, then `detect --json --changed` once | R16, R8 |
| Real read-aloud | Patrick's phone | Read Billy Goats Gruff; judge by ear | Objective |

`tools/test_safety.py` in `sentient` already fails on `main` for an unrelated reason and is not a gate here.

---

## Definition of Done

- The toys play several sounds for a sentence under R1-R4, with before and after numbers in `docs/story-mode.md`, or the plan's stop condition was followed and reported.
- `storybook-ears` is public and published, and the link opens and works on Patrick's iPhone, online and offline.
- A sync from the current toys checkout passes parity with no differing sentence.
- On the default path no request carries audio or words, checked on a real phone.
- `PRODUCT.md` and `DESIGN.md` exist in `storybook-ears`, and impeccable's finish review has no open material fix.
- `README.md` states which phones and OS versions were measured and which were not.
- Code from engines or approaches that were tried and dropped is removed, except the proof rig in `docs/proof/`.

| Unit | Done when |
|---|---|
| U1 | Harness passes; changed expectations are listed in the commit |
| U2 | Before and after rows are in `docs/story-mode.md`; the brain runs the new rule |
| U3 | Per-phone results are in `README.md`; engine chosen or stop condition raised |
| U4 | Sync is repeatable and ends with a passing parity run |
| U5 | `node --test tests/` passes |
| U6 | A story read to a real phone plays its sounds within the delay target |
| U7 | Finish review clean; Patrick has seen it on a phone |
| U8 | Page works in aeroplane mode after one visit; both READMEs updated |
