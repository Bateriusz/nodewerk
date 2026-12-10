"""Synthetic receipt controls backed by the real stock sources, not a native run."""
import hashlib
import tempfile
import json
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw11_hosted_contract import (
    GRAPH, SOURCE_DIGESTS, Origin, UpstreamArm, inspect_portable, verify_model_sources,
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
