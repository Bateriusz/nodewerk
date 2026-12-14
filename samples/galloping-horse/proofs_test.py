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
            scene = json.loads(doc.nodes["picture"].params["scene"][0])
            render = json.loads(doc.nodes["picture"].params["production"][0])["rendering"]
            objects = {o["id"]: o for o in scene["objects"]}
            self.assertTrue(render["shadows"])
            self.assertTrue(all(leg + "_hoof" in objects for leg in ("LH","RH","LF","RF")))
            self.assertEqual(objects["neareye"]["parent"], "skull")
            self.assertTrue(any("tuft" in o and objects[o]["tracks"] for o in objects))
            if "cloudburst" in name:
                self.assertEqual(render["reflection_bounces"], 1)
                self.assertEqual(objects["plain"]["material"], "water")
                self.assertTrue(any("rain" in o and objects[o]["tracks"] for o in objects))
            if "moon-run" in name:
                self.assertIn("disc", objects)
            if "grass-sea" in name:
                self.assertIn("wing0_0", objects)
                self.assertIn("monarch0_0", objects)

    def test_motion_and_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "film"
            sample.stage(dst)
            report = sample.inspect_project(dst)
            self.assertLess(report["worst_horizontal_metres"], .05)
            self.assertEqual(len(report["gallop"]), 2)
            self.assertEqual(report["score_sha256"], sample.SCORE)

    def test_evidence_loader_ignores_already_loaded_product_module(self):
        earlier = types.ModuleType("evidence")
        with patch.dict(sys.modules, {"evidence": earlier}):
            ours = _horse_peer("evidence")
            self.assertEqual(Path(ours.__file__).resolve(), sample.HERE / "evidence.py")
            self.assertEqual(len(ours.MOTION), 5)
            self.assertIs(sys.modules["evidence"], earlier)

    def test_staged_project_and_release_evidence_are_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "new"
            sample.stage(dst)
            self.assertTrue((dst / sample.CLIP).is_file())
            self.assertTrue((dst / "contacts.json").is_file())
            self.assertTrue((dst / "storyboard.json").is_file())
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
