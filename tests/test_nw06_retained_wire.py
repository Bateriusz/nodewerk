"""Closed Debris wire, reader feature and schedule checks without GPU execution."""
from dataclasses import replace
from pathlib import Path
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys

import pytest

from test_nw06_raster_package import encode_invalid, op, with_capability
from test_nw03_package_contract import make_dxil_container
from test_nw06_retained_lowering import two_producers, node, clothing_graph
from test_nw06_retained_film import FOLDER, mixed_program, structural_program

import nw03_compiler as compiler
import nw05_schedule as schedule
import nw06_retained
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained


ROOT = Path(__file__).resolve().parents[1]


def standalone(auxiliary=False, document=None):
    if document is None:
        document = compiler.load_graph(ROOT / "fixtures/nw06/retained-clothing/full-red-v1.nwgraph")
    if auxiliary:
        document = two_producers(document)
        node(document, "nw.render.retained_passes").params["observed_image"] = ["1"]
    leaf = nw06_retained.lower_program(document)
    stages = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    shaders = [wire.ShaderRecord(role.shader_id, role.generated.entry_point, role.generated.target,
        make_dxil_container(shader_type=stages[role.generated.target]), role.root_signature_id,
        role.generated.family, *role.generated.thread_group) for role in leaf.shaders]
    return with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint="sha256:v1:" + "8" * 64),
        resources=leaf.resources, parameters=leaf.parameters, initialization=leaf.initialization,
        frame=[*leaf.frame_body, op("frame.present", ("resource_ref", 2))], shaders=shaders,
        root_signatures=leaf.roots, flags=0))


def single_receiver_graph():
    document = clothing_graph()
    render = document.nodes["render"]
    for port in ("mesh_aux", "texture_aux"):
        del render.inputs[port]
    for name in ("house_aux", "retained_aux", "fragments_aux"):
        del document.nodes[name]
    bindings = json.loads(render.params["receiver_materials"][0])
    bindings["rows"] = [row for row in bindings["rows"] if row["mesh_input"] == "mesh"]
    render.params["receiver_materials"] = [json.dumps(bindings)]
    return document


