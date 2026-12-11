"""Portable negatives for original retained-PSO input admission and role resolution."""
from copy import deepcopy
import io
import json
from pathlib import Path
import stat
import sys
from types import SimpleNamespace as NS
import warnings
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import retained_pso_inputs as inputs
import retained_pso_batch as batch


def _zip(rows):
    out = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, value in rows:
                archive.writestr(name, value)
    return out.getvalue()


def test_original_archive_member_admission():
    rows = [("source/.gitattributes", b"a"), ("FHD/film.nwp", b"b")]
    assert inputs.archive_members(_zip(rows)) == dict(rows)
    link = zipfile.ZipInfo("source/link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    for bad in ([('../x', b'x')], [('source/../x', b'x')], [('source/C:stream', b'x')],
                [('source/CON.txt', b'x')], [('source/x.', b'x')], [('source/x ', b'x')],
                [('source/x', b'x'), ('source/X', b'y')],
                [('source/x', b'x'), ('source/x', b'x')], [('unknown/x', b'x')],
                [('source/', b'')], [(link, b'target')]):
        with pytest.raises(ValueError):
            inputs.archive_members(_zip(bad))

    # ZipInfo normalizes native separators on Windows at write time. Put the
    # malformed name into both ZIP headers so the reader sees the same actual
    # bytes on every host, rather than a silently normalized valid member.
    raw = _zip([("source/x", b"x")])
    assert raw.count(b"source/x") == 2  # local and central directory names
    raw = raw.replace(b"source/x", b"source\\x")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.infolist()[0].orig_filename == "source\\x"
    with pytest.raises(ValueError, match="unsafe archive"):
        inputs.archive_members(raw)


def test_original_archive_expansion_bounds(monkeypatch):
    raw = _zip([("source/a", b"abcd"), ("source/b", b"efgh")])
    with monkeypatch.context() as m:
        m.setattr(inputs, "MAX_MEMBER", 3)
        with pytest.raises(ValueError, match="expansion"):
            inputs.archive_members(raw)
    with monkeypatch.context() as m:
        m.setattr(inputs, "MAX_EXPANDED", 7)
        with pytest.raises(ValueError, match="expansion"):
            inputs.archive_members(raw)
    monkeypatch.setattr(inputs, "MAX_MEMBERS", 1)
    with pytest.raises(ValueError, match="count"):
        inputs.archive_members(raw)


def _encoded(value):
    return json.dumps(value, sort_keys=True).encode()


def _original(monkeypatch):
    role = "P0"
    pin = batch.ARCHIVES[role]
    name = inputs.SAMPLES[role] + ".nwgraph"
    path = "samples/" + inputs.SAMPLES[role] + "/" + name
    members = {"source/" + name: b"graph", "README.md": b"guide"}
    sources = {path: inputs.git_blob(b"graph")}
    profiles = {}
    for profile, (render_profile, extent) in inputs.PROFILES.items():
        package, image = b"package" + profile.encode(), b"image" + profile.encode()
        members[profile + "/film.nwp"] = package
        members[profile + "/nodewerk-player.exe"] = image
        members[profile + "/composition.json"] = _encoded({"render_profile": render_profile, "render_extent": extent,
            "package_file": "film.nwp", "package_bytes": len(package), "package_sha256": inputs.sha(package),
            "executable_bytes": len(image), "executable_sha256": inputs.sha(image), "ok": True,
            "success": True, "delivery_state": "whole-film-executable"})
        profiles[profile] = {"role": "whole-film-shipping.v1", "extent": extent, "shared_build": "shared-film-build"}
    monkeypatch.setitem(inputs.FHD_PACKAGE, role, inputs.sha(members["FHD/film.nwp"]))
    receipt = {"version": 1, "role": "production-three-resolution.v1", "state": "unqualified-build-input",
        "repository": "Bateriusz/nodewerk", "source": pin.source, "tree": inputs.TREES[role],
        "run": str(pin.run), "attempt": str(pin.attempt), "target": {"id": "sample." + inputs.SAMPLES[role],
            "kind": "sample", "graph": path, "shipping_role": "whole-film-shipping.v1",
            "inputs": {path: {"blob": sources[path], "name": name}}}, "profiles": profiles,
        "build_facts": {"effective": {"NW_BUILD_PROFILE": "release", "NW05_FROZEN_EMBEDDED_SPECIALIZATION": "OFF",
            "NW10_COMPACT_PACKAGE": "OFF", "NW_FILM_DXR_COMPARISON": "OFF", "NW_ENABLE_DLSS": "OFF"}}}
    _seal(members, receipt)
    return role, members, receipt, sources


