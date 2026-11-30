# Audio program (brief written Nov 30 2026)

Goal: improve how well the toys hear a child, measured on a fixed score card checked by the Mac mic.

## Score card

| Measure | Source |
|---|---|
| Child's words wrong (WER), and lines heard word for word | `trial2.py` 38-line set; Parakeet scoring sets |
| Turns heard (a toy replied) | `trial2.py` |
| Cut-ins stopped / false stops while a toy talks (double-talk) | `barge.sh` + `bscore.py` |
| Lag, child's last word to toy's first word | Mac mic |

Baseline before any change. Every number so far comes from Mac `say` voices; build a child-voice test set first
(MyST is licensed; recording a real child needs the user's go-ahead).

## Constraints

- Jetson: ~0.2 GB free with a fine-tuned model on llama.cpp. A new model must fit or replace something, or run on
  the Atom.
- Atom: AtomS3R (ESP32-S3, PSRAM) + Echo Base (ES8311 codec, one mic). Speech arrives as 8-bit mu-law at 16 kHz.
- A toy's mic is off while its own speaker plays; the brain cancels the talker out of the other toys' mics.

## Experiments, roughly by expected gain

1. Child-voice test set, and the current pipeline scored on it.
2. End-of-turn model ([Pipecat smart-turn](https://github.com/pipecat-ai/smart-turn), 8 MB int8 CPU) instead of the
   400 ms silence rule: split lines, dropped short lines ("Bye!"), lag.
3. Hotwords / contextual biasing for toy names and command words
   ([sherpa-onnx hotwords](https://k2-fsa.github.io/sherpa/onnx/hotwords/index.html), transducer + modified beam
   search; check NeMo TDT support first).
4. On-Atom audio front end ([ESP-SR AFE](https://docs.espressif.com/projects/esp-sr/en/latest/esp32s3/audio_front_end/README.html):
   AEC with the playing clip as the reference channel, NS, AGC), so a talking toy can hear the child.
5. Noise suppression before the ears ([RNNoise](https://jmvalin.ca/demo/rnnoise/),
   [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet)).
6. Target-speaker extraction / personal VAD from the enrolled child's voice (`brain/voiceid.py`), against siblings,
   TV and other toys ([VoiceFilter](https://google.github.io/speaker-id/publications/VoiceFilter/),
   [Personal VAD](https://arxiv.org/abs/1908.04284)).
7. Mic choice per word instead of per line across the three toys
   ([CHiME-6](https://www.chimechallenge.org/challenges/chime6/) is the multi-array reference).
8. Fine-tune Parakeet ([model card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)) on child speech mixed with
   toy talk-over, requantize to int8.
9. Playback side, if hearing stalls: 16-bit PCM instead of mu-law, speaker EQ fitted to Mac-mic curves, per-toy
   loudness.

Known open faults: "Wednesday" heard as "when"; "Penny" dropped from the start of a line; Penny is stopped by a
cut-in 3-4 times in 7; 27% of the child's words wrong after a cut-in.
