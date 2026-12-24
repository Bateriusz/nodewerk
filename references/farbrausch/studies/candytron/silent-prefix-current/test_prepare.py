"""Current source assembly, exact authored windows and ordinary editor checks."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

from prepare import prepare, SAMPLE, STUDIES, ROOT, HISTORICAL, HISTORICAL_SHA
sys.path.insert(0, str(ROOT / "tools"))
from nw08_editor import GraphEditorSession


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class SourceAssembly(unittest.TestCase):
    def test_current_source_and_editor(self):
        expected = {
            24: (5541693, "6f4d3bb82193f3f3dd73cbfb8133f8c93e9f11f8ea530132bd79184e5b429226"),
            25: (5777597, "baf19ef3db47f5af060bbe8e261e1f44bfef6708ae7771cdc1993a674af8c4dd"),
        }
        with TemporaryDirectory() as temp:
            source = GraphEditorSession.open(SAMPLE / "candytron.nwgraph")
            peers = {source.parameter(f"clip_{i:02}", "production")[0] for i in range(1, 24)}
            self.assertEqual(len(peers), 17)
            outputs = {}
            for count, (end, master_sha) in expected.items():
                out = Path(temp) / str(count)
                prepare(count, out)
                master = out / "candytron.nwgraph"
                self.assertEqual(digest(master), master_sha)
                actual = GraphEditorSession.open(master)
                self.assertEqual((actual.timeline_duration(), actual.last_drawable_tick()), (end, end-1))
                for i in range(1, 24):
                    node = f"clip_{i:02}"
                    self.assertEqual(actual.node(node).params, source.node(node).params)
                    self.assertEqual(actual.node(node).inputs, source.node(node).inputs)
                for peer in peers:
                    self.assertEqual((out / peer).read_bytes(), (SAMPLE / peer).read_bytes())
                self.assertEqual((out / "global38.nwgraph").read_bytes(),
                                 (STUDIES / "zusammenbruch2/room-and-pillow.nwgraph").read_bytes())
                self.assertEqual(actual.parameter("clip_24", "local_start"), ("0",))
                self.assertEqual(actual.parameter("clip_24", "duration"), ("130906",))
                self.assertEqual(actual.node("clip_24").inputs["previous"], ("clip_23", "out"))
                files = peers | {"candytron.nwgraph", "silent-clock.song.json", "global38.nwgraph"}
                if count == 25:
                    files.add("global39.nwgraph")
                    self.assertEqual((out / "global39.nwgraph").read_bytes(),
                                     (STUDIES / "zusammenbruch3-post/room.nwgraph").read_bytes())
                    self.assertEqual(actual.parameter("clip_25", "duration"), ("235904",))
                    self.assertEqual(actual.parameter("clip_25", "local_start"), ("0",))
                    self.assertEqual(actual.node("clip_25").inputs["previous"], ("clip_24", "out"))
                self.assertEqual(set(p.name for p in out.iterdir()), files)
                self.assertEqual(actual.node("compose").inputs["clips"], (f"clip_{count}", "out"))
                clock = json.loads((out / "silent-clock.song.json").read_text())
                self.assertEqual(clock["duration_ticks"], end)
                self.assertEqual([x["gain"] for x in clock["instruments"]], [0])
                self.assertEqual([n["velocity"] for t in clock["tracks"] for n in t["notes"]], [0])
                self.assertEqual(actual.parameter("score", "source"), ("silent-clock.song.json",))
                # Actual headless ordinary editor edit/undo/disk reopen; no link.
                old = actual.semantic_digest
                result = actual.set_parameter(f"clip_{count}", "label", "source editor test")
                self.assertTrue(result.valid)
                self.assertNotEqual(actual.semantic_digest, old)
                actual.undo()
                self.assertEqual(actual.semantic_digest, old)
                saved = actual.save(out / "editor-roundtrip.nwgraph")
                reopened = GraphEditorSession.open(saved)
                self.assertEqual(reopened.semantic_digest, old)
                self.assertEqual(reopened.timeline_duration(), end)
                outputs[count] = out
            for peer in peers | {"global38.nwgraph"}:
                self.assertEqual((outputs[24]/peer).read_bytes(), (outputs[25]/peer).read_bytes())
            self.assertEqual(digest(HISTORICAL), HISTORICAL_SHA)

    def test_refusals(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            out = root / "out"
            occupied = root / "existing"
            occupied.mkdir()
            with self.assertRaises(FileExistsError):
                prepare(24, occupied)
            self.assertEqual(list(occupied.iterdir()), [])
            with self.assertRaises(ValueError):
                prepare(23, out)
            copy = root / "copy"
            shutil.copytree(SAMPLE, copy)
            for name in ("water.nwgraph", "bday.nwgraph"):
                leaf = copy/name
                original = leaf.read_bytes()
                leaf.write_bytes(original+b"\n# mismatch\n")
                with self.assertRaises(ValueError):
                    prepare(25, out, sample=copy)
                self.assertFalse(out.exists())
                leaf.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
