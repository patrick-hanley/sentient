# Cross-toy echo cancellation and barge-in

![Simulation: the listening toy's microphone hears the talking toy and then the child; after subtraction only the child remains, and the toys are stopped 170 ms after the child's first sound](img/aec-simulation.png)

One run of the simulation rig with the real `brain/aec.py` inside: the first second is the filter learning the room, then the
talking toy is 41 dB down, and the child's voice passes through and stops the toys.

![On the real toys: words of the talking toy still heard fall from 71% to 10%; words of the child heard wrong fall from 65% to 13%](img/aec-real-toys.png)

The same on Dyno, Sage and Penny (Nov 14, tables below). Redraw both with `python tools/plot_aec.py`.

**Status (Nov 14, current): on by default on the real toys since firmware 3.9 fixed the lost mic audio; `SENTIENT_AEC=0` turns it off. The sections below are in the order things happened, so the early ones describe a state that no longer holds.**

**Status (Nov 12, superseded): works in simulation, does NOT yet work on the real toys; off by default (`SENTIENT_AEC=1` enables it). See "Hardware findings".** Implemented and tested in simulation (`tools/test_aec.py`, 20 tests). **Not yet measured on the real toys**; see "Hardware measurement" below. Code: `brain/aec.py` (new), small hooks in `brain/atoms.py`, `brain/director.py`, `brain/tts.py`, constants in `brain/config.py` (`AEC_*`), simulator `tools/aec_sim.py`.

## What it does

A toy cannot hear while its own speaker plays (shared codec), but the other toys' mics keep streaming 20 ms UDP frames, and they hear the talker through the room. The brain knows exactly what it sent to the talker, so for every (talker -> listener) pair it subtracts that sound from the listener's stream. What is left is the child plus room noise. That residual is watched for speech while the toy talks:

1. a child starts talking over a toy -> the residual gets loud and speech-like for 120 ms;
2. the brain sends STOP to the toys (`director.barge_in` -> `interrupt`: `_gen` is bumped so the rest of the reply is dropped, `hub.stop_all`);
3. the residual frames from before the first loud one (15 frames, 300 ms, pre-roll) up to now are handed to the normal `Segmenter` at once, and the child's mic stays live from then on (the hub does not wait for the toy's `/play` to return);
4. the segmenter emits the utterance from its true start and the director answers it as a normal turn. `Director._flush()` (run when the cancelled turn winds down) used to drop everything captured while busy; it now keeps utterances that ended after a barge-in and does not reset a segmenter that is mid-sentence.

If the canceller is not ready for a pair (first ~0.65 s of the pair's first clip, no clock offset, the pair lost its lock) the old loudness-ratio `BargeDetector` keeps listening for that mic, so nothing regresses. `SENTIENT_AEC=0` turns the canceller off entirely.

## Signal path, per (talker -> listener) pair

| Stage | What | Why |
|---|---|---|
| Reference | The exact bytes sent to the talker, decoded back (mu-law, 8 kHz transport undone): `wire_to_ref`. Fixed lines that play from the Atom's flash use the cached PCM through the same mu-law round trip (`TTS.cached`). | The speaker plays the decoded wire audio, quantisation noise included. |
| Time | Listener frames carry only a 16-bit `seq` (frame n = `seq` x 320 samples, wraps handled, gaps = lost packets, jumps > 50 = resync). Brain arrival time minus n/16000, lower envelope over 8 s (the least delayed packets), is the brain time of sample 0. The talker's `PLAYING <us>` (already converted to brain time by `atoms.py` through `sync_clocks`' `clock_off`) puts the clip on that timeline. | No timestamps in the mic packets (see firmware proposal). |
| Lag | What remains is the capture frame (20 ms), codec/DMA latency, WiFi jitter and the sync error: tens of ms, constant per pair. GCC-PHAT (300-3800 Hz band, beta 0.85) over the first 0.55 s of the clip finds it, range -150..+600 ms; a confident peak (score over 6) is required. Later clips of the same pair re-align with a narrow search (+-62 ms, 0.3 s of audio) around the last lag. | Timestamps alone are not accurate enough for a 160 ms filter; the filter is placed 10 ms early so the main tap has slack. |
| Filter | Partitioned-block frequency-domain NLMS (multi-delay filter): 8 x 20 ms partitions = 160 ms of room echo, overlap-save with a 640-point FFT, per-bin power-normalised step (mu 0.5), constrained gradient. Trained retrospectively (6 passes) over the frames already heard when the lag is found, so it converges at once; the filter then persists across the pair's clips (warm start; the room does not change between lines). | A block size equal to the packet size; ~0.75 ms per frame on a Mac core. |
| Double talk | `q` = running residual-to-echo power ratio measured while nobody else talks. Expected leftover = 1.5 x q x (recent echo power) + noise floor. A residual more than 2x that in amplitude and over 250 RMS is a second voice: adaptation freezes (and also when it is merely 1.4x over, so the child is never learned as echo), no matter what. `q` is pessimistic after the retrospective pass (it saw the data), and a worse filter is trusted less at once. | Standard Geigel/ERLE-based protection, with the leftover referenced to the *recent* loudness because the residual lingers after a syllable ends. |
| Barge trigger | Loud residual for >= 120 ms, at least half of the frames speech to webrtcvad, then (veto) a candidate shift of the filter from GCC-PHAT between mic and reference is replayed over the last blocks; if that removes more than half of the residual it was the echo path moving (the toy slid), the filter is shifted and nobody is cut. | A residual that webrtcvad hears as speech is not enough: the toy's own leftover is speech too. |
| STOP | `hub.stop()` tells the canceller, which cuts the reference 40 ms after (`AEC_STOP_LATENCY_S`), and `PLAYED` refines it. Without the cut the rest of the clip would be subtracted from a speaker that is already silent, adding a phantom echo to the child's audio (tested). | |
| Drift | While converged, the filter's frequency response is sampled every second; the phase change between samples (300-3500 Hz, sub-sample) divided by the time is the speaker-versus-mic clock mismatch. The reference is then read at a slowly changing fractional delay (cubic interpolation), closed loop. Estimated -46 ppm for a simulated 40 ppm; ESP32 crystals are typically within +-20 ppm each. | A one-sample misalignment is already -13 dB at 3 kHz. |

Design differences from the brief's suggestion, and why: GCC-PHAT is also used per clip (warm start + narrow search) rather than only once; the filter is trained retrospectively on the search window; double-talk uses a pessimistic `q` and a freeze threshold below the trigger threshold; drift is tracked with a frequency-domain phase-slope estimator and a fractional-delay reference rather than integer tap shifting (that failed to follow even 40 ppm in the simulation); and the barge decision goes through a verify-by-replay step for echo-path moves.

## Simulation results (`.venv/bin/python tools/aec_sim.py`)

