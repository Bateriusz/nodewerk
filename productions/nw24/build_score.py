"""Compile and edit the canonical Galloping Horse NWAS4 controls."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

FRAMES = 11_717_632
COMPILER_SHA256 = "f8fef22368f8d49685665a4d169dffd417b03f56f9ed9f30e14604e3106d8f04"
FITTER_REL = "tools/nw20/sopho_trajectory.py"
FITTER_SHA256 = "22a0000a8c1d560e4efb3a224f476aec87e641bee4c5b5b8577dd70ec29bca9e"

def sha(contents):
    return hashlib.sha256(contents).hexdigest()


def modules(repo):
    fitter = repo / FITTER_REL
    if sha(fitter.read_bytes()) != FITTER_SHA256:
        raise ValueError("the approved method requires the stock exact B fitter")
    if sha((repo / "tools/audio_trajectory.py").read_bytes()) != COMPILER_SHA256:
        raise ValueError("the authoring adapter requires the exact stock B compiler")
    sys.path[:0] = [str(repo / "tools/nw20"), str(repo / "tools")]
    import audio_trajectory
    return audio_trajectory


def stage(editable, score_folder, stock):
    # Standard B production manifest/block schema. The stock validator requires
    # legacy block filenames; keep them within a separate NW-24 score folder.
    if score_folder.exists() and any(score_folder.iterdir()):
        raise ValueError("refusing to overwrite an existing score directory")
    score_folder.mkdir(parents=True, exist_ok=True)
    data = json.loads(editable.read_bytes())
    if data["frames"] != FRAMES:
        raise ValueError("changed fitted song duration")
    bank = stock.compile_bank(data)
    names = [f"sopho-b-control-{i:02d}.json" for i in range((FRAMES+stock.CHUNK_TICKS-1)//stock.CHUNK_TICKS)]
    manifest = {"format":stock.MANIFEST, "version":1, "duration_ticks":FRAMES, "tick_rate_hz":stock.RATE,
                "bank_sha256":sha(bank), "bands":data["bands"], "blocks":names,
                "attribution":"Galloping Horse: procedural reconstruction from the supplied reference."}
    for name, begin, nt, nn in stock.chunk_plan(manifest):
        tone, noise = begin//stock.TONE_HOP, begin//stock.NOISE_HOP
        rows = [data["tone_keys"][tone:tone+nt], data["noise_keys"][noise:noise+nn]]
        lines = [',\n'.join('  '+json.dumps(row,separators=(',',':')) for row in group) for group in rows]
        chunk = (f'{{"format":"{stock.CHUNK}","start_sample":{begin},\n'
                 f'"tone_keys":[\n{lines[0]}\n],\n"noise_keys":[\n{lines[1]}\n]}}\n').encode()
        if len(chunk) > stock.MAX_BLOCK_BYTES:
            raise ValueError("trajectory block exceeds shipping schema ceiling")
        (score_folder/name).write_bytes(chunk)
    (score_folder/"galloping_horse.song.json").write_bytes((json.dumps(manifest, indent=2)+"\n").encode())
    return bank


def peer_reader(folder):
    root = folder.resolve()
    def read(name, limit):
        path = (root/name).resolve(strict=True)
        if path.parent != root or path.stat().st_size > limit:
            raise ValueError(f"untrusted trajectory block: {name}")
        return json.loads(path.read_bytes())
    return read


def compile_score(manifest, output, stock):
    # Keep the B body untouched when wrapping through the stock authored NWAS4 API.
    payload = stock.compile_authored(json.loads(manifest.read_bytes()), peer_reader(manifest.parent))
    if stock.inspect_nwas(payload)["duration_ticks"] != FRAMES:
        raise ValueError("changed authored song duration")
    output.write_bytes(payload)
    print(json.dumps({"bytes":len(payload),"sha256":sha(payload),**stock.inspect_nwas(payload)}), flush=True)
    return payload


def unpack(manifest, editable, stock):
    """Round-trip to a single editing file using the stock authoring key types."""
    import sopho_trajectory as fitter
    info = json.loads(manifest.read_bytes())
    read = peer_reader(manifest.parent)
    payload = stock.compile_authored(info, read)
    if stock.inspect_nwas(payload)["duration_ticks"] != FRAMES:
        raise ValueError("changed authored song duration")
    document = dict(format=stock.FORMAT,version=1,rate=stock.RATE,frames=FRAMES,
                    tone_hop=stock.TONE_HOP,noise_hop=stock.NOISE_HOP,slots=stock.SLOTS,
                    bands=info["bands"],units={"frequency":"millihertz","level":"Q15 amplitude",
                    "panPhase":"signed Q16 turns","correlation":"signed Q15"},
                    tone_keys=[],noise_keys=[])
    for name, *_ in stock.chunk_plan(info):
        block = read(name, stock.MAX_BLOCK_BYTES)
        for key in ("tone_keys", "noise_keys"):
            document[key].extend(block[key])
    if stock.compile_bank(document) != payload[stock.HEADER.size:]:
        raise ValueError("unpacking changed the original controls")
    fitter.write_editable(editable, document)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    cmd = parser.add_subparsers(dest="command", required=True)
    p = cmd.add_parser("stage", help="stage editable blocks without opening the reference")
    p.add_argument("--editable", type=Path, required=True)
    p.add_argument("--score-folder", type=Path, required=True)
    p.add_argument("--native", type=Path, required=True)
    p = cmd.add_parser("compile", help="compile edited blocks through production NWAS4, no audio source needed")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--native", type=Path, required=True)
    p = cmd.add_parser("unpack", help="recreate one editable JSON from pinned blocks, no audio source needed")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--editable", type=Path, required=True)
    args = parser.parse_args()
    stock = modules(args.repo.resolve(strict=True))
    if args.command == "stage":
        bank = stage(args.editable, args.score_folder, stock)
        payload = compile_score(args.score_folder/"galloping_horse.song.json", args.native, stock)
        if payload[stock.HEADER.size:] != bank:
            raise ValueError("native container changed fitted NWAB body")
    elif args.command == "unpack":
        unpack(args.manifest, args.editable, stock)
    else:
        compile_score(args.manifest, args.native, stock)


if __name__ == "__main__":
    main()
