"""Reversible Studio edit on the neutral release fixture; no rendering claims."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import nodewerkc
import nw03_compiler as compiler
import nw08_editor as editor
import nw08_studio as studio
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/release-samples/screen-layers"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def prove(work, dxc=None, *, development=False):
    """No DXC means source proof only. Actual compiler errors never select that mode."""
    check(not development or dxc is not None, "development export requires explicit DXC")
    project = work / "editable"
    shutil.copytree(FIXTURE, project)
    master = project / "screen-layers.nwgraph"
    child = project / "layered.nwgraph"
    initial = {p.name: p.read_bytes() for p in project.iterdir()}
    original = editor.GraphEditorSession.open(child).node("film").params["production"][0]
    settings = json.loads(original)
    # Edit one independently keyed channel; leave rectangle, order and all room data intact.
    settings["screen_layers"]["layers"][0]["offset_track"]["keys"][1]["value_q16"][0] = -8192
    edited = json.dumps(settings, separators=(",", ":"), ensure_ascii=True)
    records = []
    packages = []
    cache = work / "cache"

    for label, parameter in (("initial", None), ("edited", edited), ("restored", original)):
        if parameter is not None:
            app = studio.StudioApplication.create(child)
            try:
                result = app.set_parameter("film", "production", [parameter])
                check(result.valid, "Studio rejected the edited production")
                app.session.save(child)
            finally:
                app.close()
            reopened = editor.GraphEditorSession.open(child)
            check(reopened.semantic_digest == result.semantic_digest and
                  reopened.node("film").params["production"] == [parameter],
                  "reopened source does not preserve the saved layer edit")
        source = compiler.load_graph(master)
        film = composition.read(source)
        atlas = whole.overlay_atlas(film)
        resources, params, init, frame, root, shaders, scratch = whole.lower_program(
            source, film, atlas, (1920, 1080))
        records.append(((resources, params, init, frame, root, scratch, film.score, atlas),
                        [(s.entry_point, s.hlsl_sha256) for s in shaders]))
        peers = {p.name: p.read_bytes() for p in project.iterdir()}
        check({name for name in initial if initial[name] != peers[name]} ==
              ({"layered.nwgraph"} if label == "edited" else set()) and peers.keys() == initial.keys(),
              "edit did not affect precisely the intended child or did not restore original bytes")
        if dxc is None:
            continue
        out = work / ("studio-" + label)
        app = studio.StudioApplication.create(master)
        try:
            report = app.export_report(out, dxc_executable=str(dxc), cache_dir=cache,
                                       allow_unpinned_dxc=development)
        finally:
            app.close()
        raw = (out / report["package_file"]).read_bytes()
        dest = work / ("cli-" + label + ".nwp")
        args = ["export", str(master), str(dest), "--dxc", str(dxc), "--cache-dir", str(cache)]
        if development:
            args.append("--allow-unpinned-dxc")
        check(nodewerkc.main(args) == 0, "ordinary CLI failed")
        check(dest.read_bytes() == raw and report["package_sha256"] == digest(raw),
              "Studio and CLI do not export the same package")
        package = nwp_package.decode_package(raw, allow_dev=development)
        packages.append((digest(raw), [s.blob for s in package.shaders]))
        if len(packages) == 1:
            before_package = package
        else:
            for field in ("resources", "parameters", "initialization", "frame", "root_signatures", "audio_song"):
                check(getattr(package, field) == getattr(before_package, field), "unrelated package change: " + field)
            check([replace(s, blob=b"") for s in package.shaders] ==
                  [replace(s, blob=b"") for s in before_package.shaders],
                  "shader inventory changed")

    first, changed, restored = records
    check(first == restored and first[0] == changed[0], "source restore or unchanged schedule/scene/score failed")
    # Prepare and refit are alternate entries in the same HLSL source units.
    # Do not mistake changed source text for a changed compiled producer.
    check([role for role, _ in first[1]] == [role for role, _ in changed[1]], "entry order changed")
    changed_slots = [i for i, (a, b) in enumerate(zip(first[1], changed[1], strict=True), 1)
                     if a[0] == "CSMain" and a != b]
    check(changed_slots == [4, 13], "expected exactly both reachable occurrences of the edited child")
    if packages:
        before, after, again = packages
        check(before == again and before[0] != after[0], "real package edit/restore failed")
        check([i for i, (a, b) in enumerate(zip(before[1], after[1], strict=True), 1) if a != b] == changed_slots,
              "native package shader changes differ from source demand")
    return {"scope": ("source and DXC development packages" if development else
                      "source and pinned DXC packages" if packages else "source only"),
            "changed_shader_slots": changed_slots, "restored_child_sha256": digest(initial[child.name]),
            "package_sha256": [r[0] for r in packages]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dxc", type=Path, required=True, help="ordinary offline DXC executable")
    parser.add_argument("--development", action="store_true", help="explicit non-shipping cross-host export")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(prove(Path(directory), args.dxc.resolve(), development=args.development), sort_keys=True))
