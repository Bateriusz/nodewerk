"""Focused, off-catalog checks for the editable Theta visual study."""
from pathlib import Path
import hashlib
import json
import shlex
import subprocess
import sys
import tempfile
import unittest

import prepare

ROOT = prepare.SAMPLES.parent
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw13_audio as audio
import nw13_film as film


def scene(graph):
    lines = graph.read_text(encoding="utf-8").splitlines()
    offset, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
    return lines[:offset] + lines[offset + 1:], json.loads(shlex.split(lines[offset])[2])


def oracle(path):
    graph = compiler.load_graph(path)
    root, = compiler._reachable_shader_roots(graph)
    return film.FrameOracle(graph, root)


class VisualStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.master = prepare.prepare(Path(temp.name) / "editable")
        cls.original = prepare.THETA / "generation9.nwgraph"
        cls.study = cls.master.parent / "generation9.nwgraph"

    def test_composition_and_peers(self):
        report = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "nodewerkc.py"),
                                 "validate", str(self.master)], check=True,
                                capture_output=True, text=True)
        result = json.loads(report.stdout)
        self.assertTrue(result["valid"])
        self.assertEqual(result["diagnostics"], [])
        self.assertEqual(result["composition"], dict(clips=13, titles=2,
                         presentation_end=7346087, score_end=7346087))
        expected = json.loads((prepare.THETA / "delivery.json").read_text(encoding="utf-8"))
        self.assertEqual({p.name for p in self.master.parent.iterdir()},
                         set(expected["children"] + expected["titles"] +
                             ["theta.nwgraph", "visual_clock.song.json"]))
        for name in set(expected["children"] + expected["titles"]) - {"generation9.nwgraph"}:
            self.assertEqual((self.master.parent / name).read_bytes(), (prepare.THETA / name).read_bytes())
        self.assertEqual(self.master.read_text(encoding="utf-8")
                         .replace("visual_clock.song.json", "theta_marker_clock.song.json")
                         .replace(prepare.SILENCE_SHA, prepare.MARKER_SHA),
                         (prepare.THETA / "theta.nwgraph").read_text(encoding="utf-8"))

    def test_clock_has_no_audible_event(self):
        song = json.loads((self.master.parent / "visual_clock.song.json").read_text(encoding="utf-8"))
        wire = audio.compile_to_nwas(song)
        self.assertEqual(hashlib.sha256(wire).hexdigest(), prepare.SILENCE_SHA)
        decoded = audio.decode_nwas(wire)
        self.assertEqual((len(wire), decoded["duration_ticks"]), (92, 7346087))
        self.assertEqual([i["gain_milli"] for i in decoded["instruments"]], [0])
        self.assertEqual([(n["tick"], n["duration"], n["instrument"], n["velocity_milli"])
                          for n in decoded["notes"]], [(0, 24, 0, 0)])
        self.assertEqual(decoded["automation"], [])

    def test_ground_camera_tracks_and_source_light_are_the_only_changes(self):
        lines, source = scene(self.original)
        other_lines, candidate = scene(self.study)
        self.assertEqual(other_lines, lines)
        ground, = (obj for obj in candidate["objects"] if obj["material"] == "black_floor")
        self.assertEqual((ground["id"], ground["geometry"]), ("ground_0", "ground"))
        black = candidate["materials"].pop()
        self.assertEqual(black, dict(id="black_floor", base_color=[0, 0, 0, 1],
                         roughness=1, metallic=0, specular=0, emission=[0, 0, 0]))
        ground["material"] = "silver"
        camera = candidate["cameras"][0]["shots"][0]
        old = source["cameras"][0]["shots"][0]
        light, = candidate["lights"]
        self.assertEqual(light, dict(id="viewport_headlight", type="point",
                         color=[0.47058823704719543]*3, intensity=1, range=2,
                         position=camera["position"], position_track=camera["position_track"]))
        candidate["lights"] = source["lights"]
        for name in ("position_track", "target_track"):
            a, b = old[name]["keys"], camera[name]["keys"]
            self.assertEqual((len(a), len(b)), (129, 357))
            ticks = [k["tick"] for k in b]
            self.assertEqual(ticks, sorted(set(ticks)))
            self.assertTrue({k["tick"] for k in a}.issubset(ticks))
            self.assertTrue(all(k["interpolation"] == "linear" for k in b))
            camera[name] = old[name]
        self.assertEqual(source, candidate)

    def test_cpu_floor_and_non_floor_controls(self):
        # Leave the camera identical in both material controls.
        content = self.study.read_text(encoding="utf-8")
        variant = content.replace(r'\"material\":\"black_floor\"',
                                  r'\"material\":\"silver\"')
        self.assertNotEqual(content, variant)
        control = self.master.parent.parent / "silver.nwgraph"
        control.write_text(variant, encoding="utf-8")
        before, after = oracle(control), oracle(self.study)
        for t, x, y, is_floor in ((83479, 960, 840, True), (333913, 1280, 920, True),
                                  (500870, 960, 1020, True), (83479, 1280, 920, False),
                                  (83479, 970, 300, False)):
            crop = (x, y, x + 1, y + 1)
            old, new = before.render_crop(t, crop), after.render_crop(t, crop)
            if is_floor:
                self.assertTrue(all(old[k] > new[k] for k in range(3)))
                for k in range(3):
                    self.assertAlmostEqual(new[k], 0.025, places=5)
            else:
                self.assertEqual(new, old)
            self.assertEqual(new[3], 1)

    def test_camera_mounted_light_has_distinct_near_and_far_responses(self):
        # Same scene and camera on both arms; vary only the light arrangement.
        original = scene(self.original)[1]
        lines = self.study.read_text(encoding="utf-8").splitlines()
        ix, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
        source = json.loads(shlex.split(lines[ix])[2])
        source["lights"] = original["lights"]
        lines[ix] = "  param scene " + json.dumps(json.dumps(source, separators=(",", ":"), sort_keys=True))
        control = self.master.parent.parent / "inspection-light.nwgraph"
        control.write_text("\n".join(lines)+"\n", encoding="utf-8")
        old, new = oracle(control), oracle(self.study)
        for t, x, y, sign in ((168960, 640, 900, 1), (502873, 960, 540, -1),
                              (502873, 970, 300, 0)):
            crop = (x, y, x + 1, y + 1)
            a, b = old.render_crop(t, crop), new.render_crop(t, crop)
            if sign:
                self.assertTrue(all(sign*(b[k] - a[k]) > .05 for k in range(3)))
            else:
                self.assertEqual(b, a)

    def test_source_pulse_and_look_direction(self):
        before, after = oracle(self.original), oracle(self.study)
        from nw13_scene import camera_state
        for t, lift in ((0, 0), (2000, .012317255), (166957, 0), (168960, .133582503),
                        (502873, .376291156), (667825, 0)):
            a = camera_state(before.scene, t)
            b = camera_state(after.scene, t)
            self.assertLess(abs(b.position[1] - a.position[1] - lift), .00026)
            for i in (0, 2):
                self.assertAlmostEqual(a.position[i], b.position[i], places=7)
            for i in (0, 1, 2):
                self.assertAlmostEqual(a.forward[i], b.forward[i], places=7)


if __name__ == "__main__":
    unittest.main()
