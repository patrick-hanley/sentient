"""Gemma reply speed against a llama-server already running at SENTIENT_LLAMA_URL; nothing is played (no voice is called).

speed_bench.py <label> <out.jsonl> [rounds]
Text turns as the live brain sends them (round prompt, 'The child said: "..."', ReplyLines with the four-word first piece).
Per turn: time to the model's first text, to the first piece the voice would get, to the end of the reply, tokens written,
write speed, and the draft counts when speculative decoding is on. Used for the Dec 10 Gemma speed tests (docs/jetson.md).
"""
import json, logging, re, statistics as st, sys, time
sys.path.insert(0, "/data/sentient")
logging.basicConfig(level=logging.WARNING)
from brain import config
from brain.main import system_prompt
from brain.llm import LlamaCppBackend
from brain.director import ReplyLines

SAID = ["Hi Dyno!", "What is your favorite color?", "Why is the sky blue?", "Can we play a game?", "I have a dog named Max.",
        "Sage, do you like rain?", "What do penguins eat?", "Tell me a joke.", "I am sad today.", "Penny, what are you doing?",
        "How many legs does a spider have?", "Let us count to five.", "Do you remember my dog?", "Goodnight toys."]
label, out = sys.argv[1], sys.argv[2]
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 2
config.FIRST_PIECE_WORDS = 4
import os
EXTRA = os.environ.get("SPEED_EXTRA", "")   # a line added to the system prompt (option 1: a short first sentence)
b = LlamaCppBackend(system_prompt() + ("\n" + EXTRA if EXTRA else ""))
b.set_notes("speed bench %s %d" % (label, time.time()))
b.warm()
rows = []
for rnd in range(rounds):
    for s in SAID:
        prompt = ("[TOYS HERE] Dyno, Sage, Penny (only these toys may speak)\n[SCENE] A child's bedroom, evening.\n"
                  f"[HEARD BY] Dyno (closest to the child).\nThe child said: \"{s}\"\nReply with the toy lines only: no HEARD line.")
        got = {}

        def on_line(toy, text):
            if "piece" not in got:
                got["piece"], got["at"] = text, time.time()

        p = ReplyLines({"dyno", "sage", "penny"}, on_line, lambda h: None)
        p.feed(f"HEARD: {s}\n")      # the brain writes the HEARD line from the ears' words
        b.prime()
        time.sleep(0.15)
        t0, first, reply = time.time(), None, ""
        for d in b.stream(prompt):
            if first is None and d.strip():
                first = time.time()
            reply += d
            p.feed(d)
        p.feed("\n")
        end = time.time()
        tm = getattr(b, "last_timings", None) or {}
        line1 = re.sub(r"^\s*\w+\s*:\s*", "", reply.strip().splitlines()[0]) if reply.strip() else ""
        m = re.search(r"[.!?]", line1)
        row = {"label": label, "said": s, "first_ms": round(((first or end) - t0) * 1000),
               "piece_ms": round((got.get("at", end) - t0) * 1000), "end_ms": round((end - t0) * 1000),
               "tokens": tm.get("predicted_n"), "tok_s": tm.get("predicted_per_second"), "prompt_n": tm.get("prompt_n"),
               "prompt_ms": tm.get("prompt_ms"), "draft_n": tm.get("draft_n"), "draft_ok": tm.get("draft_n_accepted"),
               "piece": got.get("piece", ""), "first_sentence_words": len(line1[:m.end()].split()) if m else len(line1.split()),
               "reply": reply}
        rows.append(row)
        print(f"{label:12} first {row['first_ms']:4d}  piece {row['piece_ms']:4d}  end {row['end_ms']:5d} ms  "
              f"{row['tokens']} tok @ {row['tok_s'] or 0:.1f}/s  draft {row['draft_ok']}/{row['draft_n']} | {row['piece']}", flush=True)
        b.maybe_warm()
        time.sleep(0.5)
with open(out, "a") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
med = lambda k: st.median(r[k] for r in rows if r[k] is not None)
pie = sorted(r["piece_ms"] for r in rows)
print(f"SUMMARY {label}: n={len(rows)} first {med('first_ms'):.0f} ms, piece {med('piece_ms'):.0f} ms (p90 {pie[int(len(pie) * .9)]}), "
      f"end {med('end_ms'):.0f} ms, {med('tok_s'):.1f} tok/s, {med('tokens'):.0f} tokens, first sentence {med('first_sentence_words'):.0f} words",
      flush=True)
