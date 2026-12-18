"""Portable record and integer-code controls; no compiled/rendered witness."""
from dataclasses import replace
import hashlib
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import nwp_frame_color_resolve as resolve
import nwp_package as nwp


def instruction(name, *args):
    return nwp.Instruction(name, tuple(nwp.InstructionOperand(k, v) for k, v in args))


def texture(identity, w, h, color, family="graphics.nw06.raster_surface", slot=0):
    return nwp.ResourceDescriptor(identity, f"attachment_{identity}", "texture2d",
                                  resolve.RGBA8 if color else resolve.D32,
                                  "rtv_srv" if color else "dsv", family, slot,
                                  width=w, height=h, size_bytes=w * h * 4)


def fixture(*, offset=0, frame_offset=0):
    """Use actual stock records, abstract shaders and explicit outer owner joins."""
    a = resolve.ResolveRow(0, 10 + offset, 512, 256, 20 + offset, 21 + offset,
                           256, 256, 30 + offset, 31 + offset, 40 + offset,
                           50 + offset, 60 + offset, 61 + offset)
    b = replace(a, ordinal=1, color=22 + offset, depth=23 + offset,
                dst_w=128, dst_h=128, vs=32 + offset, ps=33 + offset, args=51 + offset)
    p = nwp.NwpPackage()
    clock_id = 1 + offset
    p.parameters = [nwp.ParameterRecord(clock_id, "time", "uint", "frame", 1, bytes(4)),
                    resolve.selector_parameter(99 + offset, (a, b))]
    p.resources = [
        texture(a.producer, 512, 256, True), texture(11 + offset, 512, 256, False),
        texture(12 + offset, 160, 90, True), texture(13 + offset, 160, 90, False),
        nwp.ResourceDescriptor(a.vertices, "resolve_vertices", "buffer", resolve.FLOAT4,
                               "uav", "compute.nw06.raster_init", size_bytes=96),
        nwp.ResourceDescriptor(a.indices, "resolve_indices", "buffer", resolve.UINT,
                               "uav", "compute.nw06.raster_init", size_bytes=12),
    ]
    args_binds = []
    binding = (nwp.RootBinding("source_color", "srv", 0, 0, 0),)
    p.root_signatures = [
        nwp.RootSignatureRecord(a.root, resolve.FAMILY, resolve.CONVENTION,
                                1, nwp.make_root_signature_blob(resolve.FAMILY, binding, flags=1),
                                binding)]
    p.initialization = [instruction("init.create_root_signature", ("root_signature_ref", a.root))]
    p.frame = [instruction("frame.set_timeline", ("u32", clock_id), ("u64", 0)),
               instruction("frame.execute_indirect", ("resource_ref", 88 + offset), ("u32", 1)),
               instruction("frame.barrier", ("u32", 8), ("resource_ref", a.producer))]
    for row in (a, b):
        p.resources += [
            texture(row.color, row.dst_w, row.dst_h, True, resolve.FAMILY, row.ordinal),
            texture(row.depth, row.dst_w, row.dst_h, False, resolve.FAMILY, row.ordinal),
            nwp.ResourceDescriptor(row.args, "args", "buffer", resolve.UINT, "uav",
                                   "compute.nw06.raster_init", size_bytes=20)]
        p.shaders += [
            nwp.ShaderRecord(row.vs, "ResolveVS", "vs_6_0", b"abstract stage record",
                             row.root, resolve.FAMILY, 1, 1, 1),
            nwp.ShaderRecord(row.ps, "ResolvePS", "ps_6_0", b"abstract stage record",
                             row.root, resolve.FAMILY, 1, 1, 1),
        ]
        for rid in (row.color, row.depth, row.args):
            p.initialization.append(instruction("init.create_resource", ("resource_ref", rid)))
        args_binds.append(len(p.initialization))
        p.initialization.append(instruction("init.set_descriptor_table", ("u32", row.ordinal),
                                            ("string", "cbv_srv_uav"), ("resource_ref", row.args)))
        p.initialization.append(instruction(
            "init.create_graphics_pipeline_state", ("shader_ref", row.vs), ("shader_ref", row.ps),
            ("root_signature_ref", row.root), ("resource_ref", row.color),
            ("resource_ref", row.depth), ("u32", 0x20)))
        p.frame += [
            instruction("frame.set_render_targets", ("resource_ref", row.color), ("resource_ref", row.depth)),
            instruction("frame.set_viewport_scissor", ("u32", 0), ("u32", 0),
                        ("u32", row.dst_w), ("u32", row.dst_h)),
            instruction("frame.set_indexed_mesh", ("resource_ref", row.vertices), ("resource_ref", row.indices)),
            instruction("frame.set_graphics_root_signature", ("root_signature_ref", row.root)),
            instruction("frame.set_graphics_descriptor_table", ("u32", 0), ("string", "cbv_srv_uav"),
                        ("resource_ref", a.producer)),
            instruction("frame.set_graphics_pipeline", ("shader_ref", row.vs)),
            instruction("frame.execute_indirect", ("resource_ref", row.args), ("u32", 1)),
            instruction("frame.barrier", ("u32", 8), ("resource_ref", row.color)),
        ]
    p.frame.append(instruction("frame.set_render_targets", ("resource_ref", 12 + offset), ("resource_ref", 13 + offset)))
    reads = []
    for row in (a, b):
        reads.append(len(p.frame))
        p.frame += [
            instruction("frame.set_graphics_descriptor_table", ("u32", 1),
                        ("string", "cbv_srv_uav"), ("resource_ref", row.color)),
            instruction("frame.execute_indirect", ("resource_ref", 89 + offset + row.ordinal), ("u32", 1)),
        ]
    route = resolve.FrameRoute(2 + frame_offset, reads[0] + frame_offset,
                               reads[1] + frame_offset, 1, 1)
    scope = resolve.BankScope(99 + offset, a.producer, 11 + offset,
                              12 + offset, 13 + offset, (route,), *args_binds)
    return p, scope, a, b


def mutate_operand(rows, index, operand, new):
    row = rows[index]
    items = list(row.operands)
    items[operand] = replace(items[operand], value=new)
    rows[index] = replace(row, operands=tuple(items))


class SelectorTests(unittest.TestCase):
    def test_exact_canonical_bytes(self):
        _, _, a, b = fixture()
        frozen = (b"FCR1" + struct.pack("<3I", 1, 2, 56) +
                  struct.pack("<28I", 0, 10, 512, 256, 20, 21, 256, 256, 30, 31, 40, 50, 60, 61,
                              1, 10, 512, 256, 22, 23, 128, 128, 32, 33, 40, 51, 60, 61))
        self.assertEqual(len(frozen), 128)
        self.assertEqual(resolve.encode_selector((a, b)), frozen)
        self.assertEqual(resolve.decode_selector(frozen), (a, b))

    def test_reject_duplicate_binding_and_invalid_domains(self):
        _, _, a, b = fixture()
        for bad in (replace(b, vs=a.vs), replace(b, ps=a.ps), replace(b, depth=a.depth),
                    replace(b, producer=a.color), replace(b, root=99), replace(b, vertices=80),
                    replace(b, ordinal=0), replace(b, dst_w=0), replace(b, dst_h=127),
                    replace(b, dst_h=512), replace(b, src_w=2048), replace(b, ps=-1),
                    replace(b, ps=True)):
            with self.subTest(row=bad), self.assertRaises(resolve.ResolveError):
                resolve.encode_selector((a, bad))

    def test_reject_noncanonical_lengths_header_and_order(self):
        _, _, a, b = fixture()
        frozen = resolve.encode_selector((a, b))
        bad = [frozen + b"\0", frozen[:-1], frozen[:16] + frozen[72:] + frozen[16:72]]
        for k, n in ((0, 0), (4, 2), (8, 3), (12, 4)):
            bad.append(frozen[:k] + struct.pack("<I", n) + frozen[k + 4:])
        for blob in bad:
            with self.subTest(blob=blob[:16]), self.assertRaises(resolve.ResolveError):
                resolve.decode_selector(blob)


