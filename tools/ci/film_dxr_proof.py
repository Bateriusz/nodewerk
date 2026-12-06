"""Reopen the delivered optional PE; verify actual Common/sidecar, native rejection and WARP.

Never substitutes for parity or timing on RTX. Runs on the existing whole-film
Windows owner after the original, independent ordinary Signal artifact is sealed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import film_pe
import nw23_dxr as dxr
import whole_film_dxr as rays

GRAPH = Path("fixtures/whole_film/rings.nwgraph")
SCORE = "d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"


def run(player, ordinary):
    image = player.read_bytes()
    common = film_pe.embedded_package(image)
    signal = film_pe.embedded_package(ordinary.read_bytes())
    side = film_pe.embedded_resource(image, dxr.PE_TYPE, dxr.PE_ID, dxr.SIDE_MAX)
    report = json.loads((player.with_suffix(".export") / "composition.json").read_bytes())
    info = report["dxr_comparison"]
    dxr.require(report["executable_sha256"] == dxr.digest(image) and report["source"] == GRAPH.name
                and report["target"] == GRAPH.stem and report["score_sha256"] == SCORE
                and info["default_backend"] == "common" and info["hardware"] == "not_run"
                and info["cues"] == [dict(index=0, begin=0, end=4800, route="world", slots=[1]),
                                     dict(index=1, begin=4800, end=9600, route="world", slots=[4])],
                "different exact comparison fixture or cue/slot coverage")
    rays.verify_native(player, image, common, info)
    # This is an independently compiled, different film with the SAME score,
    # tick ranges, ray slot IDs and extent. It must not bind to this sidecar.
    try:
        dxr.inspect_sidecar(side, signal)
    except dxr.ComparisonContractError as err:
        if "Common SHA mismatch" not in str(err):
            raise
    else:
        raise ValueError("unrelated ordinary film accepted the sidecar")
    verified = dxr.linked_probe(player, "--verify-transport", 30).stdout.splitlines()
    dxr.require(verified.count("NW_FILM_TRANSPORT=natural segments:2 score_end:9600 presentation_end:9600") == 1,
                "linked DXR-capable player's ordinary transport did not verify")
    # Change the optional payload only. Ordinary asset verification is independent;
    # explicitly selecting the mutated optional payload must fail before any GPU work.
    i = image.find(side)
    if i < 0 or image.find(side, i + 1) != -1:
        raise ValueError("ambiguous optional payload mutation")
    with tempfile.TemporaryDirectory() as temp:
        damaged = Path(temp) / "changed.exe"
        bad = bytearray(image)
        bad[i+32] ^= 1  # sidecar's embedded SHA-256 of the authentic Common bytes
        damaged.write_bytes(bad)
        dxr.linked_probe(damaged, "--verify-assets", 30)
        import subprocess
        r = subprocess.run([str(damaged), "--verify-dxr-assets"], timeout=30, capture_output=True)
        if r.returncode != 70 or b"NW23_DXR_ASSETS=verified" in r.stdout:
            raise ValueError(f"foreign sidecar was not rejected by the native linker contract: {r.returncode}")
    dxr.verify_warp_fallback(player, info["warp"])
    print("NW37_FILM_DXR=verified graph:rings world_cues:2 ray_slots:2 fallback:WARP hardware:not_run")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--player", required=True, type=Path)
    p.add_argument("--ordinary", required=True, type=Path)
    args = p.parse_args()
    run(args.player.resolve(), args.ordinary.resolve())
