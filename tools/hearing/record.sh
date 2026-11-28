#!/bin/bash
# record.sh <tag> <voice|-> <nlines>: the Mac says each line of lines.txt and every toy's raw mic is saved (<tag>/NN-<toy>.wav).
# The brain needs SENTIENT_DEBUG_RECORD=1 (the /tap.wav endpoint); its mics are muted meanwhile, so no toy answers.
# Recordings are synthetic voices only. Keep them out of git (docs/private/ is ignored).
J=sentient@sentient-jetson.local; S="-o ControlMaster=auto -o ControlPath=/tmp/cm-%r@%h -o ControlPersist=120"
tag=$1; v=$2; n=$3
ssh $S $J "curl -s -X POST 'localhost:8080/mute?on=1' >/dev/null; rm -rf /tmp/cap/$tag; mkdir -p /tmp/cap/$tag"
mkdir -p $tag; head -$n "$(dirname "$0")/lines.txt" > $tag/lines.txt
i=0
while IFS= read -r l; do i=$((i+1)); k=$(printf %02d $i)
  if [ "$v" = - ]; then say -r 165 "$l"; else say -v "$v" -r 165 "$l"; fi
  sleep 0.9
  ssh $S $J "for t in dyno sage penny; do curl -s -o /tmp/cap/$tag/$k-\$t.wav 'localhost:8080/tap.wav?toy='\$t'&sec=7' & done; wait" </dev/null
  sleep 0.6
done < $tag/lines.txt
scp -q $S $J:/tmp/cap/$tag/*.wav $tag/
echo done $tag $(ls $tag | wc -l)