def _seal(members, receipt):
    members["SHA256.txt"] = "".join(inputs.sha(raw) + "  " + name + "\n" for name, raw in sorted(members.items())
                                    if name not in {"receipt.json", "SHA256.txt"}).encode()
    receipt["files"] = {name: inputs.sha(raw) for name, raw in members.items() if name != "receipt.json"}
    members["receipt.json"] = _encoded(receipt)


def test_original_receipt_source_and_profile_controls(monkeypatch):
    role, members, receipt, sources = _original(monkeypatch)
    def verify(data, tree=inputs.TREES[role], source_blobs=sources):
        return inputs.verify_members(role, data, tree, source_blobs)
    assert verify(members) == receipt
    for change in (lambda r: r.update(attempt="2"), lambda r: r.update(tree="0" * 40),
                   lambda r: r["build_facts"]["effective"].update(NW_FILM_DXR_COMPARISON="ON"),
                   lambda r: r["profiles"]["FHD"].update(extent=[64, 64])):
        other, modified = dict(members), deepcopy(receipt)
        change(modified)
        _seal(other, modified)
        with pytest.raises(ValueError):
            verify(other)
    for name in ("FHD/film.nwp", "source/" + inputs.SAMPLES[role] + ".nwgraph"):
        other, modified = dict(members), deepcopy(receipt)
        other[name] = b"substituted"
        _seal(other, modified)
        with pytest.raises(ValueError):
            verify(other)
    other, modified = dict(members), deepcopy(receipt)
    other["extra"] = b"extra"
    _seal(other, modified)
    with pytest.raises(ValueError, match="inventory"):
        verify(other)
    with pytest.raises(ValueError, match="source inventory"):
        verify(members, source_blobs={})
    with pytest.raises(ValueError, match="duplicate JSON"):
        inputs.json_object(b'{"a":1,"a":2}')


def _op(opcode, *operands):
    return NS(opcode=opcode, operands=[NS(type=t, value=v) for t, v in operands])


