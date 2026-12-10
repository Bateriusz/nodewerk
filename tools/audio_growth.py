"""Generate matched sparse scores for the native fixtures/audio/profile.cpp callback benchmark."""
import argparse
from pathlib import Path
import subprocess
import nw13_audio
import film_fragments

def run(out,profile):
    out.mkdir(parents=True,exist_ok=True)
    doc=film_fragments.documents("umbra")[-1]
    for total in (65,1024,10000):
        first=film_fragments.note("anchor",0,48000,110000,"pulse-core",.8)
        notes=[first]+[dict(first,id=str(i),tick=50000+i*32,duration=8) for i in range(total-1)]
        song={**doc,"duration_ticks":100000+total*32,"patterns":[],"tracks":[{"id":"anchor","bus":"music","notes":notes}],
              "automation":[],"budget":{"max_voices":1,"max_memory_bytes":16*1024**2}}
        path=out/f"sparse-{total}.nwas";path.write_bytes(nw13_audio.compile_to_nwas(song))
        subprocess.run([str(profile.resolve()),str(path)],check=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",required=True,type=Path);p.add_argument("--profile",required=True,type=Path)
    a=p.parse_args();run(a.out,a.profile)
