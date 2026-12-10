"""Synthetic receipt controls backed by the real stock sources, not a native run."""
import hashlib
from contextlib import ExitStack
from dataclasses import replace
import tempfile
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw11_hosted_contract import (
    GRAPH, SOURCE_DIGESTS, Origin, UpstreamArm, inspect_portable, verify_model_sources,
    verify_stock_graph_stage, verify_decoded_stock_view, verify_recorded_stock_nwp,
)


def digest(s):
    return hashlib.sha256(s).hexdigest()


def source_bytes():
    return {path: (ROOT / path).read_bytes() for path in SOURCE_DIGESTS}


def synthetic_identity(role, names):
    # Opaque stand-ins for independently checked digest inputs, NOT PE/DXIL or a qualification.
    return UpstreamArm(role, digest((role+"-pe-token").encode()), digest((role+"-nwp-token").encode()),
                       tuple((name, digest(("synthetic:"+name).encode())) for name in names))


class TestPortableTaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = source_bytes()

    def setUp(self):
        self.origin = Origin("1"*40, "2"*40, "a"*64, 13, 1, "synthetic-producer", 17, "b"*64)
        self.bindings = (
            synthetic_identity("mesh", ("nw11_torus_amplification_as_dxil.dxil", "nw11_torus_meshlet_ms_dxil.dxil")),
            synthetic_identity("ray", ("nw11_scene_rayquery_ps_dxil.dxil", "nw11_deform_cs_dxil.dxil")),
        )
        self.raw = {
            "mesh": struct.pack("<8f", .491800, .532783, .587427, 1, .612448, .662947, .730279, 1),
            "ray": struct.pack("<8f", .592931, .550371, .592924, 1, .633352, .686635, .758488, 1),
        }
        self.doc = {"format": "nw11-portable-taps.v1",
                    "origin": dict(repository="Bateriusz/nodewerk", **vars(self.origin)),
                    "view": {"graph_sha256": SOURCE_DIGESTS[GRAPH], "extent": [1920,1080], "tick": 0,
                             "surface": "pre-bloom-scene-hdr", "layout": "RGBA32F-LE",
                             "taps": [[1232,620],[1016,540]]}, "arms": []}
        for arm, displaced in zip(self.bindings, ((6,"SceneVS","vs_6_0"),(7,"ScenePS","ps_6_0"))):
            self.doc["arms"].append({"identity": dict(**vars(arm), displaced=displaced),
                                     "capture_sha256": digest(self.raw[arm.role])})

    def check(self, receipt=None):
        data = json.dumps(self.doc).encode() if receipt is None else receipt
        return inspect_portable(data, self.raw, upstream=self.bindings, origin=self.origin, sources=self.sources)

    def test_exact_stock_model_only(self):
        self.assertIn(b"setting nw07_output_width 1920", self.sources[GRAPH])
        self.assertIn(b"param count 256", self.sources[GRAPH])
        self.assertEqual(self.check()["classification"], "PORTABLE_MODEL_MATCH")

    def test_active_cohort_is_closed_and_crlf_is_only_text_normalization(self):
        admitted = {p: b.replace(b"\r\n", b"\n") for p, b in self.sources.items()}
        self.assertEqual(len(admitted), 28)
        verify_model_sources({p: b.replace(b"\n", b"\r\n") for p, b in admitted.items()})
        # The actual historical bytes and historical verifier are checked by
        # replay against the immutable prior revision, not sourced by this
        # current test from a live branch, the network or shallow CI history.
        for key in admitted:
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, "missing"):
                verify_model_sources({p: b for p, b in admitted.items() if p != key})
            with self.subTest(changed=key), self.assertRaisesRegex(ValueError, "stale"):
                verify_model_sources({**admitted, key: admitted[key] + b"\r"})
        with self.assertRaisesRegex(ValueError, "foreign"):
            verify_model_sources({**admitted, "unknown": b""})
        compiler = "tools/nw03_compiler.py"
        blob = admitted[compiler]
        for old, new in ((b'"nw06_ticks_per_second": (48_000, 48_000)',
                          b'"nw06_ticks_per_second": (24_000, 48_000)'),
                         (b'if ("nw06_output_width" in result) != ("nw06_output_height" in result)',
                          b'if ("nw06_output_width" in result) == ("nw06_output_height" in result)')):
            self.assertIn(old, blob)
            with self.subTest(normalizer=old), self.assertRaisesRegex(ValueError, "stale"):
                verify_model_sources({**admitted, compiler: blob.replace(old, new)})

    def test_stock_timing_raster_and_header_inputs(self):
        import nw03_compiler as compiler
        import nw05_export as export
        import nw05_optimizer as optimizer
        import nw11_graph_scene as scene

        expected = {"nw06_output_width": "1920", "nw06_output_height": "1080",
                    "nw06_ticks_per_second": "48000", "nw06_frames_in_flight": "2",
                    "nw06_frame_step_numerator": "800", "nw06_frame_step_denominator": "1"}
        # Exercise the actual stock settings path used to build the Common NWP.
        doc = compiler.load_graph(ROOT / GRAPH)
        optimized = optimizer.optimize_graph(doc)
        materialized = optimized.materialize_document(generation_modes={}, apply_accepted_fusions=False)
        settings = compiler.normalise_nw06_settings(materialized.settings)
        self.assertEqual({k: settings[k] for k in expected}, expected)
        self.assertEqual(export._graph_render_dimensions(materialized, optimized), (1920, 1080))
        graph = self.sources[GRAPH].replace(b"\r\n", b"\n")
        for field in ("nw06_frame_step_numerator", "nw06_output_width", "nw07_output_width"):
            source = ("setting " + field + " ").encode()
            a = source + (b"800" if field.endswith("numerator") else b"1920") + b"\n"
            self.assertEqual(graph.count(a), 1)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "stale"):
                verify_model_sources({**self.sources, GRAPH: graph.replace(a, source+b"801\n")})
        # The generator embeds the config file's raw hash. Materialize the
        # exact Git-LF representation qualified by the offline comparison so
        # an autocrlf checkout cannot silently change what this control tests.
        config = "benchmarks/nw07/canonical-production.v1.json"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name in (GRAPH, config):
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(self.sources[name].replace(b"\r\n", b"\n"))
            header = scene.emit_header(scene.lower(root / GRAPH, repo_root=root))
        self.assertEqual(digest(header.encode()), "480eba4177764881f1194f9abbd6189678a69245242c62a9c25c596109c28184")

    def test_stale_model_is_not_validated(self):
        bad = dict(self.sources)
        bad[GRAPH] += b"\n"
        with self.assertRaisesRegex(ValueError, "stale"):
            verify_model_sources(bad)
        del bad[GRAPH]
        with self.assertRaisesRegex(ValueError, "missing"):
            verify_model_sources(bad)

    def test_actual_exported_inputs_and_retained_stages(self):
        from nw06_export import FIXED_SHADERS

        canonical = json.loads((ROOT / "benchmarks/nw07/canonical-production.v1.json").read_bytes())
        self.assertEqual(canonical["graph"], GRAPH)
        self.assertEqual(canonical["graph_sha256"], SOURCE_DIGESTS[GRAPH])
        prep = [s for s in FIXED_SHADERS if s.shader_id in range(1, 8)]
        self.assertEqual([s.entry_point for s in prep],
                         ["GenerateGeometryCS", "GenerateInstancesCS", "MaterialCS", "CameraDataCS",
                          "LightDataCS", "SceneVS", "ScenePS"])
        consumed = {"shaders/nw06/" + s.source for s in prep}
        self.assertTrue(consumed.issubset(canonical["pinned_inputs"]))
        self.assertEqual(consumed, {p for p in SOURCE_DIGESTS if p.startswith("shaders/nw06/")})
        self.assertFalse(any(p.startswith("shaders/nw07_test_demo/") for p in SOURCE_DIGESTS))
        for path in sorted(consumed):
            stale = dict(self.sources)
            stale[path] += b"// changed stock input\n"
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "stale"):
                verify_model_sources(stale)

    def test_missing_duplicate_unexpected_evidence(self):
        original = self.doc["arms"][:]
        for rows in (original[:1], original[::-1], [original[0]]*2, original+original):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                self.doc["arms"] = rows
                self.check()
        self.doc["arms"] = original
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.check(json.dumps(self.doc).replace('"tick": 0', '"tick": 0, "tick": 0').encode())
        self.raw.pop("mesh")
        with self.assertRaises(ValueError):
            self.check()

    def test_rewritten_receipts_do_not_create_trust(self):
        for key in ("role", "pe_sha256", "nwp_sha256", "programs", "displaced"):
            a, b = [v["identity"] for v in self.doc["arms"]]
            old = a[key]
            a[key] = b[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            a[key] = old
        for key, bad in (("source", "3"*40), ("tree", "4"*40), ("plan_sha256", "f"*64),
                         ("producer","foreign"), ("run",22), ("attempt",True), ("artifact",18),
                         ("artifact_sha256","c"*64), ("repository","other/project")):
            old = self.doc["origin"][key]
            self.doc["origin"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            self.doc["origin"][key] = old

    def test_view_and_stage(self):
        for key, val in (("tick", False), ("extent", [1080,1920]), ("layout", "RGBA32F-BE"),
                         ("surface","post-bloom"), ("taps",[[1016,540],[1232,620]]),
                         ("graph_sha256","c"*64)):
            view = self.doc["view"]
            old = view[key]
            view[key] = val
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            view[key] = old

    def test_wrong_semantics_with_valid_rehash(self):
        for i, role in enumerate(("mesh", "ray")):
            raw = self.raw[role]
            opposite = self.raw["ray" if i == 0 else "mesh"]
            for label, bad in (("clear",struct.pack("<8f",0,0,0,1,0,0,0,1)),
                               ("opposite",opposite), ("swapped",raw[16:]+raw[:16]),
                               ("wrong second site",raw[:16]+opposite[16:]),
                               ("NaN",struct.pack("<f",float("nan"))+raw[4:]),
                               ("infinity",struct.pack("<f",float("inf"))+raw[4:]),
                               ("alpha",raw[:12]+struct.pack("<f",.999)+raw[16:]),
                               ("trailing",raw+b"\0")):
                self.raw[role] = bad
                self.doc["arms"][i]["capture_sha256"] = digest(bad)
                with self.subTest(role=role, label=label), self.assertRaises(ValueError):
                    self.check()
            self.raw[role] = raw
            self.doc["arms"][i]["capture_sha256"] = digest(raw)

    def test_missing_or_corrupt_independent_input(self):
        good = self.bindings
        self.bindings = good[:1]
        with self.assertRaises(ValueError):
            self.check()
        self.bindings = (good[1], good[0])
        with self.assertRaises(ValueError):
            self.check()
        self.bindings = good
        self.doc["arms"][0]["capture_sha256"] = "0"*64
        with self.assertRaises(ValueError):
            self.check()


class TestStockRoute(unittest.TestCase):
    """No native/compiler toolchain: placeholder shaders, real graph and NWP codec."""

    @classmethod
    def export(cls, optimized, directory):
        import nw05_export
        import nwp_package as nwp

        raw, _, report = nw05_export._compile_profile_package(
            optimized, directory / "stock.nwp", profile_id=nwp.COMMON_PROFILE_ID,
            requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST, generation_modes={},
            dxc_executable=None, optimization="O2", cache_dir=None,
            allow_unpinned_dxc=False, allow_test_payloads=True)
        return nwp.decode_package(raw), report

    @classmethod
    def setUpClass(cls):
        import nw03_compiler
        import nw05_optimizer
        import film_resources
        import nwp_package
        import nwp_raster
        import nwp_retained

        # Cold *and* warm Python sessions must refuse heavy retained/raster or
        # film lowering here. The lightweight shared package detectors do run.
        dormant = ("nw06_raster", "nw06_raster_mesh", "nw06_raster_shaders",
                   "nw06_retained", "nw06_retained_mesh", "nw06_retained_shaders",
                   "nw06_multipart", "nw06_multipart_layout", "nwp_raster_multipart")
        with ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules, dict.fromkeys(dormant)))
            for module, name in ((nwp_raster, "parse_ownership"), (nwp_retained, "parse_ownership"),
                                 (nw03_compiler, "_lower_film_shader"), (nw03_compiler, "_native_uhd_document"),
                                 (nw03_compiler, "_compile_native_uhd_model"),
                                 (film_resources, "native_uhd_projection"), (nwp_package, "_validate_cue_film"),
                                 (nwp_package, "_film_overlay_clock")):
                stack.enter_context(mock.patch.object(module, name, side_effect=AssertionError(name)))
            td = stack.enter_context(tempfile.TemporaryDirectory())
            cls.parsed = nw03_compiler.load_graph(ROOT / GRAPH)
            cls.optimized = nw05_optimizer.optimize_graph(cls.parsed)
            cls.materialized = cls.optimized.materialize_document(
                generation_modes={}, apply_accepted_fusions=False)
            # Shared allocation/advertisement guards DO execute. Observe their
            # real results, rather than forcing False and concealing a route.
            seen = {}
            def observe(name):
                original = getattr(nwp_package, name)
                seen[name] = []
                def wrapped(*args, **kwargs):
                    result = original(*args, **kwargs)
                    seen[name].append(result)
                    return result
                stack.enter_context(mock.patch.object(nwp_package, name, wrapped))
            for name in ("_advertises_native_uhd_buffers", "_native_uhd_program", "_buffer_limit"):
                observe(name)
            cls.package, cls.report = cls.export(cls.optimized, Path(td))
            cls.guard_results = {name: set(values) for name, values in seen.items()}

    def test_ordinary_export_evaluates_but_does_not_select_native_uhd(self):
        self.assertEqual(self.guard_results, {"_advertises_native_uhd_buffers": {False},
                                              "_native_uhd_program": {False},
                                              "_buffer_limit": {64 * 1024 * 1024}})

    def test_graph_discriminators_in_all_three_stages(self):
        for label in ("parsed", "optimized", "materialized"):
            stage = getattr(self, label)
            with self.subTest(stage=label):
                verify_stock_graph_stage(stage)
                # Same node count and IDs: a typed leaf OR the render selector
                # is enough to leave the admitted stock graph.
                for name, op in (("torus", "nw.mesh.box"), ("render", "nw.render.raster_passes"),
                                 ("torus", "nw.mesh.fragments"), ("render", "nw.render.retained_passes"),
                                 ("torus", "nw.mesh.displaced_pair"), ("render", "nw.render.multipart")):
                    with self.subTest(node=name), self.assertRaisesRegex(ValueError, "typed graph"):
                        if isinstance(stage.nodes, dict):
                            rows = {**stage.nodes, name: replace(stage.nodes[name], operator_id=op)}
                        else:
                            rows = tuple(replace(n, operator_id=op) if n.node_id == name else n
                                         for n in stage.nodes)
                        verify_stock_graph_stage(replace(stage, nodes=rows))
                for changed in ({"nw06_output_height": "720"}, {"raster_passes": "1"},
                                {"retained_passes": "1"}, {"multipart": "1"}):
                    with self.subTest(setting=changed), self.assertRaisesRegex(ValueError, "settings"):
                        verify_stock_graph_stage(replace(stage, settings={**stage.settings, **changed}))

    def test_decoded_roles_and_independent_schedule(self):
        p = self.package
        verify_decoded_stock_view(p)
        import nwp_package
        with self.assertRaisesRegex(ValueError, "recorded offline"):
            verify_recorded_stock_nwp(nwp_package.encode_package(p))
        self.assertEqual(self.report["fixture"]["name"], "nw06_procedural_scene")
        schedule = self.report["runtime_plan"]["logical_schedule"]
        self.assertEqual(schedule["initialization_order"], [s.opcode for s in p.initialization])
        self.assertEqual(schedule["frame_order"], [s.opcode for s in p.frame])
        self.assertEqual((len(p.initialization), len(p.frame), schedule["frames_in_flight"]),
                         (57, 33, 2))

    def test_package_discriminators_and_stock_roles(self):
        p = self.package
        cap = p.capability
        def first(rows, **changes):
            return (replace(rows[0], **changes), *rows[1:])

        # Independent mutations at each decoded record family, without making
        # a malformed candidate look like a validated release package.
        for kw in (dict(resources=first(p.resources, pass_family="compute.nw06.raster_init")),
                   dict(root_signatures=first(p.root_signatures, family="graphics.nw06.raster_surface")),
                   dict(shaders=first(p.shaders, family="compute.nw06.raster_output")),
                   dict(initialization=first(p.initialization, opcode="init.create_graphics_pipeline_state")),
                   dict(frame=first(p.frame, opcode="frame.set_indexed_mesh")),
                   dict(frame=first(p.frame, opcode="frame.set_viewport_scissor")),
                   dict(capability=replace(cap, required_init_instructions=(
                       *cap.required_init_instructions, "init.create_graphics_pipeline_state"))),
                   dict(capability=replace(cap, required_frame_instructions=(
                       *cap.required_frame_instructions, "frame.set_indexed_mesh")))):
            with self.subTest(record=next(iter(kw))), self.assertRaisesRegex(ValueError, "Common"):
                verify_decoded_stock_view(replace(p, **kw))
        for role in ("frame.set_graphics_pipeline", "frame.execute_indirect", "frame.present"):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "instanced"):
                verify_decoded_stock_view(replace(p, frame=tuple(i for i in p.frame if i.opcode != role)))

    def test_stock_capability_and_decoded_shape(self):
        p = self.package
        stock = {
            "init.create_graphics_pipeline", "init.create_pipeline", "init.create_resource",
            "init.create_root_signature", "init.dispatch", "init.set_descriptor_table",
            "init.set_root_constants", "init.set_root_signature",
        }
        self.assertEqual(p.capability.required_init_instructions, tuple(sorted(stock)))
        self.assertEqual({i.opcode for i in p.initialization}, stock)
        self.assertEqual((len(p.shaders), len(p.initialization), len(p.frame)), (9, 57, 33))
        # Changed counts or extent: these are decoded controls,
        # not claims that the serializer would admit the mutated models.
        for change in (dict(shaders=p.shaders[1:]), dict(initialization=p.initialization[1:]),
                       dict(frame=(p.frame[0], *p.frame)), dict(resources=tuple(
                           replace(r, height=720) if r.resource_id == 17 else r for r in p.resources))):
            with self.subTest(field=next(iter(change))), self.assertRaisesRegex(ValueError, "shape"):
                verify_decoded_stock_view(replace(p, **change))
        for change in (dict(frame=(replace(p.frame[0], opcode="frame.select_cue"), *p.frame[1:])),
                       dict(capability=replace(p.capability, required_frame_instructions=(
                           *p.capability.required_frame_instructions, "frame.select_cue")))):
            with self.subTest(field=next(iter(change))), self.assertRaisesRegex(ValueError, "cue"):
                verify_decoded_stock_view(replace(p, **change))

    def test_retained_init_declarations_and_emissions_are_separate(self):
        import nwp_retained

        p = self.package
        stock_cap = p.capability
        # Independent inventory: a shared detector must not make a new opcode
        # implicitly covered. Each arm changes only the claim or the emission.
        graphics_init = {"init.set_render_targets", "init.set_viewport_scissor",
                         "init.set_indexed_mesh", "init.set_graphics_root_signature",
                         "init.set_graphics_descriptor_table", "init.set_graphics_pipeline",
                         "init.execute_indirect"}
        self.assertEqual(set(nwp_retained.INIT_GRAPHICS), graphics_init)
        for opcode in sorted(graphics_init):
            claims = tuple(sorted((*stock_cap.required_init_instructions, opcode)))
            for where, changed in (
                    ("declared", replace(p, capability=replace(stock_cap, required_init_instructions=claims))),
                    ("emitted", replace(p, initialization=(replace(p.initialization[0], opcode=opcode),
                                                          *p.initialization[1:])))):
                with self.subTest(opcode=opcode, where=where), self.assertRaisesRegex(ValueError, "retained"):
                    verify_decoded_stock_view(changed)

    def test_decoded_partial_roles_are_not_stock(self):
        import nwp_raster
        import nwp_retained

        p = self.package
        def first(rows, **changes):
            return (replace(rows[0], **changes), *rows[1:])
        for label, change in (
                ("retained parameter", dict(parameters=first(p.parameters, type="retained_draws_v1"))),
                ("retained resource", dict(resources=first(p.resources, pass_family="compute.nw06.retained_init"))),
                ("retained root", dict(root_signatures=first(p.root_signatures, family="graphics.nw06.retained_surface"))),
                ("retained shader", dict(shaders=first(p.shaders, family="compute.nw06.retained_output"))),
                ("multipart parameter", dict(parameters=first(p.parameters, type="raster_parts_v2"))),
                ("shared raster family", dict(root_signatures=first(p.root_signatures, family="graphics.nw06.raster_surface")))):
            model = replace(p, **change)
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, "Common"):
                    verify_decoded_stock_view(model)
                # The stock role/parameter predicate must not be a tautological
                # test of the two product presence helpers.
                with mock.patch.object(nwp_raster, "present", return_value=False), \
                        mock.patch.object(nwp_retained, "present", return_value=False), \
                        self.assertRaisesRegex(ValueError, "family/parameter"):
                    verify_decoded_stock_view(model)

    def test_wire_rejects_retained_declaration_without_emission(self):
        import nwp_package as wire

        p = self.package
        for opcode in ("init.set_indexed_mesh", "init.set_render_targets"):
            with self.subTest(opcode=opcode):
                cap = replace(p.capability, required_init_instructions=tuple(sorted(
                    (*p.capability.required_init_instructions, opcode))))
                cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
                # Produce an integrity-correct negative wire fixture: admit the
                # real stock model, substitute only its serialized capability
                # section, then restore the encoder before the ordinary decoder.
                emit_cap = wire._encode_capability
                with mock.patch.object(wire, "_encode_capability", return_value=emit_cap(cap)):
                    raw = wire.encode_package(p)
                with self.assertRaises(wire.PackageValidationError) as caught:
                    wire.decode_package(raw)
                self.assertEqual({d["code"] for d in caught.exception.diagnostics},
                                 {"package_capability_instruction_mismatch"})

    def test_valid_nonstock_fixed_parameters_fail_only_the_stock_witness(self):
        import nwp_package as w

        # All are legal ordinary packages. The unchanged FHD output, ordered
        # draw/Present and camera keys cannot serve as proxies for these rows.
        for index, value in ((46, 1), (54, 1912), (55, 1072), (56, 959), (57, 539),
                             (64, 47999), (65, 960800), (66, 801), (67, 2), (68, 0),
                             (69, 1912), (70, 1072)):
            with self.subTest(index=index):
                changed = replace(self.package, parameters=tuple(
                    replace(p, value=struct.pack("<I", value)) if p.parameter_id == index else p
                    for p in self.package.parameters))
                model = w.decode_package(w.encode_package(changed))
                with self.assertRaisesRegex(ValueError, "wrong stock fixed parameter"):
                    verify_decoded_stock_view(model)

    def test_decoded_parameter_id_name_type_and_phase_must_be_unique(self):
        p = self.package
        expected = next(row for row in p.parameters if row.name == "nw06.timeline.duration_ticks")
        for changed in (replace(expected, parameter_id=999), replace(expected, name="different"),
                        replace(expected, type="float"), replace(expected, phase="initialization"),
                        replace(expected, component_count=2), replace(expected, timeline_step=1)):
            with self.subTest(changed=changed):
                rows = tuple(changed if row == expected else row for row in p.parameters)
                with self.assertRaisesRegex(ValueError, "fixed parameter"):
                    verify_decoded_stock_view(replace(p, parameters=rows))
        for duplicate in (replace(expected, name="other"), replace(expected, parameter_id=999)):
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(ValueError, "fixed parameter"):
                verify_decoded_stock_view(replace(p, parameters=(*p.parameters, duplicate)))

    def test_valid_nonstock_timeline_and_dispatch_fail_the_stock_route(self):
        import nwp_package as w

        for position, operand, new in ((0, 0, 47), (0, 1, 800),
                                       (26, 0, 121), (26, 1, 67), (26, 2, 2),
                                       (30, 0, 239), (30, 1, 134), (30, 2, 2),
                                       (24, 2, 18), (29, 2, 18)):
            with self.subTest(position=position, operand=operand):
                rows = list(self.package.frame)
                ops = list(rows[position].operands)
                ops[operand] = replace(ops[operand], value=new)
                rows[position] = replace(rows[position], operands=tuple(ops))
                model = w.decode_package(w.encode_package(replace(self.package, frame=tuple(rows))))
                with self.assertRaisesRegex(ValueError, "timeline/dispatch bindings"):
                    verify_decoded_stock_view(model)

        # Swapping both shader references keeps both live; changing just one
        # would fail generic reachability before our independent pass check.
        rows = list(self.package.frame)
        left, right = rows[26], rows[30]
        rows[26] = replace(left, operands=left.operands[:-1] + right.operands[-1:])
        rows[30] = replace(right, operands=right.operands[:-1] + left.operands[-1:])
        model = w.decode_package(w.encode_package(replace(self.package, frame=tuple(rows))))
        with self.assertRaisesRegex(ValueError, "timeline/dispatch bindings"):
            verify_decoded_stock_view(model)

    def test_post_shader_identity_and_parameter_target_links(self):
        p = self.package
        for field, value in (("entry_point", "OtherCS"), ("root_signature_id", 6),
                             ("thread_group_y", 4), ("family", "compute.other")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "dispatch pass"):
                verify_decoded_stock_view(replace(p, shaders=tuple(
                    replace(s, **{field: value}) if s.shader_id == 8 else s for s in p.shaders)))
        for position, operand, new in ((10, 0, 7), (11, 1, 16), (18, 0, 18),
                                       (23, 1, 14), (28, 2, 17), (29, 0, 2)):
            with self.subTest(position=position), self.assertRaisesRegex(ValueError, "dispatch bindings"):
                rows = list(p.frame)
                ops = list(rows[position].operands)
                ops[operand] = replace(ops[operand], value=new)
                rows[position] = replace(rows[position], operands=tuple(ops))
                verify_decoded_stock_view(replace(p, frame=tuple(rows)))

    def test_decoder_valid_root_register_swap_requires_the_exact_stock_layout(self):
        import nwp_package as w

        # Each alternate is a coherent, serializable layout for a different
        # program. Keep *all* frame operands, roots, shader and resource IDs.
        for rid, names, count, flags in ((7, ("input", "bloom"), 10, 0),
                                         (6, ("camera", "light"), 8, 1)):
            with self.subTest(root=rid):
                root = next(r for r in self.package.root_signatures if r.root_signature_id == rid)
                parameters = {b.name: b.root_parameter for b in root.bindings}
                remap = {names[0]: parameters[names[1]], names[1]: parameters[names[0]]}
                bindings = tuple(replace(b, root_parameter=remap[b.name]) if b.name in remap else b
                                 for b in root.bindings)
                blob = w.make_root_signature_blob(
                    root.family, bindings, constant_dwords={"params": count}, flags=flags)
                self.assertNotEqual(blob, root.blob)
                def package_with(changed):
                    return replace(self.package, root_signatures=tuple(
                        changed if r == root else r for r in self.package.root_signatures))
                coherent = package_with(replace(root, bindings=bindings, blob=blob))
                model = w.decode_package(w.encode_package(coherent))
                self.assertEqual(model.frame, self.package.frame)
                self.assertEqual(model.shaders, self.package.shaders)
                self.assertEqual(model.resources, self.package.resources)
                with self.assertRaisesRegex(ValueError, "root layout"):
                    verify_decoded_stock_view(model)
                # The decoded-only API independently refuses either half of a
                # disagreement; these two are not claimed as valid wire inputs.
                for part in (replace(root, bindings=bindings), replace(root, blob=blob)):
                    with self.assertRaisesRegex(ValueError, "root layout"):
                        verify_decoded_stock_view(package_with(part))

    def test_selected_pipeline_root_linkage(self):
        for index, rid in ((31, 6), (32, 6), (33, 7)):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "root pipeline linkage"):
                rows = list(self.package.initialization)
                ops = rows[index].operands
                rows[index] = replace(rows[index], operands=(*ops[:-1], replace(ops[-1], value=rid)))
                verify_decoded_stock_view(replace(self.package, initialization=tuple(rows)))

    def test_valid_pass_boundary_state_and_target_substitutions(self):
        import nwp_package as w

        # Keep the same declared operations, dispatches and Present. Either a
        # different legal state or a different existing resource breaks the
        # respective handoff. Test an early duplicate affecting a live target.
        for index, state, resource in ((8, 4, 7), (8, 13, 14), (9, 14, 17), (9, 3, 18),
                                       (20, 4, 17), (20, 14, 18),
                                       (21, 14, 18), (21, 4, 19),
                                       (27, 4, 18), (27, 14, 17),
                                       (31, 14, 19), (31, 4, 18), (1, 4, 19)):
            with self.subTest(index=index, state=state, resource=resource):
                rows = list(self.package.frame)
                rows[index] = w.Instruction("frame.barrier", (w.InstructionOperand("u32", state),
                                                             w.InstructionOperand("resource_ref", resource)))
                model = w.decode_package(w.encode_package(replace(self.package, frame=tuple(rows))))
                with self.assertRaisesRegex(ValueError, "pass boundary"):
                    verify_decoded_stock_view(model)

    def test_stock_graphics_camera_and_light_table_links(self):
        import nwp_package as w

        rows = list(self.package.frame)
        left, right = rows[15], rows[16]
        rows[15] = replace(left, operands=left.operands[:-1] + right.operands[-1:])
        rows[16] = replace(right, operands=right.operands[:-1] + left.operands[-1:])
        model = w.decode_package(w.encode_package(replace(self.package, frame=tuple(rows))))
        with self.assertRaisesRegex(ValueError, "dispatch bindings"):
            verify_decoded_stock_view(model)

    def test_decoder_valid_moved_indirect_draw_is_not_the_stock_color_producer(self):
        import nwp_package as w

        # Preserve *all* rows, the original PSO→draw→Present subsequence,
        # exact target bind at 18, and both post passes. Only their positions
        # change: the draw now occurs before its scene-color/depth binding.
        p = self.package
        rows = list(p.frame)
        rows[7], rows[17] = rows[17], rows[7]
        rows[8], rows[19] = rows[19], rows[8]
        model = w.decode_package(w.encode_package(replace(p, frame=tuple(rows))))
        self.assertEqual(model.frame[18], p.frame[18])
        self.assertEqual(model.frame[20:], p.frame[20:])
        self.assertEqual([model.frame[n] for n in (7, 8, 32)], [p.frame[n] for n in (17, 19, 32)])
        with self.assertRaisesRegex(ValueError, "instanced producer"):
            verify_decoded_stock_view(model)

    def test_decoder_valid_graphics_pso_and_draw_arguments(self):
        import nwp_package as w

        p = self.package
        # Rebind the existing VS and both references coherently. Substituting
        # a PS for a VS would test a generic decoder failure, not this witness.
        def rebind_vs(rows):
            return tuple(replace(i, operands=tuple(
                replace(o, value=106) if o.type == "shader_ref" and o.value == 6 else o
                for o in i.operands)) for i in rows)
        other = replace(p, shaders=tuple(replace(s, shader_id=106) if s.shader_id == 6 else s
                                         for s in p.shaders),
                        initialization=rebind_vs(p.initialization), frame=rebind_vs(p.frame))
        models = [("other valid VS", other)]
        for label, operand, new in (("other buffer", 0, 14), ("other count", 1, 2)):
            rows = list(p.frame)
            ops = list(rows[19].operands)
            ops[operand] = replace(ops[operand], value=new)
            rows[19] = replace(rows[19], operands=tuple(ops))
            models.append((label, replace(p, frame=tuple(rows))))
        for label, other in models:
            with self.subTest(label=label):
                model = w.decode_package(w.encode_package(other))
                self.assertEqual(model.frame[18], p.frame[18])
                self.assertEqual(model.frame[20:], p.frame[20:])
                with self.assertRaisesRegex(ValueError, "instanced producer"):
                    verify_decoded_stock_view(model)

    def test_valid_render_dimensions_do_not_imply_stock_extent(self):
        import nwp_package as w

        for rid, field, n, expected in ((15, "height", 1079, "instanced package shape"),
                                        (17, "width", 1919, "instanced package shape"),
                                        (18, "width", 959, "bloom extent")):
            with self.subTest(resource=rid):
                resources = tuple(replace(r, **{field: n}, size_bytes=r.size_bytes // getattr(r, field) * n)
                                  if r.resource_id == rid else r
                                  for r in self.package.resources)
                model = w.decode_package(w.encode_package(replace(self.package, resources=resources)))
                with self.assertRaisesRegex(ValueError, expected):
                    verify_decoded_stock_view(model)

    def test_general_ordinary_output_allocation_is_not_the_fixed_view(self):
        import nwp_package as w

        p = self.package
        for size in (33177600 - 4, 33177600 + 4, 64 * 1024 * 1024):
            with self.subTest(size=size):
                cap = replace(p.capability, limit_max_buffer_bytes=size)
                cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
                resources = tuple(replace(r, size_bytes=size) if r.resource_id == 19 else r
                                  for r in p.resources)
                model = w.decode_package(w.encode_package(replace(p, resources=resources, capability=cap)))
                with self.assertRaisesRegex(ValueError, "buffer capability"):
                    verify_decoded_stock_view(model)
        # A same-size non-stock descriptor is independently rejected even when
        # the capability check succeeded. This is a decoded-only control.
        for delta in (dict(name="other"), dict(binding_slot=1), dict(flags=1), dict(format="DXGI_FORMAT_R32_FLOAT")):
            with self.subTest(delta=delta), self.assertRaisesRegex(ValueError, "output descriptor"):
                verify_decoded_stock_view(replace(p, resources=tuple(
                    replace(r, **delta) if r.resource_id == 19 else r for r in p.resources)))

    def test_wire_uhd_advertisement_and_resource_bounds_are_distinct(self):
        import nwp_package as w

        p = self.package
        uhd = 3840 * 2160 * 16
        for cap_size, output_size, expected in (
                (uhd, 33177600, {"package_native_uhd_program", "package_capability_contradictory"}),
                (64 * 1024 * 1024 + 1, 33177600, {"package_capability_contradictory"}),
                (33177600, uhd, {"package_resource_dimensions"}),
                (uhd, uhd, {"package_resource_dimensions"})):
            with self.subTest(cap_size=cap_size, output_size=output_size):
                cap = replace(p.capability, limit_max_buffer_bytes=cap_size)
                cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
                resources = tuple(replace(r, size_bytes=output_size) if r.resource_id == 19 else r
                                  for r in p.resources)
                # Emit fresh checksums/fingerprint, then use an unmodified
                # decoder. Refusal must not be a checksum or archive-SHA error.
                with mock.patch.object(w, "_encode_capability", return_value=w._encode_capability(cap)), \
                        mock.patch.object(w, "_encode_resources", return_value=w._encode_resources(resources)):
                    raw = w.encode_package(p)
                with self.assertRaises(w.PackageValidationError) as caught:
                    w.decode_package(raw)
                self.assertEqual({d["code"] for d in caught.exception.diagnostics}, expected)

    def test_retimed_valid_camera_fails_even_with_identical_angles(self):
        import nw03_compiler
        import nw05_optimizer

        before = self.parsed.source_text
        self.assertEqual(before.count("320000:2.0943951023931953"), 1)
        with tempfile.TemporaryDirectory() as td:
            graph = Path(td) / "retimed.nwgraph"
            graph.write_text(before.replace("320000:2.0943951023931953", "320001:2.0943951023931953"),
                             encoding="utf-8")
            doc = nw03_compiler.load_graph(graph)
            actual, _ = self.export(nw05_optimizer.optimize_graph(doc), Path(td))
        def curve(p):
            return {r.name: r.value for r in p.parameters if ".curve_" in r.name}
        a, b = curve(self.package), curve(actual)
        self.assertEqual(a.keys(), b.keys())
        self.assertEqual([k for k in a if a[k] != b[k]], ["nw06.params.10.curve_tick_1"])
        with self.assertRaisesRegex(ValueError, "curve_tick_1"):
            verify_decoded_stock_view(actual)