class OwnershipTests(unittest.TestCase):
    def test_direct_and_legacy_no_overlap(self):
        p, scope, a, b = fixture()
        proof = resolve.verify_ownership(p, (scope,))
        self.assertEqual(proof.roots, {40})
        self.assertEqual(proof.shaders, {30, 31, 32, 33})
        self.assertEqual(proof.resources, {a.color, a.depth, b.color, b.depth, a.args, b.args})
        self.assertEqual(len(proof.frame_indices), 19)
        self.assertEqual(len(proof.init_indices), 11)
        legacy = nwp.NwpPackage()
        legacy.resources.append(texture(10, 512, 256, True, "graphics.nw06.retained_surface.v12"))
        self.assertFalse(resolve.verify_ownership(legacy, ()).resources)

    def test_relocated_two_banks_and_reentry_and_foreign_discrimination(self):
        p, sa, a, b = fixture()
        q, sb, x, _ = fixture(offset=200, frame_offset=len(p.frame))
        original_length = len(p.frame)
        init_offset = len(p.initialization)
        sb = replace(sb, argument_bind0=sb.argument_bind0 + init_offset,
                     argument_bind1=sb.argument_bind1 + init_offset)
        for field in ("resources", "parameters", "shaders", "root_signatures", "initialization", "frame"):
            getattr(p, field).extend(getattr(q, field))
        again = sa.routes[0]
        delta = len(p.frame)
        sa = replace(sa, routes=(again, replace(again, resolve_start=again.resolve_start + delta,
                                               material0=again.material0 + delta,
                                               material1=again.material1 + delta)))
        p.frame += p.frame[:original_length]
        self.assertEqual(len(resolve.verify_ownership(p, (sa, sb)).frame_indices), 57)
        mutate_operand(p.frame, sb.routes[0].material0, 2, a.color)
        with self.assertRaisesRegex(resolve.ResolveError, "own ordered view"):
            resolve.verify_ownership(p, (sa, sb))

    def test_reciprocal_family_state_role_controls(self):
        for kind in ("legacy-dsv", "foreign-rtv", "foreign-bank-dsv",
                     "valid-raster-depth-state", "legacy-retained-state", "duplicate-vs-ref",
                     "duplicate-ps-ref", "duplicate-definition", "swapped-psos", "wrong-shader-stage",
                     "shader-root", "serialized-root", "orphan-selector", "missing-selector",
                     "orphan-tagged-object", "second-source", "alias", "extra-foreign-view-read",
                     "wrong-receiver", "wrong-slot", "wrong-size", "foreign-args", "extra-init",
                     "mixed-legacy-root", "shader-flags", "late-bind"):
            p, scope, a, b = fixture()
            target = next(i for i, op in enumerate(p.initialization)
                          if op.opcode == "init.create_graphics_pipeline_state")
            scopes = (scope,)
            by_id = {r.resource_id: i for i, r in enumerate(p.resources)}
            if kind == "legacy-dsv":
                i = by_id[a.depth]
                p.resources[i] = replace(p.resources[i], pass_family="graphics.nw06.retained_surface.v12")
            elif kind == "foreign-rtv":
                i = by_id[a.color]
                p.resources[i] = replace(p.resources[i], pass_family="graphics.nw06.raster_surface")
            elif kind == "foreign-bank-dsv":
                p.resources.append(texture(71, 256, 256, False, resolve.FAMILY))
                mutate_operand(p.initialization, target, 4, 71)
            elif kind == "valid-raster-depth-state":
                mutate_operand(p.initialization, target, 5, 0x2c)
            elif kind == "legacy-retained-state":
                mutate_operand(p.initialization, target, 5, 0x180)
            elif kind == "duplicate-vs-ref":
                mutate_operand(p.initialization, target, 0, b.vs)
            elif kind == "duplicate-ps-ref":
                mutate_operand(p.initialization, target, 1, b.ps)
            elif kind == "duplicate-definition":
                p.shaders.append(p.shaders[0])
            elif kind == "swapped-psos":
                mutate_operand(p.frame, scope.routes[0].resolve_start + 6, 0, b.vs)
            elif kind == "wrong-shader-stage":
                p.shaders[1] = replace(p.shaders[1], target="vs_6_0")
            elif kind == "shader-root":
                p.shaders[0] = replace(p.shaders[0], root_signature_id=99)
            elif kind == "serialized-root":
                p.root_signatures[0] = replace(p.root_signatures[0],
                                               blob=nwp.make_root_signature_blob(
                                                   resolve.FAMILY, p.root_signatures[0].bindings, flags=0))
                self.assertNotEqual(p.root_signatures[0].blob, fixture()[0].root_signatures[0].blob)
            elif kind == "orphan-selector":
                scopes = ()
            elif kind == "missing-selector":
                p.parameters.clear()
            elif kind == "orphan-tagged-object":
                p.resources.append(texture(70, 256, 256, True, resolve.FAMILY))
            elif kind == "second-source":
                mutate_operand(p.frame, scope.routes[0].resolve_start + 13, 2, a.color)
            elif kind == "alias":
                mutate_operand(p.frame, scope.routes[0].material1, 2, a.color)
            elif kind == "extra-foreign-view-read":
                p.frame.append(instruction("frame.set_descriptor_table", ("u32", 0),
                                           ("string", "cbv_srv_uav"), ("resource_ref", a.color)))
            elif kind == "wrong-receiver":
                mutate_operand(p.frame, scope.routes[0].resolve_start + 17, 0, a.color)
            elif kind == "wrong-slot":
                i = by_id[b.color]
                p.resources[i] = replace(p.resources[i], binding_slot=0)
            elif kind == "wrong-size":
                i = by_id[b.depth]
                p.resources[i] = replace(p.resources[i], height=256)
            elif kind == "foreign-args":
                mutate_operand(p.initialization, scope.argument_bind0, 2, b.args)
            elif kind == "extra-init":
                p.initialization.append(p.initialization[scope.argument_bind0])
            elif kind == "mixed-legacy-root":
                p.root_signatures[0] = replace(p.root_signatures[0], family="graphics.nw06.raster_surface")
            elif kind == "shader-flags":
                p.shaders[0] = replace(p.shaders[0], flags=1)
            else:
                p.frame[scope.routes[0].material0] = instruction("frame.draw", ("u32", 3), ("u32", 0))
            with self.subTest(kind=kind), self.assertRaises(resolve.ResolveError):
                resolve.verify_ownership(p, scopes)

    def test_metadata_selector_is_not_a_timeline_parameter(self):
        p, scope, _, _ = fixture()
        positive = resolve.verify_ownership(p, (scope,))
        self.assertIn(scope.selector_id, {x.parameter_id for x in p.parameters})
        mutate_operand(p.frame, 0, 0, scope.selector_id)
        with self.assertRaisesRegex(resolve.ResolveError, "selects metadata-only"):
            resolve.verify_ownership(p, (scope,))
        # Restore the actual parameter identity. A numerically equal tick is
        # not a reference: its value and all unrelated operations may remain.
        mutate_operand(p.frame, 0, 0, 1)
        mutate_operand(p.frame, 0, 1, scope.selector_id)
        self.assertEqual(resolve.verify_ownership(p, (scope,)), positive)

    def test_legacy_or_reader_default_never_silently_adopts_resolve_family(self):
        p, scope, _, _ = fixture()
        with self.assertRaisesRegex(resolve.ResolveError, "unowned resolve selector"):
            resolve.verify_ownership(p, ())


class ByteResolveTests(unittest.TestCase):
    def test_one_two_four_sample_rgba_and_alpha(self):
        unchanged = bytes(range(16))
        self.assertEqual(resolve.resolve_rgba8(unchanged, 2, 2, 2, 2), unchanged)
        left = bytes((0, 1, 4, 7))
        right = bytes((1, 2, 9, 8))
        expected = bytes((0, 2, 6, 8))
        self.assertEqual(resolve.resolve_rgba8((left + right) * 4, 4, 2, 2, 2), expected * 4)
        self.assertEqual(resolve.resolve_rgba8((left * 2 + right * 2) * 2, 2, 4, 2, 2), expected * 4)
        separate = (bytes((0, 1, 4, 7, 0, 1, 4, 8)) * 2 +
                    bytes((1, 2, 9, 7, 1, 2, 9, 8)) * 2) * 2
        self.assertEqual(resolve.resolve_rgba8(separate, 4, 4, 2, 2), expected * 4)

    def test_no_cascade_or_double_round(self):
        source = (bytes((255, 0, 0, 255)) + bytes((0, 0, 0, 255)) * 511) * 2
        view_256 = resolve.resolve_rgba8(source, 512, 2, 256, 2)
        view_128 = resolve.resolve_rgba8(source, 512, 2, 128, 2)
        cascaded = resolve.resolve_rgba8(view_256, 256, 2, 128, 2)
        self.assertEqual((view_256[0], view_128[0], cascaded[0]), (128, 0, 64))
        tile = bytes([0] * 4 + [1] * 4) * 2 + bytes([0] * 4 + [2] * 4) * 2
        packed = tile * 2
        self.assertEqual(resolve.resolve_rgba8(packed, 4, 4, 2, 2)[0], 1)
        intermediate = resolve.resolve_rgba8(packed, 4, 4, 2, 4)
        self.assertEqual(resolve.resolve_rgba8(intermediate, 2, 4, 2, 2)[0], 0)

    def test_no_invalid_buffer_or_destination(self):
        for raw, extents in ((b"x", (2, 2, 2, 2)), (b"\0" * 16, (2, 2, 4, 2)),
                             (bytearray(16), (2, 2, 2, 2)), (b"\0" * 16, (2, 2, 1, 2))):
            with self.subTest(extents=extents), self.assertRaises(resolve.ResolveError):
                resolve.resolve_rgba8(raw, *extents)

    def test_ceil_clock_edges_and_reverse_phase(self):
        intervals = [(288, 292), (296, 300), (304, 308), (312, 316), (318, 320)]
        observed = [(resolve.beat_boundary_tick(a, 480000, 23),
                     resolve.beat_boundary_tick(b, 480000, 23)) for a, b in intervals]
        self.assertEqual(observed, [(6010435, 6093914), (6177392, 6260870),
                                     (6344348, 6427827), (6511305, 6594783),
                                     (6636522, 6678261)])
        for a, b in observed:
            self.assertEqual([a <= t < b for t in (a-1, a, a+1)], [False, True, True])
            self.assertEqual([a <= t < b for t in (b-1, b, b+1)], [True, False, False])
        start, stop = 6010435, 6678261
        self.assertEqual(resolve.phase_pair(start, start, stop), (0, 0.5))
        self.assertEqual(resolve.phase_pair(start + 333913, start, stop), (0.5, 0.25))
        p, q = resolve.phase_pair(stop - 1, start, stop)
        self.assertEqual(p + 2*q, 1)
        self.assertGreater(q, 0)
        self.assertEqual(resolve.phase_pair(start, start, stop), (0, 0.5))
        for t in (-1, start - 1, stop, stop + 1):
            with self.assertRaises(resolve.ResolveError):
                resolve.phase_pair(t, start, stop)

    def test_neutral_reserve_counts_eight_attachments(self):
        self.assertEqual(resolve.neutral_trial_budget(),
                         resolve.TrialBudget(2049536, 2621440, 4980736, 9175040))


def _structural_dxil(stage):
    """Recognized synthetic stage test container, never compiled or executable."""
    kind = {"ps_6_0": 0, "vs_6_0": 1, "cs_6_0": 5}[stage]
    info = bytearray(36)
    struct.pack_into("<III", info, 12, 1, 1, 1)
    bits = b"BC\xc0\xde" + struct.pack("<20I", 0x21, 2, 0x21, 0xc, *([0] * 16))
    payloads = (struct.pack("<Q", 0),
                struct.pack("<I", len(info)) + info + struct.pack("<II", 0, 1),
                struct.pack("<II4sIII", (kind << 16) | 0x60, (24 + len(bits)) // 4,
                            b"DXIL", 0x10100, 16, len(bits)) + bits)
    chunks = [key + struct.pack("<I", len(val)) + val
              for key, val in zip((b"SFI0", b"PSV0", b"DXIL"), payloads)]
    offs = (44, 44 + len(chunks[0]), 44 + len(chunks[0]) + len(chunks[1]))
    data = b"".join(chunks)
    return (b"DXBC" + hashlib.blake2s(b"dxc-retail-sig:" + data, digest_size=16).digest()
            + struct.pack("<HHII3I", 1, 0, 44 + len(data), 3, *offs) + data)


