"""Portable record and integer-code controls; no compiled/rendered witness."""
from dataclasses import replace
from pathlib import Path
import struct
import sys
import unittest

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


if __name__ == "__main__":
    unittest.main()