def rdl2_mutations(model):
    """The same byte cases are available to both independent wire readers."""
    table=next(p for p in model.parameters if p.type==abi.V2_TABLE_TYPE)
    _,rows=nwp_retained.decode(table.value)
    ambient=[i for i,row in enumerate(rows) if row.role==abi.AMBIENT_ROLE]
    lights=[i for i,row in enumerate(rows) if row.role==abi.LIGHT_ROLE]
    posts=[i for i,row in enumerate(rows) if row.role==abi.POST_ROLE]
    selected=ambient[-1];post=posts[-1]
    other_material=rows[ambient[0]].material if len(ambient)>1 else (rows[selected].material+1)%65536
    def altered(payload):
        return replace(model,parameters=[replace(p,value=bytes(payload)) if p==table else p for p in model.parameters])
    for tag,row,field,value in (
        ("producer-receiver-sentinel",0,27,0),
        ("nonzero-reserved",post,28,1),
        ("wrong-receiver",selected,27,1-rows[selected].reserved[0]),
        ("shifted-index-range",selected,8,0 if rows[selected].first_index else 36),
        ("shifted-vertex-range",selected,10,0 if rows[selected].first_vertex else 24),
        ("receiver-range-overflow",selected,11,0xfffffff0),
        ("wrong-ambient-material",selected,21,other_material),
        ("wrong-post-material",post,21,other_material),
        ("wrong-image-ordinal",post,4,1-rows[post].image),
        ("wrong-post-image",post,22,rows[posts[0]].retained if len(posts)>1 else abi.PRESENTED),
        ("wrong-post-root",post,17,rows[posts[0]].root if len(posts)>1 else rows[selected].root),
        ("wrong-light-span",lights[-1],10,0 if rows[lights[-1]].first_vertex else 24),
        ("shared-arguments",selected,5,rows[0].arguments),
        ("shared-pixel-shader",selected,16,rows[0].ps),
        ("foreign-clock",selected,25,abi.PRESENTED),
        ("stale-table-relocation",post,26,abi.PRESENTED),
    ):
        bad=bytearray(table.value);struct.pack_into("<I",bad,16+128*row+4*field,value)
        yield tag,altered(bad)
    bad=bytearray(table.value);struct.pack_into("<I",bad,0,abi.DRAW_MAGIC)
    yield "v1-magic-v2-version",altered(bad)
    yield "v1-type-v2-payload",replace(model,parameters=[replace(p,type=abi.TABLE_TYPE) if p==table else p for p in model.parameters])
    proof=nwp_retained.parse_ownership(model)
    bank=next(b for b in proof.banks if b.version==2)
    resource=next(r for r in model.resources if r.resource_id in bank.resources and r.pass_family==abi.V2_INIT)
    yield "v1-resource-in-v2-bank",replace(model,resources=[replace(r,pass_family=abi.INIT) if r==resource else r for r in model.resources])
    for family in abi.V2_FAMILIES:
        root=next(r for r in model.root_signatures if r.root_signature_id in bank.roots and r.family==family)
        yield "v1-root-in-"+family,replace(model,root_signatures=[replace(r,family=family.removesuffix(".v2"))
                                                               if r==root else r for r in model.root_signatures])
        shader=next(s for s in model.shaders if s.shader_id in bank.shaders and s.family==family)
        yield "v1-shader-in-"+family,replace(model,shaders=[replace(s,family=family.removesuffix(".v2"))
                                                        if s==shader else s for s in model.shaders])
    frame=list(model.frame)
    site=frame.index(op("frame.set_graphics_root_signature",("root_signature_ref",rows[post].root)))
    wrong_image=rows[posts[0]].retained if len(posts)>1 else abi.PRESENTED
    frame[site+3]=op("frame.set_graphics_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",wrong_image))
    yield "foreign-image-descriptor",replace(model,frame=frame)
    if len(ambient)==2:
        # Both individual producers/receivers fit the v2 maxima; the paired
        # bank must still reject totals above the single aggregate allowance.
        bad=bytearray(table.value)
        for i in range(2):
            for field in (abi.INDEX_COUNT,abi.VERTEX_COUNT):
                struct.pack_into("<I",bad,16+128*i+4*field,3*(abi.MAX_V2_PRODUCER_TRIANGLES//2+1))
        yield "aggregate-producer-overflow",altered(bad)
        bad=bytearray(table.value);count=abi.MAX_V2_FRAGMENTS//2+1
        for i,row in enumerate(ambient):
            for field,value in ((abi.FIRST_INDEX,36*count*i),(abi.INDEX_COUNT,36*count),
                                (abi.FIRST_VERTEX,24*count*i),(abi.VERTEX_COUNT,24*count)):
                struct.pack_into("<I",bad,16+128*row+4*field,value)
        yield "aggregate-receiver-overflow",altered(bad)
    old=next((b for b in proof.banks if b.version==1),None)
    if old is not None:
        for tag,field,value in (("foreign-v1-arguments",abi.ARGUMENT,old.rows[-1].arguments),
                                ("foreign-v1-image",abi.IMAGE,old.rows[-1].retained),
                                ("foreign-v1-root",abi.ROOT,old.rows[-1].root),
                                ("foreign-v1-pixel-shader",abi.PS,old.rows[-1].ps)):
            bad=bytearray(table.value);struct.pack_into("<I",bad,16+128*post+4*field,value)
            yield tag,altered(bad)
        yield "v2-type-v1-payload",replace(model,parameters=[replace(p,type=abi.V2_TABLE_TYPE)
            if p.type==abi.TABLE_TYPE else p for p in model.parameters])


def test_rdl2_python_ownership_closes_dual_banks_and_linked_return(monkeypatch):
    cases={name:standalone(document=clothing_graph(name)) for name in
           ("dual-image0","dual-image1","dual-receiver-fhd","wrong-clothing-clock-fhd")}
    cases["single-receiver"]=standalone(document=single_receiver_graph())
    document,film,lowered,mixed=structural_program(clothing_graph("mixed-return-fhd"))
    cases["mixed-return-fhd"]=mixed
    for name,model in cases.items():
        proof=nwp_retained.parse_ownership(model)
        bank=next(b for b in proof.banks if b.version==2)
        single=name=="single-receiver"
        assert (len(bank.rows),len(bank.resources),len(bank.roots),len(bank.shaders))==((17,44,14,66) if single else (22,55,19,92))
        camera=[row for row in bank.rows if row.role>=abi.AMBIENT_ROLE]
        assert [row.reserved[0] for row in camera]==([0]*4 if single else [0,1]*4)
        data=wire.encode_package(model)
        assert wire.encode_package(wire.decode_package(data,allow_dev=True))==data
        planned=schedule.build_logical_schedule(model,frames_in_flight=2)
        table=next(r for r in planned.resources if r.resource_id==bank.table)
        assert table.lifetime.persistent and not table.alias_eligible
        assert sum(a.opcode=="init.dispatch" and a.access=="read" for a in table.access)==len(bank.rows)
        assert not any(a.phase=="frame" for a in table.access)
        for tag,malformed in rdl2_mutations(model):
            data=encode_invalid(malformed,monkeypatch)
            valid,diagnostics=wire.validate_package_bytes(data)
            assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics},(name,tag,diagnostics)
    proof=nwp_retained.parse_ownership(mixed)
    assert [b.version for b in proof.banks]==[2,1]
    assert len(proof.body_spans)==3 and proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    first,middle,last=[tuple(mixed.frame[a:b]) for a,b in proof.body_spans]
    assert first==last and first!=middle
    assert all(row.table==proof.banks[0].table for row in proof.banks[0].rows)
    from release_sample_delivery import check_raster_program
    check_raster_program(document,film,mixed,lowered)
    # A structurally valid new source material is not evidence that the old
    # editable source produced the package. Independent source replay rejects.
    table=next(p for p in mixed.parameters if p.type==abi.V2_TABLE_TYPE)
    bad=bytearray(table.value);struct.pack_into("<I",bad,16+4*abi.MATERIAL,65535)
    changed=replace(mixed,parameters=[replace(p,value=bytes(bad)) if p==table else p for p in mixed.parameters])
    wire.encode_package(changed)
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        check_raster_program(document,film,changed,lowered)


def mutations(model):
    proof = nwp_retained.parse_ownership(model)
    bank, = proof.banks
    rows = bank.rows
    table = next(p for p in model.parameters if p.type == abi.TABLE_TYPE)
    wrong_table = bytearray(table.value)
    struct.pack_into("<I", wrong_table, 12, 1)
    yield "table-association", replace(model, parameters=[replace(p, value=bytes(wrong_table)) if p == table else p
                                                          for p in model.parameters])
    for tag, row, field, word in (
        ("overlapping-producer-range", 1, abi.FIRST_INDEX, rows[0].first_index),
        ("producer-range-overflow", 1, abi.INDEX_COUNT, 0xFFFFFFFC),
        ("wrong-producer-state", 15, abi.STATE, abi.OPAQUE),
        ("cross-phase-draw", 19, abi.PHASE, 0),
        ("producer-clock-binding", 0, abi.CLOCK_REF, 1),
        ("same-sized-argument-resource", 1, abi.ARGUMENT, rows[0].arguments),
        ("wrong-shadow-face", 20, abi.TARGET_DEPTH, rows[19].depth),
        ("wrong-material-pixel-shader", 0, abi.PS, rows[1].ps),
        ("foreign-retained-image", 34, abi.IMAGE, 2),
        ("reserved-word", 34, 27, 1),
    ):
        bad = bytearray(table.value)
        struct.pack_into("<I", bad, 16 + 128 * row + 4 * field, word)
        yield tag, replace(model, parameters=[replace(p, value=bytes(bad)) if p == table else p for p in model.parameters])
    if any(p.type == "raster_parts_v2" for p in model.parameters):
        import nwp_raster
        raster = nwp_raster.parse_ownership(model, proof)
        multipart, = (b for b in raster.banks if b.parts)
        foreign = bytearray(table.value)
        struct.pack_into("<I", foreign, 16 + 4 * abi.ARGUMENT, multipart.parts[0].arguments)
        yield "foreign-multipart-arguments", replace(model, parameters=[
            replace(p, value=bytes(foreign)) if p == table else p for p in model.parameters])
    b = bank.rows[-3]
    x, y = proof.body_spans[0]
    light_root = next(i for i in range(x, y) if model.frame[i] == op("frame.set_graphics_root_signature", ("root_signature_ref", b.root)))
    shadow_table = op("frame.set_graphics_descriptor_table", ("u32", 3), ("string", "cbv_srv_uav"),
                      ("resource_ref", rows[-10].depth))
    yield "foreign-light-shadow", replace(model, frame=[*model.frame[:light_root + 4], shadow_table, *model.frame[light_root + 5:]])
    first_draw = next(i for i in range(x, y) if model.frame[i].opcode == "frame.execute_indirect")
    yield "missing-shadow-face", replace(model, frame=[*model.frame[:first_draw], *model.frame[first_draw + 1:]])
    yield "late-pose-writer", replace(model, frame=[*model.frame[:first_draw + 1], *model.frame[x+1:x+6], *model.frame[first_draw + 1:]])
    retained_barrier = op("frame.barrier", ("u32", 4), ("resource_ref", rows[-1].retained))
    yield "late-image-write-binding", replace(model, frame=[*model.frame[:y-1], retained_barrier, *model.frame[y-1:]])
    image_read = op("frame.barrier", ("u32", 8), ("resource_ref", rows[-1].retained))
    image_site = model.frame.index(image_read, x, y)
    yield "missing-image-pixel-transition", replace(model, frame=[*model.frame[:image_site], *model.frame[image_site+1:]])
    for name, state, resource in (("nonpixel-image-transition", 7, rows[-1].retained),
                                  ("foreign-image-transition", 8, rows[-1].pose)):
        changed = op("frame.barrier", ("u32", state), ("resource_ref", resource))
        yield name, replace(model, frame=[*model.frame[:image_site], changed, *model.frame[image_site+1:]])
    post_draw = model.frame.index(op("frame.execute_indirect", ("resource_ref", rows[-1].arguments), ("u32", 1)), image_site, y)
    yield "late-image-pixel-transition", replace(model, frame=[*model.frame[:image_site],
        *model.frame[image_site+1:post_draw+1], image_read, *model.frame[post_draw+1:]])
    upload = op("init.upload_resource", ("resource_ref", bank.table))
    init = [i for i in model.initialization if i != upload]
    yield "late-table-upload", replace(model, initialization=[*init, upload])


def transposed_camera(model):
    """Keep the retained bank valid while disagreeing with the master canvas."""
    bank, = nwp_retained.parse_ownership(model).banks
    camera = bank.rows[-4]
    width, height = bank.height, bank.width
    attachments = {camera.color, camera.depth}
    resources = [replace(r, width=width, height=height) if r.resource_id in attachments else r
                 for r in model.resources]
    outputs = {s.shader_id for s in model.shaders
               if s.shader_id in bank.shaders and s.entry_point == "RetainedOutputCS"}
    assert len(outputs) == 1
    frame = list(model.frame)
    for i, instruction in enumerate(frame):
        if instruction.opcode == "frame.set_render_targets" and instruction.operands[0].value == camera.color:
            assert frame[i + 1].opcode == "frame.set_viewport_scissor"
            frame[i + 1] = op("frame.set_viewport_scissor", *(("u32", v) for v in (0, 0, width, height)))
        if instruction.opcode == "frame.dispatch" and instruction.operands[-1].value in outputs:
            frame[i] = op("frame.dispatch", ("u32", (width + 7) // 8), ("u32", (height + 7) // 8),
                          ("u32", 1), ("shader_ref", instruction.operands[-1].value))
    changed = replace(model, resources=resources, frame=frame)
    # This proves that the negative reaches the master extent check rather
    # than merely violating the earlier retained viewport/dispatch proof.
    checked, = nwp_retained.parse_ownership(changed).banks
    assert (checked.width, checked.height) == (width, height)
    assert all(r == old for r, old in zip(resources, model.resources) if r.resource_id not in attachments)
    return changed


@pytest.fixture(scope="session")
def retained_public_reader(tmp_path_factory, pytestconfig):
    """Compile the public reader once per controller, not per wire family.

    The controller owns fresh scratch outside the checkout. The lock covers
    compilation/publication only; tests use the finished binary independently.
    Local pytest without the controller keeps a session-scoped private build.
    """
    cxx = shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform == "win32":
        pytest.skip("portable C++20 reader; native Windows runs its separate player")
    shared = os.environ.get("NW_CI_PORTABLE_SHARED_ROOT")
    controller_worker = "nodewerk_xdist_selection" in getattr(pytestconfig, "workerinput", {})
    use_shared = sys.platform == "linux" and controller_worker
    if use_shared:
        if not shared:
            raise ValueError("missing controller-owned shared reader root")
        root = Path(shared).resolve(strict=True)
        expected = Path(pytestconfig.option.basetemp).resolve().parent.parent / "shared-readers"
        if root != expected or not root.is_dir() or root.is_relative_to(ROOT):
            raise ValueError("invalid controller-owned shared reader root")
        import fcntl
    else:
        root = tmp_path_factory.mktemp("retained-reader")
    reader = root / "retained-public-reader"
    stamp = root / "retained-public-reader.sha256"
    failure = root / "retained-public-reader.failed"

    def prepare():
        if failure.exists():
            raise RuntimeError("current-attempt retained reader build previously failed")
        if not reader.exists() and not stamp.exists():
            building = root / "retained-public-reader.building"
            if building.exists():
                raise RuntimeError("interrupted retained reader build")
            # Mark admission before spawning the compiler. A failed/interrupted
            # build cannot turn into a silent retry or an accepted partial file.
            failure.touch(exist_ok=False)
            try:
                subprocess.run([cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
                    str(ROOT / "tests/nw06_raster_package_contract.cpp"), str(ROOT / "src/package/nwp_format.cpp"),
                    str(ROOT / "src/player/resource_plan.cpp"), "-o", str(building)], check=True, timeout=120)
                if not building.is_file() or building.stat().st_size == 0:
                    raise RuntimeError("retained reader compiler emitted no executable")
                digest = hashlib.sha256(building.read_bytes()).hexdigest()
                building.chmod(0o555)
                building.replace(reader)
                stamp.write_text(digest + "\n", encoding="ascii")
                failure.unlink()
                print(f"CI retained public reader built sha256={digest}", flush=True)
            finally:
                building.unlink(missing_ok=True)
        if (reader.is_symlink() or stamp.is_symlink() or not reader.is_file()
                or not stamp.is_file() or not os.access(reader, os.X_OK)
                or hashlib.sha256(reader.read_bytes()).hexdigest() != stamp.read_text(encoding="ascii").strip()):
            raise RuntimeError("incomplete or modified same-attempt retained reader")
        return reader

    if use_shared:
        with (root / "retained-public-reader.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return prepare()
    return prepare()


def assert_public_roundtrip(reader, package, result, name, data):
    package.write_bytes(data)
    run = subprocess.run([str(reader), str(package), str(result), "roundtrip"], capture_output=True,
                         text=True, timeout=20)
    assert run.returncode == 0, (name, run.stderr)
    assert result.read_bytes() == data


def test_authored_debris_retained_packages_round_trip_public_reader(tmp_path, retained_public_reader):
    direct = standalone(document=compiler.load_graph(FOLDER / "retained-facades.nwgraph"))
    linked = structural_program(compiler.load_graph(FOLDER / "debris-village-study.nwgraph"))[-1]
    for name, model in (("full-facades", direct), ("full-facades-film", linked)):
        assert_public_roundtrip(retained_public_reader, tmp_path / "package.nwp", tmp_path / "roundtrip.nwp",
                                name, wire.encode_package(model))


@pytest.mark.parametrize("version", ["rdl1", "rdl2", "rdl3", "rdl4"])
def test_retained_wire_ownership_requires_complete_init_frame_and_owned_views(tmp_path, monkeypatch, request, version):
    # Independent node IDs let xdist schedule the wire families without
    # nested pools, duplicate builds or shared mutable package paths.
    encoded = {}
    if version == "rdl1":
        direct, auxiliary = standalone(), standalone(auxiliary=True)
        mixed_source = tmp_path / "mixed"
        mixed_source.mkdir()
        document, film, lowered, linked = mixed_program(mixed_source)
        cases = {"direct": direct, "two-producers": auxiliary, "mixed-reentry": linked}
        for extent in ((2560, 1440), (3840, 2160)):
            source = tmp_path / f"mixed-{extent[0]}"
            source.mkdir()
            cases[f"mixed-reentry-{extent[0]}"] = mixed_program(source, extent)[-1]
        for name, model in cases.items():
            bank, = nwp_retained.parse_ownership(model).banks
            assert len(bank.rows) == (36 if name == "two-producers" else 35)
            assert len(bank.resources) == (69 if name == "two-producers" else 62)
            assert all((r.width, r.height) == (512, 512) for r in model.resources
                       if r.pass_family == abi.SURFACE and r.binding_slot not in (2, 3))
            data = wire.encode_package(model)
            encoded[name] = data
            assert wire.encode_package(wire.decode_package(data, allow_dev=True)) == data
            logical = schedule.build_logical_schedule(model, frames_in_flight=2)
            resources = {r.resource_id: r for r in logical.resources}
            draw_table = resources[bank.table]
            assert draw_table.lifetime.persistent and not draw_table.alias_eligible
            assert sum(a.opcode == "init.dispatch" and a.access == "read" for a in draw_table.access) == len(bank.rows)
            assert not any(a.phase == "frame" for a in draw_table.access)

        # A new material key can be structurally valid but cannot preserve the
        # source-selected PSO and shader transcript for the original material.
        from release_sample_delivery import check_raster_program
        table = next(p for p in linked.parameters if p.type == abi.TABLE_TYPE)
        altered = bytearray(table.value)
        struct.pack_into("<I", altered, 16 + 4 * abi.MATERIAL, 65535)
        changed = replace(linked, parameters=[replace(p, value=bytes(altered)) if p == table else p for p in linked.parameters])
        assert wire.decode_package(wire.encode_package(changed), allow_dev=True).shaders == list(linked.shaders)
        with pytest.raises(ValueError, match="schedule disagrees with source"):
            check_raster_program(document, film, changed, lowered)
    elif version == "rdl2":
        v2_cases = {name: standalone(document=clothing_graph(name)) for name in
                    ("dual-image0", "dual-image1", "dual-receiver-fhd", "wrong-clothing-clock-fhd")}
        v2_cases["single-v2"] = standalone(document=single_receiver_graph())
        v2_cases["mixed-v2-v1-return"] = structural_program(clothing_graph("mixed-return-fhd"))[-1]
        cases = v2_cases
    elif version == "rdl3":
        static_folder = tmp_path / "static-mixed"
        static_folder.mkdir()
        v3_cases = {"static-neutral": standalone(document=static_document()),
                    "static-source": standalone(document=static_document("bwsquare-static-source")),
                    "static-max-image": standalone(document=static_maximum_image_document()),
                    "static-mixed-return": static_mixed_program(static_folder)[-1]}
        cases = v3_cases
    elif version == "rdl4":
        from test_nw06_retained_sampled_wire import (sampled_document, single_sampled_document,
            first_map_document, two_map_document, maximum_image_document,
            repeated_sampled_pass_document, maximum_rows_document, rdl4_mutations)
        from test_nw06_sampled_film import sampled_mixed_program
        sampled_folder = tmp_path / "sampled-mixed"
        sampled_folder.mkdir()
        v4_cases = {
            "sampled-neutral": standalone(document=sampled_document("proposed-neutral")),
            "sampled-source": standalone(document=sampled_document()),
            "sampled-edit": standalone(document=sampled_document("proposed-source-edited")),
            "sampled-first-bank": standalone(document=first_map_document()),
            "sampled-single": standalone(document=single_sampled_document()),
            "sampled-only-zero": standalone(document=single_sampled_document(sampled_only=True, material=0)),
            "sampled-both-banks": standalone(document=two_map_document()),
            "sampled-max-image": standalone(document=maximum_image_document()),
            "sampled-repeated-pass": standalone(document=repeated_sampled_pass_document()),
            "sampled-max-rows": standalone(document=maximum_rows_document()),
            "sampled-mixed-return": sampled_mixed_program(sampled_folder)[-1],
        }
        cases = v4_cases
    else:
        raise AssertionError(f"unknown retained wire family: {version}")

    reader = request.getfixturevalue("retained_public_reader")
    nwp = tmp_path / "package.nwp"
    result = tmp_path / "roundtrip.nwp"
    for name, model in cases.items():
        assert_public_roundtrip(reader, nwp, result, name,
                                encoded[name] if name in encoded else wire.encode_package(model))
    if version == "rdl1":
        for model in (direct, linked):
            for name, malformed in mutations(model):
                data = encode_invalid(malformed, monkeypatch)
                valid, diagnostics = wire.validate_package_bytes(data)
                assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics}, (name, diagnostics)
                nwp.write_bytes(data)
                run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
                assert run.returncode == 3 and "package_retained_schedule" in run.stderr, (name, run.stderr)
        for name, model in cases.items():
            if not name.startswith("mixed-reentry"):
                continue
            data = encode_invalid(transposed_camera(model), monkeypatch)
            valid, diagnostics = wire.validate_package_bytes(data)
            assert not valid and "package_film_cue_schedule" in {d["code"] for d in diagnostics}, (name, diagnostics)
            nwp.write_bytes(data)
            run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
            assert run.returncode == 3 and "package_film_cue_schedule" in run.stderr, (name, run.stderr)
    elif version == "rdl2":
        for source in ("single-v2", "dual-receiver-fhd", "mixed-v2-v1-return"):
            for name, malformed in rdl2_mutations(v2_cases[source]):
                data = encode_invalid(malformed, monkeypatch)
                valid, diagnostics = wire.validate_package_bytes(data)
                assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics}, (source, name, diagnostics)
                nwp.write_bytes(data)
                run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
                assert run.returncode == 3 and "package_retained_schedule" in run.stderr, (source, name, run.stderr)
        # Preserve the authored master's stale-table and wrong-light negative
        # predicates on the existing small V2/V1/V2 engine fixture.
        model = v2_cases["mixed-v2-v1-return"]
        bank = next(b for b in nwp_retained.parse_ownership(model).banks if b.version == 2)
        table = next(p for p in model.parameters if p.type == abi.V2_TABLE_TYPE)
        wrong = bytearray(table.value)
        struct.pack_into("<I", wrong, 12, 1 if bank.table != 1 else 2)
        stale = replace(model, parameters=[replace(p, value=bytes(wrong)) if p == table else p
                                           for p in model.parameters])
        light = next(row for row in bank.rows if row.role == abi.LIGHT_ROLE)
        foreign = next(row.depth for row in bank.rows if row.role == abi.SHADOW_ROLE
                       and row.light != light.light)
        frame = list(model.frame)
        start = next(i for i, instr in enumerate(frame)
                     if instr.opcode == "frame.set_graphics_root_signature"
                     and instr.operands[0].value == light.root)
        site = next(i for i in range(start, len(frame))
                    if frame[i].opcode == "frame.set_graphics_descriptor_table"
                    and frame[i].operands[0].value == 3)
        assert frame[site].operands[-1].value != foreign
        operands = list(frame[site].operands)
        operands[-1] = replace(operands[-1], value=foreign)
        frame[site] = replace(frame[site], operands=tuple(operands))
        for name, malformed in (("stale-table-header", stale),
                                ("foreign-light-shadow-face", replace(model, frame=frame))):
            data = encode_invalid(malformed, monkeypatch)
            valid, diagnostics = wire.validate_package_bytes(data)
            assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics}, (name, diagnostics)
            nwp.write_bytes(data)
            run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
            assert run.returncode == 3 and "package_retained_schedule" in run.stderr, (name, run.stderr)
    elif version == "rdl3":
        for source, model in v3_cases.items():
            for name, malformed in rdl3_mutations(model):
                data = encode_invalid(malformed, monkeypatch)
                valid, diagnostics = wire.validate_package_bytes(data)
                assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics}, (source, name, diagnostics)
                nwp.write_bytes(data)
                run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
                assert run.returncode == 3 and "package_retained_schedule" in run.stderr, (source, name, run.stderr)
    elif version == "rdl4":
        for source, model in v4_cases.items():
            for name, malformed in rdl4_mutations(model):
                data = encode_invalid(malformed, monkeypatch)
                valid, diagnostics = wire.validate_package_bytes(data)
                assert not valid, (source, name, diagnostics)
                nwp.write_bytes(data)
                run = subprocess.run([str(reader), str(nwp), str(result), "roundtrip"], capture_output=True, text=True, timeout=20)
                assert run.returncode == 3, (source, name, run.stderr)


