"""Small, platform-independent checks on the sample handoff; no GPU claims."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sample


class HorseSourceTests(unittest.TestCase):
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
