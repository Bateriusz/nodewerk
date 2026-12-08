"""Reproduce the opt-in A/B from a pinned, separately supplied original; never publish that input."""
import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE_SHA = "ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77"
sys.path.insert(0,str(ROOT/"tools"))
import nw13_audio
import reconstruct_score
import sopho_listening
import sopho_trajectory


def build(reference, work, output):
    if output.exists() and any(output.iterdir()):
        raise ValueError("the audition delivery directory must be empty")
    if output.resolve()==work.resolve() or output.resolve() in work.resolve().parents:
        raise ValueError("scratch files must not be in the delivery directory")
    work.mkdir(parents=True,exist_ok=True)
    t=time.monotonic()
    for tool in ("c++","git","ffmpeg","ffprobe"):
        if shutil.which(tool) is None:
            raise ValueError(f"missing audition dependency: {tool}")
    # Explicit archival attribution and hashes refer to inputs, never to audio samples.
    exe=work/"nw_audio_offline"
    subprocess.run(["c++","-std=c++20","-O3","-DNDEBUG","-I",str(ROOT/"src"),
                    str(ROOT/"src/audio/procedural_audio.cpp"),str(ROOT/"fixtures/audio/offline.cpp"),"-o",str(exe)],check=True)
    song=json.loads((ROOT/"productions/nw20/the_cube.song.json").read_text(encoding="utf-8"))
    a=work/"A.nwas"
    a.write_bytes(nw13_audio.compile_to_nwas(song))
    if hashlib.sha256(a.read_bytes()).hexdigest()!=BASELINE_SHA:
        raise ValueError("accepted production A has changed; do not silently relabel it")
    subprocess.run([exe,a,work/"A.wav",work/"A.csv"],check=True)
    analysis_start=time.monotonic()
    decoded=reconstruct_score.decode(reference) # validates pinned Ogg before passing it to FFmpeg
    timeline=json.loads((ROOT/"docs/nw20/timeline.json").read_text(encoding="utf-8"))
    score=sopho_trajectory.analyse(decoded,timeline["durationTicks"])
    sopho_trajectory.write_editable(work/"B.json",score)
    b=work/"B.nwab"
    b.write_bytes(sopho_trajectory.compile_bank(score))
    print("B analysis and bank: %.2fs"%(time.monotonic()-analysis_start),flush=True)
    subprocess.run([exe,"--trajectory",b,work/"B.wav",work/"B.csv"],check=True)
    if (work/"A.csv").read_bytes()!=(work/"B.csv").read_bytes():
        raise ValueError("native sample/tick plans differ")
    sopho_listening.publish(work/"A.wav",work/"B.wav",output)
    # The four files / receipt ship through artifact upload; keep local convenience
    # ZIP separate from the allowlisted CI files; gzip the editable non-waveform score.
    shutil.move(str(output/"NW20-Sopho-AB.zip"),str(work/"NW20-Sopho-AB.zip"))
    with (work/"B.json").open("rb") as src, (output/"B-editable-score.json.gz").open("wb") as target:
        with gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as compressed:
            shutil.copyfileobj(src,compressed)
    sha=lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    receipt={"source_commit":subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
             "source_repository":"https://github.com/Bateriusz/nodewerk",
             "reference":"https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube",
             "reference_sha256":reconstruct_score.SHA256,"default_nwas_sha256":sha(a),
             "candidate_bank_sha256":sha(b),"candidate_bank_bytes":b.stat().st_size,
             "candidate_editable_json_sha256":sha(work/"B.json"),
             "sample_plan_sha256":sha(work/"A.csv"),
             "reproduce":"python tools/nw20/build_sopho_audition.py --reference /path/to/sopho.ogg --work build/audio-scratch --out build/audio-delivery",
             "files":{path.name:sha(path) for path in sorted(output.iterdir())}}
    (output/"provenance.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
    print("Full native audition export: %.2fs"%(time.monotonic()-t),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    build(a.reference.resolve(),a.work.resolve(),a.out.resolve())
