"""Opt-in NW-20 Sopho experiment: sparse editable partial and coloured-noise controls.

No waveform, measured phase carrier, stems, sampled percussion or Ogg bytes enter
a candidate. Analysis runs offline. Clocks and gapless interpolation use 48 kHz
source samples. NWAB is an experimental sidecar, not an NWAS version.
"""
import json
import math
import struct
from pathlib import Path

import numpy as np

RATE = 48000
TONE_HOP = 960
NOISE_HOP = 240
SLOTS = 48
# Short windows retain drum attack timing; the decay follows the falling band energy.
BANDS = [(65, 200), (200, 520), (520, 1350), (1350, 3300), (3300, 6200),
         (6200, 10500), (10500, 20500)]
LEVEL = 32768
MAX_TONES = 22
# Maximum row count and score bounds match the native opt-in reader.
MAX_FRAMES = RATE * 600


def _window(x, tick, n):
    left = tick - n // 2
    frame = np.zeros((n, 2), dtype=np.float64)
    lo, hi = max(0, left), min(len(x), left+n)
    if lo < hi:
        frame[lo-left:hi-left] = x[lo:hi]
    return frame


def _peaks(spec, n, win):
    mag = abs(spec) * (2 / win.sum())
    mx = np.sqrt(np.square(mag).sum(axis=1))
    candidates = []
    # Independent low, middle, high quotas reserve bass while allowing crowded
    # harmonics well above the old 5 kHz ceiling. The floor is relative AND absolute.
    for low, high, quota in ((35, 280, 5), (280, 2000, 9), (2000, 9500, 8)):
        ids = np.arange(max(1, math.ceil(low*n/RATE)), min(len(mx)-1, int(high*n/RATE)+1))
        if not len(ids):
            continue
        peaks = ids[(mx[ids] > mx[ids-1]) & (mx[ids] >= mx[ids+1])]
        peaks = peaks[mx[peaks] >= max(0.0025, mx.max()*0.017)]
        # Reject flat/mostly-noise maxima read as long-lived sinusoidal voices.
        for i in sorted(peaks, key=lambda ix: -mx[ix]):
            neighbours = mx[max(0, i-7):i+8]
            if mx[i] < np.median(neighbours)*2.1:
                continue
            left, centre, right = np.log(np.maximum(mx[i-1:i+2], 1e-12))
            q = np.clip(.5*(left-right)/(left-2*centre+right), -.5, .5)
            gain = mag[i] * np.exp(-.25*(left-right)*q)
            # Interchannel phase is spatial information; absolute Fourier phase is
            # never retained. New oscillators start from a deterministic phase.
            relative = np.angle(spec[i,1]*np.conj(spec[i,0])) / (2*np.pi)
            candidates.append(((i+q)*RATE/n, *gain, relative))
            quota -= 1
            if quota == 0:
                break
    return candidates


def _assign(previous, peaks):
    # Match sustained components by joint frequency/location cost. No hard
    # amplitude threshold: swells and decays don't restart the oscillator.
    pairs = []
    for slot, old in previous.items():
        for j, p in enumerate(peaks):
            distance = abs(p[0]-old[0])
            limit = max(17., .053*old[0])
            if distance <= limit:
                old_pan = old[2] / max(1e-9,old[1]+old[2])
                pan = p[2] / max(1e-9,p[1]+p[2])
                pairs.append((distance/limit + .18*abs(pan-old_pan),slot,j))
    fresh, used = {}, set()
    for _, slot, j in sorted(pairs):
        if slot not in fresh and j not in used:
            fresh[slot] = peaks[j]
            used.add(j)
    # A dying track and a new one must crossfade, not share one lane and glide.
    free = iter(s for s in range(SLOTS) if s not in previous and s not in fresh)
    for j, p in enumerate(peaks):
        if j not in used:
            fresh[next(free)] = p
    return fresh


def _quant_amp(x):
    return int(np.clip(np.rint(x*LEVEL), 0, 65535))


