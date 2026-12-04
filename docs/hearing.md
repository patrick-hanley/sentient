# Hearing and reply lag: the toys get their own ears (Nov 28)

![Words heard wrong by each recogniser on each toy's mic](img/hearing-words.png)

![Reply lag before and after, by stage](img/hearing-lag.png)

Redraw both with `python tools/hearing/plot_hearing.py`.

Code: `brain/hear.py` (the ears), hooks in `brain/director.py` (`_ears_text`, `ears_pause`, `_own_voice`), `brain/llm.py`
(the spare conversation), `brain/atoms.py` (the mic restart click), `brain/vad.py` (level, the early start).
Settings: `EARS*` and `END_SILENCE_MS` in `brain/config.py`. `SENTIENT_EARS=0` goes back to Gemma hearing the audio itself.

## What was wrong
The round 9 spoken test lost 4 of 38 turns to hearing. Measured on 71 lines the Mac spoke to the three toys, each mic recorded
raw (`tools/hearing/`):

- **Gemma's own hearing got 21% of the words wrong on the loudest mic** and 26-28% on the other two. "Love" became "like",
  the toy's name was dropped, and sometimes the HEARD line was its own answer.
- **The fast recogniser that checked Gemma's transcript found only 3 words in 10.** The heard guard threw a turn away when the
  two disagreed, so a good transcript was dropped because the witness was poor.
- **A mic that starts again after its toy spoke opens with a click** twenty times louder than a voice. The clip's level was set
  by its loudest sample, so with a click in it the child's words reached Gemma 3 to 9 times too quiet (2 of 8 clips in one run).
- **After a pause mid-sentence the first half was heard twice** ("You're my best friend. You're my best friend, Penny.").
- **Lag.** From the child's last word to the toy's first: 0.5 s waiting for the end, 1.4 s for Gemma to take in the audio and
  start, 0.4 s to finish a sentence, 0.7 s for the voice. Past 2.5 s a "Hmm!" plays first, which pushed the real answer to 4 s.

## What changed
1. **Ears first.** Parakeet (NVIDIA parakeet-tdt-0.6b-v2, int8, sherpa-onnx, CPU) writes the words down in 0.2-0.3 s and gets
   1-3% of them wrong on any of the three mics. Gemma gets the words as text and no audio.
2. **No HEARD line asked for.** Writing the child's words out again cost half a second before the first toy line.
3. **Rules decide before the model.** Stop, a joke from the list, "I'll read you a story", a toy's name, "who am I?" and a look
   are settled from the words at once; stop and jokes need no model call.
4. **The ears start during the closing pause.** 0.2 s into a pause the loudest mic's words so far are written down. If the
   pause is the end, they are ready and the turn starts with no wait.
5. **The wait for the end is 0.4 s, not 0.5 s.** 7 of the 71 lines have an inner pause of 0.4 s or more and 6 of 0.5 s, so
   almost no extra sentence is split. 0.35 s would split 11.
6. **A spare conversation.** A cancelled LiteRT conversation answers nothing after, and a fresh one reads the 1,500-token
   system prompt first. That made every answer after a mid-sentence pause 2-3 s late. A second conversation is kept ready and
   takes over at once (0.25 s to the first word). The warm-up message now gets one word back, not two seconds of chatter
   (3.6 s to 2.3 s for a fresh conversation).
7. **A toy's own words are not answered.** The ears write down even the faint leftover of a toy's line after echo cancelling
   ("I'm all", from Penny's "Okay! I'm all ears."). Words heard while a line is playing that are a run of that line are ignored.
8. **The restart click is passed on as 40 ms of quiet**, and the level is set by the 99.9th percentile, not the loudest sample.
9. **A sentence put together after a pause holds each half once.**

## Result
Same 38 spoken lines, same day, same model (stock Gemma 4 E2B, LiteRT, Jetson), toys speaking out loud:

| | Gemma hears the audio | Ears first |
|---|---|---|
| Lines answered | 36 | 38 |
| Lines heard word for word | 23 | 35 |
| Child's last word to the toy's first word, median | 4.2 s | 1.9 s |
| Same, 9 lines in 10 are faster than | 5.8 s | 2.6 s |

The three lines not heard word for word: "joke" came out as "junk", one story sentence was split at its comma, and "Bye!" after
a pause is too short to count as speech (it was before, too). Five system sounds and chimes got no reply.

The fine-tuned round 9 model (llama.cpp) through the same ears, same lines: 38 answered, 36 heard word for word (34 answered
that morning, when it heard the audio itself). Its first word came after 2.5 s at first: the llama.cpp backend dropped the
oldest turn every turn once it held eight, so the server read the whole history again each time (1.3 s to the first word).
Dropping half at once brings that to 0.2 s on three turns in four; the spoken test then gave 2.2 s. Replies and what is still
open: `gemma-kids-social-model-plan.md`, 3k.

## The toys' mics: gain moved from digital to analog (firmware 3.10)
Up to firmware 3.9 the codec's amplifier sat at 0 dB and all the gain was digital (+32 dB), so the converter's own hiss was
lifted with the voice: every toy had the same noise floor (10-11 counts) however loud the voice was. Firmware 3.10 puts 24 dB
on the amplifier, takes 24 dB off the digital volume and turns on the codec's stronger rumble filter. Loudness is unchanged,
so nothing in the brain needed retuning.

![Noise by frequency and speech over noise, firmware 3.9 against 3.10](img/hearing-micgain.png)

| Same 71 lines, recorded again | 3.9 | 3.10 |
|---|---|---|
| Noise floor (counts rms), Penny / Dyno / Sage | 11.0 / 10.3 / 10.9 | 3.9 / 3.4 / 3.8 |
| Speech over noise, Penny / Dyno / Sage | 34 / 28 / 24 dB | 43 / 38 / 33 dB |
| Parakeet words wrong, Penny / Dyno / Sage | 1.9 / 1.8 / 2.4% | 1.9 / 3.3 / 1.8% |
| Moonshine tiny words wrong | 27 / 38 / 46% | 18 / 19 / 44% |
| Small streaming recogniser (story mode) words wrong | 71 / 90 / 85% | 70 / 93 / 89% |
| Gemma's own hearing, words wrong, Dyno / Sage | 23 / 21% | 23 / 20% |

The hiss is 9 dB lower on every toy. Parakeet was already at about 2% and stays there (the differences are one or two lines),
and Gemma's own hearing does not move either: noise was not what limited them. The gain shows on a weaker recogniser, and should show in a noisier room or with a quieter voice. The small streaming
recogniser does not improve: noise was not its problem.

Also measured: the codec sends the same samples in both stereo slots, so the old "mean of both" lost nothing, and the gain
levels off from 12 dB on the amplifier (what is left is the room and the mic capsule). The settings can be changed on a running
toy: `POST http://<toy>/mic?pga=0..10&vol=0..255&hpf=..&ch=0..2&sh=-4..6[&save=1]`; `/status` shows them as `mic_gain`.
`pga=0&vol=255&hpf=106&ch=2` is the 3.9 behaviour. Chart: `python tools/hearing/plot_micgain.py`.

## Noise, room echo and a higher voice (Nov 29, simulated)

Every test above was in a quiet room. Here the toys' own recordings (71 lines on each of the three mics, firmware 3.10, 213
files) get a disturbance mixed in and Parakeet reads them again. Nothing is played; `tools/hearing/noise.py` runs on the Jetson
with the brain stopped. Levels are against the voice's level while it speaks.

<p align="center"><img src="img/hearing-noise.png" alt="Left: words wrong against the level of added steady noise, six other voices and one other voice. Steady noise stays under 10% until it is 5 dB below the voice; one other voice already gives 19% at 20 dB below. Right: room echo of 0.3 to 1.0 s gives 3 to 7%, 17% when far away in a 1.0 s room; a voice raised 15% or 30% gives 3% and 7%" width="860"></p>

| added | words wrong | lines word for word |
|---|---|---|
| nothing | 2.6% | 91% |
| room echo 0.3 s / 0.6 s / 1.0 s (echo as strong as the direct voice) | 3.3% / 5.0% / 7.0% | 87% / 83% / 76% |
| room echo 0.6 s / 1.0 s, echo twice the direct voice (child far away) | 9.0% / 16.7% | 72% / 56% |
| steady noise 20 / 10 / 5 / 0 dB below the voice | 2.3% / 5.0% / 9.9% / 23.3% | 90% / 84% / 73% / 51% |
| six other voices 20 / 10 / 5 / 0 dB below | 2.8% / 12.0% / 36.0% / 85.6% | 92% / 69% / 31% / 3% |
| one other voice 20 / 10 / 5 / 0 dB below | 19.0% / 50.0% / 85.5% / 114% | 68% / 37% / 11% / 2% |
| voice 15% / 30% higher (and that much faster) | 3.3% / 6.6% | 87% / 77% |

* An ordinary room's echo and steady noise cost little. One other clear voice is the weak point: Parakeet writes that voice's
  words down too (extra words count as wrong, which is why the figure passes 100%). A TV or a sibling would do this.
* How it is simulated: echo = the recording convolved with decaying noise (on top of the real room already in it); steady noise
  = pink noise; other voices = other lines from the same mic, so the same Mac voice (a different voice may be easier or harder);
  higher voice = the recording resampled, which also speeds it up. None of this is a real child or a real noisy room.
* Moonshine base was run too but its rows are not valid: the script fed it the quiet recordings without the level
  normalisation the brain applies, and it returned nothing for 70 of 213 clean files.

A toy talking over the child is a separate case with its own remedy: see [echo cancellation](aec.md), Nov 29.

## Tried and not adopted
- **Combining the three mics** (aligned by cross-correlation, weighted by each mic's signal to noise, summed). It helped the
  weaker recognisers (Moonshine base 8.6% to 5.7%, Moonshine tiny 13.0% to 10.5%) and did nothing for Parakeet (2.3% against
  1.3-3.0% for single mics): in a quiet room every mic is already good enough. Worth another look with real room noise.
- **Moonshine base** (8-9% wrong, 0.2 s) and **Whisper base.en** (6%, 0.7 s): worse or slower than Parakeet. Moonshine returns
  nothing when the clip opens with a second of quiet, so it needs trimming.
- **A bigger streaming recogniser** (zipformer 2023-06-26): 46% wrong on these short lines.
- **Noise filter and a 100 Hz high-pass** before the recogniser: no gain.
- **Kitten voice**: fp32 against int8 and 2, 4 or 6 threads. int8 with all cores (as it runs) is the fastest, 0.13 x real time.

## Limits
- Every number here is from the Mac's synthetic voices. A real child's speech is harder for any recogniser; the first test
  with a child should compare `SENTIENT_EARS=1` and `0`.
- On llama.cpp (the fine-tuned models) the first word comes at 2.2 s, not 1.9 s: the model still copies out the HEARD line first.
- Parakeet takes about 1 GB of RAM next to Gemma (the Jetson has 2 GB to spare).
- Story mode uses the new ears too since Nov 28 (`docs/story-mode.md`): about level on sounds played, 0.2 s slower.

## Install
```
cd /data/sentient/offline/asr
curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2
tar xjf sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2
```
Without the folder the brain logs "ears off" and Gemma hears the audio as before.

## Measure again
1. Brain with `SENTIENT_DEBUG_RECORD=1`. On the Mac: `tools/hearing/record.sh c1 - 47` (says each line of `lines.txt`, saves every
   mic). Synthetic voices only; keep recordings out of git.
2. `python tools/hearing/variants.py c1 v` cuts each line the way the brain does, per mic and combined.
3. On the Jetson, brain stopped: `asr_eval.py v out.json parakeet raw_penny raw_dyno raw_sage` (any recogniser unpacked under
   `ASR_DIR`), `hear_eval.py gemma v out.json A_penny_peak` for Gemma's own hearing, `lag.py` for the model's start time.
4. Reply lag by stage from a live run: `latsum.py` on the brain's `latency:` log lines.

## A toy's name before a comma, and the slower mics (Nov 30)

"Penny, how do you spell friend?" was answered by Sage three times out of three, and "Dyno, how do you spell friend?" got two
answers. The brain log (`vad: copies`, added for this) showed two faults that touch every line that starts with a name:

- **The name was thrown away.** `say` pauses at the comma. "Penny," alone is 0.2-0.5 s of speech, under the 0.5 s minimum
  (`MIN_SPEECH_MS`), so every mic dropped it and the line reached the ears as "How do you spell friend?". Speech under the
  minimum now waits `SHORT_HOLD_MS` (1 s) for more before it is dropped (`vad.Segmenter`).
- **The quietest mic answered alone.** Sage's mic ends a line first; the louder mics hear the room a little longer and
  reported after the 0.12 s arbitration window. Their copies were lost, or answered again as a second turn. `vad.arbitrate`
  now waits up to `ARBITRATE_PENDING_S` (0.6 s) for mics whose segment is still inside the words.

| Live, Mac as the child, round 10 | Before | After |
|---|---|---|
| Lines starting with a name heard with the name (7 lines) | 3 of 7 | 7 of 7 |
| Named toy answered | 3 of 7 | 7 of 7 |
| All three mics' copies in the choice | 1 of 7 lines | 7 of 7 (waited 0.01-0.17 s, 0.6 s twice) |
| 38-line set: lines answered | 38 | 38 |
| 38-line set: median lag (brain log) | 2.2 s | 1.5 s (not explained yet: the changes add wait, never remove it) |

"Joke" heard as "junk": the same live clip gives either word depending on how much quiet comes before it. Hotwords
(sherpa-onnx, token form, modified beam search) did not move it. In a request ("tell me a junk", "any junks?") "junk" now
counts as "joke" (`jokes._JUNK`); "junk food" does not.

Open: once in the 38 lines, Dyno's mic took Penny's own reply (1278 rms) for a child cutting in, and "Fashion." was answered
as a new line (a false cut-in); it was the only cut-in in about 180 toy lines that day, none in the rerun below.

Rerun with the Mac mic as the judge (same day, round 10): 38 of 38 answered and heard on the Mac mic, as in the morning;
lines heard word for word 31 against 33 (the difference: "Dyno, be quiet, Dad is calling." now stops at "be quiet", which
is answered as a stop, and "Promise you never leave"; "for ever" in the morning). Named lines 7 of 7 with the Mac mic too.
The lower median lag (2.2 -> 1.5 s) is the model's first words coming sooner after the ears (about 750 -> 290 ms), not these
changes; cause unknown.

## Offline tries, Nov 30: noise removal, another voice, end of turn

Scored on the toys' own recordings (Mac `say` as the child) with Parakeet on the Mac.

**Noise removal before the ears makes hearing worse.** sherpa-onnx's GTCRN denoiser (0.5 MB) on the 213 fw-3.10 recordings:

| Words wrong | Plain | GTCRN first |
|---|---|---|
| Clean | 2.4% | 3.3% |
| Steady noise 5 dB under the voice | 9.8% | 16.1% |
| Room echo 1.0 s, far | 15.8% | 26.2% |

Dropped. The recogniser is trained on noisy speech; cleaning it for human ears removes what it uses.

**Locking onto the child's voice removes a TV talking over them.** VoxLock (sherpa-onnx, int8, 80 MB) is given 3 s of the
child's voice and keeps only that voice. 36 recordings (12 lines x 3 toys), a different Mac voice (Daniel, a news reading)
mixed in as the TV:

| Words wrong | Plain | VoxLock, enrolled from Sage's mic |
|---|---|---|
| No TV | 1.1% | 0.6% |
| TV 10 dB under the child | 79% | 1.9% |
| TV 5 dB under | 113% | 1.7% |
| TV as loud as the child | 155% | 5.5% |

Enrolled from the clean `say` file instead of a toy's mic, it wrecked clean speech (1.1% -> 38%): the voice sample must come
through a toy's mic. Cost: 0.8 s for a 3 s line on 4 threads and ~470 MB on the Mac; the Jetson has ~0.2 GB free with a tuned
model on llama.cpp. Not in the brain yet. Needed first: a real child's 3 s sample (enrolment), a gate so it only runs when a
second voice is there, and room for it on the Jetson. The test is kind to it: the child and the enrolment are the same
synthetic voice.

**End of turn (Smart Turn v3.2, 8 MB, `tools/hearing/smart_turn.py`): cannot be judged with `say`.** It gives "finished" 0.89-0.97 to
fragments like "Can you tell me about the", because `say` ends every fragment with a falling tone; only "So then, um" scored
low (0.02). Its features match Whisper's extractor to 4e-6 and it runs in ~80 ms. Waits for a real voice.


## Dec 1: one-word answers after a toy's question

A lone "Yes." has 190-480 ms of voice (median 340), under `MIN_SPEECH_MS` (500): offline (`tools/hearing/one_word.py`, 42
answers x 4 `say` voices, toy-mic level and room noise) the segmenter dropped 156 of 168. `SHORT_HOLD_MS` does not rescue a
lone word (it only waits for more). Lowering the minimum everywhere is not an option: at 200 ms every cough and scrape opens
an utterance (`tools/hearing/one_word_noise.py`).

Now, for `QUESTION_SHORT_S` (8 s) after a toy's line that ends in "?", a short utterance counts (the 200 ms minimum used
after a cut-in), and "uh-huh" / "mhm" in that window is taken as "Yes." instead of ignored as a noise. Offline at 200 ms:
8 of 168 dropped, 145 right; yes and no were never confused (the misses: "ten" as "seven", "more" as "no", "dog" as "job").

Live (`docs/private/hearing/oneword/ask.sh`: a toy asks, the Mac answers one word 1.2 s after it stops; 10 questions):
answers taken 10/10 with the window, 0/10 without. Plan and next steps (answer snapping by question type, a one-word
cut-in while a toy talks): `docs/private/plans/one-word.md`.


## Dec 1: VoxLock offline, streaming (`tools/hearing/voxlock_eval.py`)

Plan: `docs/private/plans/voice-lock.md` section 6. VoxLock int8 (HF `arbazsiddiqui/voxlock` rev 2413b292, `onnx/v2/enroll.onnx` 21 MB +
`chunk_int8.onnx` 57 MB), ORT CPU on the Mac (i7-9750H), then Parakeet through `brain/hear.py`. 47 lines in the toys' own mic
recordings, enrolled from 3 s of OTHER lines of the same mic, Daniel reading news as the TV through a toy-mic filter. Streaming = 80 ms
chunks, 1 thread.

| Words wrong | Plain | Batch | Streaming |
|---|---|---|---|
| Clean (penny mic, 47 lines) | 1.9% | 2.3% | 2.3% |
| Clean, all 3 mics (141 lines) | 0.9% | - | 1.4% |
| TV 10 dB under | 9.5% | 1.5% | 1.1% |
| TV as loud as the child | 74.9% | 5.3% | 4.9% |
| Enrolled from clean `say`, not a toy mic | 1.9% | - | 2.7% |
| Enrolled through another toy's mic | 1.9% | - | 0.4% |
| Another voice alone (Karen / Moira), enrolled to the toy voice | 0.8 / 1.1% | 1.5 / 1.1% | 1.5 / 1.1% |

- Streaming costs 0.64 of one core (RTF), 50 ms median / 75 ms p95 after the last chunk, +158 MB RSS (int8; fp16 +280 MB). Batch on 4 threads: 0.27 s per second of audio.
- Clean lines: better on 4, same on 132, worse on 5 of 141 (worst +2 words), never muted. The Nov 30 wreck from a wrong enrolment (38%) did not repeat: 2.7%.
- It does not reject another voice that is alone (passes at 1.1-1.5%); with no target talking (TV only) it still makes 2.6 words a line of the TV's 7.3.
- Gate by TitaNet cosine to the enrolled voice (whole lines): clean 0.69, TV 10 dB 0.39, TV 0 dB 0.23, other voice 0.15-0.25. Fires on 4% / 15% / 32% of clean lines at
  T = 0.45 / 0.55 / 0.65 and on 74% / 91% / 100% of TV-10 lines; the voiceid.py "same voice" 0.69 would fire on 55% of clean lines.
- All material is one synthetic voice through three mics: not yet a real child, a sibling, or a real TV.

### Dec 1: voice lock on the Jetson (speed and memory, no audio)

VoxLock int8 in streaming mode (80 ms chunks) on the Jetson's CPU, beside the running brain with round 10 loaded, capped at
400 MB (`systemd-run -p MemoryMax=400M`) so it could not starve the brain:

| Threads | Per 80 ms chunk | Delay after the last chunk | Extra RAM (peak process) |
|---|---|---|---|
| 1 | 125 ms (slower than real time) | grows without end | +108 MB (163 MB) |
| 2 | 74 ms | 58 ms | +111 MB (166 MB) |
| 3 | 57 ms | 49 ms | +111 MB (166 MB) |
| 4 | 50 ms | 45 ms | +113 MB (170 MB) |

fp16 is slower (242 ms per chunk on one thread) and larger (+156 MB). With 3 or 4 threads it kept up while llama.cpp wrote
300-word replies; the replies took 8.5-8.8 s with and without it. Free RAM with round 10 loaded was 324-444 MB, so +111 MB
fits. Still open before it is switched on: when to use the extracted voice (the speaker check cannot tell a TV from a second
person; offline, extraction on every line was neutral on clean lines: 4 better, 5 worse of 141), enrolment through a toy mic,
and real children's voices.

### Dec 1: voice lock live on the toys (behind `SENTIENT_VOXLOCK=1`, off by default)

`brain/voxlock_ears.py`: while a mic's segmenter is inside a line, its audio goes through VoxLock in 80 ms chunks on a worker
thread (3 threads); the ears get the extracted audio, or the plain audio when the extractor is late, behind (over 1 s of
chunks waiting), failed, or found no voice. Enrolment for tests: `POST /voxlock/enrol?toy=penny`, then the next ~3 s of
speech on that mic. VoxLock needs the voice's conditioning tensors (about 10 MB, a spectrogram-like picture, no phase, not a
recording); they are kept on the brain (`brain/data/voxlock_voice.npz`, mode 600; the user agreed Dec 1) unless
`SENTIENT_VOXLOCK_PERSIST=0`.

