"""Package an aligned audition from two full native 48 kHz stereo renders."""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path

import numpy as np
from scipy.signal import correlate

RATE = 48000
FULL = 10368023
WINDOWS = ((0, 16), (164, 180))
GAP = 28800
FADE = 240


def command(args, data=None):
    return subprocess.run(args, input=data, capture_output=True, check=True)


def meter(x):
    proc = command(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(RATE),
                    "-ac", "2", "-i", "-", "-af", "loudnorm=I=-19:TP=-3:LRA=11:print_format=json",
                    "-f", "null", "-"], x.astype("<f4").tobytes())
    stats = json.loads(re.search(rb'\{[^{}]+"input_i"[^{}]+\}', proc.stderr).group())
    return {"LUFS": float(stats["input_i"]), "dBTP": float(stats["input_tp"])}


def windows(path):
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()) != (RATE, 2, 2, FULL):
            raise ValueError(f"{path}: full 48 kHz stereo native PCM16 render required")
        out = []
        fade = .5 - .5*np.cos(np.linspace(0, np.pi, FADE))
        for start, stop in WINDOWS:
            wav.setpos(start * RATE)
            x = np.frombuffer(wav.readframes((stop-start)*RATE), "<i2").reshape(-1, 2)/32768.
            x[:FADE] *= fade[:,None]
            x[-FADE:] *= fade[::-1,None]
            out.append(x)
        return out


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(path, exact, parts):
    probe = json.loads(command(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_streams",
                                "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate,bits_per_raw_sample",
                                "-of", "json", str(path)]).stdout)["streams"][0]
    assert (int(probe["sample_rate"]), probe["channels"]) == (RATE, 2)
    raw = command(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s32le", "-"]).stdout
    integer = np.frombuffer(raw, "<i4").reshape(-1,2)
    if integer.shape != exact.shape:
        raise ValueError(f"{path}: decoded length differs")
    if path.suffix==".flac":
        if not np.array_equal(integer, exact):
            raise ValueError("FLAC differs from integer master")
    else:
        if int(probe["bit_rate"])!=320000:
            raise ValueError("not 320 kb/s")
        sizes = command(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                         "packet=size", "-of", "csv=p=0", str(path)]).stdout.decode().splitlines()
        if {int(s.split(",")[0]) for s in sizes if s and s.split(",")[0].isdigit()}!={960}:
            raise ValueError("non-CBR MPEG packets")
    x = integer.astype(float)/2147483648
    comparison = []
    for lo,hi in parts:
        # Absolute gapless delay in each excerpt, on both channels. Test the first
        # two non-boundary seconds against a +-1152 sample search in decoded audio.
        lags=[]
        for ch in range(2):
            pos = lo + 2*RATE
            source = exact[pos:pos+RATE*2,ch].astype(float)/2147483648
            result = correlate(x[pos-1152:pos+RATE*2+1152,ch], source, mode="valid", method="fft")
            lags.append(int(np.argmax(result))-1152)
        if lags != [0,0]:
            raise ValueError(f"gapless alignment failed: {lags}")
        comparison.append(dict(**meter(x[lo:hi]), lag_frames_lr=lags))
    return dict(codec=probe["codec_name"], decoded_frames=len(x), sha256=digest(path),
                bytes=path.stat().st_size, whole=meter(x), excerpts=comparison)


