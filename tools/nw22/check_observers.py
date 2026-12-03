"""Optional SciPy gate in the delivery workflow; not a dependency of portable tests."""
import json
from pathlib import Path
import numpy as np
from articulation import ROOT,compile_patch
from measure import RATE,WINDOWS,measure,phrase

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

    # A loud NEW onset just outside an authored gate must not leak into either
    # spectral estimate; tail-energy is intentionally a separate observation.
    t=np.arange(10000);note=dict(tick=800,gate=4800,midi=45,velocity=500,legato=False)
    off=note["tick"]+note["gate"]
    baseline=.01*np.sin(2*np.pi*440*t/RATE)
    def observations(y):
        return phrase(np.stack([y,y],axis=-1),[note],0)[0]
    before=observations(baseline)
    after=baseline.copy();after[off:off+500]+=.95*np.sin(2*np.pi*1680*t[:500]/RATE)
    outside=observations(after)
    assert np.array_equal(before[:3],outside[:3]) and outside[3]>before[3]+10
    inside=baseline.copy();inside[off-1536:off]+=.8*np.sin(2*np.pi*1280*t[:1536]/RATE)
    assert observations(inside)[2]!=before[2]  # positive control: movement inside the gate is detected
    # Count movement only when a genuinely independent second window fits.
    note["gate"]=3072
    assert np.isfinite(observations(baseline)[1:3]).all()
    note["gate"]=3071
    assert np.isnan(observations(baseline)[2])
    note["gate"]=1600
    assert np.isnan(observations(baseline)[2])
    note["gate"]=1536
    one=observations(baseline);assert np.isfinite(one[1]) and np.isnan(one[2])
    note["gate"]=1535
    neither=observations(baseline);assert np.isnan(neither[1:3]).all()

if __name__=="__main__":main()
