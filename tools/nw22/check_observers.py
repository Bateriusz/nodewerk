"""Optional SciPy gate in the delivery workflow; not a dependency of portable tests."""
import json
from pathlib import Path
import numpy as np
from articulation import ROOT,compile_patch
from measure import RATE,WINDOWS,measure

def main():
    s=json.loads((ROOT/"productions/nw22/sopho-candidate.json").read_bytes())
    # Long/high note at the opening; a single hit; a valid one-tick note near
    # the edge. The second excerpt deliberately contains no authored events.
    s["notes"]=[dict(tick=1200,gate=48000,midi=102,velocity=500,legato=False),
                dict(tick=16*RATE-3,gate=1,midi=16,velocity=900,legato=False)]
    s["hits"]=[dict(tick=3200,velocity=600)]
    compile_patch(s,"candidate")
    pcm=np.sin(np.arange(16*RATE)/15.)[:,None]*np.ones((1,2))
    ref=[pcm for _ in WINDOWS]
    first,empty=measure(ref,ref,s)
    assert first["notes"]==2 and first["gate_tails"]==1 and first["peak_movements"]==0
    assert first["resonant_peak_movement_cents_MAE"] is None and first["pitch_intervals"]==0
    assert len(first["hit_examples"])==1 and first["alternate_hits"]["onset_ms_MAE"] is None
    assert not empty["notes"] and empty["gate_tail_dB_MAE"] is None and not empty["hit_examples"]
    json.dumps([first,empty],allow_nan=False)
    s["notes"]=[];s["hits"]=[]
    assert all(x["notes"]==0 and x["representative_hits"]["n"]==0 for x in measure(ref,ref,s))

if __name__=="__main__":main()