def shader_structure_cases(blob):
    """Rebuild the recognized synthetic container with one controlled PSV0/DXIL difference."""
    def variant(psv_size=None, psv_len=None, duplicate=False):
        count, = struct.unpack_from("<I", blob, 28)
        chunks = []
        for offset in struct.unpack_from(f"<{count}I", blob, 32):
            kind, size = struct.unpack_from("<4sI", blob, offset)
            data = blob[offset + 8:offset + 8 + size]
            if kind == b"PSV0" and psv_size is not None:
                if psv_len is not None:
                    data = data[:psv_len]
                data = struct.pack("<I", psv_size) + data[4:]
            record = struct.pack("<4sI", kind, len(data)) + data
            chunks.append(record)
            if kind == b"DXIL" and duplicate:
                chunks.append(record)
        at = 32 + 4 * len(chunks)
        offsets = []
        for chunk in chunks:
            offsets.append(at)
            at += len(chunk)
        data = b"".join(chunks)
        return (b"DXBC" + hashlib.blake2s(b"dxc-retail-sig:" + data, digest_size=16).digest()
                + struct.pack(f"<HHII{len(chunks)}I", 1, 0, at, len(chunks), *offsets) + data)

    # The fixture PSV0 chunk has 48 payload bytes, of which four are its size.
    return {
        "shader-psv-exact-minimum": (True, variant(psv_size=24, psv_len=28)),
        "shader-psv-exact-remaining": (True, variant(psv_size=44)),
        "shader-psv-zero": (False, variant(psv_size=0)),
        "shader-psv-23-bytes": (False, variant(psv_size=23)),
        "shader-psv-overrun-by-one": (False, variant(psv_size=45)),
        "shader-psv-u32-overrun": (False, variant(psv_size=0xffffffff)),
        "shader-duplicate-dxil": (False, variant(duplicate=True)),
    }


def shader_plain_digest_cases(blob):
    """Two plain digest decoys and exact same-chunk table/range controls."""
    count, = struct.unpack_from("<I", blob, 28)
    offsets = struct.unpack_from(f"<{count}I", blob, 32)
    raw = []
    for offset in offsets:
        size, = struct.unpack_from("<I", blob, offset + 4)
        raw.append(blob[offset:offset+8+size])
    joined = b"".join(raw)
    native_order = list(reversed(range(count)))
    body = bytearray()
    gapped_offsets = []
    header_size = 32 + 4*count
    for i, record in enumerate(raw):
        body.extend(b"gap" * (i + 1))
        gapped_offsets.append(header_size + len(body))
        body.extend(record)
    body.extend(b"trailer")
    reordered = b"".join(raw[i] for i in native_order)
    assert joined != reordered and reordered != body
    header = struct.pack(f"<HHII{count}I", 1, 0, header_size + len(body), count,
                         *(gapped_offsets[i] for i in native_order))
    layout = b"DXBC" + bytes(16) + header + body

    def sign(raw_blob, digest):
        return raw_blob[:4] + digest + raw_blob[20:]

    return {
        "shader-plain-md5": (False, sign(blob, hashlib.md5(joined).digest())),
        "shader-plain-sha256-prefix": (False, sign(blob, hashlib.sha256(joined).digest()[:16])),
        "shader-reordered-gapped-md5": (False, sign(layout, hashlib.md5(reordered).digest())),
        "shader-reordered-gapped-sha256": (False, sign(layout, hashlib.sha256(reordered).digest()[:16])),
        "shader-reordered-gapped-test-container": (True, sign(
            layout, hashlib.blake2s(b"dxc-retail-sig:" + reordered, digest_size=16).digest())),
        # Not a real retail signature; deliberately hash the wrong bytes to
        # verify exact stream semantics, not an overbroad signature policy.
        "shader-physical-body-not-the-chunk-stream": (True, sign(layout, hashlib.sha256(body).digest()[:16])),
    }


def shader_range_cases(blob):
    """Individually valid part headers with repeated or truly partial physical overlap."""
    count, = struct.unpack_from("<I", blob, 28)
    raw = []
    for offset in struct.unpack_from(f"<{count}I", blob, 32):
        size, = struct.unpack_from("<I", blob, offset + 4)
        raw.append(blob[offset:offset+8+size])
    assert raw[0][:4] == b"SFI0"

    def rebuild(extra_count, tail=b"", directory=lambda at, extra: [*at, at[0]]):
        start = 32 + 4*(count + extra_count)
        offsets = []
        body = bytearray()
        for part in raw:
            offsets.append(start + len(body))
            body.extend(part)
        extra = start + len(body)
        body.extend(tail)
        indexed = directory(offsets, extra)
        assert len(indexed) == count + extra_count
        joined = b"".join(body[at-start:at-start+8+struct.unpack_from("<I", body, at-start+4)[0]]
                          for at in indexed)
        digest = hashlib.blake2s(b"dxc-retail-sig:" + joined, digest_size=16).digest()
        return (b"DXBC" + digest + struct.pack(f"<HHII{len(indexed)}I",
                1, 0, start + len(body), len(indexed), *indexed) + body)

    # Outer occupies [0,24), inner [12,32): neither equals nor contains the other.
    outer = struct.pack("<4sI", b"XTRA", 16) + b"head"
    inner = struct.pack("<4sI", b"MORE", 12) + b"payload-data"
    assert 0 < len(outer) < 24 < len(outer) + len(inner)
    return {
        "shader-repeated-sfi0-range": rebuild(1),
        "shader-partially-overlapping-ranges": rebuild(
            2, outer + inner, lambda offsets, tail: [tail + len(outer), *offsets, tail]),
    }


def neutral_package():
    import nwp_raster as raster

    p, scope, a, b = fixture()
    O = instruction
    R, U, S, G = "resource_ref", "u32", "shader_ref", "root_signature_ref"
    generate = "compute.nw06.generate"

    def buffer(rid, name, size, fmt, usage, family, slot):
        return nwp.ResourceDescriptor(rid, name, "buffer", fmt, usage, family, slot, size_bytes=size)
    p.resources = [
        buffer(1, "params", 64, resolve.FLOAT4, "cbv", "compute.math_noise", 0),
        buffer(2, "output", 160*90*16, resolve.UINT, "uav", "compute.math_noise", 0),
        buffer(a.vertices, "vertices", 96, resolve.FLOAT4, "uav", generate, 1),
        buffer(a.indices, "indices", 12, resolve.UINT, "uav", generate, 2),
        *[replace(x, name=("color" if x.usage == "rtv_srv" else "depth"))
          for x in p.resources if x.kind == "texture2d"],
        *[buffer(rid, "args", 20, resolve.UINT, "uav", generate, 4)
          for rid in (70, a.args, b.args, 71, 72)],
    ]
    p.shaders = [replace(s, blob=_structural_dxil(s.target)) for s in p.shaders]
    def make_shader(sid, rid, family, entry, stage, threads=(1, 1, 1)):
        p.shaders.append(nwp.ShaderRecord(sid, entry, stage, _structural_dxil(stage), rid, family, *threads))
    def make_root(rid, family, spec):
        binding = tuple(nwp.RootBinding(n, u, s, 0, i) for i, (n, u, s) in enumerate(spec))
        p.root_signatures.append(nwp.RootSignatureRecord(rid, family, family + ".v1", len(binding),
            nwp.make_root_signature_blob(family, binding, {"time": 1}, flags=int(family.startswith("graphics."))),
            binding))
    make_root(41, raster.SURFACE, (("time", "cbv", 0),))
    make_root(42, raster.SURFACE, (("image0", "srv", 0),))
    make_root(43, raster.OUTPUT, (("time", "cbv", 0), ("color", "srv", 0), ("output", "uav", 0)))
    make_root(44, generate, (("vertices", "uav", 1), ("indices", "uav", 2)))
    make_root(45, generate, (("args", "uav", 4),))
    make_shader(46, 44, generate, "FrameColorMeshCS", "cs_6_0")
    make_shader(47, 45, generate, "FrameColorArgsCS", "cs_6_0")
    make_shader(48, 43, raster.OUTPUT, "RasterOutputCS", "cs_6_0", (8, 8, 1))
    for vs, ps, root, name in ((34, 35, 41, "FrameColorProducer"),
                                (36, 37, 42, "FrameColorMaterial"),
                                (38, 39, 42, "FrameColorMaterial")):
        make_shader(vs, root, raster.SURFACE, name + "VS", "vs_6_0")
        make_shader(ps, root, raster.SURFACE, name + "PS", "ps_6_0")
    def targets(color, depth, width, height):
        return [O("frame.set_render_targets", (R,color), (R,depth)),
                O("frame.set_viewport_scissor", (U,0), (U,0), (U,width), (U,height)),
                O("frame.set_indexed_mesh", (R,a.vertices), (R,a.indices))]
    def draw(vs, args):
        return [O("frame.set_graphics_pipeline", (S,vs)),
                O("frame.execute_indirect", (R,args), (U,1))]
    def table(phase, parameter, rid):
        return O(phase + ".set_descriptor_table", (U,parameter), ("string","cbv_srv_uav"), (R,rid))
    old = p.frame
    start = scope.routes[0].resolve_start
    resolves = old[start:start+17]
    p.frame = [O("frame.set_timeline",(U,1),("u64",0)), *targets(10,11,512,256),
               O("frame.set_graphics_root_signature",(G,41)),
               O("frame.set_graphics_root_constants",(U,0),(R,1),(U,1)), *draw(34,70),
               *resolves, *targets(12,13,160,90), O("frame.set_graphics_root_signature",(G,42)),
               O("frame.set_graphics_descriptor_table",(U,0),("string","cbv_srv_uav"),(R,20))]
    p.frame += [*draw(36,71), O("frame.set_graphics_descriptor_table",(U,0),("string","cbv_srv_uav"),(R,22)),
                *draw(38,72), O("frame.barrier",(U,7),(R,12)), O("frame.set_root_signature",(G,43)),
                O("frame.set_root_constants",(U,0),(R,1),(U,1)), table("frame",1,12), table("frame",2,2),
                O("frame.barrier",(U,4),(R,2)), O("frame.dispatch",(U,20),(U,12),(U,1),(S,48)),
                O("frame.present",(R,2))]
    p.initialization = [O("init.create_resource",(R,r.resource_id))
                        for r in sorted(p.resources, key=lambda x:x.resource_id)]
    p.initialization += [O("init.create_root_signature",(G,r.root_signature_id))
                         for r in sorted(p.root_signatures, key=lambda x:x.root_signature_id)]
    p.initialization += [O("init.create_pipeline",(S,s),(G,r)) for s,r in ((46,44),(47,45),(48,43))]
    p.initialization += [O("init.create_graphics_pipeline_state",(S,v),(S,ps),(G,r),(R,c),(R,d),(U,state))
                         for v,ps,r,c,d,state in ((34,35,41,10,11,0x2c),(30,31,40,20,21,0x20),
                             (32,33,40,22,23,0x20),(36,37,42,12,13,0x2c),(38,39,42,12,13,0x2c))]
    p.initialization += [O("init.set_root_signature",(G,44)), table("init",0,a.vertices),
                         table("init",1,a.indices), O("init.dispatch",(U,1),(U,1),(U,1),(S,46))]
    for rid in (70,a.args,b.args,71,72):
        p.initialization += [O("init.set_root_signature",(G,45)), table("init",0,rid),
                             O("init.dispatch",(U,1),(U,1),(U,1),(S,47))]
    p.flags = 0
    p.capability = replace(p.capability, **nwp.derive_capability_requirements(
        p.resources, p.initialization, p.frame, p.shaders, p.root_signatures),
        emitted_shader_targets=tuple(sorted({item.target for item in p.shaders})),
        required_init_instructions=tuple(sorted({op.opcode for op in p.initialization})),
        required_frame_instructions=tuple(sorted({op.opcode for op in p.frame})),
        compiler_fingerprint="sha256:v1:" + "0" * 64)
    return p