def analyse(x, duration):
    if not 0 < duration <= MAX_FRAMES:
        raise ValueError("invalid timeline")
    if abs(len(x)-duration) > RATE//10:
        raise ValueError("reference does not match the film timeline")
    if x.ndim != 2 or x.shape[1] != 2:
        raise ValueError("stereo analysis required")
    # The pinned 44.1 kHz master ends 1,539 resampled frames before the graph.
    # Keep the film clock exact; do not time-stretch or loop the source.
    x = x[:duration] if len(x)>=duration else np.pad(x,((0,duration-len(x)),(0,0)))
    nt = (duration+TONE_HOP-1)//TONE_HOP+1
    nn = (duration+NOISE_HOP-1)//NOISE_HOP+1
    previous, tonal = {}, []
    # Sum predicted stationary tonal powers per band for the residual estimator.
    powers = np.zeros((nt,len(BANDS),2))
    nw = 3072
    win = np.hanning(nw)
    for row in range(nt):
        tick = row*TONE_HOP
        spec = np.fft.rfft(_window(x,tick,nw)*win[:,None], n=4096, axis=0)
        peaks = _peaks(spec,4096,win) if tick < duration else []
        previous = _assign(previous,peaks)
        tonal.append([[slot,round(f*1000),_quant_amp(l),_quant_amp(r),
                       int(np.clip(round(delta*65536),-32768,32767))]
                      for slot,(f,l,r,delta) in sorted(previous.items())])
        for f,l,r,_ in previous.values():
            # Distribute boundary tones over the short Hann analysis lobe.
            for j,(lo,hi) in enumerate(BANDS):
                u=lambda z: min(1.,max(0.,(z-f+90)/180))
                w=.5*(u(hi)-u(lo))
                powers[row,j,0] += w*l*l
                powers[row,j,1] += w*r*r
    noise = []
    n = 768
    win = np.hanning(n)
    bins = np.fft.rfftfreq(n,1/RATE)
    ranges=[np.flatnonzero((bins>=lo)&(bins<hi)) for lo,hi in BANDS]
    factor = 2./(n*sum(win*win))
    smooth = np.zeros((len(BANDS),2))
    corr = np.zeros(len(BANDS))
    # Process bounded batches. This avoids allocating a full-song spectrogram.
    for begin in range(0,nn,240):
        rows = np.arange(begin,min(begin+240,nn))
        frame = np.stack([_window(x,int(i)*NOISE_HOP,n) for i in rows])
        spectra = np.fft.rfft(frame*win[None,:,None],axis=1)
        p = np.abs(spectra)**2*factor
        cross = (spectra[:,:,0]*np.conj(spectra[:,:,1])).real*factor
        energy = np.stack([p[:,ix].sum(1) for ix in ranges],1)
        co = np.stack([cross[:,ix].sum(1) for ix in ranges],1)
        t = rows*NOISE_HOP/TONE_HOP
        lo = np.minimum(t.astype(int),nt-1)
        hi = np.minimum(lo+1,nt-1)
        w=(t-lo)[:,None,None]
        tone_power = powers[lo]*(1-w)+powers[hi]*w
        residual = np.sqrt(np.maximum(0,energy-tone_power))
        # Deliberately keep some harmonic energy unmodelled rather than replacing
        # a missing tonal peak in the bass with loud rumble.
        residual *= np.array([.22,.37,.45,.65,.82,.95,.95])[None,:,None]
        signed = np.clip(co/np.sqrt(energy[:,:,0]*energy[:,:,1]+1e-20),-.98,.98)
        for k in range(len(rows)):
            # One control per 5ms. Follow increases quickly; releases vary by band
            # (~8ms high hats, ~22ms low drums); independent stereo band envelopes.
            release = np.linspace(.21,.48,len(BANDS))[:,None]
            smooth += np.where(residual[k]>=smooth,.90,release)*(residual[k]-smooth)
            corr += .32*(signed[k]-corr)
            gain=np.rint(np.clip(smooth*LEVEL,0,65535)).astype(int)
            noise.append([[int(l),int(r),int(round(v*32767))]
                          for (l,r),v in zip(gain,corr)])
    return dict(format="nodewerk.experimental-partials",version=1,rate=RATE,
                frames=duration,tone_hop=TONE_HOP,noise_hop=NOISE_HOP,slots=SLOTS,
                bands=BANDS,units={"frequency":"millihertz","level":"Q15 amplitude","panPhase":"signed Q16 turns","correlation":"signed Q15"},
                tone_keys=tonal,noise_keys=noise)


def compile_bank(score):
    if (score["format"], score["version"],score["rate"]) != ("nodewerk.experimental-partials",1,RATE):
        raise ValueError("unexpected experiment")
    frames,th,nh,slots = (score[k] for k in ("frames","tone_hop","noise_hop","slots"))
    if not 0<frames<=MAX_FRAMES or (th,nh,slots)!=(TONE_HOP,NOISE_HOP,SLOTS):
        raise ValueError("invalid experiment timing")
    tones, noise, bands = (score[k] for k in ("tone_keys","noise_keys","bands"))
    if len(tones)!=(frames+th-1)//th+1 or len(noise)!=(frames+nh-1)//nh+1 or not 1<=len(bands)<=8:
        raise ValueError("invalid experiment shape")
    b=bytearray(struct.pack("<4s8I",b"NWAB",1,RATE,frames,th,nh,slots,len(bands),len(tones)))
    b.extend(struct.pack("<I",len(noise)))
    for low,high in bands:
        if not 20<=low<high<=22000: raise ValueError("invalid noise band")
        b.extend(struct.pack("<HH",low,high))
    for row in tones:
        if len(row)>MAX_TONES or len({v[0] for v in row})!=len(row):
            raise ValueError("invalid tonal controls")
        b.append(len(row))
        for slot,f,l,r,phi in row:
            if not 0<=slot<slots or not 20000<=f<=20000000: raise ValueError("invalid oscillator")
            b.extend(struct.pack("<BIHHh",slot,f,l,r,phi))
    for row in noise:
        if len(row)!=len(bands): raise ValueError("invalid noise controls")
        for l,r,c in row: b.extend(struct.pack("<HHh",l,r,c))
    return bytes(b)


def write_editable(path,score):
    # One row per analysis keyframe, easy to diff and hand-edit.
    head=dict(score,tone_keys="TONAL_ROWS",noise_keys="NOISE_ROWS")
    s=json.dumps(head,indent=2)
    for token,key in (("TONAL_ROWS","tone_keys"),("NOISE_ROWS","noise_keys")):
        s=s.replace('"'+token+'"', '[\n'+',\n'.join(json.dumps(row,separators=(',',':')) for row in score[key])+'\n]')
    Path(path).write_bytes((s+'\n').encode('utf-8'))
