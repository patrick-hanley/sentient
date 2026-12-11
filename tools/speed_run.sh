#!/bin/bash
# Gemma speed tests (Dec 10): llama-server settings, speculative decoding, quantizations. Brain stopped; nothing is played.
# speed_run.sh <rounds> <config>...   config = label from the table below
cd /data/sentient
sudo systemctl stop sentient-brain
pkill -f "[l]lama-server" ; sleep 2
trap 'pkill -f "[l]lama-server"; sudo systemctl start sentient-brain; sleep 50; bash /data/ft/requiet.sh; echo ALL-OVER' EXIT
S=/data/build/llama.cpp/build/bin/llama-server
D=/data/models/draft
export SENTIENT_GGUF=/data/ft/toys-round12-Q4_0.gguf SENTIENT_LLAMA_AUDIO=1 SENTIENT_LLAMA_URL=http://127.0.0.1:8081
R=$1; shift
for c in "$@"; do
  M=/data/ft/toys-round12-Q4_0.gguf; A=(); unset SPEED_EXTRA
  case $c in
    short) export SPEED_EXTRA="Make each toy's first sentence very short: one to three words, like \"Ooh, a dog!\" or \"Green!\", then say the rest." ;;
    base*) ;;
    fa-off) A=(-fa off) ;;
    fa-on) A=(-fa on) ;;
    kvq8) A=(-fa on -ctk q8_0 -ctv q8_0) ;;
    ub128) A=(-ub 128) ;;
    ngram-simple) A=(--spec-type ngram-simple) ;;
    ngram-mod) A=(--spec-type ngram-mod) ;;
    ngram-cache) A=(--spec-type ngram-cache) ;;
    mtp-q8) A=(-md $D/mtp-gemma-4-E2B-it-Q8_0.gguf -ngld 99 --spec-type draft-mtp) ;;
    mtp-q4) A=(-md $D/mtp-gemma-4-E2B-it-Q4_0.gguf -ngld 99 --spec-type draft-mtp) ;;
    mtp-cache) A=(-md $D/mtp-gemma-4-E2B-it-Q8_0.gguf -ngld 99 --spec-type draft-mtp,ngram-cache) ;;
    d270m) A=(-md $D/gemma-3-270m-it-Q8_0.gguf -ngld 99 --spec-type draft-simple) ;;
    q-*) M=/data/ft/toys-round12-${c#q-}.gguf ;;
    *) echo "unknown $c"; continue ;;
  esac
  $S -m $M --port 8081 -c 4096 -ngl 99 -np 1 --reasoning-budget 0 "${A[@]}" > /data/ft/srv-$c.log 2>&1 &
  pid=$!; up=0
  for i in $(seq 120); do curl -sf localhost:8081/health >/dev/null && { up=1; break; }; kill -0 $pid 2>/dev/null || break; sleep 1; done
  if [ $up = 1 ]; then
    .venv-brain/bin/python /data/ft/speed_bench.py $c /data/ft/speed.jsonl $R 2>&1 | grep -E "SUMMARY|Traceback|Error"
  else
    echo "SERVER-FAILED $c: $(grep -iE "error|fail|invalid|unknown" /data/ft/srv-$c.log | head -3)"
  fi
  kill $pid 2>/dev/null; wait $pid 2>/dev/null; sleep 2
done
