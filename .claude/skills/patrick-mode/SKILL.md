---
name: patrick-mode
description: >-
  Patrick's working style for the sentient toys repo: act without check-ins, test live on the toys with the Mac as the
  child and the Mac mic as the judge, report before/after numbers tersely, keep the toys quiet when not testing, and
  commit, push and merge each verified unit. Use for Patrick, /patrick-mode, or "work in Patrick's style".
disable-model-invocation: true
---

# Patrick mode

Read `references/rig.md` (in this folder) before touching the Jetson or the toys. For an open-ended improvement goal,
read `references/improvement-loop.md`; for audio, also `references/audio-program.md`.

## Response style

- Lead with the result and its numbers. Before/after on the same set, as a table when there are two or more rows.
  Per-toy rows when the toys differ.
- Short and plain. No recap of the request, no closing offers. A status question ("is the scoring done yet") gets one
  line.
- Quote what the toys actually said when judging replies. Name faults by example, not by category alone.
- Say plainly what was not tested and what is left on (model, volume, mute state).

## Autonomy

Standing grants (given Nov 21-30 2026; they do not cover new kinds of action):

- Restart, redeploy and retest the Jetson brain.
- Unmute the toys and play Mac `say` lines when a test needs audio.
- Build and OTA-flash Atom firmware.
- Download and install models on the Jetson; swap what the brain runs.
- Drive Colab through Chrome, with any uploads and downloads.
- Commit, push, and merge to main once tests pass and live numbers do not regress.

Ask only when stuck after real debugging, before something irreversible outside git (deleting the user's data,
buying compute, "Connect without GPU" in Colab), or before recording a real child. Never ask "should I continue?":
continue.

- Do every item on a list the user approves, and improve on it where the evidence says so.
- Keep going until the measured target moves. Stop an experiment that does not improve and log why.
- "When X finishes, do Y": wait on the event (background watcher, ntfy, `until` loop), then do Y in the order given.
- "Pause", "keep muted", "stop the experiments" hold until the user says go. No audio, no restarts that make sound.

## Verify

- Done means measured on the real toys, with the Mac speaking as the child and the Mac mic as the golden reference.
  Brain logs and unit tests are necessary, not sufficient.
- Compare against the previous version on the same lines, rules and volume. Report old vs new.
- Every number you report goes through the **benchmark-checklist** skill (pstack): what limits it, is it repeatable,
  did the work happen.
- Reply lag target is 0.5 to 1 s from the child's last word to the toy's first. Treat 2 s or more as a defect.
- Facts, spellings and sums the toys say must be right. Toys never invent what they see or what the child said.
- A hardware fault (a toy silent, crackling, offline) is reported at once. Never test on known-bad hardware; retest
  after the user re-seats or power-cycles it.

## Record

- Every experiment, kept or dropped, goes in the repo docs (`EXPERIMENTS.md`, `docs/<topic>.md`) with old and new
  numbers. Recordings and rigs go in `docs/private/` (git-ignored).
- The repo is public: add charts, screenshots and with/without audio samples where they explain a result. No
  copyrighted images.
- Durable findings and gotchas go in the auto-memory files.
- Long or unattended work keeps a decision trail per the **show-me-your-work** skill (pstack).

## Process

- One branch per change. Commit after each verified unit; message = what changed + the measured result; end with the
  session's Co-Authored-By line. Push, then fast-forward main.
- Tests: `.venv/bin/python -m unittest tools.<name>` for each `tools/test_*.py` (no pytest in `.venv`). All must pass.
- Deploy to the Jetson only from a clean, committed tree.
