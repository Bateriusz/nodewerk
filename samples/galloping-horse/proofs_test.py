"""Small, platform-independent checks on the sample handoff; no GPU claims."""
import importlib.util
import json
import sys
import types
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

def _horse_peer(name):
    # The full product suite already imports the NW-15 evidence.py by its
    # basename. Do not consume or replace that module via sys.modules.
    path = Path(__file__).with_name(name + ".py")
    spec = importlib.util.spec_from_file_location("nw27_sample_" + name, path)
    peer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(peer)
    return peer


sample = _horse_peer("sample")


class HorseSourceTests(unittest.TestCase):
    def _staged_composition(self):
        import nw03_compiler as compiler
        import nw20_composition
        # The repository stores the approved NW-24 block closure under
        # productions; a staged source project has those actual peers.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "horse"
            sample.stage(target)
            return nw20_composition.read(compiler.load_graph(target / sample.GRAPH))

    def test_from_merged_score_uses_only_exact_eleven_blocks(self):
        names = sample.source_files(sample.SCORE_DIR)
        self.assertEqual(len(names), 12)
        self.assertEqual(len(set(names)), len(names))
        self.assertTrue(all((sample.SCORE_DIR / n).is_file() for n in names))

    def test_manifest_cannot_select_an_outside_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / sample.MANIFEST).write_text(json.dumps({"blocks": ["../unrelated.file"]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "block closure"):
                sample.source_files(d)

    def test_stage_refuses_to_change_an_existing_working_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            marker = d / "working-project"
            marker.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                sample.stage(d)
            self.assertEqual(marker.read_bytes(), b"keep")

    def test_modified_artifact_manifest_cannot_copy_arbitrary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            data = json.loads((sample.HERE / "delivery.json").read_text(encoding="utf-8"))
            data["docs"].append("../not-in-project.md")
            (top / "delivery.json").write_text(json.dumps(data), encoding="utf-8")
            with patch.object(sample, "HERE", top), self.assertRaisesRegex(ValueError, "source closure"):
                sample.stage(top / "staged")

    def test_cinematic_children_have_shadows_weather_and_finite_authored_gaits(self):
        import nw03_compiler as compiler
        board = json.loads((sample.HERE / "storyboard.json").read_text(encoding="utf-8"))["chapters"]
        names = list(dict.fromkeys(q["clip"] for q in board))
        self.assertEqual(len(names), 5)
        self.assertEqual(len(board), 16)
        self.assertEqual([q["end_tick"] for q in board[:-1]], [q["start_tick"] for q in board[1:]])
        self.assertEqual((board[0]["start_tick"], board[-1]["end_tick"]), (0, sample.FRAMES))
        for name in names:
            doc = compiler.load_graph(sample.HERE / name)
            scene = json.loads(doc.nodes["film"].params["scene"][0])
            render = json.loads(doc.nodes["film"].params["production"][0])["rendering"]
            objects = {o["id"]: o for o in scene["objects"]}
            self.assertTrue(render["shadows"])
            self.assertTrue(all(leg + "_hoof" in objects for leg in ("LH","RH","LF","RF")))
            self.assertEqual(objects["near_eye"]["parent"], "head_poll")
            self.assertTrue(any("wind_tuft" in o and objects[o]["tracks"] for o in objects))
            if "cloudburst" in name:
                self.assertEqual(render["reflection_bounces"], 1)
                self.assertTrue(any("standing_water" in o for o in objects))
                self.assertTrue(any("rain_band" in o and objects[o]["tracks"] for o in objects))
            if "moon-run" in name:
                self.assertIn("moon_disk", objects)
            if "grass-sea" in name:
                self.assertIn("turkey_vulture_0", objects)
                self.assertIn("prairie_fritillary", objects)

    def test_actual_dawn_sole_support_and_long_stride_on_the_score_clock(self):
        import math
        import nw03_compiler as compiler
        import nw13_film
        import nw13_scene
        checks = _horse_peer("horse_motion")
        doc = compiler.load_graph(sample.HERE / sample.CLIP)
        admitted, _, _ = nw13_film.admit_film(doc, compiler._reachable_shader_roots(doc)[0])
        prepared, _, _, scene, _, _ = admitted
        source = nw13_film.geometry_dag.postorder(prepared.root, lambda n: n.get("children", ()), id)
        fields = {n["id"]: n for n in source}
        terrain = checks.Terrain(scene, fields)
        contacts = json.loads((sample.HERE / "contacts.json").read_text())["contacts"]
        tick = 1071422
        expected = {leg for leg, e in contacts.items() if any(q["touch"] <= tick <= q["release"] for q in e)}
        actual = {leg: checks.sole_gap(scene, fields, terrain, leg, tick) for leg in checks.LEGS}
        self.assertEqual(expected, {"LH", "RH", "LF"})
        self.assertTrue(all(abs(actual[leg]) <= .003 for leg in expected))
        # Swing path changed with the corrective rig. The non-supporting
        # foot must be physically clear of the sampled support envelope, not
        # match the historical, mechanically wrong aerial height.
        self.assertGreater(actual["RF"], .006)
        motion = checks.verify_forelimbs(scene, contacts, 96, 59 * checks.R)
        for leg in ("LF", "RF"):
            self.assertEqual(set(motion[leg]), {"walk", "trot", "canter", "gallop"})
            self.assertGreater(motion[leg]["gallop"]["cycles"], 10)
        self.assertTrue(all(math.isfinite(gap) for gap in actual.values()))
        def stride(gait, seconds):
            a, b = [v["touch"] for v in contacts["LH"] if v["gait"] == gait and
                    v["touch"] >= seconds * checks.R][:2]
            root = lambda t: nw13_scene.object_world_position(scene, "ribcage", t)[0]
            travel = root(b) - root(a)
            return travel, travel*checks.R/(b-a)
        canter, csp = stride("canter", 41)
        extended, gsp = stride("gallop", 48)
        self.assertGreater(extended, 1.4*canter)
        self.assertGreater(gsp, 1.55*csp)

    def test_cloudburst_link_reuses_exact_authored_time_at_the_existing_cut(self):
        import nw03_compiler as compiler
        import nw13_scene
        film = self._staged_composition()
        first, second = [q for q in film.clips if "cloudburst" in q.target]
        cut = 184 * film.rate
        self.assertEqual((first.end, second.start, second.local_start),
                         (cut, cut, cut-first.start))
        docs = [compiler.parse_graph_text(q.graph, source_name=q.target)[0] for q in (first,second)]
        data = [json.loads(d.nodes["film"].params["scene"][0]) for d in docs]
        self.assertEqual([{k:v for k,v in x.items() if k != "objects"} for x in data],
                         [{k:v for k,v in data[0].items() if k != "objects"}]*2)
        a,b = [nw13_scene.compile_scene(x) for x in data]
        tick = second.local_start
        # The complete graph remains editable. Verify identity at its
        # adjoining active time, not hold behavior outside the linked windows.
        for name in a.objects:
            self.assertEqual(a.objects[name].local_components(tick),b.objects[name].local_components(tick),name)
        self.assertEqual(nw13_scene.camera_state(a,tick),nw13_scene.camera_state(b,tick))
        self.assertIn(tick, a.cuts)

    def test_evidence_loader_ignores_already_loaded_product_module(self):
        earlier = types.ModuleType("evidence")
        with patch.dict(sys.modules, {"evidence": earlier}):
            ours = _horse_peer("evidence")
            self.assertEqual(Path(ours.__file__).resolve(), sample.HERE / "evidence.py")
            self.assertEqual(len(ours.MOTION), 5)
            self.assertIs(sys.modules["evidence"], earlier)

    def test_photographic_evidence_belongs_to_the_editable_graphs(self):
        # Without the closure hashes an old attractive still can be accidentally
        # shipped alongside a new film. Decode the sheet, not just its JSON.
        from hashlib import sha256
        evidence = _horse_peer("evidence")
        home = sample.HERE
        board = json.loads((home / "storyboard.json").read_bytes())["chapters"]
        sources = {c["clip"]: sha256((home / c["clip"]).read_bytes()).hexdigest() for c in board}
        root = sha256((home / sample.GRAPH).read_bytes()).hexdigest()
        authored = self._staged_composition()
        origin = {name: clip.start-clip.local_start for name,clip in
                  zip(sources,authored.clips,strict=True)}
        for filename, arcs, stills in (("capture-receipt.json", evidence.MOTION, evidence.STILLS),
                                      ("transition-receipt.json", evidence.TRANSITIONS, ())):
            receipt = json.loads((home / "evidence" / filename).read_bytes())
            self.assertEqual(receipt["master"], root)
            self.assertEqual(receipt["children_sha256"], sources)
            wanted = {name: (round(t*evidence.RATE), list(evidence.STILL_EXTENT)) for name, t in stills}
            for label, t, count in arcs:
                for i in range(count):
                    wanted[f"{label}-{i:03d}"] = (round(t*evidence.RATE) + i*4000, list(evidence.MOTION_EXTENT))
            records = {r["name"]: r for r in receipt["frames"]}
            self.assertEqual(len(records), len(receipt["frames"]))
            self.assertEqual(set(records), set(wanted))
            for name, (tick, extent) in wanted.items():
                ref = records[name]
                expected_cut, = [c for c in board if c["start_tick"] <= tick < c["end_tick"]]
                self.assertEqual((ref["clip"], ref["global_tick"], ref["clip_tick"], ref["raster"]),
                                 (expected_cut["clip"], tick, tick-origin[expected_cut["clip"]], extent))
            expected_files = {"views.png", "five-gaits.gif"} if stills else {"transitions.gif"}
            self.assertEqual(set(receipt["artifacts_sha256"]), expected_files)
            for filename in expected_files:
                self.assertEqual(sha256((home / "evidence" / filename).read_bytes()).hexdigest(),
                                 receipt["artifacts_sha256"][filename])

    def test_staged_project_and_release_evidence_are_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "new"
            sample.stage(dst)
            self.assertTrue((dst / sample.CLIP).is_file())
            self.assertTrue((dst / "evidence" / "five-gaits.gif").is_file())
            self.assertTrue((dst / "evidence" / "transitions.gif").is_file())
            self.assertTrue(all((dst / name).is_file() for name in sample.source_files(dst)))
            self.assertNotEqual((dst / sample.GRAPH).read_bytes(), (dst / sample.CLIP).read_bytes())
            with patch.object(sample, "HERE", dst):
                sample.stage(Path(tmp) / "restaged")
            again = Path(tmp) / "restaged"
            self.assertEqual({p.relative_to(dst): p.read_bytes() for p in dst.rglob("*") if p.is_file()},
                             {p.relative_to(again): p.read_bytes() for p in again.rglob("*") if p.is_file()})
            media = {".mp3", ".ogg", ".wav", ".flac", ".mp4", ".obj", ".fbx", ".gltf"}
            self.assertFalse(any(p.suffix.lower() in media for p in dst.rglob("*")))


if __name__ == "__main__":
    unittest.main()
