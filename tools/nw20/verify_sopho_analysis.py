"""Synthetic authoring regression for the opt-in A/B workflow (no reference needed)."""
import json
import tempfile
from pathlib import Path


def check(tmp_path):
    import numpy as np
    import sopho_trajectory as exp
    rate, duration = exp.RATE, 12000
    t = np.arange(duration) / rate
    env = np.linspace(.25, .6, duration)
    x = np.column_stack([env*np.sin(2*np.pi*440*t), env*.5*np.sin(2*np.pi*440*t+.4)])
    x[4000:4130,1] += .35 * np.random.default_rng(16).uniform(-1,1,130)
    controls = exp.analyse(x,duration)
    assert controls["frames"]==duration
    # Mid-range sustains keep the same oscillator through amplitude changes.
    rows = controls["tone_keys"][2:10]
    matched = [next(v for v in row if abs(v[1]-440000)<1000) for row in rows]
    assert len({v[0] for v in matched})==1 and matched[-1][2]>matched[0][2]
    assert all(v[4]>0 for v in matched)
    assert max(r[6][1] for r in controls["noise_keys"][15:20]) > max(r[6][0] for r in controls["noise_keys"][15:20])
    score=tmp_path/"edit.json"
    exp.write_editable(score,controls)
    raw=exp.compile_bank(json.loads(score.read_text()))
    assert raw == exp.compile_bank(controls)
    try:
        exp.analyse(x,duration+10000)
    except ValueError as err:
        assert "timeline" in str(err)
    else:
        raise AssertionError("an invalid source duration was accepted")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
    print("Synthetic stereo, continuity, timing, and editable control checks passed")
