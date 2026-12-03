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
    # Static estimate of each articulated pitch in a constrained semitone band:
    # mix observations, not the MIDI notes themselves, enter the comparison.
    for e in notes:
        t=e["tick"]-lo
        if not (0<=t<len(pcm)-8000):continue
        f0=440*2**((e["midi"]-69)/12)
        mono=pcm[t:t+8000].mean(1)
        def spec_at(at):
            v=mono[at:at+1536]*np.hanning(1536)
            return np.abs(np.fft.rfft(v,8192))
        def peak(x):
            f=np.arange(len(x))*RATE/8192
            mask=(f>=max(180,2*f0))&(f<2400)
            return f[mask][np.argmax(x[mask])]
        z=spec_at(200);z2=spec_at(max(300,e["gate"]-1200))
        f=np.arange(len(z))*RATE/8192
        freqs=f0*2**(np.arange(-6,7)/12)
        res=sum(np.interp(freqs*k,f,z)/np.sqrt(k) for k in range(1,7))
        pitch=freqs[np.argmax(res)]
        mid=mono[e["gate"]//3:e["gate"]*2//3]
        tail=mono[e["gate"]:e["gate"]+500]
        ratio=10*np.log10((np.mean(tail*tail)+1e-12)/(np.mean(mid*mid)+1e-12))
        values.append([pitch,peak(z),peak(z2),ratio,t])
    return np.array(values)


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
    return np.array(v)


def measure(ref,render,score):
    out=[]
    for (lo,hi),a,b in zip(WINDOWS,ref,render):
        r=phrase(a,score["notes"],lo*RATE);c=phrase(b,score["notes"],lo*RATE)
        h=hit_series(a,score["hits"],lo*RATE);g=hit_series(b,score["hits"],lo*RATE)
        def mae(v):return round(float(np.mean(abs(v))),3)
        intv=lambda f:1200*np.diff(np.log2(f))[np.diff(r[:,4])<RATE/4]
        def band(ix):return dict(n=len(h[ix]),onset_ms_MAE=mae(h[ix,0]-g[ix,0]),
                                  late_early_body_dB_MAE=mae(h[ix,1]-g[ix,1]))
        # Two actual, differently accented occurrences kept beside aggregate metrics.
        sample_ids=[int(np.argmax(h[::2,3]))*2,int(np.argmin(h[1::2,3]))*2+1]
        examples=[dict(tick=int(h[i,2]),velocity=int(h[i,3]),reference_onset_ms=h[i,0],
                       render_onset_ms=g[i,0],reference_decay_dB=round(float(h[i,1]),3),
                       render_decay_dB=round(float(g[i,1]),3)) for i in sample_ids]
        out.append(dict(hit_examples=examples,seconds=[lo,hi],reference=balance(a),render=balance(b),notes=len(r),
            pitch_interval_cents_MAE=mae(intv(r[:,0])-intv(c[:,0])),
            resonant_peak_movement_cents_MAE=mae(1200*np.log2(r[:,2]*c[:,1]/(r[:,1]*c[:,2]))),
            gate_tail_dB_MAE=mae(r[:,3]-c[:,3]),representative_hits=band(slice(None,None,2)),
            alternate_hits=band(slice(1,None,2))))
    return out
