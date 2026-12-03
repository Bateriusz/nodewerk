"""Stage exact approved B as reviewable, input-only chunks; authoring helper."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import audio_trajectory as a

APPROVED = "270c718729cad9ebb0d2d5a438615f4d6f2f63deef694c41404727b25c756c8a"


def write(source, folder):
    editable=json.loads(source.read_text(encoding="utf-8"))
    digest = sha256(a.compile_bank(editable)).hexdigest()
    if digest!=APPROVED:
        raise ValueError("editable score does not match the owner's approved B")
    total=editable["frames"]
    names=[f"sopho-b-control-{i:02d}.json" for i in range((total+a.CHUNK_TICKS-1)//a.CHUNK_TICKS)]
    manifest={"format":a.MANIFEST,"version":1,"duration_ticks":total,"tick_rate_hz":a.RATE,
              "bank_sha256":digest,"bands":editable["bands"],"blocks":names,
              "attribution":"Sopho by paniq (Farbrausch fr-062: the cube); procedural adaptation CC-BY-SA-3.0"}
    for name, begin, nt, nn in a.chunk_plan(manifest):
        tone=begin//a.TONE_HOP
        noise=begin//a.NOISE_HOP
        rows=[editable["tone_keys"][tone:tone+nt],editable["noise_keys"][noise:noise+nn]]
        lines=[',\n'.join('  '+json.dumps(row,separators=(',',':')) for row in group) for group in rows]
        text=(f'{{"format":"{a.CHUNK}","start_sample":{begin},\n'
              f'"tone_keys":[\n{lines[0]}\n],\n"noise_keys":[\n{lines[1]}\n]}}\n')
        (folder/name).write_bytes(text.encode())
    dst=folder/"the_cube_b.song.json"
    dst.write_bytes((json.dumps(manifest,indent=2)+"\n").encode())
    data=a.compile_authored(manifest,lambda n,_:json.loads((folder/n).read_bytes()))
    print(f"{dst} NWAS v4 bytes={len(data)} sha256={sha256(data).hexdigest()}")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("editable_b",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    write(args.editable_b,args.out)
