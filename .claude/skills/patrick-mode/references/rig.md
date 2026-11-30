# Rig: Jetson, toys, Mac

- Jetson: `ssh sentient@sentient-jetson.local` (in sandboxed sessions, run ssh with the sandbox disabled). Brain is the
  systemd unit `sentient-brain`, code in `/data/sentient/brain`, dashboard API on `:8080`.
- Deploy: `rsync -a --exclude data --exclude __pycache__ brain/ sentient@sentient-jetson.local:/data/sentient/brain/`,
  then `sudo systemctl restart sentient-brain`.
- Quiet state (the default whenever no test is running): `bash /data/ft/requiet.sh` → mics muted, every speaker 0,
  idle chatter off, cameras off. Run it at the end of every test session unless the user said to leave the toys on.
- Model switch: `bash /data/ft/trial_sw.sh <roundN|stock> <vol>` (vol 200 to test, 0 to silence), then requiet if
  silencing. A restart locks the Parent Board until the PIN is entered at `:8090`; say so in the report.
- Speakers read 0 after a firmware flash or toy restart; set them back for a test.
- Memory: with a fine-tuned model on llama.cpp the Jetson has ~0.2 GB free. Check `free -m` before adding a model.
  Never run more than one Parakeet scoring job beside the brain (the Jetson rebooted once).
- Mac as the child: `docs/private/spoken-tests/trial2.py <out.json> [lines.json]` speaks each line with `say`, reads
  the brain's `/convlog`, and listens with the Mac mic. `say` takes ~2 s from command to sound; never time from the
  command. The first line of a run is unreliable.
- Cut-in: `docs/private/hearing/cutin/barge.sh <tag> ""` (24 trials), score with `bscore.py <tag>`. Offline replay
  of canceller dumps: `tools/hearing/cutin_replay.py DUMPS --vol 200 --ears ~/models/parakeet`.
- Hearing under noise and echo (simulated, brain may stay up): `tools/hearing/noise.py`; recordings in
  `docs/private/hearing/`.
- Firmware: build with `arduino-cli compile --fqbn m5stack:esp32:m5stack_atoms3r:CDCOnBoot=cdc,PSRAM=opi ...
  firmware/toy-client`, flash with `tools/ota.py`. Check the build's exit code first: a failed build followed by
  `ota.py` pushes the old image.
- Colab: the user's notebook via Claude in Chrome; never "Connect without GPU", never buy compute units. Download the
  adapter after every save.