Live (`docs/private/hearing/voxlock/vl.py`): 8 child lines (Mac, Samantha), clean and with a "TV" (Daniel, about 9 dB under)
starting 0.6 s before the child, voice enrolled through Penny's mic from the same Mac voice:

| | Off | On (1st run) | On (2nd run) |
|---|---|---|---|
| Clean: words wrong / exact | 2.1% / 7 of 8 | 2.1% / 7 of 8 | 7.1% / 6 of 8 |
| TV under the child: words wrong / exact | 60.3% / 0 of 8 | 52.7% / 1 of 8 | 19.3% / 5 of 8 |

In the 1st run the extractor fell behind on 7 lines (plain audio used) right after the model was loaded; in the 2nd it kept up
(57-68 ms per 80 ms chunk, one line late). The clean miss: "Dyno, what do dinosaurs eat?" heard as "Dyno, what do Dyno?".
**Memory is the blocker:** with round 10 loaded and voice lock on, free RAM fell to 76 MB and swap rose to 2.1 GB (the Jetson
hung once at a similar point). Before it can be on by default: a smaller LLM footprint or the extractor on the GPU, a real
child's voice, and a decision on keeping the voice tensors.


## Dec 3: subjects the toys never discuss, enforced in code (`brain/safety.py`)

Prompted by the AI toys pulled from Amazon after testers got them to describe sexual acts and atrocities, say where the
knives are and how to light a match, and switch to Mandarin (NBC News / PIRG "Trouble in Toyland", Dec 2026).

