"""Reply lag by stage from the brain's log.  journalctl -u sentient-brain --since <time> | grep 'latency: ' | sed 's/.*latency: //' > lat.txt; python latsum.py lat.txt"""
import ast, sys, statistics as st
rows=[ast.literal_eval(l) for l in open(sys.argv[1]) if l.strip()]
sp=[r for r in rows if r["source"]=="speech" and "first_line_ready_ms" in r["milestones_ms"] and "atom_first_sample_ms" in r["milestones_ms"]]
print("turns", len(rows), "speech turns with a reply", len(sp))
keys=["utterance_ready_ms","arbitrate_done_ms","turn_started_ms","stt_done_ms","first_model_text_ms","first_line_ready_ms","first_pcm_ready_ms","first_audio_post_ms","atom_first_sample_ms"]
for k in keys:
    v=sorted(r["milestones_ms"][k] for r in sp if k in r["milestones_ms"])
    if v: print(f"{k:24} median {st.median(v):7.0f}  p90 {v[int(len(v)*.9)]:7.0f}  n={len(v)}")
d=lambda a,b:[r["milestones_ms"][b]-r["milestones_ms"][a] for r in sp if a in r["milestones_ms"] and b in r["milestones_ms"]]
for a,b in [("turn_started_ms","stt_done_ms"),("stt_done_ms","first_model_text_ms"),("turn_started_ms","first_model_text_ms"),("first_model_text_ms","first_line_ready_ms"),("first_line_ready_ms","first_pcm_ready_ms"),("first_pcm_ready_ms","atom_first_sample_ms")]:
    v=d(a,b)
    if v: print(f"  {a[:-3]:20} -> {b[:-3]:20} median {st.median(v):6.0f}  max {max(v):6.0f}")
