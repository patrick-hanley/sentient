<p align="center">
  <img src="docs/img/banner.png" alt="Sentient Toys: three plush toys that listen, see and talk with a child. Everything runs in the house. Pictured: Penny the penguin, Sage and Dyno the dinosaur, each with a small camera module." width="100%">
</p>

# Sentient Toys

The things in a child's room come alive and keep them company, like the clock, the teapot and the candlestick in
*Beauty and the Beast*. These ones run on a small computer in the house and never phone home.

**Dyno** is a curious green dinosaur, **Sage** is the reader, and **Penny** is a silly penguin who gives careful, accurate
answers. They listen hands-free, look only when asked, and talk with a child and with each other.

| | |
|---|---|
| **Private** | No cloud anywhere in the loop. Audio is never stored; cameras are off unless the child asks. |
| **Fast** | Under 3 s from the end of a child's sentence to the toy's first word, on a Jetson Orin Nano. |
| **Careful** | A tuned model and checks in code keep the toys from saying "I love you", promising forever or keeping secrets from a parent. Every round is scored. |
| **Open** | Firmware, brain, 1,970 training scenes and every experiment are in this repo. |

Built at the [Google Gemma Hardware Hackathon](https://www.agihouse.org/events/the-google-gemma-hardware-hackathon), AGI House,
Oct 24 2026, and worked on since. [What was built](docs/history.md) · [Every experiment](EXPERIMENTS.md) · [What comes next](docs/next-steps.md)

## How it works

```mermaid
flowchart LR
  mic(["Toy microphones<br/>16 kHz"])
  cam(["Toy camera<br/>only when asked"])
  subgraph brain["Brain in the house: Jetson Orin Nano Super"]
    direction LR
    vad["Who spoke, to which toy<br/>echo cancellation, barge-in"]
    ears["Ears: Parakeet on the CPU<br/>writes the child's words down"]
    gemma["Gemma 4 E2B on the GPU<br/>answers from the words"]
    guards["Checks in code<br/>stop, facts, own voice, warmth"]
    voice["Voices and recorded sounds<br/>one voice per toy"]
    vad --> ears --> gemma --> guards --> voice
  end
  spk(["Toy speakers"])
  mic --> vad
  cam -.-> gemma
  voice --> spk
```
Three toys, one firmware (AtomS3R-CAM + Voice Base, 3.10). Audio goes to the brain over UDP and comes back over HTTP.

## Story mode

A child reads a story aloud and the toys become the sound effects. "I'm going to read you a story" turns it on: no toy talks
over the reading, and after each sentence one recorded sound plays, about 0.7 s behind the reader. "The end" turns it off and
one toy says one kind thing about the story.

<p align="center"><img src="docs/img/story-mode.png" alt="Six sentences of Billy Goats Gruff as a child reads them, each followed by the sound the toys play: goat bleats, troll roars, hooves, creak, splash" width="860"></p>

It works because a small, fast speech recogniser listens beside Gemma and hands over the words at each pause; the sound is chosen
in code from those words. Six stories have a word table. Read aloud to the real toys, 46 of 49 expected sounds played.
[How story mode works](docs/story-mode.md)

## A child can interrupt

A toy cannot hear while its own speaker plays, but the other two can. The brain knows exactly what it sent to the talking toy,
so it subtracts that sound from what the other toys' microphones pick up. What is left is the child, and the toys stop
mid-sentence when the child cuts in.

<p align="center"><img src="docs/img/aec-simulation.png" alt="Two waveforms from the simulation: the listening toy's microphone hears the talking toy and then the child; after the brain subtracts the toy's own sound only the child remains, and the toys are told to stop 170 ms after the child's first sound" width="860"></p>

On the real toys this removes most of the talking toy from the other microphones (71% of its words still audible before, 10%
after) and lets the child be understood (65% of words wrong before, 13% after). [Echo cancellation and barge-in](docs/aec.md)

A sample, recorded on the toys: Sage talks, the Mac speaks a child's line over it, and Dyno listens. The first file is Dyno's
microphone as it is; the second is the same moment after the brain's cancellation. Both voices are synthetic.
[Without cancellation (wav)](docs/audio/talkover-without-cancellation.wav) ·
[with cancellation (wav)](docs/audio/talkover-with-cancellation.wav)

<p align="center"><img src="docs/img/aec-talkover.png" alt="Two spectrograms of the same 12 seconds at Dyno's microphone. Without cancellation Sage's voice fills the picture and the recogniser writes down Sage's sentence; with cancellation Sage's voice is mostly gone and the recogniser writes the child's line, My tower fell down. I worked on it all morning." width="860"></p>

This sample is one of the cleaner ones. Over 36 such moments (12 lines over each toy, toys at full play volume) the better of the
two listening toys got the child's line word for word 6% of the time without cancellation and 75% with it.

## A parent tells the toys about their child

The Parent Board is a small website on the brain. Anyone at home can read it and send a cue; a family PIN is asked to add,
change or delete anything. A parent types a few sentences ("Spelling test Friday,
she loves space, soccer is Tuesdays at four, peanut allergy, nothing scary before bed") or photographs a homework sheet. The
brain sorts it into notes the parent can check and delete, and the toys then know what the child likes, what is coming up at
school, and what to stay away from.

<p align="center"><img src="docs/img/parent-board-notes.png" alt="The Parent Board: a parent writes a few sentences about a child, and the toys keep them as notes grouped by interests, school, schedule, care, people and boundaries, each with Still true and Delete" width="860"></p>

- **One tap cues:** dinner, bedtime, bath, homework, leaving. The toys say it in their own words at once.
- **Per child:** each child has their own notes; the toys use them only while that child is marked as playing.
- **Private by design:** notes are encrypted on the brain and never uploaded. Schedule notes expire, and a weekly check-in asks
  what is still true. One button deletes everything.

[Parent Board](docs/parent-board.md)

## The dashboard

One page on the home network shows the three toys, what they heard and said, and the switches a grown-up needs: speakers,
microphones, idle chatter and the cameras.

<p align="center"><img src="docs/img/dashboard.png" alt="The dashboard: Dyno, Sage and Penny online with cameras off, volume sliders, firmware and voice for each toy, and switches for speakers, microphones, idle chatter and cameras" width="860"></p>

## What the toys do now
- **The child leads.** A toy answers the child before anything else, one toy per answer, and "stop" (or "be quiet", "don't talk to
  me") silences all three. [review loop](docs/review-loop.md)
- **Cameras only on request.** "What do you see?" and "can we play I spy?" start a look; otherwise no picture is taken.
  [vision](docs/vision.md)
- **Who is talking.** Faces and voices of people a parent enrolled, stored as numbers only inside the encrypted Parent Board.
  [Parent Board](docs/parent-board.md)
- **Ears before the model.** A local recogniser writes the child's words down and Gemma answers from the text: 35 of 38 spoken
  lines heard word for word (23 when Gemma heard the audio itself) and the first word 1.9 s after the child stops (4.2 s).
  [Hearing and reply lag](docs/hearing.md)
- **Checks in code, not in the prompt.** Wrong facts, a toy's own words picked up by another toy's mic and cold "I am a toy, so
  I cannot..." openers are caught before they are spoken (`brain/factcheck.py`, `_own_voice` in `brain/director.py`, `brain/warm.py`).
- **Motion sounds and quiet mode.** Toys snore, yell when tossed, and go quiet after a few minutes alone. [IMU sounds](docs/imu-sounds.md)
- **A fine-tuned Gemma, in trial.** Nine LoRA rounds on synthetic scenes; round 9 is the best by the rule scores and is not the
  default model yet. [fine-tune](tools/finetune/README.md) · [plan and results](gemma-kids-social-model-plan.md)

<p align="center"><img src="docs/img/finetune-round9.png" alt="Dot plot: round 9 scores higher than round 8 on all seven test sets under the Nov 27 checker, from 86.9% on the live-failure scenes to 94.5% on the cameras set" width="820"></p>

## Docs
| Topic | Where |
|---|---|
| What was built, in order | [docs/history.md](docs/history.md) |
| What to do next | [docs/next-steps.md](docs/next-steps.md) |
| Every experiment and where its results are | [EXPERIMENTS.md](EXPERIMENTS.md) |
| Jetson setup and services | [docs/jetson.md](docs/jetson.md) · [benchmarks](docs/benchmarks.md) |
| Latency: streaming replies, turn log, tools | [LATENCY.md](LATENCY.md) |
| Echo cancellation and barge-in | [docs/aec.md](docs/aec.md) |
| Cameras, vision model choice, I spy | [docs/vision.md](docs/vision.md) |
| Story mode | [docs/story-mode.md](docs/story-mode.md) |
| Toy-to-toy chat settings and their grades | [docs/gemma-conversation-settings.md](docs/gemma-conversation-settings.md) · [docs/grades/](docs/grades/README.md) |
| Reviewing conversation logs, reply rubric | [docs/review-loop.md](docs/review-loop.md) · [docs/reply-rubric.md](docs/reply-rubric.md) |
| Conversation metrics and coaching | [docs/metrics.md](docs/metrics.md) |
| California academics repository | [docs/curriculum.md](docs/curriculum.md) |
| Parent Board, motion sounds | [docs/parent-board.md](docs/parent-board.md) · [docs/imu-sounds.md](docs/imu-sounds.md) |
| Fine-tuning Gemma for the toys | [tools/finetune/README.md](tools/finetune/README.md) · [plan](gemma-kids-social-model-plan.md) |

## Layout
<details>
<summary>What is in each folder</summary>

| Path | What |
|---|---|
| `firmware/toy-client/` | Arduino sketch for all three Atoms (M5AtomS3R, OPI PSRAM, USB CDC on boot). Copy `secrets.example.h` → `secrets.h`. Update over the air with `tools/ota.py`. |
| `brain/` | `python -m brain.main`: VAD, echo cancellation, perception, director, LLM backends, voices, sounds, dashboard on `:8080`, Parent Board on `:8090`. |
| `tools/` | Test suites (`test_*.py`), benchmarks, latency and echo tools, the toy-chat grader, OTA, setup scripts. |
| `tools/finetune/` | Scene checker, training mixes, LoRA training, merge, scoring; the synthetic scenes are in `data/`. |
| `docs/` | The documents in the table above; `docs/design/` has original design notes, `docs/grades/` the grade ledger (numbers only). |
| `tools/fetch_offline.sh`, `tools/setup_brain.sh` | Download models, voices and aarch64 wheels into `offline/` (not committed); install on the Jetson. |
| `tools/atom_probe.py`, `tools/make_aruco_sheet.py` | Mac-side Atom test; printable toy tags (id 1 Dyno, 2 Sage, 3 Penny). |
| `today-plan-2026-10-24.md`, `atom-agent-latency-plan.md` | Hackathon-day plan; the original latency test plan (done, see `LATENCY.md`). |
| `dyno-sage-penny-deck.pptx` | The 10-slide pitch deck (with speaker notes). Rebuild: `cd deck && npm install && NODE_PATH=$PWD/node_modules PPTX_SKILL=<pptx skill dir> node build_deck.js`. |

</details>

## Run
```bash
bash tools/fetch_offline.sh                 # once, on a fast network
python -m brain.main --selftest             # voices, vision, LLM
python -m brain.main                        # add --cpu on a Pi 5; --backend llamacpp on an Intel Mac
for t in tools/test_*.py; do python $t; done   # 18 test suites, no hardware needed
```
On the Jetson the brain is the `sentient-brain` service; see [docs/jetson.md](docs/jetson.md).

## Hardware notes
<details>
<summary>Six things learned the hard way</summary>

- GC0308 camera has **no JPEG encoder** → capture RGB565, encode in `/capture`.
- esp32-camera takes I2C port 1 with its own pins, which is the ES8311 codec's bus → open port 0 on the
  camera pins (`Wire`) and pass `pin_sccb_sda = -1, sccb_i2c_port = 0`.
- The Echo/Voice Base ES8311 puts ADC data in the I2S slot M5Unified's mono mode doesn't read → set
  `Mic.config().stereo = true` (record() still returns mono).
- `cfg.external_speaker.atomic_echo = true` or the base's mic/speaker stay off.
- `WiFi.macAddress()` is junk before Wi-Fi starts → use `esp_read_mac()`.
- Gemma 4 thinks by default (+8 s/turn) → `ThinkingConfig(enable_thinking=False)`.

</details>

## Privacy
No audio is stored (utterances live in RAM/`/dev/shm` and are deleted after Gemma reads them).
Face, voice and pet embeddings stay on the brain in `brain/data/` (git-ignored), the people's ones encrypted inside the Parent
Board; wipe with `python -m brain.enroll --wipe`. Names and vectors are never logged. Cameras are off unless the child asks.
The fine-tune uses invented scenes only: a real child's words are never uploaded or trained on.
