"""Portable sample acceptance checks; no fake binary, test-only score or GUI claims."""
import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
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
        graphs=[x for x in self.folder.iterdir() if x.suffix == ".nwgraph"]
        self.assertEqual({q.name for q in graphs},{project.NAME,"horizon.nwgraph"})
        self.assertEqual([q.name for q in graphs if composition.is_composition(compiler.load_graph(q))],[project.NAME])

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

    def test_child_studio_edit_changes_real_geometry_camera_and_light(self):
        path=self.folder/"horizon.nwgraph"
        original=path.read_bytes()
        try:
            session=editor.GraphEditorSession.open(path)
            self.assertTrue(session.set_parameter("rim","major_radius","1.095").valid)
            raw=json.loads(session.document.nodes["film"].params["scene"][0])
            # Exercise each requested artist control through the editable
            # scene parameter, not by regenerating a disconnected project.
            materials={m["id"]:m for m in raw["materials"]}
            objects={o["id"]:o for o in raw["objects"]}
            materials["corona"]["emission"][1] *= .8
            objects["primary-00"]["transform"]["rotation"][0] += 2.
            objects["inner-phase-1"]["tracks"][0]["keys"][3]["value"][1] += 3.
            raw["lights"][1]["intensity"] += .25
            raw["cameras"][0]["shots"][0]["position_track"]["keys"][2]["value"][2] -= .1
            self.assertTrue(session.set_parameter("film","scene",[json.dumps(raw,sort_keys=True,separators=(",",":"))]).valid)
            session.save(path)
            doc=editor.GraphEditorSession.open(path).document
            self.assertEqual(float(doc.nodes["rim"].params["major_radius"][0]),1.095)
            edited=composition.read(editor.GraphEditorSession.open(self.graph).document)
            self.assertNotEqual(edited.clips[0].graph,self.film.clips[0].graph)
            self.assertNotEqual(edited.clips[0].sources["graph"],self.film.clips[0].sources["graph"])
            compiled,_=compiler.parse_graph_text(edited.clips[0].graph,source_name="horizon.nwgraph")
            self.assertEqual(float(compiled.nodes["rim"].params["major_radius"][0]),1.095)
            self.assertEqual(json.loads(compiled.nodes["film"].params["scene"][0]),raw)
            self.assertEqual(edited.score,self.film.score)
        finally:path.write_bytes(original)

    def test_extracted_sample_uses_its_own_score_not_sdk_projects(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            other=root/"other-sdk"/"productions"/"nw25"
            other.mkdir(parents=True)
            (other/project.SCORE).write_text("{}")
            with patch.object(project,"REPO",root/"other-sdk"), patch.object(project,"HERE",self.folder):
                graph=project.prepare(root/"restaged")
            self.assertEqual(project.read_film(graph).score,self.film.score)

    def test_prepare_does_not_replace_an_edit(self):
        target=self.folder/"horizon.nwgraph"
        original=target.read_bytes()
        try:
            target.write_bytes(b'{"changed":true}')
            with self.assertRaisesRegex(ValueError,"refusing to overwrite"):
                project.prepare(self.folder)
            self.assertEqual(target.read_bytes(),b'{"changed":true}')
        finally:target.write_bytes(original)


if __name__=="__main__":
    unittest.main()
