"""Portable sample acceptance checks; no fake binary, test-only score or GUI claims."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).with_name("project.py")
spec = importlib.util.spec_from_file_location("nw28_sample", SRC)
project = importlib.util.module_from_spec(spec)
spec.loader.exec_module(project)
import nw03_compiler as compiler
import nw08_editor as editor
import nw20_composition as composition


class Gargantua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name) / "project"
        cls.graph = project.prepare(cls.folder)
        cls.film = project.read_film(cls.graph)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_motion_score_and_camera(self):
        report=project.inspect(self.graph)
        self.assertAlmostEqual(report["angular_travel_degrees"],160)
        self.assertAlmostEqual(report["silhouette_fraction"],.28,5)
        self.assertEqual(self.film.score[:4],b"NWAS")
        self.assertEqual((self.film.score_end,self.film.end),(21702113,21702113))

    def test_one_graph_and_complete_peer_inventory(self):
        deps=[]
        composition.read(compiler.load_graph(self.graph),observe_source=deps.append)
        names={d.name for d in deps}
        self.assertEqual(names|{self.graph.name},{x.name for x in self.folder.iterdir()})
        self.assertEqual(names,set(project.VISUAL)|{project.SCORE}|
                         {f"sopho-b-control-{i:02}.json" for i in range(19)})
        self.assertEqual([x.suffix for x in self.folder.iterdir()].count(".nwgraph"),1)

    def test_studio_lane_edit_undo_save_reopen(self):
        path=self.folder/"studio-roundtrip.nwgraph"
        try:
            session=editor.GraphEditorSession.open(self.graph)
            self.assertEqual(session.timeline_duration(),project.END)
            self.assertTrue(session.set_parameter("horizon","label","Lens passage").valid)
            session.save(path)
            reopened=editor.GraphEditorSession.open(path)
            edited=composition.read(reopened.document)
            self.assertEqual(edited.clips[0].label,"Lens passage")
            self.assertEqual(edited.score,self.film.score)
            self.assertTrue(session.undo().valid)
            session.save(path)
            self.assertEqual(composition.read(editor.GraphEditorSession.open(path).document),self.film)
        finally:
            path.unlink(missing_ok=True)

    def test_peer_edit_changes_admitted_geometry_camera_and_light(self):
        # Actual authoritative peers, not an ignored edited <stem>.nwgraph.
        scene_path=self.folder/"horizon.scene.json"
        geometry_path=self.folder/"horizon.geometry.json"
        olds=[q.read_bytes() for q in (scene_path,geometry_path)]
        try:
            scene=json.loads(olds[0]); geometry=json.loads(olds[1])
            scene["lights"][1]["intensity"] += .25
            scene["cameras"][0]["shots"][0]["position_track"]["keys"][2]["value"][2] -= .1
            shape=geometry["root"]; stack=[shape]
            while stack:
                shape=stack.pop()
                if shape["id"]=="rim":
                    shape["parameters"]["major_radius"] += .015
                    break
                stack.extend(shape["children"])
            else:self.fail("no editable boundary geometry")
            for q,v in [(scene_path,scene),(geometry_path,geometry)]:q.write_text(json.dumps(v))
            edited=composition.read(editor.GraphEditorSession.open(self.graph).document)
            self.assertNotEqual(edited.clips[0].graph,self.film.clips[0].graph)
            self.assertNotEqual(edited.clips[0].sources['geometry'],self.film.clips[0].sources['geometry'])
            self.assertEqual(edited.score,self.film.score)
        finally:
            for q,old in zip((scene_path,geometry_path),olds):q.write_bytes(old)

    def test_prepare_does_not_replace_an_edit(self):
        target=self.folder/"horizon.production.json"
        original=target.read_bytes()
        try:
            target.write_bytes(b'{"changed":true}')
            with self.assertRaisesRegex(ValueError,"refusing to overwrite"):
                project.prepare(self.folder)
            self.assertEqual(target.read_bytes(),b'{"changed":true}')
        finally:target.write_bytes(original)


if __name__=="__main__":
    unittest.main()