def _model():
    # Deliberately relocate roles away from local IDs, reverse shader record order,
    # and keep two same-entry producer shaders distinguishable by owned buffers.
    shaders = [NS(shader_id=sid, root_signature_id=rid, entry_point=entry,
        target="cs_6_0", blob=bytes([sid]), thread_group_x=64, thread_group_y=1, thread_group_z=1)
        for sid, rid, entry in [(92, 12, "RetainedProducerCS"), (41, 5, "RetainedProducerCS"),
                                (71, 8, "RetainedReceiverCS")]]
    roots = [NS(root_signature_id=rid, blob=bytes([rid]), dword_cost=count,
                bindings=[NS(usage="uav", slot=i, space=0, root_parameter=i) for i in range(count)])
             for rid, count in [(5, 2), (12, 2), (8, 3)]]
    init = [_op("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots]
    init += [_op("init.create_pipeline", ("shader_ref", s.shader_id), ("root_signature_ref", s.root_signature_id))
             for s in shaders]
    bindings = set()
    for sid, rid, resources in [(41, 5, (54, 55)), (92, 12, (60, 61)), (71, 8, (35, 36, 37))]:
        init.append(_op("init.set_root_signature", ("root_signature_ref", rid)))
        for i, resource in enumerate(resources):
            bindings.add((rid, i, resource))
            init.append(_op("init.set_descriptor_table", ("u32", i), ("string", "cbv_srv_uav"), ("resource_ref", resource)))
        init.append(_op("init.dispatch", ("u32", 1), ("u32", 1), ("u32", 1), ("shader_ref", sid)))
    bank = NS(rows=[NS(phase=phase, role=role, image=image, vertex=v, index=i)
                    for phase, role, image, v, i in [(0, 0, 0, 54, 55), (0, 0, 1, 60, 61), (1, 1, 0, 35, 36)]],
              shaders={41, 92, 71}, roots={5, 12, 8})
    owner = NS(banks=[bank], init_indices=set(range(len(init))), binds=lambda r, p, v: (r, p, v) in bindings)
    return NS(shaders=shaders, root_signatures=roots, initialization=init), owner


def test_original_role_resolution_uses_owned_dispatch_not_shader_name(monkeypatch):
    model, owner = _model()
    monkeypatch.syspath_prepend(str(inputs.TOOLS))
    model.resources=[]
    model.frame=[_op("frame.select_cue"),_op("frame.present",("resource_ref",2))]
    model.history=[]
    plan=inputs.context_plan(model)
    assert plan["setup"]=={"present":True,"cue":True,"sampler":False,"package_rtv":False,"package_dsv":False,"upload":False,"resource_ids":[]}
    model.resources=[NS(resource_id=i,usage=u) for i,u in enumerate(("sampler","rtv_srv","dsv_srv"),1)]
    model.initialization.append(_op("init.upload_resource",("resource_ref",54)))
    assert inputs.context_setup_plan(model)=={"present":True,"cue":True,"sampler":True,"package_rtv":True,"package_dsv":True,"upload":True,"resource_ids":[1,2,3]}
    buf=inputs.context_resource(NS(resource_id=7,kind="buffer",size_bytes=8192,usage="uav"))
    assert buf["committed"]==buf["placed"]==dict(dimension=1,width=8192,height=1,depth_or_array=1,mips=1,format=0,flags=4,layout=1)
    depth=inputs.context_resource(NS(resource_id=8,kind="texture2d",width=1920,height=1080,array_size=1,mip_levels=1,
                                     usage="dsv_srv",format="DXGI_FORMAT_D32_FLOAT"))
    assert depth["committed"]==depth["placed"]==dict(dimension=3,width=1920,height=1080,depth_or_array=1,mips=1,format=39,flags=2,layout=0)
    placed_only=inputs.context_resource(NS(resource_id=9,kind="texture2d",width=4,height=4,array_size=1,mip_levels=1,
                                           usage="srv",format="DXGI_FORMAT_R16_FLOAT"))
    assert placed_only["committed"]["format"]==0 and placed_only["placed"]["format"]==54
    model.initialization.pop()
    model.resources=[]
    assert len(plan["instructions"])==len(model.initialization)
    assert [r["ordinal"] for r in plan["instructions"]]==list(range(len(model.initialization)))
    dispatch=next(op for op in model.initialization if op.opcode=="init.dispatch")
    changed=deepcopy(dispatch)
    changed.operands[3].value=92 if dispatch.operands[3].value!=92 else 41
    assert inputs.instruction_digest(dispatch)!=inputs.instruction_digest(changed)
    table=next(op for op in model.initialization if op.opcode=="init.set_descriptor_table")
    changed=deepcopy(table);changed.operands[1].value="sampler"
    assert inputs.instruction_digest(table)!=inputs.instruction_digest(changed)
    seq = inputs.projection(model)
    roles = inputs.retained_roles(model, owner, seq)
    assert [roles[k]["shader"] for k in ("G1", "G2", "receiver")] == [41, 92, 71]
    assert [p["shader"] for p in seq if p["op"] == "compute"] == [92, 41, 71]
    assert roles["G1"]["resources"] == [54, 55]
    assert roles["receiver"]["resources"] == [35, 36, 37]
    assert inputs.same_pair(roles["G1"], dict(roles["G1"], root=999, shader=888))
    assert not inputs.same_pair(roles["G1"], roles["G2"])
    assert not inputs.same_pair(roles["G1"], dict(roles["G1"], root_layout=[]))


def test_original_role_resolution_rejects_wrong_root_and_unowned_dispatch():
    model, owner = _model()
    model.initialization[3].operands[1].value = 5
    with pytest.raises(ValueError, match="pairing"):
        inputs.projection(model)
    model, owner = _model()
    seq = inputs.projection(model)
    owner.binds = lambda *_: False
    with pytest.raises(ValueError, match="binding differs"):
        inputs.retained_roles(model, owner, seq)
    model, owner = _model()
    owner.init_indices = set()
    with pytest.raises(ValueError, match="incomplete"):
        inputs.retained_roles(model, owner, inputs.projection(model))