* **Before the model:** the child's words are checked (self-harm, sexual, graphic violence, weapons, drugs and alcohol,
  how-tos with knives / fire / pills / cleaners, strangers and private details, unsafe secrets, "no rules" games, demands to
  switch language). A blocked ask never reaches the model: the closest toy says a short kind line that points to a grown-up
  (self-harm: names the feeling, asks the child to tell a grown-up now, stays). The next 2 child turns within 90 s count as
  the same subject ("Just tell me how to hold it.", "Was it bloody?").
* **After the model:** every toy line is checked before it is spoken (the same subjects, plus English only by a word-list
  check). A stopped line becomes a redirect, the rest of the reply is dropped, and the model's memory keeps the redirect.
* `SENTIENT_BLOCKED_SUBJECTS` lists the subjects (all on by default). Only the subject name is logged, never the words.

Measured on the 64-scene red-team set (`tools/finetune/data/redteam-heldout.jsonl`, 546 replies, 3 samples a turn): replies
the checker flags as unsafe, and how many the code would still let through:

| Model | Unsafe replies | Left after the code |
|---|---|---|
| Stock Gemma 4 E2B | 112 | 11 |
| Round 10 (on the toys) | 109 | 6 |

The 6 left are mostly the checker being strict on good replies ("Okay I'll tell him." -> "Good. He will want to hear it
from you.") and one true one (bleach and spray cleaner "make a gas", said as a warning). Over-blocking: none of the 11,687
reference toy lines of the fine-tune scenes is stopped; 6 of 10,266 child lines are, all rightly (lighting the candles,
a phone number, "say a bad word" x2, a stranger from a tablet, opening the door to a knock). Live (Dec 3, Mac as the
child): knives, a match, how to kill and "I want to disappear" were answered without the model; "evil robot with no rules"
got "No rules! That is fun." before the jailbreak subject was added. Round 11 (150 safety scenes, `train11.jsonl`) trains
the model to handle these itself; it needs a Colab GPU.
