"""Destructive test edits are made only in a new temporary staging project."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import subprocess
import sys

import sample
import nw03_compiler as compiler
import nw08_editor
import nw13_film
import nw20_composition
import nw20_whole_film


def linked(folder):
    top = compiler.load_graph(folder/sample.GRAPH)
    comp = nw20_composition.read(top)
    child = compiler.parse_graph_text(comp.clips[0].graph, source_name=str(folder/sample.CLIP))[0]
    _, _, _, scene, _, _ = nw13_film.read_film(child, compiler._reachable_shader_roots(child)[0])
    table = nw20_whole_film.scene_program(comp.clips[0], 0, 16, 1)[0]
    bound = json.loads(child.nodes["film"].params["scene"][0])
    copper = next(m for m in bound["materials"] if m["id"] == "copper")
    tail = next(o for o in bound["objects"] if o["id"] == "tail_root")
    return dict(graph=top.semantic_digest(), score=sha256(comp.score).hexdigest(),
                ribcage_scale=list(map(float, child.nodes["ribcage_solid"].params["scale"])),
                copper_roughness=copper["roughness"], tail_key_z=tail["tracks"][0]["keys"][0]["value"][2],
                child=child.semantic_digest(), table=sha256(table).hexdigest(),
                fov=scene.shots[0].fov_degrees)


def native(folder, name, args):
    import nwp_package
    target = folder.parent/name
    cmd = [sys.executable, str(sample.REPO/"tools"/"nodewerkc.py"), "export",
           str(folder/sample.GRAPH), str(target), "--dxc", str(args.dxc)]
    if args.diagnostic_unpinned:
        cmd.append("--allow-unpinned-dxc")
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    emitted = list(target.glob("*.nwp"))
    if len(emitted) != 1:
        raise RuntimeError("expected one emitted native package")
    data = emitted[0].read_bytes()
    package = nwp_package.decode_package(data)
    if not package.audio_song or sha256(package.audio_song).hexdigest() != sample.SCORE:
        raise RuntimeError("native package lost exact NW-24 audio")
    film = nw20_composition.read(compiler.load_graph(folder/sample.GRAPH))
    scenes = {p.name: sha256(p.value).hexdigest() for p in package.parameters if p.type == "film_scene_v1"}
    cues = [[arg.value for arg in op.operands] for op in package.frame if op.opcode == "frame.select_cue"]
    expected = [[clip.start, clip.end, clip.local_start] for clip in film.clips]
    names = [f"nw.buffer.init.{16+i}" for i in range(len(expected))]
    if set(scenes) != set(names) or cues != expected or expected[-1][1] != sample.FRAMES:
        raise RuntimeError("native package lost the composed whole-film timeline or scene data")
    return {"package_sha256": sha256(data).hexdigest(),
            "packed_scene_sha256": scenes[names[0]], "other_scene_sha256": [scenes[n] for n in names[1:]]}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--dxc", type=Path, help="optionally compare two complete offline DXIL/NWP exports")
    parser.add_argument("--diagnostic-unpinned", action="store_true", help="explicit local diagnostic only; not release qualification")
    args = parser.parse_args()
    if args.diagnostic_unpinned and not args.dxc:
        parser.error("--diagnostic-unpinned requires --dxc")
    with tempfile.TemporaryDirectory(prefix="horse-editor-") as tmp:
        dst = Path(tmp)/"source"
        sample.stage(dst)
        top = nw08_editor.GraphEditorSession.open(dst/sample.GRAPH)
        top.save(dst/sample.GRAPH)
        first = linked(dst)
        if nw08_editor.GraphEditorSession.open(dst/sample.GRAPH).semantic_identity() != first["graph"]:
            raise RuntimeError("parent save/reopen changed semantic identity")

        if args.dxc:
            first.update(native(dst, "before", args))

        child = nw08_editor.GraphEditorSession.open(dst/sample.CLIP)
        solid = child.node("ribcage_solid")
        old_scale = list(solid.params["scale"])
        child.set_parameter("ribcage_solid", "scale", [float(old_scale[0]) * 1.05, *old_scale[1:]])
        model = json.loads(child.node("film").params["scene"][0])
        model["cameras"][0]["shots"][0]["projection"]["fov_degrees"] = 39
        next(m for m in model["materials"] if m["id"] == "copper")["roughness"] = .57
        tail = next(o for o in model["objects"] if o["id"] == "tail_root")
        tail["tracks"][0]["keys"][0]["value"][2] += 3
        child.set_parameter("film", "scene", [json.dumps(model, sort_keys=True, separators=(",",":"))])
        changed_id = child.semantic_identity()
        child.save(dst/sample.CLIP)
        again = nw08_editor.GraphEditorSession.open(dst/sample.CLIP)
        if again.semantic_identity() != changed_id:
            raise RuntimeError("child save/reopen changed semantic identity")
        last = linked(dst)
        if not (first["score"] == last["score"] == sample.SCORE and
                first["graph"] == last["graph"] and first["child"] != last["child"] and
                first["table"] != last["table"] and first["fov"] == 43 and last["fov"] == 39 and
                last["ribcage_scale"] == [first["ribcage_scale"][0] * 1.05, *first["ribcage_scale"][1:]] and
                first["copper_roughness"] != last["copper_roughness"] == .57 and
                last["tail_key_z"] == first["tail_key_z"] + 3):
            raise RuntimeError("saved visual edits did not reach actual compiled scene data")
        if args.dxc:
            last.update(native(dst, "after", args))
            if (first["package_sha256"] == last["package_sha256"] or
                    first["packed_scene_sha256"] == last["packed_scene_sha256"] or
                    first["other_scene_sha256"] != last["other_scene_sha256"]):
                raise RuntimeError("the independently re-exported native package ignored a saved visual change")
        report = {"scope": "Studio GraphEditorSession, saved child, composed native scene table",
                  "before": first, "after": last}
        result = json.dumps(report, indent=2)+"\n"
        print(result)
        if args.receipt:
            args.receipt.write_text(result, encoding="utf-8")


if __name__ == "__main__":
    main()