def changed_section(blob, name, payload):
    """Replace one section, repairing directory offsets, header and checksum only."""
    section_count, entry_size = struct.unpack_from("<II", blob, 40)
    first = nwp.HEADER_SIZE + section_count * entry_size
    out = bytearray(blob[:first])
    found = False
    for at in range(nwp.HEADER_SIZE, first, entry_size):
        key, _, _, offset, length, _ = struct.unpack_from("<4sIIQQI", blob, at)
        found |= key == name
        section = payload if key == name else blob[offset:offset+length]
        struct.pack_into("<QQ", out, at+12, len(out), len(section))
        out.extend(section)
    assert found, "missing section"
    struct.pack_into("<Q", out, 32, len(out) + nwp.CHECKSUM_SIZE)
    struct.pack_into("<Q", out, 48, len(out))
    out.extend(hashlib.sha256(out).digest())
    return bytes(out)


def blob_inventory_wire_controls(package, include_counts=True):
    """Same bytes with correct directory counts and illegal embedded ownership."""
    def put_count(payload, offset, count):
        changed = bytearray(payload)
        struct.pack_into("<I", changed, offset, count)
        return bytes(changed)

    if include_counts:
        for section, stream in ((b"INIT", package.initialization), (b"FRAM", package.frame)):
            raw = nwp._encode_instructions(stream)
            for label, count in (("too-many", 4096), ("too-few", len(stream) - 1)):
                yield f"{section.decode().lower()}-{label}-actual-records", section, put_count(raw, 2, count), "wire-inst"

    root_blob = nwp.make_root_signature_blob("compute.math_noise", (nwp.RootBinding("control", "cbv", 6, 0, 0),))
    _, stage_blob = shader_structure_cases(package.shaders[0].blob)["shader-psv-exact-minimum"]
    tables = (
        (b"RSIG", package.root_signatures, nwp._encode_root_signatures, root_blob),
        (b"SHDR", package.shaders, nwp._encode_shaders, stage_blob),
    )
    for section, records, serialize, orphan in tables:
        name = section.decode().lower()
        raw = serialize(records)
        slots, = struct.unpack_from("<I", raw, 2)
        end = 6
        for _ in range(slots):
            length, = struct.unpack_from("<I", raw, end)
            assert raw[end+4:end+4+length] != orphan
            end += 4 + length
        assert slots < len(records) or not include_counts
        orphan_wire = put_count(raw[:end], 2, slots + 1) + struct.pack("<I", len(orphan)) + orphan + raw[end:]
        yield f"{name}-unreferenced-valid-blob", section, orphan_wire, "wire-orphan"
        if include_counts:
            yield f"{name}-too-many-blob-slots", section, put_count(raw, 2, len(records) + 1), "wire-slots"
            for label, count in (("too-many", 4096), ("too-few", len(records) - 1)):
                yield f"{name}-{label}-actual-records", section, put_count(raw, end, count), "wire-records"
            # Locate the first owner slot after ID, two string fields and
            # (RSIG only) cost. Leave all other wire bytes and outer counts fixed.
            offset = end + 8
            for _ in range(2):
                size, = struct.unpack_from("<H", raw, offset)
                offset += 2 + size
            if section == b"RSIG":
                offset += 4
            yield f"{name}-first-owner-missing-slot", section, put_count(raw, offset, slots), "wire-index"
            peer_id = records[1].root_signature_id if section == b"RSIG" else records[1].shader_id
            yield f"{name}-duplicate-owner-id", section, put_count(raw, end + 4, peer_id), "wire-id"
            if section == b"RSIG":
                yield "rsig-oversized-embedded-bindings", section, put_count(raw, offset + 4, 4096), "wire-bindings"


def legacy_same_names(capability=None):
    legacy = nwp.make_test_package(shader_blob=_structural_dxil("cs_6_0"), capability=capability)
    legacy.parameters[0] = replace(legacy.parameters[0], name=resolve.SELECTOR)
    legacy.shaders[0] = replace(legacy.shaders[0], entry_point="ResolveVS")
    return legacy


def typed_marker_wire_controls():
    """Valid legacy envelope with exactly one newly typed metadata field."""
    legacy = legacy_same_names()
    data = nwp.encode_package(legacy)
    for name, section, payload, evidence in (
        ("selector-only", b"PARM", nwp._encode_parameters(
            [replace(legacy.parameters[0], type=resolve.SELECTOR)]), "selectors=1"),
        ("attachment-only", b"RES ", nwp._encode_resources(
            [replace(legacy.resources[0], pass_family=resolve.FAMILY), *legacy.resources[1:]]), "attachments=1"),
        ("root-family-only", b"RSIG", nwp._encode_root_signatures(
            [replace(legacy.root_signatures[0], family=resolve.FAMILY)]), "roots=1, paired_roots=0"),
        ("root-convention-only", b"RSIG", nwp._encode_root_signatures(
            [replace(legacy.root_signatures[0], convention=resolve.CONVENTION)]), "roots=1, paired_roots=0"),
        ("root-pair-only", b"RSIG", nwp._encode_root_signatures(
            [replace(legacy.root_signatures[0], family=resolve.FAMILY, convention=resolve.CONVENTION)]),
         "roots=1, paired_roots=1"),
        ("shader-family-only", b"SHDR", nwp._encode_shaders(
            [replace(legacy.shaders[0], family=resolve.FAMILY)]), "shaders=1"),
    ):
        yield name, changed_section(data, section, payload), evidence


def reprofile(capability, **changes):
    updated = replace(capability, **changes)
    return replace(updated, profile_fingerprint=updated.computed_profile_fingerprint())