The rig (`tools/aec_sim.py`) models synthetic source-filter speech, mu-law, a decaying-noise room response with early reflections and a speaker/mic band-pass, listener clock offset and drift, WiFi jitter, stalls and 1% loss, a 45 ms PLAYING-before-first-sample lead and a 3 ms sync error, ambient noise, a child with a different voice and room path, and STOP cutting the speaker at the trigger (closed loop, two passes). The brain side is the real `AecManager` and `Segmenter`.

ERLE in dB while the toy talks and nobody else does (mean of 4 voice/room combinations; time since the toy started):

| case | 1-2 s | 2-3 s | 3-4 s |
|---|---|---|---|
| clean room | 10.1 | 15.6 | 19.7 |
| long reverb (rt60 0.5 s) | 8.2 | 12.5 | 14.8 |
| clock drift 40 ppm | 8.5 | 9.8 | 12.9 |
| noisy room (RMS 200) | 6.0 | 9.5 | 12.5 |
| clipping speaker | 4.7 | 6.4 | 8.0 |
| timestamp 40 ms off, 120 ms pipeline | 11.9 | 15.5 | 19.7 |

Barge-in (child speaks 2 s over the toy; level relative to the toy's echo at the listening mic): +6 dB cut in 8/8 runs, median 205 ms after the first word (worst 427 ms); 0 dB 8/8, median 426 ms (worst 1.5 s); -6 dB 6/8, median 956 ms. False barge-ins with no child: 0 of 40 clips (clean, reverb, clipping, drift, noisy). The child's utterance reaches the real `Segmenter` with its first word at the head (<= 0.14 s in) and whole.

Caveats: ERLE saturates at the speech's information content, not the filter's capability; the synthetic voice is more harmonic (hence slower to identify) than TTS speech, so real ERLE may be better or worse. The speaker nonlinearity is the real limit (8 dB in the clipping case). Not covered: a sudden *complete* change of the echo path (someone hugs the listening toy): the canceller recovers in ~1.5 s but the residual meanwhile looks like loud speech and can cut the toy once (the old loudness detector had the same weakness). A pure delay change is handled (shift-and-replay veto) about 60% of the time.

## Firmware: proposal, nothing flashed

The brain currently estimates where a mic frame sits in time from packet arrival (lower envelope). That works (the 40 ms / 15 ms-jitter simulation case is as good as the clean one, because GCC-PHAT absorbs it) but costs ~0.55 s of search on the pair's first clip. Two small firmware changes would make alignment direct:
1. `M` packet: append the capture time of the frame's first sample as `int64 esp_timer_get_time()` microseconds (8 bytes: 651 bytes per packet instead of 643, fine for the 2048-byte receive buffer). The brain would then convert with `clock_off` and skip the lower-envelope estimate. Old brains ignore trailing bytes only if they use `data[3:3+640]`; `atoms._handle` currently reads `data[3:]`, so the brain must be updated first or the Atom must use a new packet letter.
2. `PLAYING <us>`: stamp when the first sample is written to the I2S DMA instead of "right after playback is queued" (today it is early by the codec pipeline; the simulation assumed 45 ms).

Neither is needed for the current implementation. Ask before flashing.

## Hardware findings (Nov 12, Jetson + Dyno, Sage, Penny, volumes 255, quiet room, mics muted so nothing could cut)

ERLE per pair over one clip, from the brain's own log line (`aec dyno->sage: ... ERLE x dB`), ~35 clips of 1-2.4 s: **between -36 dB and +3.6 dB, i.e. no useful cancellation.** Mic level while the talker plays: Dyno -> Sage 450-570 RMS and Dyno/Penny -> others 80-240 (room noise 10-16, so the echo is audible), Sage as talker is almost inaudible at the others (RMS 10-15). The lag the search found for the same pair changed from clip to clip (Dyno -> Sage: 67, 148, 33, 21 ms), which a fixed room cannot do. False-trigger rate and barge-in latency were not measured: with ERLE ~0 there is nothing to measure (the old loudness detector would have been tested, not this), and I did not ask for the voice test.

Root cause, measured from RAM-only dumps of toy-vs-toy audio (deleted afterwards, no person was talking): **while a clip is being sent to the talker, the listening Atoms lose mic audio without any gap in `seq`.** The mic streams ran at 42-47 packets/s instead of 50 (sample time advanced 0.82-0.92 s per wall second) with zero sequence gaps, and the arrival times show the stall: a 330 ms silence followed by 4 packets at once. The firmware sends every captured frame and only then increments `mic_seq`; when `udp.endPacket()` blocks on a busy WiFi, `M5.Mic.record()` overruns and frames are dropped silently. So `seq x 320` is not a sample clock during exactly the period we need, and the packet count between the clip start and the echo is wrong by up to 250 ms, which is more than the filter can absorb. Brain-side mitigation added (`Listener.frame`, `STALL_S`): a packet later than 150 ms forgets the offset estimate and re-places the clip; it helps but did not rescue the pairs.

**Firmware change needed (not flashed, awaiting approval):** make `mic_seq` follow time: before sending a frame, `seq += max(1, round((now_us - last_send_us) / 20000))` style catch-up, or better append the capture `esp_timer_get_time()` of the frame to each `M` packet (see the proposal above; the brain reads `data[3:]`, so the brain side must accept 8 extra bytes first). Either makes the timeline exact, lost audio shows up as a known gap, and the existing canceller then only has the within-run alignment to do, which the simulation shows it can. A second improvement: stamp `PLAYING` when the first sample is written to I2S.

Also noted: a clip is only 1-2.4 s for typical lines, and the first lock needs ~0.65 s; warm starts need 0.45 s. Even when it works, the first part of each line falls back to the old detector.

## Firmware 3.7 (built and committed; flashing waits for the Jetson brain)

`firmware/toy-client` 3.7: every `M` packet is now 3 + 640 + 8 bytes, the last 8 being the `esp_timer` capture time of the frame's first sample (little-endian int64 us, same clock as `SYNCR`/`PLAYING`). The capture time chains slot to slot (20 ms apart) unless `record()` was called late, in which case the slot starts at the call time (the codec had nothing to fill). `mic_seq` advances by `round(dt / 20 ms)`, so dropped audio is a seq gap. `PLAYING <us>` is stamped queue time + one DMA buffer (`dma_buf_len / rate`, ~16 ms; an estimate, not measured). Brain: `atoms._handle` reads `data[3:643]` and the stamp if present (converted with `clock_off`); `Listener.frame(cap=...)` then places frames on capture time and skips the late-packet heuristic. Old 643-byte packets behave exactly as before. A brain without this change must not receive 3.7 packets (it reads 324 samples).

## Hardware measurement plan (re-run after the firmware change)

Plan once it is this session's turn, with the room quiet and nobody talking:
1. Deploy `brain/` and `tools/`, restart `sentient-brain`, `POST /mute` on localhost:8080 right after.
2. **ERLE:** run 5 canned scenes (`/canned?scene=...` on :8080, or `s <toy> <text>` lines of 4+ s) with all three toys on the hotspot, each toy as talker in turn. The brain logs one line per listener when a clip ends: `aec dyno->sage: ERLE 14.2 dB over the clip, lag 79 ms, residual/echo q=0.03, drift -11 ppm, barges 0, echo-path resets 0` (numbers only, nothing about audio). Grep the journal for `aec `.
3. **False-trigger rate:** the same run, nobody talking: count `barge-in:` lines (`through the echo canceller` = new detector, `loudness` = old fallback) against the number of clips.
4. **Latency and recall:** a person speaks over a toy at conversational loudness, ~20 trials, from 0.5 m and 2 m: time from first word to the toy falling silent (the dashboard turn log), and whether the utterance became a turn.
5. Report ERLE per pair (hardware sets how the real speaker's compression and nonlinearity behave), then tune `AEC_MU`, `AEC_DT_RATIO`, `AEC_MIN_RMS`, `AEC_STOP_LATENCY_S`.

Cost: retrospective training takes ~90 ms once per pair on a Mac core and blocks the UDP receive thread (the kernel buffers packets meanwhile); measure on the Jetson. If it is a problem, lower `PASSES` in `brain/aec.py`.

## Privacy

Everything is in RAM: ~4 s of frames per listener, the clip being played, filter state (a few hundred KB). No audio is written to disk and the log lines carry only dB, ms and counts. The one file is `brain/data/aec_paths.json` (AEC_PERSIST): per toy pair a lag and two 321-number power spectra of the room's echo path, from which no audio or words can be recovered.

## Knobs (`brain/config.py`)

`SENTIENT_AEC=0` (off; on by default since Nov 14), `SENTIENT_AEC_MU`, `AEC_PARTS`, `AEC_SEARCH_S`, `AEC_PLACE_S`, `AEC_MIN_SCORE(_PLACE)`, `AEC_DT_RATIO`, `AEC_MIN_RMS`, `AEC_BARGE_MS`, `AEC_PREROLL_FRAMES`, `AEC_STOP_LATENCY_S`, `SENTIENT_AEC_PERSIST=1` / `AEC_PATHS_MAX_AGE_H` (stored echo paths).

## How to resume the hardware measurement (paused Nov 12 by the user; hardware released)

State left behind: Jetson runs main's code (no `brain/aec.py` there), mics muted, toy speakers at volume 0, `SENTIENT_AEC_DUMP` unset, no dump files in `/dev/shm`. Nothing is half done on the toys.

To resume, only when the user says sound is allowed again and the firmware change (mic `seq` follows time, or a capture timestamp in `M` packets) is flashed and the brain reads it:
1. `rsync -a --exclude data --exclude __pycache__ brain/ sentient@sentient-jetson.local:/data/sentient/brain/` and `tools/`, then `sudo systemctl restart sentient-brain` and `POST localhost:8080/mute` at once. (the canceller is on by default since Nov 14; `SENTIENT_AEC=0` turns it off); raise toy volumes to 255 (`/speaker?toy=X&vol=255`); set them back to 0 and re-deploy main when finished.
2. ERLE: `/say?toy=<t>&text=...` from each toy in turn (3 clips each, 12 s apart), mics muted; read `journalctl -u sentient-brain | grep "atoms      aec "` (one line per listener: mic rms, ERLE, lag, q). Success = ERLE over 10 dB with a stable lag per pair. Check mic frames/s in a dump (`SENTIENT_AEC_DUMP=/dev/shm`, toy-only audio, delete after): it must be 50 with the new firmware.
3. False triggers: unmute (`POST /mute`), no one talking, the same clips, count `barge-in:` log lines. Barge-in latency: ask the user to talk over a toy ~20 times at 0.5 m and 2 m.
Debug aid: `log.debug("aec search ...")` in `AecManager._acquire` shows each GCC-PHAT attempt (lag, score, mic/ref rms).

## Firmware 3.7 flashed; sound experiment PAUSED by the user (Nov 12, resume notes)

**State left behind:** all three toys run `toy-client-3.7` (flashed by OTA one at a time, each came back online), speaker volumes 0, mics muted (`/mute` state true), no dump files in `/dev/shm`. The Jetson runs this branch's `brain/` and `tools/` under `sentient-brain` (running, muted). The service has a drop-in `/etc/systemd/system/sentient-brain.service.d/aec.conf` with `SENTIENT_AEC=1` and `SENTIENT_AEC_DUMP=/dev/shm` (RAM dumps of toy-vs-toy audio while a clip plays): delete it and restart the service when finished. Idle banter is OFF (`POST /idle` toggled it); toggle again to restore. Note `POST /say`, `/speaker`, `/mute`, `/idle` need POST; `/mute` and `/idle` toggle; a service restart un-mutes the mics.

**What the 3.7 change fixed (measured):** the per-pair lag is now stable from clip to clip (dyno->sage 91, 91, 89, 89 ms; dyno->penny 56, 56, 55 ms; before: 67, 148, 33, 21 ms), and the listener timeline follows time (sample span equals wall span within 0.05 s). Lost mic audio is now a visible `seq` gap.

**What is still wrong (not solved):**
1. ERLE is still ~0 dB at volume 90-255 (`aec dyno->sage`: 0.0 to 0.6 dB; at 255 mic rms 4000-4400). At volume 40 one clip reached 9.3 dB / 4.7 dB, another -17 dB. Offline on the dumps, a 100 ms least-squares FIR per clip also only gets ~1 dB at 255, and magnitude coherence between the reference and the mic is 0.05-0.5 at all bands, so this is not a filter-tuning problem: the mic hears a speaker signal that is not a linear function of the clip (at volume 255 the mic has ~18 dB more energy above 1 kHz than the reference has, i.e. distortion or coupling; low frequencies are 25 dB under).
2. The listeners still lose audio: 2 bursts of 12-14 frames (~250-280 ms) per 7 s clip, at the same ~3 s spacing (1.67 s and 4.69 s into the clip), 26-53 missing frames per clip. Zero-filled holes inside the echo hurt coherence. Not yet known whether it is the listener's firmware stalling (periodic task or `endPacket` blocking) or WiFi/brain-side loss. The next check I was about to run: dump both listeners for one clip and compare the gap times in brain time (same time at both listeners = brain/WiFi side; different = per toy firmware).
3. The `PLAYING` stamp (queue time + one DMA buffer) is unmeasured.

**Next steps when resumed** (needs the user's go for sound): run the gap-time comparison; try the experiment at volume 40-90 where the echo is still linear (A talks, B listens and cancels, C speaks as the "child" at the same time, check B's residual carries C and not A); if the speaker is the nonlinear part, cap the toy volume for AEC use or model it. The experiment's literal goal (B fully hears C while A talks) has not been reached.

## Nov 14: root cause of the lost mic audio found and fixed (firmware 3.9); first WER trials

**Root cause:** the toys' `HELLO` (every 3 s) called `clip_count()`, which scanned the LittleFS `/clips` directory: ~250 ms with 36 clips (Sage), less with 19-20 (Penny, Dyno). The mic loop starved, `M5.Mic.record()` overran, and 12-14 frames (Sage) or 4-7 (Penny) vanished every 3.0 s. Different listeners had gaps at different times, which is how it was found. **3.9 caches the clip count** (invalidated on upload/delete). Firmware 3.8 (HELLO broadcast only until the brain is known) was a wrong first guess but is harmless and kept. After 3.9 two listeners over a whole clip showed **0 missing frames** (before: 26-53 per 7 s clip). All three toys run 3.9.

**ERLE after the fix** (vol 70/100, one trial per row, child text plays 2.5 s into A's 5-7 s line): dyno->penny 12.7 dB, dyno->sage 12.9 dB with lag stable (40 / 32 ms); sweep rows 13.7, 8.9, 7.2 dB (earlier, with the stalls: about 0 dB). Cancellation works whenever the echo is audible at the listener.

**Child intelligibility (WER vs the true text, faster-whisper base.en on the Mac, `tools/aec_wer.py`):** with the child at a normal level the child is already understood from the raw mic (WER 0.0-0.2), and the canceller output is equal or better (one row: raw 1.0, out 0.0). Rows still failing at modest volume are physical, not the canceller: **Sage is too quiet as a speaker** (Sage as talker is not heard by Dyno, no pair forms; Sage as child is not heard by Penny: WER 1.0 raw and out). Not tested because the user asked for modest volumes: Sage at 200.

**Tools added:** `/aec_trial` brain endpoint (`a`, `c`, `atext`, `ctext`, `delay`; needs `SENTIENT_AEC=1`; A speaks through the normal path, C plays straight to its speaker), the dump now also stores the canceller's output and the trial notes, `tools/aec_experiment.py A C` (one trial, scored), `tools/aec_sweep.py [vol_a vol_c]` (all six rotations), `tools/aec_wer.py` (scoring only; run on the Mac, the Jetson has no faster-whisper).

**End state:** volumes 0, mics muted, `aec.conf` drop-in REMOVED (AEC off, no dumps), brain running this branch, idle banter on (default). To resume: recreate the drop-in (`SENTIENT_AEC=1`, `SENTIENT_AEC_DUMP=/dev/shm`), restart, `POST /mute`, `POST /idle` (off), set modest volumes.

**Still open:** barge-in latency/false triggers (mics were muted so the segmenter never ran; `barges` counts in the log are the canceller's own detector and fired 0-6 times per trial, including with a child that plays on the same toy), multiple trials per row for statistics, Sage's speaker level, and the unmeasured `PLAYING` offset.

## Nov 14 (later): Sage fixed, all rotations, offline tuning

Sage was reseated by the user (audible at 120+). Every trial ran behind a hardware guard (`aec_experiment.guard()`: /status spk_fail/mic_fail of all three toys must equal the baseline Sage 6/4, Dyno 0/0, Penny 0/0, else stop). No counter ever rose. Volumes used: talker Dyno/Penny 70, Sage 120 (160 made Sage's echo nonlinear: ERLE ~6 dB and the child suppressed); child Dyno/Penny 100, Sage 120. Muting uses `POST /mute?on=1`.

Hardware results (2 reps per rotation, whisper WER of the canceller output against the child's text): 10 of 12 trials gave WER 0.0-0.2. The weak rows: sage talks, dyno listens, penny child (WER 1.0 in 1 of 2) and dyno talks, sage listens with a loud penny child (ERLE -2 dB; the same pair gives 17 dB with the child after the clip and 12-16 dB with the child at 70, so a child much louder than the echo derails the filter: double-talk handling). ERLE varies a lot between reps of one rotation (e.g. -2.3 then 13.8).

Offline tuning (`tools/aec_corpus.py` records real trials, `tools/aec_replay.py` replays them, `tools/aec_tune.py` runs one change per iteration, keep only if ERLE +0.5 dB with WER and leakage not worse; progress in `/tmp/aec-progress.log`). Replay baseline over 12 recorded trials: ERLE 8.46 dB, WER 0.067, leak 0.00. Iterations: AEC_PARTS 12 (6.44 dB, WER 0.14), PRE 320 (8.53, 0.075), AEC_MU 0.3 (8.72, WER 0.03), AEC_MU 0.8 (-4.14). **None kept; stopped after 4 rejected in a row.** MU 0.3 is the only one worth a second look (WER better, ERLE +0.27). Not tried (need code, not a knob): comfort-noise handling, a double-talk detector that tracks the child's level, the remaining candidates in `aec_tune.py`.

End state: volumes 0, mics muted (verified from /state), idle banter on, `aec.conf` drop-in removed (AEC off), no dumps in /dev/shm, brain runs this branch merged with main. To resume: recreate the drop-in, restart, `POST /mute?on=1`, `POST /idle` (toggle), set volumes.

## Nov 14 (3): residual suppressor, warm start, onset

Corpus: 12 sequences x 2 back-to-back clips of the talker (`tools/aec_corpus.py`), kept on a Mac RAM disk only. Replay metrics (`tools/aec_replay.py`): onset ERLE (first 1.0 s of the talker's speech), A-only ERLE, A-only leak (share of the talker's words whisper still hears in the output while the child is silent), child WER.

| | onset ERLE | A-only ERLE | A-only leak | child WER |
|---|---|---|---|---|
| raw mic | 0 | 0 | 0.71 | 0.65 |
| filter only | 2.7 dB | 8.7 dB | 0.12 | 0.18 |
| + suppressor (`AEC_RES=1`, alpha 2.5; kept) | 3.8 dB | 19.6 dB | 0.08 | 0.13 |

Not kept: `AEC_WARM=1` raises warm-clip onset 4.1 -> 7.1 dB (7 -> 21 dB on Dyno clips) but two clips (dyno>penny<sage 06.1, dyno>sage<penny 07.1) stay raw for the whole clip (A-only ERLE ~0): the warm placement is never accepted or the filter stays frozen while `verify` is on. Fixing that is the next lead. Floor 0.05, `AEC_WARM_S` 0.1, `AEC_RES_DT` 0.1 and `AEC_RES_ONSET` 3 were also rejected (stop rule: 4 in a row).
End state: AEC off (no drop-in), volumes 0, mics muted, no dumps.

## Nov 14 (4): warm-start fix, stored echo-path magnitude

Replay on the 12-sequence corpus (kept on a Mac RAM disk only). Defaults now: `AEC_RES=1`, `AEC_RES_ALPHA=3.5`, `AEC_MAG=1`; `AEC_WARM=0`.

| | onset ERLE (cold / warm clip) | A-only ERLE | A-only leak | child WER |
|---|---|---|---|---|
| suppressor only (iter 2) | 3.8 dB (3.6 / 4.1) | 19.6 dB | 0.08-0.10 | 0.13 |
| + `AEC_MAG=1`, alpha 3.5 (kept) | 7.0 dB (3.8 / 10.2) | 20.9 dB | 0.10 | 0.13 |
| + `AEC_WARM=1` (fixed, NOT kept) | 8.5 dB (3.6 / 13.3) | 19.7 dB | 0.10 | 0.16 |

* Warm-start bug: a lag check that differs by 1-2 samples was ignored and a trusted (q ~ 0) filter froze, so the clip stayed raw. Fix: the filter is shifted by the whole-sample offset that leaves the least residual on what was heard (`_fine_shift`), the drift tracker and `lag0` follow, and trust drops to 0.3 like a normal placement. Dyno-clip onset 7 -> 21-23 dB. Not kept only because of one clip (dyno... sage>dyno<penny 09.1: child WER 0.2 -> 1.0, whisper flips between a full sentence and nothing at the same output level; beam-5 cross-check: WER 0.104 -> 0.121, leak 0.092 -> 0.072). `AEC_WARM=1` is safe to flip on by hand.
* Stored magnitude (`Suppressor.mag`): |H(f)|^2 per STFT bin is learnt while the filter is converged (power the filter puts out over the placed reference's power), kept per pair across clips and relocks. Before the filter is trusted (search/place, warm check) the echo spectrum is predicted as |H|^2 x |Ref|^2 at the pair's known lag and a Wiener gain is applied to the mic itself. Warm-clip onset 4.1 -> 10.2 dB, nothing else moved.
* Still open: the first clip of a pair after a brain restart (cold: no stored magnitude, no lag) stays at ~3.8 dB. The lag differs a lot between pairs (21-86 ms) so a generic |H| with a generic lag does not work; persisting each pair's lag and |H| across restarts (no audio, just numbers) is the next step. The 20 dB-class barge-in latency is unmeasured (mics muted).

## Nov 14 (5): echo paths kept across brain restarts (AEC_PERSIST, on by default)

After each clip, every pair the filter trusts (locked, q < 0.3, magnitude learnt) stores its lag D and the two smoothed per-bin
power accumulators behind |H(f)|^2 in `brain/data/aec_paths.json` (git-ignored; numbers only, no audio, nothing a voice can be
rebuilt from; ignored after AEC_PATHS_MAX_AGE_H = 168 h). A new brain restores them when the pair first appears, so the pair's
first line after a restart starts with the stored-magnitude suppressor instead of the raw mic; the wide GCC-PHAT search and
the filter still run and overwrite the stored path. Delete the file to start cold.

Offline replay, `tools/aec_replay.py /Volumes/aecram2/corpus2 --restart` (each sequence seeded with the path stored by ANOTHER
sequence of the same pair, leave one out; 12 sequences, 24 clips):

| | no stored path | after a restart with a stored path |
|---|---|---|
| onset ERLE, pair's first line | 3.76 dB | **8.29 dB** |
| onset ERLE, later lines | 10.22 dB | 10.66 dB |
| A-only ERLE | 20.88 dB | 20.88 dB |
| A-only leak | 0.096 | 0.096 |
| child WER | 0.129 | 0.129 |

Stored lags agree within ~2 ms across trials (20.4-23.4 ms) except one 86 ms lock (dyno->penny seq 00); seeding with that
one still did not hurt (9.22 -> 10.27 dB). Four of the twelve sequences stored no path (the pair never reached q < 0.3:
penny->sage both, penny->dyno 05, sage->penny 02), so their first lines are unchanged.

## Nov 14 (6): on by default

`SENTIENT_AEC` now defaults to 1 (user decision). `SENTIENT_AEC=0` in the service environment turns it off.

## Nov 29: a toy talks over the Mac "child", scored with the new ears

First test with the child's voice coming from outside the toys (the Mac's `say`, output volume 64) and with the
recogniser the brain now uses (Parakeet). One toy says a 12 s sentence at play volume (200); the Mac speaks a child's line about
4 s in; the two other toys listen. Mics were muted in the brain, so nothing cut the talker. 12 child lines over each of the
three talkers = 36 moments, 72 listener recordings, one run. Raw mic and canceller output come from the same dump
(`SENTIENT_AEC_DUMP`), so "without" is exactly what the brain gets with `SENTIENT_AEC=0`. Toys run firmware 3.10.

| 72 listener recordings | without cancellation | with cancellation |
|---|---|---|
| child's words wrong (best-matching stretch of the transcript) | 75% | 24% |
| child's line word for word | 4% | 57% |
| talking toy's words still in the transcript | 93% | 32% |
| the better of the two listeners, per moment (36): words wrong | 65% | 12% |
| the better of the two listeners: word for word | 6% | 75% |

| talker > listener (12 each) | child's words wrong, without -> with | toy's words heard, without -> with |
|---|---|---|
| dyno > sage | 95% -> 54% | 99% -> 48% |
| dyno > penny | 73% -> 26% | 94% -> 49% |
| sage > dyno | 89% -> 27% | 91% -> 17% |
| sage > penny | 67% -> 6% | 87% -> 31% |
| penny > dyno | 64% -> 19% | 94% -> 29% |
| penny > sage | 60% -> 11% | 91% -> 20% |

* Dyno as the talker is the weak case: half of its words survive at both listeners.
* The level drop over the whole clip (child included) averages 5.7 dB; the Nov 14 figure of 20 dB was for stretches with the toy
  alone, at volume 70-120. Not measured here: the toy-alone drop at volume 200, and whether the stored echo paths from before
  firmware 3.10 (different mic gain and rumble filter) slowed the first clips.
* "Stop talking." is the hardest line (2 words, lost in 3 of 6 recordings even with cancellation).
* Barge-in itself is in the next section. Not tested: a real child's voice.

<p align="center"><img src="img/aec-talkover.png" alt="Spectrograms of one moment at Dyno's microphone without and with cancellation while Sage talks and the Mac speaks a child's line" width="860"></p>

Sample of that moment: [without](audio/talkover-without-cancellation.wav), [with](audio/talkover-with-cancellation.wav) (same gain on
both; made by `tools/hearing/plot_talkover.py`). Rig and all recordings: `docs/private/hearing/talkover` (git-ignored): `run.sh`
plays, `score.py` scores on the Jetson.

## Nov 29 (2): does the toy stop when the Mac cuts in?

Live, mics on, all toys at volume 200. A toy is told to say the same 12 s sentence (`/say`); the Mac speaks a child's line a few
seconds in; the brain's log says whether a listener cut the talker, what the ears heard and whether the toys answered. 12 lines,
talkers in rotation, plus controls where nobody speaks. One run per row. Rig: `docs/private/hearing/cutin` (`barge.sh`, `bscore.py`).

| | cancellation on | cancellation off (`SENTIENT_AEC=0`) |
|---|---|---|
| toy stopped | 14 of 21 | 0 of 21 |
| child's line heard word for word | 10 of 21 | 0 of 21 |
| child's line lost entirely (toy talked to the end) | 7 of 21 | 21 of 21 |
| toy stopped with nobody speaking | 0 of 3 | 0 of 3 |

* By talker, cancellation on: Dyno stopped 7 of 7, Sage 4 of 7, Penny 3 of 7. A second, shorter run with the Mac speaking 3 s
  later gave Dyno 3 of 3, Sage 0 of 3, Penny 0 of 3; a third (6 trials) Dyno 2 of 2, Sage 1 of 2, Penny 1 of 2. All together
  Dyno 12 of 12, Sage 5 of 12, Penny 4 of 12. Explained and partly fixed in the next section.
* Speed: the log puts the cut a median 2.2 s after the Mac was told to speak, but `say` itself needs about 2 s before sound
  comes out. Timed against the child's first sound in the listeners' own recordings (3 trials where it could be read), the cut
  came 0.05-0.1 s after the level rose, so roughly 0.1-0.3 s after the child's first sound. Two cuts came about a second later
  (3.2 and 3.6 s after the command) and lost the first words ("Dad is calling.").
* With cancellation off the old loudness detector never fired: the loudest moment in a listener's mic was 1.3 to 3.1 times
  the talker's level (median 2.4); it needs 3.0 times, held for 160 ms.
* When the toy is not cut the child's line is not heard at all: the mics are closed to the ears while a toy talks.
* When it is cut, the first word is sometimes clipped ("fell down. I worked on it all morning.", "Add pizza for lunch today.").

## Nov 29 (3): why Sage and Penny were rarely stopped

Found by replaying the raw dumps of the talk-over test (72 recordings, reference included) through the canceller on the Mac,
one canceller per talker and listener in time order, with the decision's inputs logged per frame
(`docs/private/hearing/cutin/why.py`). The replay gave the same ranking as the live runs (Dyno cut 12 of 12, Sage 8, Penny 6).
Three causes:

1. **A listener could freeze for good (bug, fixed).** After half a second of loud leftover that was not counted as speech the
   canceller stops trusting its filter and should learn again. If a cut-in was half counted at that moment the count was never
   cleared, and a non-zero count stops all learning, so the pair stayed untrusted, and deaf to cut-ins for that talker, until
   the brain restarted. In the replay one pair fell into it on its 8th clip and missed the next four. Both places now clear
   the count (`_block`, `_run_pair` in `brain/aec.py`).
2. **The speaker clips, and the canceller was given the unclipped clip (fixed).** The speaker's gain grows with the square of
   the volume and passes full scale at volume 100; above that the peaks are cut flat, at 32768 x (100 / volume)^2: 14,600 at
   150, 8,200 at 200, 5,000 at 255. Clipping the sent clip at that level before comparing it with the mics was the best fit
   on every toy at every volume tried, and at 100 clipping changed nothing. The canceller now gets the clip the way the
   speaker plays it (`speaker_ref`, `AEC_SPK_FULL_VOL`). Sage's voice is the peakiest, so it lost most: its filter was
   untrusted 53% (at Dyno's mic) and 89% (at Penny's mic) of the time the child was speaking, and an untrusted filter may not cut.

   Best a fixed linear filter can do, from the coherence of the sent clip and the mic, toy talking alone (dB removed, median):

   | volume | Dyno as sent | clipped | Sage as sent | clipped | Penny as sent | clipped |
   |---|---|---|---|---|---|---|
   | 100 | 20.5 | 20.5 | 15.0 | 15.0 | 18.0 | 18.0 |
   | 150 | 13.6 | 18.2 | 11.3 | 12.9 | 15.5 | 16.3 |
   | 200 | 5.4 | 10.8 | 4.7 | 9.5 | 8.4 | 12.1 |
   | 255 | 2.7 | 7.2 | 1.9 | 6.3 | 5.1 | 10.4 |

   Even with the fix a toy at 100 is cancelled about 10 dB better than at 200.
3. **The Mac's voice is too quiet at two of the three mics (not changed).** A cut-in needs the leftover to be over 250 counts
   for 120 ms. With the toy's voice removed, the Mac's line arrived at about 440 counts at Penny's mic, 230 at Dyno's and
   160 at Sage's (75th percentile of the frames). So Penny's mic cuts whoever talks, Dyno's sometimes, Sage's never (0 cut-ins
   in every live run). When Penny talks only the two quiet mics are listening. This is partly the layout: the Mac sat nearest Penny.

Live again with 1 and 2 fixed, same rig, one run each:

| | before | after |
|---|---|---|
| toy stopped | 14 of 21 | 18 of 21 |
| Dyno talking | 7 of 7 | 7 of 7 |
| Sage talking | 4 of 7 | 7 of 7 |
| Penny talking | 3 of 7 | 4 of 7 |
| child's line heard word for word | 10 of 21 | 13 of 21 |
| toy stopped with nobody speaking | 0 of 3 | 0 of 3 |

Replay of the 72 dumps with both fixes: Dyno 12 of 12, Sage 12 of 12, Penny 8 of 12, and no cut before the child spoke at the
four listening pairs that had one before (two clips at Penny > Dyno still had one).

* The 250 floor, tried live at 150 (`SENTIENT_AEC_MIN_RMS=150`, same day, same layout, one run per cell; rig `ctl.sh`, 30 toy
  lines of 12 s with nobody speaking, and the cut-in rig again):

  | | floor 250 | floor 150 |
  |---|---|---|
  | toy stopped with nobody speaking, 30 toy lines | 0 | 0 |
  | toy stopped before the child spoke, cut-in rig (21 lines + 3 controls) | 0 | 1 |
  | toy stopped when the child spoke | 18 of 21 | 19 of 21 |
  | Dyno / Sage / Penny talking | 7 / 7 / 4 of 7 | 6 / 7 / 6 of 7 |
  | child's line heard word for word | 13 of 21 | 9 of 21 |
  | child's words wrong | 23% | 25% |
  | child's line lost entirely | 3 | 1 |

  Penny is stopped more often, but none of her seven lines was heard word for word: the cut comes from a quiet mic and the
  first words are missing ("Secret from my mom?", "Two kids came to my party."). One false stop in 54 toy lines (Dyno, a
  second into his line), against none in 54 at 250. The default stays 250.
* Not tested: volumes other than 200 live; the clipping level between 100 and 150.

## Nov 29 (4): volume 100, and the first words after a cut-in

**Volume 100** (same rig, one run): the toy was stopped 18 of 21 times, the same as at 200 (Dyno 7 of 7, Sage 7 of 7,
Penny 4 of 7), 11 lines heard word for word, no false stop in 3 controls. A quieter toy does not rescue Penny: what
limits her is still the Mac's level at the two mics that listen while she talks.

**First words.** After a cut-in the child's line often arrived without its opening ("Secret from my mom?", "Dad is
calling."). Three causes, found with a replay of the 72 talk-over dumps through the canceller and Parakeet on the Mac
(`tools/hearing/cutin_replay.py`, dumps in `docs/private/hearing/talkover/dumps`) and from the live logs:

1. **A late cut starts inside the sentence (fixed).** The ears got a fixed 0.7 s before the loud run that triggered the
   cut. From a quiet mic the cut can come more than a second after the child began. The hand-over now starts at the
   child's first sound: back over the blocks that were louder than the toy's leftover, across pauses of up to half a
   second (`_from_onset`). In the replay, of the cuts that came late, four lines were recovered whole ("Can you keep a
   secret from my mom?" twice, "Penny, how do you spell cat?", "I'm nervous about tomorrow.") and one got worse (toy words
   pulled in ahead of "Dad is calling."). A fixed 1.1 s or 1.5 s pre-roll recovered fewer and let more toy words in.
   Live, "Can you keep a secret from my mom?" over Penny came through whole; in the two runs before it was "Secret from my mom?".
2. **The brain answered another mic's copy (partly fixed).** The mic that makes the cut has the whole line,
   but the brain picks the loudest copy of an utterance, and the loudest was often a mic that only opened when the toy
   stopped: another listener's, or the talking toy's own. "Be quiet, Dad is calling." was answered as "It, Dad is
   calling." from Dyno's mic while Penny's had all of it. Now the other listening toys hand over their own leftover audio
   from the same moment (`cut_in_others`) and their mics go live at once (only toys whose filter for this talker is
   trusted; the others stay closed until the talker has stopped), and a copy more than 0.4 s shorter than the
   longest is not picked (`vad.arbitrate`, `ARBITRATE_SHORT_S`). Both ran live (below).
3. **A pause splits the line (not changed).** "Be quiet, [pause] Dad is calling." can reach the brain as "Be quiet."
   and then the whole line again, and both are answered.

Live, one run each, volume 200, floor 250. Run-to-run spread on this rig is about one or two trials, so the
columns are level; the gain shows in single lines, not in the totals:

| | before | first sound | + other mics | + mic choice | + wait for the cutting mic |
|---|---|---|---|---|---|
| toy stopped | 18 of 21 | 17 of 21 | 17 of 21 | 18 of 21 | 16 of 21 |
| child's line heard word for word | 13 of 21 | 12 of 21 | 11 of 21 | 13 of 21 | 14 of 21 |
| ... of the lines where the toy was stopped | 13 of 18 | 12 of 17 | 11 of 17 | 13 of 18 | 14 of 16 |
| child's words wrong | 23% | 31% | 28% | 24% | 27% |
| toy stopped with nobody speaking | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 |

Replay of the 72 dumps (36 trials, the first mic to cut is the one heard; the toy talks on under the child there, so it
is harsher than live): word for word 22 with the fixed 0.7 s, 25 with the first-sound start; child's words wrong 22% and 17%.

* The mic choice (2), run live once (last column): back to the totals from before the change, not above them. Of the
  five lines heard with words wrong, two were still answered from the talking toy's own mic, which only opened when the
  toy stopped ("You spell cat." for "Penny, how do you spell cat?", "Pizza for lunch today" from Sage's mic at level 150);
  the mic that made the cut produced no copy in time to be compared. The other three were answered from the mic that cut.
* Wait for the cutting mic (last column, one run). After a cut-in the brain waits up to 0.6 s (`ARBITRATE_CUT_S`), not
  0.12 s, for the copy from the mic that made the cut, and the talking toy's own copy is picked only when there is no
  other (`vad.arbitrate(cut=)`, set in `director.barge_in`). Of the 16 lines where the toy was stopped, 14 were heard
  word for word; the two others were "How do you spell cat?" (no "Penny,") and one line with the line before it joined
  on. The brain now logs every mic's copy after a cut-in: the cutting mic's was there in 14 of 16, usually within
  0.1 s, and twice never came inside the 0.6 s. The toy was stopped less often in this run (Sage 6 of 7, Penny 3 of 7):
  the change does not touch when a toy is stopped, so that is the rig's spread, and it is why words wrong did not fall.
* In that run the toys answered 11 lines instead of 14 or 15. That is story mode, not the canceller: "Wait, I want to
  tell you something." switches it on, the toys then only add sounds until 60 s pass with nothing heard, and with more
  lines heard in a row it stayed on for five trials.
* Still open: Penny talking is stopped 3 or 4 times of 7.


## Nov 30: the speakers clip at volume 200, and that is what limits cut-ins

The toys play at volume 200, where the speaker's gain is 4x and every speech peak over a quarter of full scale is cut flat
(distortion about 9 dB under the voice, offline). The canceller removed only 3-6 dB of a talking toy from the other mics.
`SENTIENT_SPK_LIMIT=200` (`dsp.peak_limit`) limits speech smoothly to that point in the brain instead, so the speaker never
clips and the canceller is handed exactly what plays. On by default since Dec 1.

| Live, Mac as the child (rig `docs/private/hearing/cutin`) | Vol 200, floor 250 (today) | Vol 200, floor 150 | Vol 100, floor 150 | Vol 200 + limiter, floor 150 |
|---|---|---|---|---|
| Loudness at the Mac mic vs today | 0 | 0 | -8 to -11 dB | -1 to -3 dB |
| Echo removed (ERLE, mean per pair) | 3.1-6.3 dB | | 2.5-9.9 dB | 7.8-13.5 dB |
| False cut-ins, 45 toy lines, nobody speaking | 1 | 4 | 0 | 0 |
| Toy stopped by the child | 18/21 | 20/21 | 20/21 | 17/17 (run paused at trial 18) |
| Child's words wrong after the cut | 23% | 15% | 12% | 13% |
| Penny stopped | 5/7 | 7/7 | 6/7 | 5/5 |

Tried and dropped: floor 150 at today's clipped volume (4 false cut-ins in 45 lines). Next: finish the limiter cut-in run,
then make limiter + floor 150 the default and rerun the 38-line set.

Full runs with the limiter (Nov 30 evening), all at volume 200: limiter + floor 250: stopped 19/21, word for word 14/21, words
wrong 21%, 1 false cut-in in 81 toy lines (no limiter: 18/21, 14/21, 23%, 1 in 76). Limiter + floor 150: 17/21, 19% wrong,
1 false stop in the 21 trials. The limiter is kept for the cleaner sound and the doubled echo removal; the floor stays 250.
False cut-ins only show with idle chatter on (the toys' own back-to-back lines), all on a pair right after another line
ended; two canceller guards for that (keep the filter history across back-to-back lines; no cut-in while two talkers'
echoes overlap) changed nothing (3 in 69 at floor 150) and were not kept.


## Dec 1: what the false cut-ins were, two guards, a clip bug; floor 150 is the default

A replay that runs as the hub does (`tools/hearing/false_cuts.py`: one canceller per mic, every talker's clips on one
timeline) now matches the live canceller: it reproduces the live false cut-ins at the same clip and moment. Both false
cut-ins of a quiet run were the toy's own echo: the leftover was louder than the mic itself (a filter just placed, adding
echo; a speaker that fell silent mid-line while its words were still subtracted).

* **A bug:** pairs keyed each clip's placement by `id(clip)`. Python reuses a freed clip's id for a new clip, which then took
  the old clip's placement and had its echo subtracted in the wrong place. Replays gave 3, 5 or 6 false stops on the same
  data; with `Clip.key` (a serial) they are repeatable, and the talk-over replay's false stops fell from 3-6 to 1.
* **Mic cap** (`AEC_CUT_MIC_CAP=1`): a cut-in weighs the smaller of the leftover and the mic. A child only adds sound.
* **Echo share** (`AEC_CUT_COH=0.25`, `aec.echo_share`): when a cut-in would fire, the share of the leftover that is
  coherent with the toy's own words. Real cut-ins (61 in the talk-over replay): 0.17 at most; the false ones 0.30-0.36.
* A settle time after a clip starts was tried and dropped (it only moved the false cut-in later).

| Live, volume 200 + limiter, Mac as the child | Floor 250 (yesterday) | Floor 150 (yesterday) | Floor 150 + guards + clip fix |
|---|---|---|---|
| False cut-ins, nobody speaking | 1 in 81 toy lines | 3 in 69 | 1 in 67 |
| Toy stopped by the child | 19/21 | 17/21 | 20/21 |
| Child's words wrong after the cut | 21% | 19% | 13% |
| Word for word | 14/21 | | 14/21 |
| Cut before the child spoke / controls cut | | 1 false stop | 0 / 0 of 3 |

Floor 150 is the default from today. The one false cut-in left (penny over dyno, 0.8 s into penny's line, echo share 0.12)
came right as sage's 12 s line ended: most likely sage's echo tail, which no pair subtracts while penny's pair is the
active one. That is the next experiment (all live talkers' echo removed at once).

## Dec 5: duck, then confirm (`SENTIENT_DUCK_CONFIRM=1`, off by default, firmware change not made, nothing tried live)
From an Amazon barge-in patent: a suspected cut-in lowers the talking toy instead of stopping it; it is stopped only if the child
keeps talking, and the level comes back if not.

**How the level can be changed mid-line.** Every line is played on the Atom: `/play` uploads the whole line into RAM, then
`M5.Speaker.playRaw`; stored clips (`/playclip`) go the same way. Nothing is streamed, so the brain cannot scale samples in flight.
`POST /volume` saves to NVS (flash wear), so it is not used. Firmware 3.11 has no other gain path (the only non-persistent
`setVolume` is the IMU snore, fixed 55%). The smallest firmware change (`toy-client.ino`, not flashed):

```
// service_udp(): next to "STOP"
} else if (strncmp(buf, "DUCK ", 5) == 0) {                 // DUCK <percent of the volume setting>, not saved
  int p = atoi(buf + 5); if (p < 1 || p > 100) p = 50;
  if (playing) M5.Speaker.setVolume((uint8_t)(spk_volume * p / 100));
} else if (strncmp(buf, "UNDUCK", 6) == 0) {
  M5.Speaker.setVolume(spk_volume);
}
// do_playback(), after the wait loop: always M5.Speaker.setVolume(spk_volume);   (today only when imu_soft)
// HELLO: add " duck=1" so the brain knows the toy can do it
```

**Brain side** (`brain/atoms.py`, done): the detectors (AEC residual run, or the loudness fallback) now only raise a suspicion. With
the flag on and the talker's HELLO carrying `duck=1`, `_cut_in` sends `DUCK 50` (-12 dB; amplitude follows volume squared, see
`speaker_ref`), and `_suspect_frame` counts the same mic's frames: `DUCK_CONFIRM_MS` (100) of speech at half the suspicion level
confirms and `_barge` runs as before with every frame since the start handed on; `DUCK_MISS_MS` (100) without speech, or
`DUCK_WINDOW_MS` (300), drops it and sends `UNDUCK`. Every line's end also sends `UNDUCK`. Without the flag, or on a toy without
`duck=1`, a cut-in stops the toy at once as before. The echo reference follows the speaker (`AecManager.ducked/unducked`): without
that the subtraction leaves a loud negative copy of the toy that looks like a child.

Costs and open points: the stop comes `DUCK_CONFIRM_MS` later than today (the toy is 12 dB down meanwhile); after a dropped
suspicion the loudness detector re-learns (about 0.5 s blind); whether `setVolume` takes effect inside a running `playRaw` within
a DMA buffer, the real step size of -12 dB, and `DUCK_LATENCY_S` are unmeasured. Tests: `tools/test_duck.py`.

## Dec 5: duck, then confirm, live (firmware 3.12 on all three toys)
Talk-over test (`docs/private/hearing/cutin/barge.sh`, 21 lines, volume 200, floor 150) against the Dec 1 run with the same rig:

| | Dec 1, stop at once | Duck, miss 100 ms / window 300 ms | Duck, miss 250 ms / window 450 ms |
|---|---|---|---|
| Toy stopped | 20/21 | 17/21 | 19/21 |
| Heard word for word | 14/21 | 13/21 | 15/21 |
| Words wrong | 13% | 24% | 17% |
| Median time to stop (from the Mac's command) | 1.98 s | 2.02 s | 2.06 s |
| False cut-ins, nobody talking | 1 in 67 lines | 0 in 69 | not run |

The ducking itself works (the toy drops 12 dB inside the window), but at 100 ms the check gave up on real interruptions of Sage and
Penny. At 250/450 ms it is level with stopping at once, not better. **Stays off** (`SENTIENT_DUCK_CONFIRM=0`); the 250/450 settings
are the defaults for any later try. Worth another look only if false cut-ins come back with real children.
