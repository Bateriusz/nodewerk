#!/usr/bin/env python3
"""Project pinned playback record IDs onto the NW-19 decisions, not engine code."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT=Path(__file__).resolve().parents[2]
DIR=ROOT/"docs/nw19"
OUTPUT=DIR/"production-coverage.v1.json"
# These decisions concern grouped observable use, not legacy operator parity.
GROUPS=(
    ("editorial_control",("AnyType.Load","AnyType.Store","AnyType.Nop","Wz4Render.Clip","Wz4Render.Spline",
                          "Wz4Render.Beat","Wz4Render.Camera","Wz4Render.Transform"),
     "mapped", "shared exact presentation/action ticks, editable camera/object keys, explicit shots, cuts and 504-beat procedural score", "the-cube.cues.json and native proof ticks; independently authored roll by carrier transforms"),
    ("regular_and_split_carriers",("Wz4Mesh.Cube","Wz4Mesh.Grid","Wz4Mesh.Add","Wz4Mesh.Multiply","Wz4Mesh.Transform",
                                  "Wz4Mesh.TransformEx","Wz4BSP.FromMesh","Wz4BSP.SliceAndDice","Wz4Mesh.BSPToMesh"),
     "independent-composition", "finite geometry DAG with rounded grid, thin cross-slices, hoop instances, transforms and authored fractured planes, no BSP conversion", "controls in author.py, 15 cue-linked shots and exact CPU capture crops"),
    ("direction_and_displacement",("Wz4Mesh.Invert","ModShader.Displace","GenBitmap.Cell","GenBitmap.Perlin",
                                    "GenBitmap.Rotate","Texture2D.MakeTexture","Texture2D.MakeTexture2",
                                    "ModShaderSampler.Tex2D","ModShaderSampler.Tex2DSurround"),
     "approximation", "independent enclosed/inward-facing carriers, curved geometry, smooth tracks, seeded local displacement and repeated cell subtraction. No legacy bitmap or sampling port.", "cave/return and early tunnel evidence; original local sampling and fine texture are not identical"),
    ("mask_phase_tint",("ModShader.SphereSlicer","Wz4Render.ModSlice"),
     "shared-extension", "editable action-tick inverse-radius potential, linear/sine/repeat band, coverage and edge tint for shared Common/DXR traces", "independent rejection/continuation, numeric, tint and real-DXC fixtures"),
    ("material_and_lighting",("Wz4Mesh.SetMaterial","GenBitmap.Flat","ModMtrl.ModMaterial","ModShader.Alpha",
                               "ModShader.Diffuse","ModShader.Flat","ModShader.Lambert","ModShader.Phong",
                               "ModShaderSampler.Const","Wz4Render.ModLight","Wz4Render.ModLightEnv",
                               "Wz4Render.ModMisc","Wz4Render.Render"),
     "independent-composition", "typed film material/emission/response, light timing and spatial tracks, shadow rays, exact admission and ordinary Common/DXR lowering", "moving amber cave hotspot, two concurrent light windows, no shader code or raster material imports"),
    ("depth_and_glow",("Wz4Render.Bloom","Wz4Render.SSAO","Wz4Render.DepthOfField2"),
     "approximation", "Tilt uses a source-shaped additive half-resolution cyan bloom and camera fog; other shots retain their usual shared tone/bloom. No original screen-space AO or defocus kernel.", "108 reference previews and separate Tilt first-hit/raster controls; original AO, soft focus, capture registration and device output remain open"),
    ("title_and_credits",("Texture2D.Import","Wz4Render.Layer2D"),
     "shared-extension", "post-tone ordered display text, original procedural glyphs, fixed-point pixel membership and exact display fades; no original font or bitmap", "title/credit edits and verified nonempty glyph controls at Full HD crop coordinates"),
)


def report(directory=DIR):
    party=json.loads((directory/"fr-062_party.inventory.v1.json").read_text(encoding="utf-8"))
    text=json.loads((directory/"fr-062_texts_kb.inventory.v1.json").read_text(encoding="utf-8"))
    nodes={n["id"]:n for page in party["pages"] for n in page["shown"]}
    active={id:nodes[id] for id in party["playback_static_reachability"]}
    index={}
    for group,types,status,summary,proof in GROUPS:
        for k in types:
            if k in index:
                raise ValueError(f"duplicate coverage group for {k}")
            index[k]=group
    seen={n["kind"]+"."+n["operator"] for n in active.values()}
    if seen!=index.keys():
        raise ValueError(f"inventory/decision types differ: {sorted(seen^index.keys())}")
    groups=[{"id":group,"state":status,"behavior":summary,"proof":proof,
             "record_ids":[id for id,node in sorted(active.items()) if index[node["kind"]+"."+node["operator"]]==group],
             "operator_kinds":list(types)} for group,types,status,summary,proof in GROUPS]
    links={}
    for id,n in sorted(active.items()):
        if (n["kind"],n["operator"])!=("Texture2D","Import"):
            continue
        asset=n["texture_asset"]
        writers={name:source["texture_writers"][asset] for name,source in (("party",party),("text",text))
                 if asset in source["texture_writers"]}
        if not writers:
            raise ValueError(f"runtime import has no reference authoring record: {asset}")
        links[id]={"reference_asset":asset,"reference_writers_by_document":writers}
    return {"format":"nw19.playback-coverage-trace","version":1,"party_sha256":party["source_sha256"],
            "text_sha256":text["source_sha256"],"reached_records":len(active),"groups":groups,
            "runtime_text_links":links,"music":{"reference":{"original":"sopho (edited)","creator":"paniq"},
             "coverage":"independently authored rhythmic/tonal arrangement from actual mixed-reference analysis, shared NWAS v3 synthesis",
             "proof":"exact C++ full duration, patch, clock and edit checks; full subjective listening is not yet attested"}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    generated=json.dumps(report(),indent=2,ensure_ascii=True)+"\n"
    if args.check:
        if OUTPUT.read_bytes()!=generated.encode():
            raise SystemExit("NW-19 coverage trace needs regeneration")
    else:
        OUTPUT.write_text(generated,encoding="utf-8",newline="\n")


if __name__=="__main__":
    main()
