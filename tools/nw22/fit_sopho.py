"""Offline-only, deliberately low-dimensional transcription of two passages.

The result is an editable interpretation of a stereo mix, not recovered stems
or a claim about a particular instrument. No audio or FFT frames are stored.
"""
import argparse
import json
import sys
from pathlib import Path
import numpy as np
from scipy.signal import butter, find_peaks, sosfilt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/nw20"))
from reconstruct_score import decode, RATE

HOP = 240
SCORE_END = 10368023
# The graph runs 504 beats in just over 216 seconds. Use a rational clock,
# not a rounded number of samples per sixteenth: long-term offsets matter.
STEP = RATE * 60 / 140 / 4
# Two editable accents/patterns, both inside the requested auditions.
PHRASES = [(4.28, 8.57), (164.0, 172.0), (174.0, 178.0)]
DRUM_RANGES = [(9.7, 15.99), (164.0, 179.85)]


def feature(pcm, tick):
    n = 4096
    frame = pcm[tick:tick+n].mean(1)
    if len(frame) != n:
        raise ValueError("short reference window")
    spec = np.abs(np.fft.rfft(frame*np.hanning(n), n=16384))
    hz = np.arange(len(spec)) * RATE / 16384
    # Ignore the very bottom octave of the kick. Pick stable pitched ladders
    # of 2..8 partials, with penalties for bright inter-harmonic energy.
    mids = np.arange(33, 54)
    freq = 440.0 * 2**((mids-69)/12)
    strength = np.zeros(len(freq))
    for k in range(2, 9):
        center = np.interp(k*freq, hz, spec)
        flank = (np.interp((k-.45)*freq, hz, spec) + np.interp((k+.45)*freq, hz, spec))/2
        strength += np.maximum(0, center-flank) / np.sqrt(k)
    j = int(np.argmax(strength))
    return int(mids[j]), float(strength[j])


def bass_notes(pcm, lo, hi):
    starts = [int(round(i*STEP)) for i in range(int(np.ceil(lo*RATE/STEP)),int(hi*RATE/STEP))]
    data = [feature(pcm,t+int(.012*RATE)) for t in starts]
    scale = max(np.percentile([s for _,s in data],90), 1e-8)
    out = []
    for i,(start,(pitch,strength)) in enumerate(zip(starts,data)):
        stop = int(round(round(start/STEP+1)*STEP))
        # Deliberately leave room on quiet notes. Adjacent loud different
        # pitches can be joined by an editable portamento instead of a retrigger.
        vel = int(np.clip(round(800*strength/scale),180,1000))
        joined = bool(i and out[-1]["velocity"]>=690 and vel>=550 and 0<abs(pitch-data[i-1][0])<=7)
        if joined:
            out[-1]["gate"] = start-out[-1]["tick"]
        out.append(dict(tick=start,gate=int((stop-start)*(.65+.26*vel/1000)),midi=pitch,
                        velocity=vel,legato=joined))
    return out


def hits(pcm,lo,hi):
    # Detect rising energy in the body and short noisy attack separately.
    # No waveform, FFT phase or per-sample envelope enters the arrangement.
    t=round(lo*RATE)
    x=pcm[t:round(hi*RATE)].mean(1)
    n=len(x)//HOP
    energy=[]
    for freqs in ((40,165),(1400,6000)):
        y=sosfilt(butter(3,freqs,fs=RATE,btype="bandpass",output="sos"),x)
        energy.append(np.sqrt(np.mean(y[:n*HOP].reshape(n,HOP)**2,axis=1)))
    low,high=energy
    slope=np.maximum(0,low-np.r_[low[:3],low[:-3]])
    noisy=np.maximum(0,high-np.r_[high[:2],high[:-2]])
    power=slope+np.minimum(noisy,.14)*.3
    indices,_=find_peaks(power,distance=22,prominence=max(.018,np.percentile(power,72)*.75))
    cap=max(np.percentile(power[indices],90),.01) if len(indices) else 1.
    return [dict(tick=t+max(0,int(j)-2)*HOP,velocity=int(np.clip(round(850*power[j]/cap),220,1000))) for j in indices]


def fit(pcm):
    return dict(format="nw22.articulation",version=1,frames=SCORE_END,rate=RATE,
                residual_gain_milli=[1000,1000,980,970,940,690,680],
                # Scale excess agreement toward zero only on the middle/top bands.
                correlation_milli=[860,770,760,680,600,550,550],
                bass=dict(wave="saw",level=85,cutoff_hz=620,sweep_hz=370,resonance_q100=145,
                          decay=3200,release=630,slide=950,partial_reduction_milli=200),
                drum=dict(level=210,start_hz=164,end_hz=50,pitch_decay=760,body_decay=1750,
                          noise_hz=2100,noise_decay=575,noise_mix=330,attack=38,
                          residual_reduction_milli=280),
                notes=[n for lo,hi in PHRASES for n in bass_notes(pcm,lo,hi)],
                hits=[e for lo,hi in DRUM_RANGES for e in hits(pcm,lo,hi)])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    a.out.write_text(json.dumps(fit(decode(a.reference)),indent=2)+"\n",encoding="utf-8")