class SerializedNeutralTests(unittest.TestCase):
    def test_roundtrip_via_stock_writer_and_reader(self):
        blob = nwp.encode_package(neutral_package())
        model = nwp.decode_package(blob)
        proof = resolve.parse_neutral_package(model)
        self.assertEqual(len(proof.resource_ids), 17)
        self.assertEqual(len(proof.shader_ids), 13)
        self.assertEqual(nwp.encode_package(model), blob)

    def assert_rejected(self, data, code, message=None):
        with self.assertRaises(nwp.PackageValidationError) as found:
            nwp.decode_package(data)
        items = [d for d in found.exception.diagnostics if d["code"] == code]
        self.assertTrue(items, found.exception.diagnostics)
        if message is not None:
            self.assertTrue(any(message in d["message"] for d in items), items)

    def test_legacy_names_are_not_abi_markers(self):
        legacy = legacy_same_names()
        blob = nwp.encode_package(legacy)
        model = nwp.decode_package(blob)
        self.assertFalse(resolve.present(model))
        self.assertEqual(model.parameters, legacy.parameters)
        self.assertEqual(model.shaders, legacy.shaders)
        self.assertEqual(nwp.encode_package(model), blob)

    def test_each_closed_marker_is_reciprocal_not_a_bare_name(self):
        legacy = legacy_same_names()
        changes = (
            {"parameters": [replace(legacy.parameters[0], type=resolve.SELECTOR)]},
            {"resources": [replace(legacy.resources[0], pass_family=resolve.FAMILY)]},
            {"shaders": [replace(legacy.shaders[0], family=resolve.FAMILY)]},
            {"root_signatures": [replace(legacy.root_signatures[0], family=resolve.FAMILY)]},
            {"root_signatures": [replace(legacy.root_signatures[0], convention=resolve.CONVENTION)]},
        )
        for mutation in changes:
            with self.subTest(mutation=mutation):
                self.assertTrue(resolve.present(replace(legacy, **mutation)))

    def test_all_typed_wire_markers_gate_stock_decode_workers(self):
        for name, data, evidence in typed_marker_wire_controls():
            with self.subTest(name=name), patch.object(nwp, "_decode_root_signatures") as rsig, \
                    patch.object(nwp, "_decode_shaders") as shdr, patch.object(nwp, "_decode_instructions") as ins, \
                    patch.object(nwp, "_decode_parameters") as parm:
                self.assert_rejected(data, "package_frame_color_resolve_wire", evidence)
                for worker in (ins, parm, rsig, shdr):
                    worker.assert_not_called()

    def test_exact_tokens_in_untyped_legacy_fields_do_not_select_neutral(self):
        for name in (resolve.SELECTOR, resolve.FAMILY, resolve.CONVENTION):
            with self.subTest(untyped=name):
                legacy = legacy_same_names()
                legacy.parameters[0] = replace(legacy.parameters[0], name=name)
                legacy.shaders[0] = replace(legacy.shaders[0], entry_point=resolve.SELECTOR)
                data = nwp.encode_package(legacy)
                model = nwp.decode_package(data)
                self.assertFalse(resolve.present(model))
                self.assertEqual(nwp.encode_package(model), data)

    def test_reader_rejects_missing_or_malformed_abi_markers(self):
        neutral = neutral_package()
        data = nwp.encode_package(neutral)
        parm = neutral.parameters
        changes = (
            (b"PARM", nwp._encode_parameters([parm[0], replace(parm[1], type="uint")]),
             "package_frame_color_resolve_wire", "selectors=0"),
            (b"PARM", nwp._encode_parameters([parm[0], replace(parm[1], name="legacy_label")]),
             "package_frame_color_resolve", "resolve parameter flags or encoding are not canonical"),
            (b"RES ", nwp._encode_resources([replace(r, pass_family="graphics.nw06.raster_surface")
               if r.resource_id == 20 else r for r in neutral.resources]),
             "package_frame_color_resolve_wire", "attachments=3"),
            (b"SHDR", nwp._encode_shaders([replace(s, family="graphics.nw06.raster_surface")
               if s.shader_id == 30 else s for s in neutral.shaders]),
             "package_frame_color_resolve_wire", "shaders=3"),
            (b"RSIG", nwp._encode_root_signatures([replace(r, convention="graphics.nw06.raster_surface.v1")
               if r.root_signature_id == 40 else r for r in neutral.root_signatures]),
             "package_frame_color_resolve_wire", "roots=1, paired_roots=0"),
        )
        for section, payload, code, message in changes:
            with self.subTest(section=section, message=message):
                self.assert_rejected(changed_section(data, section, payload), code, message)

    def test_neutral_requires_exact_primary_common_and_no_optional_profile(self):
        data = nwp.encode_package(neutral_package())
        common = nwp.decode_package(data).capability
        wave = nwp.OPTIONAL_PROFILE_WAVE_OPS
        digest = nwp.OPTIONAL_PROFILE_WAVE_OPS_DIGEST
        self.assertEqual((common.profile_id, common.requirements_digest, common.optional_profile_id,
                          common.optional_requirements_digest, common.profile_fingerprint),
                         (nwp.COMMON_PROFILE_ID, nwp.COMMON_REQUIREMENTS_DIGEST, "", "",
                          common.computed_profile_fingerprint()))
        for kind, change in (
                ("optional-primary", dict(profile_id=wave, requirements_digest=digest)),
                ("optional-secondary", dict(optional_profile_id=wave, optional_requirements_digest=digest)),
                ("invalid-common-digest", dict(requirements_digest=digest)),
        ):
            with self.subTest(kind=kind):
                cap = reprofile(common, **change)
                if kind != "invalid-common-digest":
                    # Stock accepts this recognized capability identity and its matching digest.
                    legacy = legacy_same_names(nwp.CapabilityRecord(
                        compiler_fingerprint=common.compiler_fingerprint, **change))
                    legacy_bytes = nwp.encode_package(legacy)
                    self.assertEqual(nwp.encode_package(nwp.decode_package(legacy_bytes)), legacy_bytes)
                    identity_errors = []
                    nwp._validate_capability_identity(cap, identity_errors)
                    self.assertEqual(identity_errors, [])
                mutated = changed_section(data, b"CAP ", nwp._encode_capability(cap))
                if kind == "invalid-common-digest":
                    self.assert_rejected(mutated, "package_profile_digest_mismatch")
                else:
                    self.assert_rejected(mutated, "package_frame_color_resolve",
                                         "exact Common capability profile")
        bad_fingerprint = replace(common, profile_fingerprint="sha256:v1:" + "0" * 64)
        self.assert_rejected(changed_section(data, b"CAP ", nwp._encode_capability(bad_fingerprint)),
                             "package_profile_fingerprint_mismatch")

    def test_missing_dxil_validator_rejects_neutral_but_not_legacy(self):
        from offline_shader_pack import validate_dxil_container

        neutral = neutral_package()
        self.assertIs(nwp.validate_dxil_container, validate_dxil_container)
        with patch.object(nwp, "validate_dxil_container", wraps=validate_dxil_container) as validator:
            data = nwp.encode_package(neutral)
            model = nwp.decode_package(data)
            self.assertEqual(validator.call_count, 2 * len(model.shaders))
        self.assertTrue(all(validate_dxil_container(s.blob)["is_test_container"]
                            for s in model.shaders))
        legacy = legacy_same_names()
        legacy_data = nwp.encode_package(legacy)
        with patch.object(nwp, "validate_dxil_container", None):
            self.assert_rejected(data, "package_dxil_validator_unavailable")
            with self.assertRaises(nwp.PackageValidationError) as found:
                nwp.encode_package(neutral)
            self.assertIn("package_dxil_validator_unavailable", {d["code"] for d in found.exception.diagnostics})
            self.assertEqual(nwp.encode_package(nwp.decode_package(legacy_data)), legacy_data)

    def test_available_dxil_validator_rejects_bad_container_and_wrong_stage(self):
        neutral = neutral_package()
        data = nwp.encode_package(neutral)
        vs = next(s for s in neutral.shaders if s.shader_id == 30)
        for payload, code in ((b"XXXX" + vs.blob[4:], "package_shader_payload_invalid"),
                              (_structural_dxil("ps_6_0"), "package_shader_target_mismatch")):
            with self.subTest(code=code):
                shaders = [replace(s, blob=payload) if s.shader_id == 30 else s for s in neutral.shaders]
                self.assert_rejected(changed_section(data, b"SHDR", nwp._encode_shaders(shaders)), code)

    def test_neutral_shader_structure_is_reciprocal_and_legacy_unchanged(self):
        from offline_shader_pack import validate_dxil_container

        package = neutral_package()
        data = nwp.encode_package(package)
        shader = next(s for s in package.shaders if s.shader_id == 30)
        for label, (valid, payload) in shader_structure_cases(shader.blob).items():
            with self.subTest(label=label):
                shaders = [replace(s, blob=payload) if s.shader_id == 30 else s for s in package.shaders]
                edited = changed_section(data, b"SHDR", nwp._encode_shaders(shaders))
                if valid:
                    self.assertEqual(nwp.encode_package(nwp.decode_package(edited)), edited)
                else:
                    message = "exactly one DXIL chunk" if label.endswith("duplicate-dxil") else "PSV0 runtime info size"
                    self.assert_rejected(edited, "package_frame_color_resolve", message)
        legacy = legacy_same_names()
        original = legacy.shaders[0]
        _, duplicate = shader_structure_cases(original.blob)["shader-duplicate-dxil"]
        self.assertEqual(validate_dxil_container(duplicate)["shader_model"], original.target)
        legacy.shaders[0] = replace(original, blob=duplicate)
        legacy_data = nwp.encode_package(legacy)
        self.assertEqual(nwp.encode_package(nwp.decode_package(legacy_data)), legacy_data)

    def test_neutral_plain_digest_rejection_uses_exact_chunk_table_stream(self):
        from offline_shader_pack import validate_dxil_container

        package = neutral_package()
        data = nwp.encode_package(package)
        shader = next(s for s in package.shaders if s.shader_id == 30)
        for label, (valid, payload) in shader_plain_digest_cases(shader.blob).items():
            with self.subTest(label=label):
                shaders = [replace(s, blob=payload) if s.shader_id == 30 else s for s in package.shaders]
                edited = changed_section(data, b"SHDR", nwp._encode_shaders(shaders))
                if valid:
                    self.assertEqual(nwp.encode_package(nwp.decode_package(edited)), edited)
                else:
                    self.assert_rejected(edited, "package_shader_payload_invalid", "pseudo-DXBC")
        self.assertTrue(validate_dxil_container(shader.blob)["is_test_container"])
        with self.assertRaisesRegex(ValueError, "unit-test synthetic"):
            validate_dxil_container(shader.blob, allow_test_container=False)

    def test_neutral_aliases_never_reach_the_stock_payload_validator(self):
        from offline_shader_pack import validate_dxil_container

        package = neutral_package()
        data = nwp.encode_package(package)
        shader = next(s for s in package.shaders if s.shader_id == 30)
        for label, payload in shader_range_cases(shader.blob).items():
            with self.subTest(label=label):
                # Before the neutral preflight these boxes satisfy the actual
                # stock validator, including its recognized synthetic digest.
                self.assertTrue(validate_dxil_container(payload)["is_test_container"])
                shaders = [replace(s, blob=payload) if s.shader_id == shader.shader_id else s
                           for s in package.shaders]
                edited = changed_section(data, b"SHDR", nwp._encode_shaders(shaders))
                with patch.object(nwp, "validate_dxil_container", wraps=validate_dxil_container) as worker:
                    self.assert_rejected(edited, "package_shader_payload_invalid", "overlapping neutral DXIL")
                    with self.assertRaises(nwp.PackageValidationError):
                        nwp.encode_package(replace(package, shaders=shaders))
                    self.assertEqual(worker.call_count, 2 * (len(shaders) - 1))
                    self.assertFalse(any(call.args[0] == payload for call in worker.call_args_list))
        legacy = legacy_same_names()
        original = legacy.shaders[0]
        for label, payload in shader_range_cases(original.blob).items():
            with self.subTest(legacy=label):
                legacy.shaders[0] = replace(original, blob=payload)
                wire = nwp.encode_package(legacy)
                self.assertEqual(nwp.encode_package(nwp.decode_package(wire)), wire)

    def test_neutral_raw_owners_rejected_before_stock_blob_or_instruction_workers(self):
        package = neutral_package()
        data = nwp.encode_package(package)
        messages = {
            "wire-inst": "embedded instruction count",
            "wire-slots": "blob table count",
            "wire-records": "embedded blob-owner record count",
            "wire-orphan": "unreferenced neutral blob slot",
            "wire-index": "blob owner references a missing slot",
            "wire-id": "blob owner ID is zero or repeated",
            "wire-bindings": "root binding count outside its closed contract",
        }
        for name, section, payload, kind in blob_inventory_wire_controls(package):
            with self.subTest(name=name), patch.object(nwp, "_decode_root_signatures") as rsig, \
                    patch.object(nwp, "_decode_shaders") as shdr, patch.object(nwp, "_decode_instructions") as ins:
                self.assert_rejected(changed_section(data, section, payload),
                                     "package_frame_color_resolve_wire", messages[kind])
                for worker in (ins, rsig, shdr):
                    worker.assert_not_called()
        legacy = legacy_same_names()
        original = nwp.encode_package(legacy)
        for name, section, payload, _ in blob_inventory_wire_controls(legacy, include_counts=False):
            with self.subTest(legacy=name):
                edited = changed_section(original, section, payload)
                self.assertNotEqual(edited, original)
                self.assertEqual(nwp.encode_package(nwp.decode_package(edited)), original)

    def test_reader_rejects_checksummed_single_field_mutations(self):
        valid = neutral_package()
        data = nwp.encode_package(valid)
        frame = valid.frame
        resolve_buffers = [i for i, op in enumerate(frame)
                           if op.opcode == "frame.set_graphics_descriptor_table"]
        for name, pos, which, value in (
            ("selector timeline", 0, 0, 99),
            ("foreign producer", resolve_buffers[0], 2, 12),
            ("cascade", resolve_buffers[1], 2, 20),
            ("wrong material view", resolve_buffers[3], 2, 20),
            ("bad retirement", len(frame)-1, 0, 10),
        ):
            with self.subTest(name=name):
                changed = list(frame)
                mutate_operand(changed, pos, which, value)
                raw = changed_section(data, b"FRAM", nwp._encode_instructions(changed))
                with self.assertRaises(nwp.PackageValidationError) as found:
                    nwp.decode_package(raw)
                self.assertIn("package_frame_color_resolve", {d["code"] for d in found.exception.diagnostics})
        init = list(valid.initialization)
        at = next(i for i, op in enumerate(init)
                  if op.opcode == "init.create_graphics_pipeline_state" and op.operands[0].value == 30)
        mutate_operand(init, at, 5, 0x2c)
        raw = changed_section(data,b"INIT",nwp._encode_instructions(init))
        with self.assertRaises(nwp.PackageValidationError) as found:
            nwp.decode_package(raw)
        self.assertIn("package_frame_color_resolve", {d["code"] for d in found.exception.diagnostics})

    def test_writer_refuses_release_or_second_bank_or_cue(self):
        for kind in ("release", "bank", "cue"):
            candidate = neutral_package()
            if kind == "release":
                candidate.flags = 1
            if kind == "bank":
                candidate.resources += [texture(95, 256, 256, True, resolve.FAMILY)]
            if kind == "cue":
                candidate.frame.insert(0,instruction("frame.select_cue",("u32",0),("u32",16),("u32",0)))
            with self.subTest(kind=kind), self.assertRaises(nwp.PackageValidationError):
                nwp.encode_package(candidate)