def test_retained_studio_overlay_replays_the_whole_init_chain(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "tools/nw08_authoring_runtime_overlay.py"),
                    "--repo-root", str(ROOT), "--output-dir", str(tmp_path)], check=True)
    source = (tmp_path / "package_player.cpp").read_text()
    site = source.index("const bool authoring_retained_dispatch")
    guard = source[site:source.index("++authoring_skipped_init_dispatches_", site)]
    declaration, condition = guard.split("if (", 1)
    assert " ".join(declaration.split()) == (
        "const bool authoring_retained_dispatch = init_root_record != nullptr && "
        "package::IsRetainedInitFamily(init_root_record->family);"
    )
    assert {part.strip() for part in condition.split(") {", 1)[0].split("&&")} == {
        "authoring_reload_in_progress_", "!complete_raster_init", "!authoring_retained_dispatch",
        "authoring_signature_unchanged", "authoring_root_reused", "authoring_pipeline_reused",
        "authoring_resources_clean",
    }


def test_retained_cue_cannot_use_private_sdf_observer_extent(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    import nw13_audio
    import nw20_composition as composition
    import nw20_whole_film as whole
    from test_nw06_retained_film import structural_program
    from test_nw20_cue_package_wire import _exercise_readers

    source = ROOT / "fixtures/nw06/retained-clothing/full-red-v1.nwgraph"
    score = json.loads((FOLDER / "silent-clock.song.json").read_bytes())
    score["duration_ticks"] = 12000
    film = SimpleNamespace(
        clips=(composition.Clip("retained", "retained", source.name, 0, 12000, 0,
                                source.read_text(encoding="utf-8"), {}),),
        credit=None, titles=(), width=160, height=90, score_end=12000, end=12000,
        score=nw13_audio.compile_to_nwas(score))
    document = compiler.load_graph(FOLDER / "debris-village-study.nwgraph")
    cases = []
    for extent in ((1920, 1080), (160, 90)):
        # Construct the otherwise valid retained cue through real leaf
        # lowering, bypassing only the author's public-profile admission.
        # Restore that admission before either public reader examines it.
        with monkeypatch.context() as draft:
            draft.setattr(composition, "read", lambda _: film)
            draft.setitem(whole.RENDER_PROFILES, "observer-fixture", (160, 90))
            model = structural_program(document, extent)[-1]
        bank, = nwp_retained.parse_ownership(model).banks
        assert (bank.width, bank.height) == extent
        assert [i for i in model.frame if i.opcode == "frame.select_cue"] == [whole.select(0, 12000, 0)]
        atlas = next(p.value for p in model.parameters if p.type == "film_overlay_v1")
        assert len(atlas) == whole.ATLAS_HEADER.size
        if extent == (1920, 1080):
            cases.append(("public-retained-fhd", wire.encode_package(model), None))
        else:
            assert atlas == whole.overlay_atlas(film, extent, observer=True)
            cases.append(("private-observer-retained", encode_invalid(model, monkeypatch),
                          "package_film_cue_schedule"))
    _exercise_readers(tmp_path, cases)


def test_frozen_reader_retains_bounded_draw_metadata_only_with_indexed_feature(tmp_path, monkeypatch):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform == "win32":
        pytest.skip("portable C++20 frozen feature check")
    nwp = tmp_path / "retained.nwp"
    from test_nw06_retained_sampled_wire import sampled_document, maximum_rows_document
    from retained_composition_cases import composition_document
    from test_nw06_retained_source_window import source_window_document
    from retained_shell_cases import shell_document
    cases = (standalone(), standalone(document=single_receiver_graph()),
             standalone(document=clothing_graph()), standalone(document=sampled_document()),
             standalone(document=maximum_rows_document()),
             standalone(document=compiler.load_graph(
                 ROOT / "fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph")),
             standalone(document=static_document("neutral-two-group")),
             standalone(document=static_document("neutral-ordered-surfaces")),
             standalone(document=composition_document()), standalone(document=source_window_document()),
             standalone(document=shell_document()))
    src = tmp_path / "frozen.cpp"
    src.write_text(r'''
#include "package/nwp_format.h"
#include <cstdlib>
#include <fstream>
#include <iterator>
int main(int argc, char** argv) {
    if (argc != 4) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
    nw::package::Package model;
    std::vector<nw::package::Diagnostic> diagnostics;
    const bool parsed = nw::package::DecodePackage(bytes.data(), bytes.size(), model, diagnostics, true);
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    if (!parsed) return 3;
    const auto rows = nw::package::ReadRetainedDrawBindings(model);
    if (!rows || rows->size() != std::strtoul(argv[2], nullptr, 10) ||
        rows->front().phase != std::strtoul(argv[3], nullptr, 10) || rows->back().phase != 1u) return 4;
    // Exact-SHA frozen decode omits CAP opcode lists. Restore the declared
    // flags here to independently exercise compiled ownership admission.
    model.capability.required_init_instructions.push_back("init.create_graphics_pipeline_state");
    for (auto op : nw::package::kRetainedInitGraphics) model.capability.required_init_instructions.emplace_back(op);
    nw::package::ValidatePackage(model, diagnostics, true);
    for (const auto& issue : diagnostics) if (issue.code == "package_retained_schedule") return 5;
#else
    if (parsed) return 6;
#endif
    return 0;
}
''')
    for enabled in (0, 1):
        reader = tmp_path / f"frozen-{enabled}"
        subprocess.run([cxx, "-std=c++20", "-O1", "-DNW05_FROZEN_EMBEDDED_SPECIALIZATION=1",
                        f"-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT={enabled}", "-I", str(ROOT / "src"),
                        str(src), str(ROOT / "src/package/nwp_format.cpp"), "-o", str(reader)], check=True, timeout=120)
        assert (b"RetainedArgsCS" in reader.read_bytes()) == bool(enabled)
        for model in cases:
            nwp.write_bytes(wire.encode_package(model))
            bank, = nwp_retained.parse_ownership(model).banks
            # Grouped and composition geometry initializes with compute; all
            # of its raster draws belong to the frame phase.
            first_phase = 1 if bank.version in (6, 7, 8, 9, 10) else 0
            subprocess.run([str(reader), str(nwp), str(len(bank.rows)), str(first_phase)], check=True, timeout=20)
            if enabled and bank.version == 10:
                # The frozen feature still authenticates typed recipes before
                # interpreting the source-free directory or copying its data.
                for kind, word, value in (("retained_subdivided_shell_v1", 2, 0),
                                           ("retained_subdivided_shell_v1", 16, 0xffffffff),
                                           ("retained_ordered_dots_v1", 11, 0xffffffff)):
                    selected = next(p for p in model.parameters if p.type == kind)
                    data = bytearray(selected.value)
                    struct.pack_into("<I", data, 4*word, value)
                    changed = replace(model, parameters=[replace(p,value=bytes(data)) if p == selected else p
                                                        for p in model.parameters])
                    nwp.write_bytes(encode_invalid(changed, monkeypatch))
                    rejected = subprocess.run([str(reader), str(nwp), str(len(bank.rows)), str(first_phase)],
                                              capture_output=True, timeout=20)
                    assert rejected.returncode == 3, (kind,word,rejected.stderr)


def static_document(name="neutral-static-lit"):
    return compiler.load_graph(ROOT/"fixtures/graphs/channels15"/(name+".nwgraph"))


def static_maximum_image_document():
    document=static_document()
    recipe=json.loads(document.nodes["pattern"].params["recipe"][0])
    recipe.update(width=1024,height=512,blur=[.01,.01],transforms=[[0,1,1,.5,.5,0]]*4)
    recipe["branches"]*=2
    for branch in recipe["branches"]: branch["transforms"]=[[0,1,1,.5,.5,0]]*4
    document.nodes["pattern"].params["recipe"]=[json.dumps(recipe)]
    return document


def static_mixed_program(tmp_path):
    from copy import deepcopy
    from hashlib import sha256
    import nw13_audio
    source=compiler.load_graph(FOLDER/"debris-village-study.nwgraph")
    template=source.nodes["shot"]
    source.nodes={key:node for key,node in source.nodes.items() if node.operator_id!="nw.film.clip"}
    child=static_document();child.nodes["render"].params["duration_ticks"]=["1000"]
    child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
    (tmp_path/"static.nwgraph").write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
    (tmp_path/"clothing.nwgraph").write_bytes((ROOT/"fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph").read_bytes())
    previous="clips"
    for name,target in (("static","static.nwgraph"),("clothing","clothing.nwgraph"),("return","static.nwgraph")):
        clip=deepcopy(template);clip.node_id=name
        clip.params={"duration":["1000"],"local_start":["0"],"label":[name],"production":[target]}
        clip.inputs={"previous":(previous,"out")};source.nodes[name]=clip;previous=name
    source.nodes["sequence"].inputs["clips"]=(previous,"out")
    song=json.loads((FOLDER/"silent-clock.song.json").read_bytes());song["duration_ticks"]=3000
    score=nw13_audio.compile_to_nwas(song)
    (tmp_path/"silent-clock.song.json").write_text(json.dumps(song),encoding="utf-8")
    source.nodes["score"].params["sha256"]=[sha256(score).hexdigest()]
    path=tmp_path/"mixed.nwgraph";path.write_text(compiler.emit_semantic_graph_text(source),encoding="utf-8")
    return structural_program(compiler.load_graph(path))


def rdl3_mutations(model):
    table=next(p for p in model.parameters if p.type==abi.V3_TABLE_TYPE)
    _,rows=nwp_retained.decode(table.value)
    def altered(payload):
        return replace(model,parameters=[replace(p,value=bytes(payload)) if p==table else p for p in model.parameters])
    for name,offset,value in (("magic",0,abi.V2_DRAW_MAGIC),("version",4,2),("draw-count",8,17),
        ("table",12,2),("width-nonpower",16,3),("width-overflow",16,2048),("height-zero",20,0),
        ("branches-zero",24,0),("branches-excess",24,3),("header-reserved",28,1)):
        payload=bytearray(table.value);struct.pack_into("<I",payload,offset,value)
        yield name,altered(payload)
    for name,row,field,value in (("init-phase",0,abi.PHASE,0),("pose",0,abi.POSE,2),
        ("receiver-sentinel",0,27,0),("shadow-source-pass",0,28,1),("camera-source-pass",15,28,1),
        ("reserved-row",15,29,1),("nonzero-range",12,abi.FIRST_INDEX,3),
        ("index-capacity",12,abi.INDEX_COUNT,0xfffffff0),("arguments-alias",12,abi.ARGUMENT,rows[0].arguments),
        ("camera-material",15,abi.MATERIAL,(rows[12].material+1)%65536),("nonpost-image",12,abi.IMAGE,rows[-1].retained),
        ("wrong-post-image",15,abi.IMAGE,2),("wrong-post-image-index",15,abi.IMAGE_INDEX,1),
        ("vertex-index-alias",0,abi.INDEX,rows[0].vertex),("pixel-shader-alias",15,abi.PS,rows[0].ps)):
        payload=bytearray(table.value);struct.pack_into("<I",payload,32+128*row+4*field,value)
        yield name,altered(payload)
    yield "trailing-table-byte",altered(table.value+b"\0")
    yield "old-table-type",replace(model,parameters=[replace(p,type=abi.V2_TABLE_TYPE) if p==table else p for p in model.parameters])
    proof=nwp_retained.parse_ownership(model);bank=next(b for b in proof.banks if b.version==3)
    owned=[r for r in model.resources if r.resource_id in bank.resources]
    scratch=next(r for r in owned if r.name=="image_work_b")
    yield "scratch-size",replace(model,resources=[replace(r,size_bytes=r.size_bytes//2) if r==scratch else r for r in model.resources])
    image=next(r for r in owned if r.name=="image")
    yield "image-size",replace(model,resources=[replace(r,size_bytes=r.size_bytes-4) if r==image else r for r in model.resources])
    root=next(r for r in model.root_signatures if r.root_signature_id in bank.roots and
              any(b.name=="image_work_b" for b in r.bindings))
    init=list(model.initialization)
    at=init.index(op("init.set_root_signature",("root_signature_ref",root.root_signature_id)))
    duplicate=list(init);duplicate[at+2]=replace(duplicate[at+2],operands=(
        *duplicate[at+2].operands[:2],duplicate[at+1].operands[-1]))
    yield "work-bank-alias",replace(model,initialization=duplicate)
    shader=next(s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point=="RetainedImageStore15CS")
    yield "packed8-store",replace(model,shaders=[replace(s,entry_point="RasterStoreCS") if s==shader else s for s in model.shaders])
    role=next(s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point=="RetainedImageMip15CS")
    yield "old-mip-family",replace(model,shaders=[replace(s,family=abi.V2_INIT) if s==role else s for s in model.shaders])
    site=next(i for i,op_ in enumerate(init) if op_.opcode=="init.dispatch" and op_.operands[-1].value==role.shader_id)
    wrong=list(init);wrong[site]=replace(wrong[site],operands=(replace(wrong[site].operands[0],value=1),*wrong[site].operands[1:]))
    yield "mip-work",replace(model,initialization=wrong)
    yield "missing-image-stage",replace(model,initialization=init[:site-4]+init[site+1:])
    yield "duplicate-image-stage",replace(model,initialization=init[:site+1]+init[site-4:site+1]+init[site+1:])
    upload=op("init.upload_resource",("resource_ref",bank.table))
    yield "late-upload",replace(model,initialization=[i for i in init if i!=upload]+[upload])
    created=next(i for i,op_ in enumerate(init) if op_==op("init.create_resource",("resource_ref",scratch.resource_id)))
    yield "late-creation",replace(model,initialization=init[:created]+init[created+1:]+[init[created]])
    frame=list(model.frame);first=next(i for i,op_ in enumerate(frame) if op_==op("frame.execute_indirect",("resource_ref",rows[0].arguments),("u32",1)))
    yield "missing-shadow",replace(model,frame=frame[:first]+frame[first+1:])
    affine=next((s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point=="RetainedImageBranchAffineCS"),None)
    if affine:
        site=next(i for i,op_ in enumerate(init) if op_.opcode=="init.dispatch" and op_.operands[-1].value==affine.shader_id)
        changed=init[:site-4]+init[site+1:]
        changed=[op_ for op_ in changed if not (op_.opcode=="init.create_pipeline" and op_.operands[0].value==affine.shader_id)]
        yield "branch-parity",replace(model,initialization=changed,shaders=[s for s in model.shaders if s!=affine])
    extra=next((b for b in proof.banks if b.version==2),None)
    if extra:
        payload=bytearray(table.value);struct.pack_into("<I",payload,32+128*15+4*abi.IMAGE,extra.rows[-1].retained)
        yield "foreign-v2-image",altered(payload)


def test_rdl3_python_ownership_relocates_static_banks_and_keeps_old_init_obligations(tmp_path,monkeypatch):
    document,film,lowered,mixed=static_mixed_program(tmp_path)
    cases={"neutral":standalone(document=static_document()),
           "source":standalone(document=static_document("bwsquare-static-source")),
           "max-image":standalone(document=static_maximum_image_document()),
           "mixed":mixed}
    for name,model in cases.items():
        proof=nwp_retained.parse_ownership(model);bank=next(b for b in proof.banks if b.version==3)
        assert len(bank.rows)==16 and len(bank.resources)==38 and len(bank.roots)==10
        data=wire.encode_package(model)
        assert wire.encode_package(wire.decode_package(data,allow_dev=True))==data
        logical=schedule.build_logical_schedule(model,frames_in_flight=2)
        work_ids={r.resource_id for r in model.resources if r.resource_id in bank.resources and r.name.startswith("image_work_")}
        for resource in logical.resources:
            if resource.resource_id in work_ids:
                assert not any(a.phase=="frame" for a in resource.access)
        for tag,malformed in rdl3_mutations(model):
            data=encode_invalid(malformed,monkeypatch)
            valid,diagnostics=wire.validate_package_bytes(data)
            assert not valid and "package_retained_schedule" in {d["code"] for d in diagnostics},(name,tag,diagnostics)
    proof=nwp_retained.parse_ownership(cases["mixed"])
    assert [b.version for b in proof.banks]==[3,2] and len(proof.body_spans)==3
    first,middle,last=[tuple(cases["mixed"].frame[a:b]) for a,b in proof.body_spans]
    assert first==last and first!=middle
    assert proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    cap=replace(cases["mixed"].capability,required_init_instructions=tuple(
        name for name in cases["mixed"].capability.required_init_instructions if name!="init.execute_indirect"))
    with pytest.raises(ValueError,match="legacy retained"):
        nwp_retained.parse_ownership(replace(cases["mixed"],capability=cap))

    from release_sample_delivery import check_raster_program
    check_raster_program(document,film,mixed,lowered)
    table=next(p for p in mixed.parameters if p.type==abi.V3_TABLE_TYPE)
    payload=bytearray(table.value)
    for row in range(12,16):struct.pack_into("<I",payload,32+128*row+4*abi.MATERIAL,65535)
    forged=replace(mixed,parameters=[replace(p,value=bytes(payload)) if p==table else p for p in mixed.parameters])
    wire.encode_package(forged)  # Structurally valid ownership is not source authority.
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        check_raster_program(document,film,forged,lowered)
