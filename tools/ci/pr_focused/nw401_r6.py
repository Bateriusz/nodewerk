"""Private, device-free neutral R6 producer and independent receiver primitives.

The host owns tool/source authentication, sealed transport, resource accounting,
positive retirement and dispatch. No result here authorizes opening a device.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import re

import neutral_rgt1_init as w

ARMS = (9, 11)
PEER = 604
SOURCE_SHA = "8908070136b5c220c6d92d9d8b39802da6183e82946ff98db1fc9dbcca4d415c"
ROSTER = ("arm9.nwp", "arm11.nwp", "wrong9.nwp", "wrong11.nwp")
need = w.need


def program_key(role):
    p = role.generated
    return (p.hlsl, p.entry_point, p.target, p.family, tuple(p.thread_group))


def sources():
    need(w.digest(w.SOURCE.read_bytes()) == SOURCE_SHA, "unexpected neutral fixture bytes")
    arms, peers = {}, {}
    for flag in ARMS:
        leaf = arms[flag] = w.source_leaf(flag)
        ordinary = w.roster(leaf.shaders, "shader_id")
        wrong = w.roster(w.source_leaf(flag, wrong_peer=True).shaders, "shader_id")
        need(wrong.keys() == ordinary.keys() and
             [i for i in ordinary if program_key(ordinary[i]) != program_key(wrong[i])] == [PEER] and
             program_key(ordinary[PEER])[1:] == program_key(wrong[PEER])[1:],
             "wrong-peer change is not confined to the actual 604 program")
        peers[flag] = wrong[PEER]
    need(program_key(peers[9]) != program_key(peers[11]), "duplicate negative program")
    return arms, peers


def with_peer(model, blob):
    return replace(model, shaders=tuple(replace(s, blob=blob) if s.shader_id == PEER else s
                                        for s in model.shaders))


def assemble(arms, peers, compiled, independent, *, release):
    """Pure package boundary, also used with structural containers in CPU tests."""
    data = {}
    for flag in ARMS:
        model = w.model_of(arms[flag], compiled, release=release)
        data[f"arm{flag}.nwp"] = w.wire.encode_package(model)
        peer = compiled(peers[flag])
        need(peer == independent(peers[flag]), "unexpected compiled negative")
        wrong = data[f"wrong{flag}.nwp"] = w.wire.encode_package(with_peer(model, peer))
        w.actual_writers(w.wire.decode_package(wrong, allow_dev=not release))
        try:
            w.admit(flag, wrong, independent, release=release)
        except ValueError as exc:
            need(str(exc) == "neutral RGT1 INIT: actual writer 604 differs",
                 "negative rejected for the wrong reason")
        else:
            raise ValueError("wrong peer accepted by producer")
    w.admit_pair(data["arm9.nwp"], data["arm11.nwp"], independent, release=release)
    need(len(set(data.values())) == 4 and compiled(peers[9]) != compiled(peers[11]),
         "producer duplicated a negative")
    return data


def prepare_windows(scratch: Path, dxc: Path, dxc_sha256, slots):
    """Called only inside the owned Windows build with a verified NW-02 helper."""
    import os
    need(os.name == "nt" and type(slots) is int and 1 <= slots <= 2 and
         w.compiler._PARALLEL_DIGEST_HELPER.get() is not None and
         os.environ.get("NODEWERK_NW03_TEST_DIGEST") != "1", "unowned Windows build")
    need(dxc.is_absolute() and not dxc.is_symlink() and dxc.is_file() and
         w.digest(dxc.read_bytes()) == dxc_sha256, "DXC identity")
    arms, peers = sources()

    def compile_roles(name, roles):
        path = scratch / name
        path.mkdir()
        unique = {program_key(role): role for role in roles}

        def compile_one(item):
            i, (key, role) = item
            result = w.compiler.compile_generated_shader(
                role.generated, path / str(i) / f"raster-{role.shader_id}.dxil", dxc_executable=str(dxc),
                pinned_dxc_version="1.8.2407.7", optimization="O2")
            return key, result["blob"]

        with ThreadPoolExecutor(max_workers=slots) as pool:
            return dict(pool.map(compile_one, enumerate(unique.items())))

    all_roles = [role for arm in arms.values() for role in arm.shaders] + list(peers.values())
    materialized = compile_roles("producer", all_roles)
    # Independent compiler outputs, never a self-comparison of the package cache.
    expected_arms, expected_peers = sources()
    writers = [role for leaf in expected_arms.values() for role in leaf.shaders
               if role.shader_id in w.GEOMETRY_WRITERS] + list(expected_peers.values())
    expected = compile_roles("expected", writers)
    data = assemble(arms, peers, lambda r: materialized[program_key(r)],
                    lambda r: expected[program_key(r)], release=True)
    need(w.digest(dxc.read_bytes()) == dxc_sha256, "DXC changed")
    return data


def replay_linux(data, replay):
    """Only on the isolated receiver. Reconstruct both role sets before INIT.

    data contains only the four packets from the authenticated original archive.
    A fresh owned RasterShaderReplay must enforce the existing tool limits.
    """
    need(set(data) == set(ROSTER) and len(set(data.values())) == 4 and
         all(type(raw) is bytes and 0 < len(raw) <= w.MAX_PACKAGE for raw in data.values()),
         "wrong R6 input roster")
    _, peers = sources()
    cache, receipts, negatives = {}, {}, []
    for arm in ARMS:
        raw = data[f"arm{arm}.nwp"]
        model = w.wire.decode_package(raw, allow_dev=False, max_total_bytes=w.MAX_PACKAGE,
                                      max_section_bytes=w.MAX_PACKAGE)
        actual = w.roster(model.shaders, "shader_id")
        observed = receipts[arm] = {}

        def verify(role, blob):
            p = role.generated
            result = replay.verify(hlsl=p.hlsl, slot=role.shader_id, actual_dxil=blob,
                                   entry_point=p.entry_point, target=p.target,
                                   thread_group=p.thread_group, family=p.family)
            need(type(result) is dict and set(result) == {"windows_dxil_sha256", "linux_dxil_sha256",
                                                          "canonical_ir_sha256"} and
                 all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v) for v in result.values()) and
                 result["windows_dxil_sha256"] == w.digest(blob), "unbound program receipt")
            return dict(result)

        def bind(role):
            slot = role.shader_id
            blob = actual[slot].blob
            key = (slot, role.root_signature_id, program_key(role), blob)
            # One immutable Windows byte string, same source and same slot,
            # same pinned tool instance, only within this single A/B replay.
            if arm == 9:
                cache[key] = verify(role, blob)
            need(key in cache and slot not in observed, "unverified or repeated writer")
            observed[slot] = cache[key]
            return blob

        checked = w.admit(arm, raw, bind)
        need(checked.package_bytes is raw and set(observed) == w.GEOMETRY_WRITERS,
             "missing actual writer")
        wrong = data[f"wrong{arm}.nwp"]
        altered = w.wire.decode_package(wrong, allow_dev=False, max_total_bytes=w.MAX_PACKAGE,
                                        max_section_bytes=w.MAX_PACKAGE)
        bad = w.roster(altered.shaders, "shader_id")[PEER].blob
        need(bad != actual[PEER].blob and wrong == w.wire.encode_package(with_peer(model, bad)),
             "negative differs outside 604")
        verify(peers[arm], bad)  # genuine compiled, independently derived peer
        correct = w.roster(w.source_leaf(arm).shaders, "shader_id")[PEER]
        try:
            verify(correct, bad)
        except ValueError as exc:
            need(str(exc) == ("raster shader replay: sealed " + correct.generated.entry_point +
                              " differs from independently compiled program"),
                 "negative did not reach actual-program mismatch")
        else:
            raise ValueError("independent Linux receiver accepted wrong peer")
        negatives.append([arm, PEER, "actual-program-mismatch", 0, w.digest(bad)])
    need(receipts[9] == receipts[11] and negatives[0][-1] != negatives[1][-1],
         "incomplete A/B discrimination")
    return {"writers": [[flag, [[k, row[k]["windows_dxil_sha256"]] for k in sorted(row)]]
                        for flag, row in receipts.items()],
            "negatives": negatives, "replays": receipts}