def _editable_source():
    return Path(__file__).resolve().parents[1] / "fixtures/nwp-frame-color-resolve/authoring-source.nwgraph"


class EditableFrameColorSourceTests(unittest.TestCase):
    def test_authored_graph_lowers_real_owned_two_view_source(self):
        import nw03_compiler as compiler
        import nw06_export as backend
        graph = compiler.load_graph(_editable_source())
        owner = backend.raster_backend(graph)
        program = owner.lower_program(graph)
        self.assertEqual((len(program.resources), len(program.initialization),
                          len(owner.direct_frame(program)), len(program.shaders)), (17, 50, 43, 13))
        self.assertEqual(sum(resource.size_bytes for resource in program.resources), 2049808)
        self.assertEqual({shader.generated.target for shader in program.shaders},
                         {"vs_6_0", "ps_6_0", "cs_6_0"})
        self.assertEqual([x.generated.execution_root for x in program.shaders
                          if x.generated.entry_point == "FrameColorMaterialPS"], ["m0", "m1"])
        names = {x.shader_id: x.generated.hlsl for x in program.shaders}
        self.assertIn("Tick >= 8u", names[35])
        self.assertIn("uint2(2,1)", names[31])
        self.assertIn("uint2(4,2)", names[33])
        self.assertIn("View:register(t0)", names[37])
        self.assertIn("View:register(t0)", names[39])
        self.assertNotEqual(names[37], names[39])
        current_view, current_pass, draws = None, None, []
        for instruction_ in owner.direct_frame(program):
            args = [item.value for item in instruction_.operands]
            if instruction_.opcode == "frame.set_graphics_pipeline":
                current_pass = args[0]
            if instruction_.opcode == "frame.set_graphics_descriptor_table":
                current_view = args[-1]
            if instruction_.opcode == "frame.execute_indirect" and current_pass in {36, 38}:
                draws.append((current_pass, current_view, args[0]))
        self.assertEqual(draws, [(36, 20, 71), (38, 22, 72)])

    def test_sibling_alias_and_ordinary_name_negative_controls(self):
        import nw03_compiler as compiler
        import nw06_frame_color_source as owner
        from types import SimpleNamespace
        text = _editable_source().read_text()
        for before, after in (("input view r1.out", "input view r0.out"),
                              ("input material1 m1.out", "input material1 m0.out"),
                              ("param duration_ticks 8", "param duration_ticks 8\nparam duration_ticks 9"),
                              ("input image producer.image", "input image producer.image\ninput image producer.image"),
                              ("setting nw06_output_height 90", "setting nw06_output_height 91")):
            with self.subTest(after=after):
                _, diagnostics = compiler.parse_graph_text(text.replace(before, after, 1))
                self.assertTrue(any(diag["severity"] == "error" for diag in diagnostics))
        old = SimpleNamespace(nodes={"bank": SimpleNamespace(operator_id="nw.render.present")})
        self.assertFalse(owner.marked(old))
        owner.refuse_consumer(old, AssertionError)

    def test_real_cli_and_application_refuse_without_outputs(self):
        import subprocess
        import tempfile
        import nw08_studio as studio
        from nw08_editor import EditorError, GraphEditorSession
        from nw08_preview import PreviewError
        from nw06_frame_color_source import DIAGNOSTIC, lower_program
        source = _editable_source()
        cli = source.parents[2] / "tools/nodewerkc.py"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            nwp_path, exe_path = root / "existing.nwp", root / "existing.exe"
            nwp_path.write_bytes(b"existing package")
            exe_path.write_bytes(b"existing executable")
            for command, output in (("compile-package", nwp_path), ("export", exe_path)):
                completed = subprocess.run(
                    [sys.executable, str(cli), command, str(source), str(output),
                     "--allow-test-payloads", "--byte-ceiling", "22"],
                    capture_output=True, text=True, timeout=20)
                self.assertEqual(completed.returncode, 1, completed.stderr)
                self.assertIn(DIAGNOSTIC, completed.stderr)
            self.assertEqual(nwp_path.read_bytes(), b"existing package")
            self.assertEqual(exe_path.read_bytes(), b"existing executable")
            with patch.object(studio, "create_preview_backend", side_effect=AssertionError("graphics initialized")):
                app = studio.StudioApplication.create(source, execution_kind="native", dxc_executable="never-run")
            self.assertIsNone(app.pipeline.backend)
            initial = lower_program(app.session.document)
            self.assertTrue(app.set_parameter("m0", "mask", 23).valid)
            edited = lower_program(app.session.document)
            self.assertEqual([a.shader_id for a, b in zip(initial.shaders, edited.shaders, strict=True)
                              if a.generated.hlsl != b.generated.hlsl], [37])
            self.assertTrue(app.undo().valid)
            path = root / "reopened.nwgraph"
            app.session.save(path)
            reopened = GraphEditorSession.open(path)
            self.assertEqual(reopened.semantic_digest, app.session.semantic_digest)
            self.assertEqual(lower_program(reopened.document), initial)
            with self.assertRaisesRegex(PreviewError, "authoring-only"):
                app.preview()
            with self.assertRaisesRegex(EditorError, "authoring-only"):
                app.export(root / "must-not-exist" / "out", allow_test_payloads=True)
            self.assertEqual({file.name for file in root.iterdir()},
                             {"existing.nwp", "existing.exe", "reopened.nwgraph"})

    def test_native_digest_refuses_ambiguous_source_declarations(self):
        import json
        import subprocess
        import tempfile
        import nw03_compiler as compiler
        import nw06_frame_color_source as owner
        native = compiler._ensure_nw02_digest_binary()
        if native is None and compiler._nw02_digest_compiler() is None:
            self.skipTest("native authoring parser requires C++20")
        self.assertIsNotNone(native, "native graph CLI did not build")
        source = _editable_source().read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as work:
            graph = Path(work) / "source.nwgraph"

            def digest(text):
                graph.write_text(text, encoding="utf-8")
                return subprocess.run([str(native), "digest", str(graph)], capture_output=True,
                                      text=True, timeout=30, check=False)

            initial = digest(source)
            self.assertEqual(initial.returncode, 0, initial.stdout + initial.stderr)
            for old, new, node, operator, port in (
                ("param duration_ticks 8", "param duration_ticks 9", "producer", owner.SOURCE, "duration_ticks"),
                ("param mask 22", "param mask 23", "m0", owner.MATERIAL, "mask"),
                ("input image producer.image", "input image producer.image", "r0", owner.RESOLVE, "image"),
                ("input image bank.image", "input image bank.image", "present", owner.PRESENT, "image"),
            ):
                with self.subTest(node=node, port=port):
                    if old != new:
                        edited = digest(source.replace(old, new, 1))
                        self.assertEqual(edited.returncode, 0, edited.stdout + edited.stderr)
                        self.assertNotEqual(edited.stdout, initial.stdout)
                    duplicate = source.replace(old, old + "\n" + new, 1)
                    _, py = compiler.parse_graph_text(duplicate)
                    code = "duplicate_input_port" if old == new else "invalid_frame_color_source"
                    self.assertIn(code, {d["code"] for d in py})
                    result = digest(duplicate)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    native_code = "duplicate_input_port" if old == new else "invalid_parameter_value"
                    self.assertTrue(any((d["code"], d["node_id"], d["operator_id"], d["port_id"])
                                        == (native_code, node, operator, port)
                                        for d in json.loads(result.stdout)["diagnostics"]), result.stdout)

            zero = source.replace("param tint_r 255", "param tint_r 0", 1).replace(
                "param tint_g 209", "param tint_g 0", 1).replace("param tint_b 127", "param tint_b 0", 1)
            constant = zero.replace("param fog_sixteenths 4", "param fog_sixteenths 15", 1)
            for invalid in (zero, source.replace("param fog_sixteenths 4", "param fog_sixteenths 16", 1),
                            constant.replace("param tint_r 0", "param tint_r 1", 1),
                            constant.replace("param tint_g 0", "param tint_g 8", 1),
                            constant.replace("param tint_b 0", "param tint_b 9", 1),
                            constant.replace("param tint_b 0", "param tint_b 25", 1),
                            constant.replace("param fog_sixteenths 15", "param fog_sixteenths 14", 1)
                            .replace("param tint_r 0", "param tint_r 4", 1)):
                _, diagnostics = compiler.parse_graph_text(invalid)
                self.assertIn("invalid_frame_color_source", {d["code"] for d in diagnostics})
                result = digest(invalid)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            for valid in (constant.replace("param tint_b 0", "param tint_b 26", 1),
                          source.replace("param duration_ticks 8", "param duration_ticks 4294967295", 1)):
                _, diagnostics = compiler.parse_graph_text(valid)
                self.assertFalse(diagnostics)
                result = digest(valid)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            legacy = "\n".join(source.splitlines()[:2]) + "\n" + (
                "node nw06.frame_color_resolve.bank nw.math.scalar_const@1.0.0 frequency=frame residency=cpu\n"
                "param value 2.0\n")
            older = legacy.replace("param value 2.0", "param value 1.0\nparam value 2.0")
            parsed, errors = compiler.parse_graph_text(older)
            self.assertFalse(errors)
            self.assertFalse(owner.marked(parsed))
            self.assertEqual(parsed.nodes["nw06.frame_color_resolve.bank"].params["value"], ["2.0"])
            canonical, repeated = digest(legacy), digest(older)
            self.assertEqual((canonical.returncode, repeated.returncode), (0, 0),
                             canonical.stdout + repeated.stdout)
            self.assertRegex(canonical.stdout.strip(), r"^sha256:v1:[0-9a-f]{64}$")
            self.assertEqual(repeated.stdout, canonical.stdout)

    def test_actual_entrypoints_never_touch_downstream_or_outputs(self):
        from contextlib import ExitStack, redirect_stderr
        import io
        import tempfile
        import nodewerkc
        import nw03_compiler as compiler
        import nw05_export
        import nw08_studio as studio
        import nw20_composition
        from nw08_editor import EditorError
        from nw08_preview import (AuthoringRuntimeSession, PreviewError, ReferencePreviewBackend,
                                  RuntimePackageExporter, WindowsRuntimePreviewBackend)
        document = compiler.load_graph(_editable_source())
        app = studio.StudioApplication.create(_editable_source())
        exporter = RuntimePackageExporter(mode="package-host", allow_test_payloads=True)
        backend = WindowsRuntimePreviewBackend(sys.executable, mode="package-host", allow_test_payloads=True)
        self.addCleanup(backend.close)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "untouched.exe"
            out.write_bytes(b"existing output")
            with ExitStack() as stack:
                hooks = [stack.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
                         for obj, name in ((tempfile, "mkstemp"), (tempfile, "mkdtemp"),
                             (Path, "mkdir"), (Path, "write_bytes"), (Path, "write_text"),
                             (compiler, "query_dxc_version"), (compiler, "lower_to_fused_hlsl"),
                             (nw20_composition, "is_composition"), (nw05_export, "_compile_profile_package"),
                             (app.pipeline.queue, "submit"), (app.pipeline, "_reserve_runtime_locked"),
                             (backend, "_document_key"), (AuthoringRuntimeSession, "prepare"))]
                # Studio export checks before reaching even composition dispatch.
                with self.assertRaisesRegex(PreviewError, "authoring-only"):
                    app.submit_preview()
                with self.assertRaisesRegex(PreviewError, "authoring-only"):
                    app.pipeline.preview_now()
                for export in (app.export, app.session.export):
                    with self.assertRaisesRegex(EditorError, "authoring-only"):
                        export(out, allow_test_payloads=True)
                with self.assertRaisesRegex(PreviewError, "authoring-only"):
                    exporter.export(document, out.parent, width=160, height=90)
                for graphics_backend in (ReferencePreviewBackend(), backend):
                    with self.assertRaisesRegex(PreviewError, "authoring-only"):
                        graphics_backend.render(document, 0, width=160, height=90)
                with self.assertRaisesRegex(compiler.CompilerError, "authoring-only"):
                    compiler.compile_package(_editable_source(), out, allow_test_payloads=True)
                with self.assertRaisesRegex(nw05_export.ExportError, "authoring-only"):
                    nw05_export.export_graph(_editable_source(), out.parent, allow_test_payloads=True)
                # CLI must fail even before those public compiler/export backends.
                hooks.extend(stack.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
                             for obj, name in ((compiler, "compile_package"), (nw05_export, "export_graph")))
                for command in ("compile-package", "export"):
                    with redirect_stderr(io.StringIO()) as stderr:
                        self.assertEqual(nodewerkc.main([command, str(_editable_source()), str(out),
                            "--allow-test-payloads", "--byte-ceiling", "22", "--dxc", "never-run"]), 1)
                    self.assertIn("authoring-only", stderr.getvalue())
                for hook in hooks:
                    hook.assert_not_called()
            self.assertEqual(list(out.parent.iterdir()), [out])
            self.assertEqual(out.read_bytes(), b"existing output")

    def test_ordinary_studio_reopen_restores_dormant_preview_configuration(self):
        import tempfile
        import nw08_studio as studio
        from nw08_cache import AdapterDeviceIdentity, ToolchainIdentity
        from nw08_preview import PreviewError, ReferencePreviewBackend
        initial = _editable_source().read_text().splitlines()[:2]
        initial += ["node ordinary nw.math.scalar_const@1.0.0 frequency=frame residency=cpu", "param value 2.0"]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ordinary.nwgraph"
            path.write_text("\n".join(initial) + "\n")
            class RecordedBudgetBackend(ReferencePreviewBackend):
                changes = ()
                _budget = 512 * 1024**2

                @property
                def memory_budget_bytes(self):
                    return self._budget

                @memory_budget_bytes.setter
                def memory_budget_bytes(self, value):
                    self._budget = value
                    self.changes += (value,)

            backend = RecordedBudgetBackend()
            adapter = AdapterDeviceIdentity.unavailable()
            toolchain = ToolchainIdentity(compiler_id="test-fixture", os_build="fixture-os")
            with patch.object(studio, "create_preview_backend", side_effect=AssertionError("factory ran")):
                app = studio.StudioApplication.create(path, backend=backend, adapter=adapter,
                    driver_version="fixture-driver", os_build="fixture-os", toolchain=toolchain)
                neutral = app.reopen(_editable_source())
                self.assertIsNone(neutral.pipeline.backend)
                self.assertNotEqual(neutral.pipeline.toolchain, toolchain)
                with self.assertRaisesRegex(PreviewError, "authoring-only"):
                    neutral.preview()
                new_budget = 16 * 1024**2
                neutral.configure_gpu_cache_budget(new_budget)
                self.assertEqual(backend.changes, ())
                second_neutral = neutral.reopen(_editable_source())
                self.assertEqual(backend.changes, ())
                reopened = second_neutral.reopen(path)
            self.assertIs(reopened.pipeline.backend, backend)
            self.assertEqual(reopened.gpu_cache_budget_bytes, new_budget)
            self.assertEqual(backend.changes, (new_budget,))
            self.assertEqual(reopened.pipeline.device.generation.adapter, adapter)
            self.assertEqual(reopened.pipeline.device.generation.driver_version, "fixture-driver")
            self.assertEqual(reopened.pipeline.device.generation.os_build, "fixture-os")
            self.assertEqual(reopened.pipeline.toolchain, toolchain)

    def test_both_emitted_materials_observe_their_live_source(self):
        from fractions import Fraction
        import re
        import nw03_compiler as compiler
        import nw06_frame_color_source as owner

        graph = compiler.load_graph(_editable_source())
        program = owner.lower_program(graph)
        roles = {shader.shader_id: "".join(shader.generated.hlsl.split()) for shader in program.shaders}
        extents = {r.resource_id: (r.width, r.height) for r in program.resources}
        pso = {tuple(op.value for op in ins.operands)[0]: tuple(op.value for op in ins.operands)
               for ins in program.initialization if ins.opcode == "init.create_graphics_pipeline_state"}
        texture_slot, stage, attachments, active_root = None, None, None, None
        binds = {}
        for ins in owner.direct_frame(program):
            args = [operand.value for operand in ins.operands]
            if ins.opcode == "frame.set_graphics_root_signature":
                texture_slot = None
                active_root = args[0]
            elif ins.opcode == "frame.set_render_targets":
                attachments = tuple(args)
            elif ins.opcode == "frame.set_graphics_pipeline":
                stage = args[0]
            elif ins.opcode == "frame.set_graphics_descriptor_table":
                if args[0] == 0:
                    texture_slot = args[-1]
            elif ins.opcode == "frame.execute_indirect":
                _, ps, root, col, dep, _ = pso[stage]
                self.assertEqual((active_root, attachments), (root, (col, dep)))
                binds[ps] = col, texture_slot
        self.assertEqual(binds, {35: (10, None), 31: (20, 10), 33: (22, 10),
                                 37: (12, 20), 39: (12, 22)})

        def producer(role):
            self.assertIn("uint2p=uint2(i.pos.xy);", role)
            limit = int(re.search(r"if\(Tick>=(\d+)u\)returnfloat4\(0,0,0,1\);", role)[1])
            self.assertIn(f"uintremainder={limit}u-Tick;", role)
            expression = re.search(r"uintshift=8u-\(([^;]+)\);", role)[1]
            thresholds = [int(x) for x in re.findall(r"uint\(remainder>=(\d+)u\)", expression)]
            self.assertEqual(expression, "+".join(f"uint(remainder>={t}u)" for t in thresholds))
            self.assertEqual(thresholds, [(k * limit + 7) // 8 for k in range(1, 9)])
            self.assertIn("uint3code=uint3((p.x==shift)?255u:0u,32u+((3u*p.x+5u*p.y+11u*shift)%127u),"
                          "48u+(((p.x/8u)+2u*(p.y/8u)+7u*shift)&31u));returnfloat4(float3(code)/255.0,1);", role)
            return limit, thresholds

        duration, thresholds = producer(roles[35])
        self.assertEqual([owner._reachable_shifts(d) for d in (3, 8, 9, 0xffffffff)],
                         [(0, 3, 6), tuple(range(8)), tuple(range(9)), tuple(range(9))])
        longer, longer_thresholds = producer("".join(owner._producer(9).split()))
        self.assertEqual(8 - sum(longer - 8 >= v for v in longer_thresholds), 8)
        self.assertEqual(longer, 9)
        with self.assertRaises((AssertionError, TypeError)):
            producer(roles[35].replace("uintshift=8u-(", "uintshift=0u*("))

        def resolve_math(role, source_extent, dest_extent):
            _, marker, body = role.partition("Texture2D<float4>Source:register(t0);")
            self.assertTrue(marker)
            rule, stage, body = body.partition("float4ResolvePS(VertexOuti):SV_Target{")
            self.assertTrue(stage)
            self.assertEqual(rule, "uintRoundUp(uintq,uintr,uintcount){"
                                 "returnuint(r>count||(r==count&&(q&1u)!=0u));}")
            flow = ("uint4q=total/count;uint4r=(total%count)*2u;q+=uint4(" +
                    ",".join(f"RoundUp(q.{c},r.{c},count)" for c in "xyzw") +
                    ");returnfloat4(q)/255.0;}")
            match = re.fullmatch(
                r"uint2first=uint2\(i\.pos\.xy\)\*uint2\((\d+),(\d+)\)\+uint2\((\d+),(\d+)\);"
                r"uint4total=0;(.*?)uintcount=(\d+)u;" + re.escape(flow), body)
            self.assertIsNotNone(match, "resolve must accumulate the exact owned taps, round, and return q")
            sx, sy, ox, oy = map(int, match.groups()[:4])
            raw, count = match[5], int(match[6])
            fetch = re.compile(r"total\+=uint4\(round\(Source\.Load\(int3\(first\+uint2\((\d+),(\d+)\),0\)\)\*255\.0\)\);")
            matches = list(fetch.finditer(raw))
            self.assertEqual("".join(item[0] for item in matches), raw)
            taps = tuple(tuple(map(int, item.groups())) for item in matches)
            expected_steps = tuple(i // o for i, o in zip(source_extent, dest_extent, strict=True))
            self.assertEqual((sx, sy), expected_steps)
            self.assertEqual((ox, oy), tuple(step//2-1 if step > 1 else 0 for step in expected_steps))
            self.assertEqual(taps, tuple((x,y) for y in range(min(sy,2)) for x in range(min(sx,2))))
            self.assertEqual(count, len(taps))
            return sx, sy, ox, oy, taps, count

        by_view = {col: resolve_math(roles[ps], extents[read], extents[col])
                   for ps, (col, read) in binds.items() if ps in (31, 33)}
        for ps in (31, 33):
            col, read = binds[ps]
            for broken in (
                re.sub(r"Source\.Load\(int3\(first\+uint2\(\d+,\d+\),0\)\)", "float4(0.2,0.3,0.4,1)", roles[ps]),
                roles[ps].replace("returnuint(r>count||(r==count&&(q&1u)!=0u));", "return0u;"),
                roles[ps].replace("Source.Load(int3(first+uint2(0,0),0))", "Source.Load(int3(first+uint2(1,0),0))"),
                roles[ps].replace("returnfloat4(q)/255.0;", "returnfloat4(total)/255.0;"),
            ):
                self.assertNotEqual(broken, roles[ps])
                with self.assertRaises(AssertionError):
                    resolve_math(broken, extents[read], extents[col])

        def material(role):
            self.assertNotIn("register(b", role)
            self.assertIn("Texture2D<float4>View:register(t0);", role)
            self.assertIn("uint2wrapped=lattice%uint2(160,180);", role)
            self.assertIn("uint2pixel=uint2(wrapped)*uint2(w,h)/uint2(160,180);"
                          "uint3sampleCode=uint3(round(View.Load(int3(pixel,0)).rgb*255.0));", role)
            self.assertIn("uintToUNorm8(uintn){uintq=n/4080u,r=n%4080u;"
                          "returnq+uint(r>2040u||(r==2040u&&(q&1u)!=0u));}", role)
            self.assertIn("uint3total=(16u-fog)*surface+(255u*fog)*uint3(16,32,64);"
                          "returnfloat4(float3(ToUNorm8(total.x),ToUNorm8(total.y),ToUNorm8(total.z))/255.0,1);", role)
            pairs = (
                r"uint2lattice=uint2\(round\(i\.uv\*float2\(160,180\)\)\)\+uint2\((\d+),(\d+)\);",
                r"uintmaskCode=\(wrapped\.x>=40&&wrapped\.y>=90\)\?(\d+)u:0u;",
                r"uint3surface=uint3\(max\(int3\(sampleCode\)-int\(maskCode\),int3\(0,0,0\)\)\)\*uint3\((\d+),(\d+),(\d+)\);",
                r"uintfog=(\d+)u;",
            )
            groups = [tuple(map(int, re.search(pattern, role).groups())) for pattern in pairs]
            du, dv = groups[0]
            self.assertEqual((du % 40, dv % 45), (0, 0))
            return (du // 40, dv // 45), groups[1][0], groups[2], groups[3][0]

        params = [material(roles[ps]) for ps in (37, 39)]
        # Negative authored quarter offsets are canonically positive before
        # hitting shader modulo; role0 v=-1 => 135, role1 u=-1 => 120.
        self.assertEqual([param[0] for param in params], [(1, 3), (3, 1)])
        for ordinal, vs in enumerate((36, 38)):
            self.assertIn("i.pos.x*0.5+" + ("-0.5", "0.5")[ordinal], roles[vs])
            ps = vs + 1
            with self.assertRaises(AssertionError):
                material(roles[ps].replace("View.Load(int3(pixel,0)).rgb", "float3(0,0,0)"))

        def draw(arm, tick, *, wrong_view=False, ignore_uv=False, ignore_mask=False, late_mask=False):
            x, y = ((4, 6), (80, 48))[arm]
            view = binds[37 + 2 * (1 - arm if wrong_view else arm)][1]
            width, height = extents[view]
            (du, dv), mask, tint, fog = params[arm]
            u = (Fraction(2 * (x - arm * 80) + 1, 160) + Fraction(0 if ignore_uv else du, 4)) % 1
            v = (Fraction(2 * y + 1, 180) + Fraction(0 if ignore_uv else dv, 4)) % 1
            sx, sy, ox, oy, taps, count = by_view[view]
            ix, iy = int(u * width) * sx + ox, int(v * height) * sy + oy
            codes = []
            for dx, dy in taps:
                px, py = ix + dx, iy + dy
                shift = 8 - sum(duration - tick >= t for t in thresholds)
                codes.append((255 if px == shift else 0, 32 + ((3*px+5*py+11*shift) % 127),
                              48 + ((px//8+2*(py//8)+7*shift) & 31)) if tick < duration else (0, 0, 0))
            texel = [round(Fraction(sum(channel), count)) for channel in zip(*codes)]
            mask = mask if not ignore_mask and u >= Fraction(1, 4) and v >= Fraction(1, 2) else 0
            colors = []
            for c, tint_value, fog_color in zip(texel, tint, (16, 32, 64)):
                sample = Fraction((c if late_mask else max(0, c - mask)) * tint_value, 255)
                blended = ((16 - fog) * sample + fog * fog_color) / 16
                colors.append(max(0, round(blended - (mask if late_mask else 0))))
            return tuple(colors)

        self.assertEqual(tuple(draw(i, 0) for i in range(2)), ((4, 89, 28), (2, 72, 40)))
        fresh = tuple(draw(i, 1) for i in range(2))
        self.assertEqual(fresh, ((4, 18, 31), (2, 28, 46)))
        self.assertEqual((draw(0, 0), draw(1, 1)), ((4, 89, 28), fresh[1]))
        self.assertEqual((draw(0, 1), draw(1, 0)), (fresh[0], (2, 72, 40)))
        self.assertEqual(tuple(draw(i, 0, wrong_view=True) for i in range(2)), ((4, 34, 28), (2, 24, 40)))
        self.assertEqual(tuple(draw(i, 0, ignore_uv=True) for i in range(2)), ((4, 57, 37), (2, 73, 52)))
        self.assertEqual(tuple(draw(i, 0, ignore_mask=True) for i in range(2)), ((4, 103, 37), (2, 83, 52)))
        self.assertEqual(tuple(draw(i, 0, late_mask=True) for i in range(2)), ((0, 81, 15), (0, 69, 38)))

    def test_budget_only_reactivation_retires_warm_host_before_same_bundle_prepare(self):
        import tempfile
        from unittest.mock import Mock
        import nw08_studio as studio
        from nw08_cache import ToolchainIdentity
        from nw08_preview import PreviewError, PreviewExportBundle, WindowsRuntimePreviewBackend

        initial = _editable_source().read_text().splitlines()[:2]
        initial += ["node ordinary nw.math.scalar_const@1.0.0 frequency=frame residency=cpu", "param value 2.0"]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ordinary.nwgraph"
            path.write_text("\n".join(initial) + "\n")
            original, changed = 512 * 1024**2, 16 * 1024**2
            backend = WindowsRuntimePreviewBackend(sys.executable, mode="package-host",
                                                   memory_budget_bytes=original)
            self.addCleanup(backend.close)
            session = backend._session
            bundle = PreviewExportBundle(package_sha256="a"*64, package_path=Path(td) / "never-loaded.nwp")
            runs = []

            def record_transport(candidate, *, width, height, memory_budget_bytes):
                argv = session._session_command(candidate, width=width, height=height,
                                                memory_budget_bytes=memory_budget_bytes)
                proc = Mock(stdout=None, stderr=None)
                proc.poll.return_value = None
                session._process = proc
                session._package_sha = candidate.package_sha256
                session._width, session._height = width, height
                runs.append((proc, argv))

            def drive(document):
                # Exercise the real preview-to-prepare path without running the
                # native player. The transport intentionally has no readback.
                with self.assertRaisesRegex(PreviewError, "no presented-output readback"):
                    backend.render(document, 0, width=160, height=90)
                return backend.device_epoch

            with patch.object(session, "_start_process", side_effect=record_transport), \
                    patch.object(session, "_render_session", return_value={}), \
                    patch.object(backend, "_ensure_bundle", return_value=("bundle-key", bundle, 0.0)) as build:
                app = studio.StudioApplication.create(path, backend=backend, toolchain=ToolchainIdentity())
                before = drive(app.session.document)
                self.assertTrue(session.persistent)
                self.assertEqual(backend.prepare(app.session.document, width=160, height=90), before)
                self.assertEqual(len(runs), 1)
                self.assertEqual(runs[0][1][-2:], ["--memory-budget", str(original)])
                # A warm ordinary host can already have a pending requested
                # budget that was not applied to its original startup argv.
                app.configure_gpu_cache_budget(changed)
                self.assertEqual(backend.memory_budget_bytes, changed)
                self.assertEqual(len(runs), 1)
                neutral = app.reopen(_editable_source())
                self.assertIsNone(neutral.pipeline.backend)
                neutral.configure_gpu_cache_budget(2 * changed)
                neutral.configure_gpu_cache_budget(changed)
                with self.assertRaisesRegex(PreviewError, "authoring-only"):
                    neutral.preview()
                self.assertEqual(build.call_count, 2)
                self.assertEqual(len(runs), 1)
                runs[0][0].stdin.write.assert_not_called()
                resumed = neutral.reopen(path)
                self.assertIs(resumed.pipeline.backend, backend)
                self.assertEqual(len(runs), 1)
                runs[0][0].stdin.write.assert_called_once_with("quit\n")
                self.assertEqual(backend._prepared_key, "")
                after = drive(resumed.session.document)
                self.assertGreater(after, before)
                self.assertEqual(backend.prepare(resumed.session.document, width=160, height=90), after)
                self.assertEqual(len(runs), 2)
                self.assertEqual(runs[1][1][-2:], ["--memory-budget", str(changed)])
                # Writing the same budget while dormant must not stop a warm instance.
                unchanged = resumed.reopen(_editable_source())
                unchanged.configure_gpu_cache_budget(changed)
                resumed_again = unchanged.reopen(path)
                self.assertIs(resumed_again.pipeline.backend, backend)
                self.assertEqual(backend.prepare(resumed_again.session.document, width=160, height=90), after)
                self.assertEqual(len(runs), 2)
                runs[1][0].stdin.write.assert_not_called()

if __name__ == "__main__":
    unittest.main()
