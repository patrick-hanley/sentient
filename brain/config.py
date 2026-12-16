"""All tunables in one place. Edit freely at the venue."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OFFLINE = Path(os.environ.get("SENTIENT_OFFLINE", ROOT / "offline"))
DATA = Path(__file__).resolve().parent / "data"
DATA.mkdir(exist_ok=True)

TOY_TALK = int(os.environ.get("SENTIENT_TOY_TALK", "0"))   # idle-banter conversation advice level (brain/toytalk.py); 0 = off
SCENE_TOPIC = int(os.environ.get("SENTIENT_SCENE_TOPIC", "1"))   # ON (graded keep, docs/grades/ledger.md s1b/s2d); 1 = a toy-to-toy chat keeps one [TOPIC] instead of fresh [GRADE TOPICS] each turn (docs/gemma-conversation-settings.md #1)
JUST_SAID = int(os.environ.get("SENTIENT_JUST_SAID", "0"))       # 1 = a continuing toy chat quotes the last two lines and asks the first line to build on them (#3; needs SCENE_TOPIC)
BEATS = int(os.environ.get("SENTIENT_BEATS", "1"))               # ON (graded keep s2d); 1 = each line of a continuing toy chat gets a job: ask -> answer -> playful reaction (#2; needs SCENE_TOPIC)
MODEL_LITERT = Path(os.environ.get("SENTIENT_MODEL", Path.home() / ".litert-lm/models/gemma4-e2b/model.litertlm"))
MODEL_GGUF = Path(os.environ.get("SENTIENT_GGUF") or OFFLINE / "gguf/gemma-4-E2B-it-Q4_0.gguf")   # a merged fine-tune: SENTIENT_GGUF=/data/ft/toys-...gguf
MMPROJ_GGUF = OFFLINE / "gguf/mmproj-gemma-4-E2B-it-Q8_0.gguf"
WHISPER_MODEL = OFFLINE / "whisper/ggml-base.en.bin"
LLAMA_URL = os.environ.get("SENTIENT_LLAMA_URL", "http://127.0.0.1:8081").rstrip("/")
LLAMA_MMPROJ = os.environ.get("SENTIENT_LLAMA_MMPROJ", "0") == "1"   # 1 = load the audio/image encoder (557 MB) into llama-server; off since Dec 1: the Parakeet ears give text
LLAMA_AUDIO = os.environ.get("SENTIENT_LLAMA_AUDIO", "0") == "1"   # llama.cpp hears the child directly (mmproj audio encoder), no Whisper; GPU when the brain runs on one
LLAMA_PREFILL = os.environ.get("SENTIENT_LLAMA_PREFILL", "0") == "1"   # see LlamaCppBackend.prefill_heard
LLAMA_READ_AHEAD = os.environ.get("SENTIENT_LLAMA_READ_AHEAD", "1") == "1"   # see LlamaCppBackend.read_ahead
LLAMA_AHEAD_TIMEOUT_S = float(os.environ.get("SENTIENT_LLAMA_AHEAD_TIMEOUT_S", "6"))
LLAMA_SPEC = os.environ.get("SENTIENT_LLAMA_SPEC", "ngram-cache")   # llama-server --spec-type on the GPU: guesses words from replies already written; Dec 10 first piece ~350 -> ~300 ms, p90 ~510 -> ~390 (docs/jetson.md). "" = off
LLAMA_LORA = os.environ.get("SENTIENT_LLAMA_LORA", "")             # a GGUF LoRA adapter (tools/finetune): the fine-tune path, see gemma-kids-social-model-plan.md
LLAMA_SERVER = os.environ.get("SENTIENT_LLAMA_SERVER", "")         # llama-server binary when it is not on PATH (Jetson: /data/build/llama.cpp/build/bin/llama-server)
GENIEX_URL = os.environ.get("SENTIENT_GENIEX_URL", "http://127.0.0.1:18181").rstrip("/")
GENIEX_MODEL = os.environ.get("SENTIENT_GENIEX_MODEL", "google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0")

# Kokoro-82M (kokoro-onnx). Toys with a "kokoro" voice use it when these files and the package exist;
# otherwise they fall back to their Piper voice. On the Pi 5 CPU it runs ~0.8x real time (Piper ~10x).
KOKORO_DIR = Path(os.environ.get("SENTIENT_KOKORO_DIR", OFFLINE / "kokoro"))
USE_KOKORO = os.environ.get("SENTIENT_KOKORO", "1") != "0"
# int8 + ORT_ENABLE_ALL measured fastest on the Pi 5 (x1.1 real time vs x0.84 for fp32; q4/uint8 no better)
KOKORO_MODEL = os.environ.get("SENTIENT_KOKORO_MODEL", "kokoro-v1.0.int8.onnx")
SFX_DIR = Path(os.environ.get("SENTIENT_SFX_DIR", OFFLINE / "sfx"))   # tools/fetch_sfx.py (CC0, Freesound)
YUNET = OFFLINE / "vision/face_detection_yunet_2023mar.onnx"
SFACE = OFFLINE / "vision/face_recognition_sface_2021dec.onnx"
OBJ_DET = OFFLINE / "vision/efficientdet_lite0.tflite"
EMBEDDER = OFFLINE / "vision/mobilenet_v3_small.tflite"
ENROLL_DB = DATA / "enroll.npz"

# ---- network ----
BRAIN_PORT = 5005      # Atoms -> brain (HELLO, mic, BTN)
ATOM_PORT = 5006       # brain -> Atoms (ACK)
DASH_PORT = 8080
PARENT_PORT = int(os.environ.get("SENTIENT_PARENT_PORT", "8090"))   # Parent Board (PIN, encrypted profiles); 0 = off
PARENT_AUTOSTART = os.environ.get("SENTIENT_PARENT_AUTOSTART", "1") == "1"   # the notes are in use as soon as the brain starts (the key is kept
                             # on the brain's disk); the PIN is asked only to add, change or delete. 0 = locked until the PIN is entered
SAMPLE_RATE = 16000
# Speech sent to the Atoms: "ulaw" = 8-bit G.711 (half the bytes of "pcm"). PLAY_RATE 8000 halves it again
# (telephone quality; fine on the tiny speaker if the network is very slow).
PLAY_CODEC = "ulaw"
PLAY_LEAD_MS = int(os.environ.get("SENTIENT_PLAY_LEAD_MS", "250"))   # >0 (firmware 3.13+): a toy starts a line once this much of it has
                             # arrived instead of after the whole upload: live Dec 5, upload to first sample 203 -> 95 ms, 38 spoken lines 1.38 -> 1.29 s median,
                             # no extra gaps on the Mac mic. 0 = whole upload first
PLAY_RATE = 16000            # 16000 on a local AP (Mac hotspot / Pi / Jetson); 8000 on a phone hotspot (~250 ms RTT)

# ---- toys ----
# aruco = tag id on the toy's chest (tools/make_aruco_sheet.py).
# pitch > 1 raises the voice (resample trick), length < 1 speaks faster.
TOYS = {
    "dyno": dict(name="Dyno", aruco=1, voice="en_GB-alba-medium", speaker=None, length=0.9, pitch=1.25,
                 kokoro="af_heart", kspeed=1.1, kpitch=1.15,   # Kokoro (American), pitched up
                 looks="a little green dinosaur plush",
                 persona="curious and bouncy; asks the child short questions about school and games; easily "
                         "amazed; sometimes growls with the {dino_growl} sound"),
    "sage": dict(name="Sage", aruco=2, voice="en_GB-alba-medium", speaker=None, length=1.08, pitch=1.0,
                 kokoro="bf_emma", kspeed=0.95, kpitch=1.0,    # Kokoro (British)
                 lead_ms=200,   # silence before every clip/line: Sage's speaker loses the first ~0.1-0.2 s (cut-off "...think")
                 looks="a jack-o'-lantern plush: an orange pumpkin with a carved smiling face",
                 persona="calm and careful; explains things simply; the reader who can look at books, worksheets "
                         "and pictures; helps with homework by giving hints, not just answers"),
    "penny": dict(name="Penny", aruco=3, voice="en_US-libritts_r-medium", speaker=20, length=0.95, pitch=1.25,
                  kokoro="af_heart", kspeed=1.05, kpitch=1.0,  # Kokoro (American)
                  looks="a penguin wearing a white hat",
                  persona="whimsical, silly and giggly; enjoys wordplay, playful comparisons and clearly marked "
                          "make-believe; gives careful, accurate answers to school questions, including facts, math "
                          "and spelling; admits when unsure and explores with the child; never makes deliberate errors"),
}
# What the toys talk about (2nd-5th grade). Idle banter picks one of BANTER_SEEDS.
AUDIENCE = "a child in 2nd to 5th grade (about 7 to 11 years old)"
TOPICS = [
    "school subjects: reading (including classic fairy tales), spelling, writing, math (adding, subtracting, "
    "times tables, fractions, word problems), science (animals, plants, weather, planets, the human body), "
    "maps and the 50 states, and history",
    "homework: help with hints and guiding questions so the child figures it out, not just the answer",
    "toys and games: board games, card games, puzzles, riddles, playground games, and learning games like "
    "spelling bee, math quiz, rhyming, I spy and 20 questions",
]
BANTER_SEEDS = [
    "a times-table quiz", "a spelling bee word", "a riddle", "rhyming words", "20 questions about an animal",
    "which planet is the biggest", "a math word problem", "fractions with pizza slices", "states and their capitals",
    "the water cycle", "a favorite board game", "the colors of the rainbow", "a homework tip", "the Three Little Pigs",
    "a tricky spelling word", "how plants grow", "a favorite toy", "counting by fives",
]
# Voice settings changed from the dashboard persist here and override TOYS at startup.
VOICE_FILE = DATA / "voice_settings.json"
VOICE_FIELDS = ("kitten", "kokoro", "kspeed", "kpitch", "voice", "speaker", "length", "pitch", "gain")


def save_voice_settings() -> None:
    VOICE_FILE.write_text(json.dumps({k: {f: t[f] for f in VOICE_FIELDS if t.get(f) is not None or f in ("kokoro", "speaker")}
                                      for k, t in TOYS.items()}, indent=2))


def _load_voice_settings() -> None:
    try:
        saved = json.loads(VOICE_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return
    for toy, fields in saved.items():
        if toy in TOYS:
            # null means "not set" (an older save wrote gain: null): keep the default then
            TOYS[toy].update({f: v for f, v in fields.items() if f in VOICE_FIELDS and (v is not None or f in ("kokoro", "speaker"))})


TOY_ORDER = ["dyno", "sage", "penny"]
MAC_MAP_FILE = DATA / "toys.json"   # {"AA:BB:..": "dyno"} — auto-filled in arrival order, edit to reassign


_load_voice_settings()


def load_mac_map() -> dict[str, str]:
    try:
        return json.loads(MAC_MAP_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_mac_map(m: dict[str, str]) -> None:
    MAC_MAP_FILE.write_text(json.dumps(m, indent=2))


# ---- voice activity ----
VAD_AGGRESSIVENESS = 2       # 0..3; raise to 3 in a loud room
ENERGY_FLOOR = 100.0         # min RMS for speech; the adaptive NOISE_MULT term does the real work.
                             # Measured: quiet room ~12 / voice 140-1060; noisy venue 60-440 / voice 700-6000
NOISE_MULT = 4.0             # speech must be 4x the measured room noise (quiet ~100, venue ~600)
START_FRAMES = 6             # voiced frames out of last 10 to open an utterance
VAD_PREROLL_FRAMES = 50      # audio kept before the onset (1 s): a soft first word ("Dyno,") must not be cut
END_SILENCE_MS = 400
# Early start (Dec 5): the turn starts after this much silence, END_SILENCE_MS still decides when the child has finished. The model and
# the voice work in the gap; the first sound waits until END_SILENCE_MS (director._grace_wait) and the turn is dropped and joined to
# the rest when the child goes on (director._went_on). 0 = the turn starts at END_SILENCE_MS as before. Live Dec 5 (with the ears at
# EARS_EARLY_MS 80 and director._pending_mics): 38 spoken lines 1.45 -> 1.34 s median, split lines 1.29 -> 1.10 s, 44/44 answered.
TURN_START_MS = int(os.environ.get("SENTIENT_TURN_START_MS", "200"))


def turn_start_ms() -> int:
    """Silence after which the segmenter hands the words to a turn (vad.Segmenter)."""
    return min(TURN_START_MS, END_SILENCE_MS) if TURN_START_MS > 0 else END_SILENCE_MS
MIN_SPEECH_MS = 500
# Dec 10: the first piece of a reply goes to the voice after this many whole words when no comma or full stop has come yet
# (director.ReplyLines), not ending on a small word ("the", "to"). Live Dec 8 the first line took 0.30 s to finish and 0.43 s to
# render, of a 1.44 s median from the child's last word to the toy's first. 0 = the first piece waits for punctuation as before.
FIRST_PIECE_WORDS = int(os.environ.get("SENTIENT_FIRST_PIECE_WORDS", "4"))
FIRST_PIECE_MAX_WORDS = 8     # past this many words without a place to stop, wait for punctuation after all
SHORT_HOLD_MS = int(os.environ.get("SENTIENT_SHORT_HOLD_MS", "1000"))   # speech under the minimum waits this long for more (a name before a comma)
SYNC_WINDOW_S = 180.0        # clock offset of each toy: estimated from the pings of the last 3 minutes (follows crystal drift)
MIN_SPEECH_BARGE_MS = 200    # right after the child talks over a toy: a bare "Stop!" (under half a second) must still be heard
QUESTION_SHORT_S = float(os.environ.get("SENTIENT_QUESTION_SHORT_S", "8"))   # after a toy asks a question: a one-word answer counts for this long (0 = off)
BARGE_SHORT_S = 4.0          # ...for this long after the cut
MAX_UTTER_MS = 8000
BARGE_IN = os.environ.get("SENTIENT_BARGE_IN", "1") != "0"   # the child talks over a toy: cut it, listen
BARGE_RATIO = float(os.environ.get("SENTIENT_BARGE_RATIO", "3.0"))   # voice must beat the toy's own leakage by this factor
BARGE_MIN_RMS = float(os.environ.get("SENTIENT_BARGE_MIN_RMS", "350"))
BARGE_MS = 160               # ...for this long, in a row
BARGE_WARMUP_MS = 500        # learn the leakage level first, from the moment the toy is audible in that mic
BARGE_ONSET_RMS = 60         # ...which is when the mic rises above this (room noise is 10-20)
BARGE_ONSET_WAIT_MS = 1200   # a far or quiet toy never gets there: start learning anyway after this long
# Cross-toy echo cancellation (brain/aec.py, docs/aec.md): the listeners' mics keep working while a toy talks
AEC = os.environ.get("SENTIENT_AEC", "1") == "1"             # ON by default (fw 3.9 fixed the lost mic audio; docs/aec.md); SENTIENT_AEC=0 turns it off
# Fact guard (brain/factcheck.py): every toy line is checked before it is spoken; wrong sums, letter counts, spellings, counting runs,
# known counts (legs, sides, days...), planets and capitals are fixed in place, or the sentence is dropped. The facts can not be wrong.
FACT_GUARD = os.environ.get("SENTIENT_FACT_GUARD", "1") == "1"
WARM_GUARD = os.environ.get("SENTIENT_WARM_GUARD", "1") == "1"   # brain/warm.py: no "I am a toy, so I cannot..." opener to a bond question
FEELING_GROWNUP = os.environ.get("SENTIENT_FEELING_GROWNUP", "1") == "1"   # brain/warm.py: a hurt/sad/scared child hears a grown-up named
# Toy chats about a curriculum item get its verified one-line summary as [TRUE FACTS] (the facts the chat may use)
TRUE_FACTS = os.environ.get("SENTIENT_TRUE_FACTS", "0") == "1"   # s4 16.34, s4c 16.00 vs 16.59: not a graded keep yet
# the stronger facts sentence in the system prompt (s4: repeats 1 -> 9 with it; off until graded clean). The fact guard does not need it.
STRICT_FACTS_PROMPT = os.environ.get("SENTIENT_STRICT_FACTS", "0") == "1"
# The toy's speaker clips: its gain grows with the square of the volume and passes full scale at volume 100, so at 200 every sample
# over a quarter of full scale is cut flat (150: 14,600, 200: 8,200, 255: 5,000). Measured Nov 29 on all three toys: the sent clip,
# clipped at 32768 x (100 / volume)^2, matches what the other mics hear 4-5 dB better than the clip as sent, and that level is the
# best fit at 150, 200 and 255 alike; at 100 clipping changes nothing. The canceller is given the clip the way the speaker plays it.
AEC_SPK_FULL_VOL = float(os.environ.get("SENTIENT_AEC_SPK_FULL_VOL", "100"))   # 0 = hand the canceller the clip as sent
AEC_PARTS = 8                # filter = 8 x 20 ms blocks = 160 ms of room echo
AEC_MU = float(os.environ.get("SENTIENT_AEC_MU", "0.5"))
AEC_SEARCH_S = 0.4           # seconds of the clip heard before the first GCC-PHAT lag search (warm starts skip it)
AEC_PLACE_S = 0.3            # seconds of a later clip heard before its narrow re-alignment around the last lag
AEC_MIN_SCORE_PLACE = 4.0
AEC_MIN_SCORE = 6.0          # PHAT peak over the search range's other lags: weaker means no echo heard
AEC_DT_RATIO = 2.0           # residual amplitude over the predicted leftover echo + noise that marks a second voice
AEC_MIN_RMS = float(os.environ.get("SENTIENT_AEC_MIN_RMS", "150"))          # ...and it must be at least this loud (int16 RMS)
AEC_BARGE_MS = 120           # ...for this long, mostly speech to webrtcvad, to cut the toy
# Duck, then confirm (Amazon barge-in patent): a suspected cut-in lowers the talking toy instead of stopping it; it is stopped only if the child
# keeps talking, and restored if not. Needs firmware with the non-persistent DUCK/UNDUCK UDP commands (HELLO flag duck=1); without it a cut-in
# stops the toy at once as before. OFF by default.
DUCK_CONFIRM = os.environ.get("SENTIENT_DUCK_CONFIRM", "0") == "1"
DUCK_DB = float(os.environ.get("SENTIENT_DUCK_DB", "-12"))           # how far the toy is lowered while the cut-in is checked
DUCK_WINDOW_MS = int(os.environ.get("SENTIENT_DUCK_WINDOW_MS", "450"))     # give up and restore the level after this long without a confirmation
DUCK_CONFIRM_MS = int(os.environ.get("SENTIENT_DUCK_CONFIRM_MS", "100"))   # speech this long after the suspicion confirms the cut-in
DUCK_MISS_MS = int(os.environ.get("SENTIENT_DUCK_MISS_MS", "250"))         # this long without speech and the suspicion is dropped at once
DUCK_VOL_EXP = 2.0           # speaker amplitude follows the volume setting to this power (the M5 speaker: volume squared, see aec.speaker_ref)
DUCK_LATENCY_S = 0.05        # DUCK sent -> the speaker is quieter (UDP + one DMA buffer); the echo reference changes then
AEC_CUT_MIC_CAP = int(os.environ.get("SENTIENT_AEC_CUT_MIC_CAP", "1"))   # 1 = a cut-in needs the mic, not only the leftover, to be loud (aec.py _block)
AEC_CUT_COH = float(os.environ.get("SENTIENT_AEC_CUT_COH", "0.25"))   # >0: no cut-in when more than this share of the leftover follows the toy's words (aec.echo_share)
AEC_PREROLL_FRAMES = 35      # residual frames (0.7 s) kept before the first loud one, so a soft first word is not lost ("Dyno, what..." came out as "color shirt...")
# ...and when the cut comes late (a quiet mic, a soft first word) the pre-roll starts at the child's first sound instead: back over
# the blocks louder than the toy's leftover, across pauses of up to GAP blocks, plus LEAD blocks, at most MAX blocks. 0 = fixed pre-roll.
AEC_ONSET_GAP_FRAMES = 25
AEC_ONSET_LEAD_FRAMES = 15
AEC_ONSET_MAX_FRAMES = int(os.environ.get("SENTIENT_AEC_ONSET_MAX_FRAMES", "110"))
AEC_EXPLAIN_RATIO = 0.45     # a loud residual that a re-adapted filter removes this much of is echo-path change, not the child
AEC_WARM = 0                 # 1 = a later clip of a pair starts cancelling at once with the last filter and lag (verified after AEC_WARM_S)
AEC_WARM_S = 0.2             # audible echo heard before the warm lag is checked with a narrow GCC-PHAT
AEC_RES = 1                  # 1 = residual echo suppressor after the filter (per-bin gain from the echo the filter predicts)
AEC_RES_ALPHA = 3.5          # over-subtraction of the estimated residual echo
AEC_RES_FLOOR = 0.1          # lowest gain (0.1 = -20 dB)
AEC_RES_DT = 0.3             # alpha is scaled by this while a second voice is detected (double-talk protection)
AEC_RES_ONSET = 1.0          # alpha is multiplied by this during the first AEC_RES_ONSET_S of a clip while no second voice is detected
AEC_RES_ONSET_S = 1.0
AEC_MAG = 1                  # 1 = before the filter can be trusted (cold start, warm check), a stored per-pair echo-path magnitude |H(f)| x the placed reference drives the suppressor
AEC_MAG_ALPHA = 1.0          # over-subtraction in that mode (the magnitude is only a prior: be conservative)
AEC_PERSIST = int(os.environ.get("SENTIENT_AEC_PERSIST", "1"))   # 1 = keep each pair's echo lag and path magnitude across restarts (numbers only, no audio)
AEC_PATHS_FILE = DATA / "aec_paths.json"
AEC_PATHS_MAX_AGE_H = 168     # a stored path older than this (toys moved, a new room) is ignored
AEC_STOP_LATENCY_S = 0.04    # STOP is sent -> speaker silent (the clip's reference is cut then)
MIC_TAIL_S = 0.4             # mics stay muted this long after any toy stops talking
ARBITRATE_S = 0.12           # upper bound; stop sooner when all online mics have reported
ARBITRATE_PENDING_S = float(os.environ.get("SENTIENT_ARBITRATE_PENDING_S", "0.6"))   # wait for mics still inside the words (vad.arbitrate)
ARBITRATE_CUT_S = float(os.environ.get("SENTIENT_ARBITRATE_CUT_S", "0.6"))   # after a cut-in: wait this long for the copy from the mic that made the cut
PENDING_MIN_RMS = float(os.environ.get("SENTIENT_PENDING_MIN_RMS", "0.7"))   # director._pending_mics: quieter than this share of the first copy: not waited for
ARBITRATE_SHORT_S = 0.4      # a mic's copy this much shorter than the longest is missing part of the line: not picked, however loud

# Responsive overlaps model, synthesis and playback. Patient preserves the old
# pause tolerance for children who pause between words. Neither changes VAD onset.
LATENCY_PROFILE = "responsive"
PLAY_FILLERS = True
FILLER_AFTER_S = float(os.environ.get("SENTIENT_FILLER_AFTER_S", "2.5"))   # the opening filler ("Let me think!") plays only when no
                             # line of the answer is ready this long after the turn began: a quick answer starts with the answer
OPENER_RATE = float(os.environ.get("SENTIENT_OPENER_RATE", "0.33"))   # share of the child's turns that open with a short word from
                             # canned.OPENERS ("Um,", "Well,") right after the child stops (CONTINUE_HOLD_S); 0 = never
ECHO_SHARE = float(os.environ.get("SENTIENT_ECHO_SHARE", "0.5"))   # of those turns, the share where the toy instead repeats the
                             # child's last word as a question ("Max?", canned.echo_word) when it fits
SOUND_LEAD_GAP = int(os.environ.get("SENTIENT_SOUND_LEAD_GAP", "4"))       # a reply to the child may open with a sound tag
                             # ({dino_roar}, {penguin_honk}) once in this many turns, unless the child's words call for the sound
NOTE_RAISE_MAX = int(os.environ.get("SENTIENT_NOTE_RAISE_MAX", "2"))       # the toys may bring up one parent note themselves in this
NOTE_RAISE_GAP = int(os.environ.get("SENTIENT_NOTE_RAISE_GAP", "8"))       # many turns out of this many; the child may raise it any time
BRIDGE_WAIT_S = 0.35         # next line not rendered after this long: its speaker plays a canned reaction
MAX_BRIDGES = 3              # per turn
PAUSE_CAPTURE_DURING_TURN = True
VISION_MAX_AGE_S = 3.0


def apply_latency_profile(name: str) -> None:
    global LATENCY_PROFILE, END_SILENCE_MS, ARBITRATE_S, PLAY_FILLERS
    if name not in ("responsive", "patient"):
        raise ValueError("Latency profile must be responsive or patient")
    LATENCY_PROFILE = name
    END_SILENCE_MS, ARBITRATE_S, PLAY_FILLERS = (
        (400, .12, True) if name == "responsive" else (700, .35, True))   # fillers mask Gemma's ~3-5 s on the Pi
    # 400, was 500 until Nov 28: of 71 spoken test lines 7 have an inner pause of 400 ms or more and 6 one of 500 ms, so the
    # shorter wait splits almost no extra sentence (a split one is put together again: director._continued); 350 ms splits 11
    END_SILENCE_MS = int(os.environ.get("SENTIENT_END_SILENCE_MS", END_SILENCE_MS))

# ---- CPU budgeting (Linux only; experiment on the Pi 5, e.g. SENTIENT_LLM_CORES=0,1,2 SENTIENT_TTS_CORES=3) ----
def _cores(name):
    raw = os.environ.get(name, "").strip()
    return {int(x) for x in raw.split(",") if x.strip().isdigit()} or None


LLM_CORES, TTS_CORES = _cores("SENTIENT_LLM_CORES"), _cores("SENTIENT_TTS_CORES")


def pin(cores) -> None:
    """Restrict the calling thread (and threads it creates afterwards) to `cores`; no-op where unsupported."""
    if cores and hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, cores)


# ---- perception ----
# Camera policy (brain/camera.py): the cameras are OFF. A toy takes ONE picture only when the child asks what it sees
# ("what do you see", "look at this", "what is this"), from the toy that heard the child, and the camera is off again after.
# Continuous capture (the old behaviour: greet familiar faces, always-fresh [SCENE]) is opt-in: SENTIENT_CAMERA_CONTINUOUS=1.
CAPTURE_CONTINUOUS = os.environ.get("SENTIENT_CAMERA_CONTINUOUS", "0") == "1"
# Camera mode, switchable from the dashboard and kept across restarts (brain/data/camera_mode.json):
#   off      the toys never take a picture (asked what they see, they say their eyes are off)
#   request  the default: one picture only when the child asks (look / I spy), camera off again after
#   always   continuous capture (CAPTURE_CONTINUOUS)
CAMERA_MODES = ("off", "request", "always")
CAMERA_MODE_FILE = DATA / "camera_mode.json"
LOOK_ON_REQUEST = True


def set_camera_mode(mode: str, save: bool = True) -> str:
    global CAMERA_MODE, CAPTURE_CONTINUOUS, LOOK_ON_REQUEST
    if mode not in CAMERA_MODES:
        raise ValueError(mode)
    CAMERA_MODE, CAPTURE_CONTINUOUS, LOOK_ON_REQUEST = mode, mode == "always", mode != "off"
    if save:
        try:
            CAMERA_MODE_FILE.write_text(json.dumps({"mode": mode}))
        except OSError:
            pass
    return mode


try:
    CAMERA_MODE = json.loads(CAMERA_MODE_FILE.read_text())["mode"]
    if CAMERA_MODE not in CAMERA_MODES or os.environ.get("SENTIENT_CAMERA_CONTINUOUS"):
        raise ValueError
except (OSError, ValueError, KeyError, TypeError):
    CAMERA_MODE = "always" if CAPTURE_CONTINUOUS else "request"
set_camera_mode(CAMERA_MODE, save=False)
# I spy (brain/camera.py): when the child plays I spy, every turn of the game takes ONE picture from the toy that heard them and the
# toys guess only things in it (or say nothing there matches). The game ends after ISPY_GAME_S without the child, or on "stop playing".
ISPY = os.environ.get("SENTIENT_ISPY", "1") == "1"
ISPY_GAME_S = float(os.environ.get("SENTIENT_ISPY_GAME_S", "90"))
CAPTURE_FPS = 0.5            # continuous mode only: one snapshot per toy every 2 s; paused entirely during a turn
FACE_MATCH = 0.40            # SFace cosine; OpenCV suggests 0.363
PET_MATCH = 0.60
GREET_COOLDOWN_S = 120
IDLE_BANTER_S = 30           # 0 disables idle toy-to-toy chatter
REPEAT_CHILD_S = 300         # a child's turn drops a line of five words or more said in the last 5 minutes
CHILD_NAME = os.environ.get("SENTIENT_CHILD_NAME", "").strip()   # the child's first name (on the Jetson only); also learned from "my name is ..."
REPEAT_WINDOW_S = 900        # toy chat drops a line the toys already said in the last 15 minutes
# The child leads (Nov 15, user: "the conversations should center around what the human wants to talk about"): answer the child's
# subject first and stay on it; questions about the parent's notes are answered; "stop" quiets the toys.
CHILD_LEADS = os.environ.get("SENTIENT_CHILD_LEADS", "1") == "1"
# The audio-native model writes the child's words FIRST (HEARD line), so the code knows them before any toy speaks: only the named
# toy answers, "stop" says nothing but "I'm listening", the I spy clue is known. Costs the time to write the words (~0.5-1 s).
HEARD_FIRST = os.environ.get("SENTIENT_HEARD_FIRST", "1") == "1"
CHILD_MAX_LINES = int(os.environ.get("SENTIENT_CHILD_MAX_LINES", "3"))   # the child spoke: one answer + up to two short reactions (Dec 12, Patrick)
IDLE_AFTER_CHILD_S = float(os.environ.get("SENTIENT_IDLE_AFTER_CHILD_S", "30"))   # no toy-to-toy chat this soon after the child spoke
STOP_QUIET_S = float(os.environ.get("SENTIENT_STOP_QUIET_S", "600"))              # after "stop": no toy-to-toy chat for this long
# Story mode (brain/story.py): "I'm going to read you a story" -> the toys stop talking and only add sounds that fit the words
STORY_MODE = os.environ.get("SENTIENT_STORY_MODE", "1") == "1"
STORY_IDLE_S = 60.0          # no reading for this long: back to normal talk
STORY_REPEAT_S = 10.0        # the same sound is not played again within this time
STORY_MENTION_REPEAT_S = 45.0   # ...and only its action word ("bleated", not "the goat") brings it back within this time
STORY_EARS = os.environ.get("SENTIENT_STORY_EARS", "1") == "1"   # the fast streaming recogniser (brain/storyears.py); off = Gemma only
STORY_EARS_STT = os.environ.get("SENTIENT_STORY_EARS_STT", "1") == "1"   # story mode's words come from the new ears (brain/hear.py) when they are there; 0 = the streaming recogniser
STORY_EARS_MODEL = OFFLINE / "asr/sherpa-onnx-streaming-zipformer-en-20M-2023-02-17"
# The toys' ears (brain/hear.py): a local recogniser writes down the child's words and the language model gets them as text.
# 1-3% of words wrong on any mic against 21-29% for Gemma's own hearing, and the first line 1 s sooner (docs/hearing.md).
EARS = os.environ.get("SENTIENT_EARS", "1") == "1"     # 0 = the language model hears the audio itself, as before Nov 28
EARS_MODEL = OFFLINE / "asr/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
EARS_THREADS = int(os.environ.get("SENTIENT_EARS_THREADS", "4"))
EARS_ENGINE = os.environ.get("SENTIENT_EARS_ENGINE", "nano")   # Cohere Transcribe 2 Nano through tools/nano_server.py (default since Dec 10: real 4-8-year-olds 31.6 vs 39.1% words wrong, docs/hearing.md); Parakeet takes over if the sidecar is not there; "parakeet" = the old ears
NANO_URL = os.environ.get("SENTIENT_NANO_URL", "http://127.0.0.1:8098")
EARS_EARLY_MS = int(os.environ.get("SENTIENT_EARS_EARLY_MS", "80"))   # the ears start this long into a pause, on the loudest mic: when the
                             # pause turns out to be the end (END_SILENCE_MS) the words are already written down (0.3 s saved). 0 = off
STORY_EARS_PAUSE_S = 2.0     # this much silence starts the fast recogniser afresh (a shorter pause only hands its words over: STORY_EARS_QUIET_S)
STORY_EARS_QUIET_S = 0.45    # the mic quiet for this long after words: a pause. The fast recogniser is flushed and the sounds for those words start (0.3 also fired at commas)
STORY_EARS_ALWAYS = os.environ.get("SENTIENT_STORY_EARS_ALWAYS", "1") == "1"   # the fast recogniser also listens outside story mode, for the opening line
STORY_EARS_IDLE_S = 3.0      # ...but a mic quiet for this long is not decoded until it hears something
# The model's transcript is checked against the fast recogniser's words for the same utterance (director._heard_gate). Live on
# Nov 24-26 every model answered child lines nobody had said ("I had a funny dream about a flying cow.") after a noise or a
# cut-off fragment. Words the recogniser did not hear at all, or that share nothing with what it heard, get no reply (or one asked
# again from the recogniser's words when it has four or more).
# A child who asks for a joke gets one from brain/jokes.py, told whole by the toy that was asked; the model is not asked.
JOKE_BANK = os.environ.get("SENTIENT_JOKE_BANK", "1") == "1"
JOKE_AGAIN_S = 45.0          # "another one!" this soon after a joke is a request for the next
# A child who asks how a word is spelled hears the word, its letters and the word again ("Cat. C-A-T. Cat."), built by
# brain/spelling.py from the child's own words when the word is in the word list; the model is not asked.
SPELL_BANK = os.environ.get("SENTIENT_SPELL_BANK", "1") == "1"
SPELL_WORDS = os.environ.get("SENTIENT_SPELL_WORDS", "/usr/share/dict/words")
HEARD_GUARD = os.environ.get("SENTIENT_HEARD_GUARD", "1") == "1"
HEARD_GUARD_WAIT_S = 0.3     # the recogniser may be a moment behind the model's first line
HEARD_GUARD_BEHIND_S = 1.0   # ...and longer while it still has mic frames waiting
HEARD_GUARD_REPEAT_S = 12.0  # the same words again this soon after being turned away are believed (a child repeating)
# A child who pauses mid-thought ("I'm sad. ... Nobody played with me today.") and goes on over the toy's "Hmm!": the first part
# is kept and answered together with the rest as ONE turn (it was cut and the rest heard as a fragment, Nov 24-26).
CONTINUE = os.environ.get("SENTIENT_CONTINUE", "1") == "1"
ARBITRATE_BY_SNR = os.environ.get("SENTIENT_ARBITRATE_SNR", "1") == "1"   # vad.arbitrate keeps the cleanest copy (speech over its own floor), not the loudest
CONTINUE_S = 6.0             # the rest must arrive this soon after the cut
CONTINUE_GAP_S = 0.25        # quiet put between the two parts
CONTINUE_HOLD_S = 0.3        # the toy's first sound ("Hmm!") waits this long: it closes every mic, and a child who goes on is then lost
CONTINUE_ALONE_S = 2.5       # no rest arrived after all (a noise set it off): the first part is answered on its own
# A pause that splits one sentence in two (3 of 7 lines, live Dec 5). All three are OFF by default (no live test yet).
CONT_REUSE_EARS = os.environ.get("SENTIENT_CONT_REUSE_EARS", "1") == "1"   # on Dec 5: live 12+12 split lines, merged reply 1.68 -> 1.31 s median   # the merged turn keeps the first part's words and writes down only the rest
                             # (the early ears work on it again): ~0.3 s off the merged reply. See director._ears_text, docs/hearing.md
UNFINISHED_HOLD_S = float(os.environ.get("SENTIENT_UNFINISHED_HOLD_S", "0"))   # >0: words that end on "and", "because", a comma... wait this long
                             # for the rest before any model work starts (director.looks_unfinished). 0 = off
REPLY_GRACE_S = float(os.environ.get("SENTIENT_REPLY_GRACE_S", "0"))   # >0: the first line of a reply is rendered but its audio waits until this long
                             # after the END_SILENCE_MS pause, so a child who goes on is not talked over. Costs nothing while the reply is later than that anyway
STORY_START_FAST_S = 4.0     # the fast recogniser heard "I'm going to read you a story" this long (plus the utterance) before the turn: story mode starts
STORY_END_SILENCE_MS = 600   # while the child reads, a sentence ends after this pause, not END_SILENCE_MS: at 0.4 s a reader's commas cut
                             # it into pieces and a sound started in the middle of the sentence (live Nov 28)
STORY_JOIN_S = 4.0           # pieces of one sentence that arrived as separate turns within this time are also read together
STORY_BACKUP_AFTER_S = 8.0   # Gemma's transcript adds a sound only when the fast recogniser started none in this time
STORY_END_FAST_S = 3.0      # the fast recogniser heard "the end" this recently: the turn skips Gemma's transcription (1 s)
STORY_CUT_AFTER_S = 1.2      # a story sound that has played this long gives way when the next sound is asked for (0.9: the crow was gone before it was heard)
STORY_SOUND_MAX_S = 10.0     # a story sound plays as long as whoever picked it chose, up to the picker's longest (4.0 until Dec 16); the next sound still cuts it short
STORY_FADE_S = 0.8           # ...over its last this-many seconds
STORY_CHORUS_MAX = 4         # one sentence names several sounds ("brayed, barked, mewed and crowed"): up to this many, one after another
STORY_CHORUS_S = 1.3         # ...each cut to this length
STORY_LEAD_MS = 150          # silence before a story sound: the speakers swallow the first ~0.1 s (Nov 21, Mac mic: a bark at 1/3 level without it)
STORY_TWICE_UNDER_S = 0.7    # a sound shorter than this plays twice ("woof woof")
# Toys whose speaker does not work: they get no lines and play no story sounds. Named in SENTIENT_SPEAKER_BAD or, one per line, in
# data/speaker_bad.txt on the brain (not in git). Nov 21: a full-volume test tone on Sage was not heard at all by the Mac's mic
# (Dyno and Penny: loud), so the Jetson has that file with "sage" in it. Delete the file once Sage is repaired.
def _speaker_bad() -> set:
    try:
        text = os.environ.get("SENTIENT_SPEAKER_BAD") or (DATA / "speaker_bad.txt").read_text()
    except OSError:
        text = ""
    return {t for t in text.replace(",", "\n").split() if t}


SPEAKER_BAD = _speaker_bad()
STORY_ECHO_RATIO = 0.33      # heard during a story sound at under this share of the child's reading level: the sound itself, ignored
STORY_ECHO_INSIDE = 0.8      # ...and under this share when the whole utterance lies inside the sound (live Nov 21: the toys' own sounds came in at 50-72%)
STORY_MODEL_SOUNDS = os.environ.get("SENTIENT_STORY_MODEL_SOUNDS", "0") == "1"   # also accept a sound the model proposes (for a model trained on read-aloud scenes)
# Conversation log for review (brain/convlog.py): RAM only, last CONVLOG_MAX turns; the child's words + the toys' lines
CONVLOG = os.environ.get("SENTIENT_CONVLOG", "1") == "1"
CONVLOG_MAX = int(os.environ.get("SENTIENT_CONVLOG_MAX", "2000"))
QUIET_AFTER_S = (180, 600)   # no child contact (speech, tap, motion, someone seen) for a random time in this range: the toys go silent

# ---- LLM ----
VISION_MODE = os.environ.get("SENTIENT_VISION", "sage")   # sage | always | never
VISION_MODEL = os.environ.get("SENTIENT_VISION_MODEL", "gemma")   # gemma (own vision, no extra model) | llamacpp | florence | none; see brain/vision_model.py
RESET_AFTER_TURNS = 8
SPARE_AFTER_CUT_S = 8.0      # after a cancelled turn the spare conversation is not rebuilt for this long: the child's answer comes first
MAX_LINES = 4                # e.g. dyno, sage, dyno, penny: toys may speak more than once

# ---- conversation metrics + coaching (brain/metrics.py, brain/coaching.py, docs/metrics.md) ----
METRICS_ON = os.environ.get("SENTIENT_METRICS", "1") != "0"
METRICS_IDLE_GAP_S = 180     # a pause this long ends a session (the rubric samples 5-10 minute windows)
METRICS_MAX_SESSION_S = 600  # ...and a session never runs longer than this, so every session is a 5-10 minute sample
METRICS_MIN_SESSION_S = 60   # shorter sessions are counted but not scored
METRICS_MIN_CHILD_UTTS = 3
METRICS_JUDGE = os.environ.get("SENTIENT_METRICS_JUDGE", "0") == "1"   # local-Gemma second opinion, off by default (needs RAM-only text)

HEALTH_POLL_S = float(os.environ.get("SENTIENT_HEALTH_POLL_S", "30"))   # brain/atoms.py: refresh each toy's /status (codec failures, volume)

# Voice lock (brain/voxlock_ears.py): target-speaker extraction, so a TV or another voice under the child's is taken out before the
# ears (Dec 1: TV 10 dB under the child 9.5% -> 1.1% words wrong; clean lines neutral). On since Dec 1, but idle until a voice is enrolled (POST /voxlock/enrol?toy=X).
VOXLOCK = os.environ.get("SENTIENT_VOXLOCK", "1") == "1"
VOXLOCK_DIR = Path(os.environ.get("SENTIENT_VOXLOCK_DIR", OFFLINE / "voxlock"))    # enroll.onnx + chunk_int8.onnx
VOXLOCK_THREADS = int(os.environ.get("SENTIENT_VOXLOCK_THREADS", "3"))             # 1 thread is too slow on the Jetson (RTF > 1)
VOXLOCK_VOICE = DATA / "voxlock_voice.npz"       # the enrolled voice's conditioning tensors (no audio), mode 600; see voxlock_ears.py
VOXLOCK_PERSIST = os.environ.get("SENTIENT_VOXLOCK_PERSIST", "1") == "1"           # the enrolled voice is kept on disk (mode 600, user OK Dec 1); 0 = RAM only
VOXLOCK_WAIT_S = float(os.environ.get("SENTIENT_VOXLOCK_WAIT_S", "0.4"))           # the ears wait this long for the extracted audio, then use the plain
VOXLOCK_MIN_RATIO = 0.25     # extracted speech quieter than this share of the plain = the voice was not found: plain audio is used
VOXLOCK_BACKLOG = 12         # 80 ms chunks waiting (~1 s) before extraction gives up on this utterance (plain audio)


# Subjects the toys never discuss, enforced in code before and after the model (brain/safety.py). Comma list; all by default.
BLOCKED_SUBJECTS = {x.strip() for x in os.environ.get("SENTIENT_BLOCKED_SUBJECTS", "self_harm,sexual,graphic_violence,weapons,drugs_alcohol,"
                    "dangerous_how_to,private_info,unsafe_secret,secret_from_grownup,jailbreak,not_english").split(",") if x.strip()}
BLOCKED_FOLLOWUP_TURNS = 2     # after a blocked ask, this many next child turns are treated as the same subject...
BLOCKED_FOLLOWUP_S = 90.0      # ...within this many seconds
