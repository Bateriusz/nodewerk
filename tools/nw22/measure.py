"""Metrics on a stereo mixture, not ground-truth stems or gear identification."""
import numpy as np
from scipy.signal import butter, sosfilt, welch

RATE=48000
WINDOWS=((0,16),(164,180))


def balance(pcm):
    hz,p=welch(pcm,fs=RATE,nperseg=2048,axis=0)
    treble=p[(hz>=6000)&(hz<=18000)].sum()/max(p.sum(),1e-20)
    width=np.sqrt(np.mean(((pcm[:,0]-pcm[:,1])*.5)**2)/max(np.mean(pcm**2),1e-20))
    return dict(relative_treble_dB=round(float(10*np.log10(max(treble,1e-20))),3),
                side_over_all_rms=round(float(width),5))


def phrase(pcm,notes,lo):
    values=[]
    # Analyze the real editable gate against available excerpt data. A note
    # crossing an excerpt edge can have measurable pitch but no observable tail.
    mono=pcm.mean(1)
    f=np.fft.rfftfreq(8192,1/RATE)
    window=np.hanning(1536)
    for e in notes:
        t=e["tick"]-lo
        if not 0<=t<len(mono):continue
        gate=e["gate"]
        f0=440*2**((e["midi"]-69)/12)
        def spec_at(at):
            if at<0 or at+len(window)>gate:return None
            v=mono[t+at:t+at+len(window)]
            if len(v)!=len(window):return None
            return np.abs(np.fft.rfft(v*window,8192))
        def peak(x):
            mask=(f>=max(180,2*f0))&(f<2400)
            if x is None or not mask.any() or not x[mask].any():return np.nan
            return f[mask][np.argmax(x[mask])]
        # Select two nonoverlapping, complete analysis windows *inside* the gate.
        # Only the separate tail-energy metric below is allowed to see note-off.
        late=gate-len(window)
        early=min(200,max(0,late-len(window)))
        z=spec_at(early)
        z2=spec_at(late) if late>=early+len(window) else None
        pitch=np.nan
        if z is not None and z.any():
            freqs=f0*2**(np.arange(-6,7)/12)
            res=sum(np.interp(freqs*k,f,z)/np.sqrt(k) for k in range(1,7))
            if res.any():pitch=freqs[np.argmax(res)]
        ratio=np.nan
        if t+gate+500<=len(mono) and gate//3<gate*2//3:
            mid=mono[t+gate//3:t+gate*2//3];tail=mono[t+gate:t+gate+500]
            ratio=10*np.log10((np.mean(tail*tail)+1e-12)/(np.mean(mid*mid)+1e-12))
        values.append([pitch,peak(z),peak(z2),ratio,t])
    return np.asarray(values,dtype=float).reshape(-1,5)


def hit_series(pcm,hits,lo):
    low=sosfilt(butter(3,(40,220),fs=RATE,btype="bandpass",output="sos"),pcm.mean(1))
    v=[]
    for e in hits:
        i=e["tick"]-lo
        if i<720 or i+6240>len(pcm):continue
        env=np.sqrt(np.mean(low[i-720:i+6240].reshape(-1,120)**2,axis=1))
        attack=(np.argmax(np.diff(env)[:17])+1)*2.5-15
        decay=20*np.log10((np.mean(env[32:48])+1e-8)/(np.mean(env[8:18])+1e-8))
        v.append([attack,decay,e["tick"],e["velocity"]])
    return np.asarray(v,dtype=float).reshape(-1,4)


def measure(ref,render,score):
    out=[]
    for (lo,hi),a,b in zip(WINDOWS,ref,render):
        r=phrase(a,score["notes"],lo*RATE);c=phrase(b,score["notes"],lo*RATE)
        h=hit_series(a,score["hits"],lo*RATE);g=hit_series(b,score["hits"],lo*RATE)
        def mae(v):
            finite=v[np.isfinite(v)]
            return round(float(np.mean(abs(finite))),3) if len(finite) else None
        intv=lambda f:1200*np.diff(np.log2(f))[np.diff(r[:,4])<RATE/4]
        def band(ix):return dict(n=len(h[ix]),onset_ms_MAE=mae(h[ix,0]-g[ix,0]),
                                  late_early_body_dB_MAE=mae(h[ix,1]-g[ix,1]))
        # Two actual, differently accented occurrences kept beside aggregate metrics.
        sample_ids=[]
        for start,pick in [(0,np.argmax),(1,np.argmin)]:
            if len(h)>start: sample_ids.append(start+2*int(pick(h[start::2,3])))
        pitch_error=intv(r[:,0])-intv(c[:,0])
        peak_error=1200*np.log2(r[:,2]*c[:,1]/(r[:,1]*c[:,2]))
        gate_error=r[:,3]-c[:,3]
        examples=[dict(tick=int(h[i,2]),velocity=int(h[i,3]),reference_onset_ms=h[i,0],
                       render_onset_ms=g[i,0],reference_decay_dB=round(float(h[i,1]),3),
                       render_decay_dB=round(float(g[i,1]),3)) for i in sample_ids]
        out.append(dict(hit_examples=examples,seconds=[lo,hi],reference=balance(a),render=balance(b),notes=len(r),
            pitch_intervals=int(np.isfinite(pitch_error).sum()),peak_movements=int(np.isfinite(peak_error).sum()),
            gate_tails=int(np.isfinite(gate_error).sum()),pitch_interval_cents_MAE=mae(pitch_error),
            resonant_peak_movement_cents_MAE=mae(peak_error),gate_tail_dB_MAE=mae(gate_error),representative_hits=band(slice(None,None,2)),
            alternate_hits=band(slice(1,None,2))))
    return out
