# Open-ended improvement goals

For goals like "improve the audio" or "keep improving the replies" with no fixed end:

1. Run the **figure-it-out** skill (pstack) to set the playbook: write the score card and the stop rule before the
   first experiment.
2. Keep a decision trail with **show-me-your-work** (pstack): one row per experiment with what, why, evidence and
   result.
3. List experiments ranked by expected gain per hour. Research what comparable products do first (the **reframe**
   skill gives the terms). Cite only sources you opened.
4. One change per experiment, scored on the same set as the baseline. Keep it only if it wins on the score card and
   breaks nothing else (all unit tests, no new false stops, lag not worse).
5. When two fixes built on the same idea fail, test the idea itself (**principle-attack-the-premise**).
6. Contested design or a large change → **interrogate** (pstack) before merging.
7. After each kept change: commit, push, merge, deploy, requiet, update the doc and memory, then start the next
   experiment. Report to the user after each kept change and at the end, in numbers.