def publish(a, b, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    inputs = [windows(a), windows(b)]
    meters = [[meter(x) for x in side] for side in inputs]
    # One common target for all, and >=3 dB of intersample headroom. Loudnorm
    # supplies meters only; no compressor, limiter or dynamic level correction.
    target = float(np.floor(100*min([-19.]+[v["LUFS"]-v["dBTP"]-3. for side in meters for v in side]))/100)
    size = (WINDOWS[0][1]-WINDOWS[0][0])*RATE
    size2 = (WINDOWS[1][1]-WINDOWS[1][0])*RATE
    parts = [(0,size), (size+GAP,size+GAP+size2)]
    report = dict(rate=RATE, channels=2, decoded_frames=parts[-1][-1], gap_frames=GAP,
                  source_sample_ranges=[[s*RATE,e*RATE] for s,e in WINDOWS],
                  target_LUFS=target, native_pre_gain=meters, fade_frames=FADE,
                  encoder=command(["ffmpeg","-version"]).stdout.decode().splitlines()[0],
                  attribution="Sopho by paniq, fr-062: the cube, CC BY-SA 3.0; procedural adaptations by nodewerk.",
                  files={})
    with tempfile.TemporaryDirectory() as tmp:
        for i,name in enumerate(("A-current","B-candidate")):
            gains = [target-r["LUFS"] for r in meters[i]]
            seg = [x*10**(g/20) for x,g in zip(inputs[i],gains)]
            pcm = np.concatenate([seg[0],np.zeros((GAP,2)),seg[1]])
            exact = (np.rint(pcm*(2**23)).astype("<i4") << 8)
            master = Path(tmp)/"master.wav"
            command(["ffmpeg","-nostdin","-y","-v","error","-f","s32le","-ar",str(RATE),"-ac","2",
                     "-i","-","-c:a","pcm_s24le",str(master)],exact.tobytes())
            opts={"mp3":["-c:a","libmp3lame","-b:a","320k","-joint_stereo","0","-write_xing","1"],
                  "flac":["-c:a","flac","-sample_fmt","s32","-compression_level","8"]}
            for ext,args in opts.items():
                dest=outdir/(name+"."+ext)
                command(["ffmpeg","-nostdin","-y","-v","error","-i",str(master),"-map_metadata","-1",*args,str(dest)])
                measured=verify(dest,exact,parts)
                measured["gain_dB"]=[round(v,2) for v in gains]
                if max(v["dBTP"] for v in measured["excerpts"])>-1. or measured["whole"]["dBTP"]>-1.:
                    raise ValueError(f"{dest}: insufficient headroom")
                report["files"][dest.name]=measured
        for ext,tolerance in [("flac",.12),("mp3",.30)]:
            sides=[report["files"][n+"."+ext]["excerpts"] for n in ("A-current","B-candidate")]
            if any(abs(x["LUFS"]-y["LUFS"])>tolerance for x,y in zip(*sides)):
                raise ValueError(f"{ext}: A/B loudness mismatch")
    (outdir/"measurements.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    (outdir/"README.txt").write_text(
        "NODEWERK / SOPHO: A/B listening test\n\n"
        "A-current: accepted production synth. B-candidate: experimental procedural synth.\n"
        "Use either pair (MP3 or FLAC). Do not use player normalization, shuffle or crossfade.\n"
        "0:00-0:16: opening; 0.6s silence; 0:16.6-0:32.6: dense excerpt from 2:44-3:00.\n"
        "Compare drum attack and width, bass stability, and high-end fizz. Production remains A.\n"
        "Each excerpt was cut from a complete 48 kHz stereo native render and constant-gain matched.\n"
        "MP3: LAME 320 kb/s CBR independent stereo. FLAC: 24-bit lossless from same PCM master.\n"
        "Source composition: Sopho by paniq (fr-062: the cube, Farbrausch).\n"
        "https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube\n"
        "These independently synthesized adaptations are distributed under CC BY-SA 3.0.\n"
        "https://creativecommons.org/licenses/by-sa/3.0/\n"
        "No original recording is included. See measurements.json for exact per-excerpt levels.\n",encoding="utf-8")
    with zipfile.ZipFile(outdir/"NW20-Sopho-AB.zip","w") as archive:
        for filename in sorted([*report["files"],"README.txt","measurements.json"]):
            info = zipfile.ZipInfo(filename, date_time=(2026,1,1,0,0,0))
            archive.writestr(info,(outdir/filename).read_bytes())
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("outdir",type=Path)
    args=parser.parse_args()
    publish(args.baseline,args.candidate,args.outdir)
