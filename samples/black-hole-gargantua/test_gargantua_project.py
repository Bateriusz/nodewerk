"""Portable acceptance tests for the ordinary editable film and exact score."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).with_name("project.py")
spec = importlib.util.spec_from_file_location("nw28_sample", SRC)
project = importlib.util.module_from_spec(spec)
spec.loader.exec_module(project)
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film
import nw20_composition as composition


class Gargantua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name) / "project"
        cls.graph = project.prepare(cls.folder)
        cls.film = project.read_film(cls.graph)
        cls.report = project.inspect(cls.graph)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_exact_score_and_fifteen_contiguous_shots(self):
        r=self.report
        self.assertEqual((r["clips"],len(r["shots"]),r["output"]),(3,15,[1920,1080]))
        self.assertEqual((r["sample_rate"],r["final_exclusive_tick"],r["silent_tail_frames"]),(48000,21702113,0))
        self.assertEqual(r["score_sha256"],project.HASH)
        self.assertEqual(self.film.score[:4],b"NWAS")
        self.assertEqual((self.film.score_end,self.film.end),(21702113,21702113))
        self.assertEqual([s["start"] for s in r["shots"]],[q[0] for q in project.STORY])
        self.assertGreaterEqual(len({s["fov_degrees"] for s in r["shots"]}),10)

    def test_one_parent_and_complete_peer_inventory(self):
        deps=[]
        composition.read(compiler.load_graph(self.graph),observe_source=deps.append)
        names={d.name for d in deps}
        self.assertEqual(names|{self.graph.name},{x.name for x in self.folder.iterdir()})
        self.assertEqual(names,set(project.VISUAL)|{project.SCORE}|
                         {f"sopho-b-control-{i:02}.json" for i in range(19)})
        graphs=[x for x in self.folder.iterdir() if x.suffix==".nwgraph"]
        self.assertEqual({q.name for q in graphs},{project.NAME,*project.VISUAL})
        self.assertEqual([q.name for q in graphs if composition.is_composition(compiler.load_graph(q))],[project.NAME])

    def test_actual_optics_volume_ship_and_fractal(self):
        r=self.report
        self.assertEqual([p["media_count"] for p in r["structural_profiles"]],[2,0,2])
        fit=r["canonical_camera"]
        self.assertAlmostEqual(fit["silhouette_fraction"],.28,3)
        self.assertAlmostEqual(fit["inclination_degrees"],6.5,5)
        self.assertEqual(fit["disk_normal"],(0.,1.,0.))
        inner,outer=r["benchmark_orbits"]
        self.assertAlmostEqual(inner["mean_degrees_per_second"],32.,5)
        self.assertAlmostEqual(outer["mean_degrees_per_second"],27.,5)
        self.assertTrue(all(125.<q["travel_degrees"]<200. for q in (inner,outer)))
        ship=r["expedition"]
        self.assertGreater(ship["end_speed_m_s"],2*ship["start_speed_m_s"])
        self.assertLess(ship["final_radius_m"],ship["initial_radius_m"])
        self.assertGreater(ship["screen_path"][-1]["depth_m"],ship["screen_path"][0]["depth_m"]*1.35)
        self.assertLess(ship["screen_path"][0]["x_ndc"],0.)
        self.assertGreater(ship["screen_path"][-1]["x_ndc"],0.)
        dive=r["fracture"]
        self.assertEqual(dive["iterations"],3)
        self.assertGreater(dive["signed_distance_witnesses"]["nested_void"],0)
        self.assertLess(dive["signed_distance_witnesses"]["retained_oxide"],0)
        self.assertLess(dive["exit_position"][2],-3.)

    def test_benchmark_rejects_a_bright_but_stationary_stream(self):
        child, root = project.child_for(self.film.clips[0])
        raw = json.loads(root.params["scene"][0])
        stream = next(o for o in raw["objects"] if o["id"]=="calibration-inner-stream")
        del stream["tracks"]
        root.params["scene"] = [json.dumps(raw)]
        (_,recipes,_,scene,_,_),_,_=nw13_film.admit_film(child,root)
        with self.assertRaisesRegex(ValueError,"stopped or exceed"):
            project.probe_benchmark_orbit(scene,recipes,(0.,1.,0.))

    def test_real_participating_medium_changes_picture_not_opaque_depth(self):
        def sample(with_media):
            child, root = project.child_for(self.film.clips[0])
            prod = json.loads(root.params["production"][0])
            prod["rendering"].update(width=64, height=36)
            if not with_media:
                del prod["media"]
            root.params["production"] = [json.dumps(prod)]
            child.settings.update(nw05_output_width="64", nw05_output_height="36")
            return nw13_film.FrameOracle(child, root).sample(project.BENCH+2000)

        composite, composite_depth, _ = sample(True)
        solid_only, solid_depth, _ = sample(False)
        self.assertEqual(composite_depth, solid_depth)
        self.assertGreater(max(abs(a-b) for a,b in zip(composite, solid_only, strict=True)), .10)

    def test_studio_lane_edit_undo_save_reopen(self):
        path=self.folder/"studio-roundtrip.nwgraph"
        try:
            session=editor.GraphEditorSession.open(self.graph)
            self.assertEqual(session.timeline_duration(),project.END)
            self.assertTrue(session.set_parameter("across-the-current","label","Lens passage").valid)
            session.save(path)
            reopened=editor.GraphEditorSession.open(path)
            edited=composition.read(reopened.document)
            self.assertEqual(edited.clips[0].label,"Lens passage")
            self.assertEqual(edited.score,self.film.score)
            self.assertTrue(session.undo().valid)
            session.save(path)
            self.assertEqual(composition.read(editor.GraphEditorSession.open(path).document),self.film)
        finally:path.unlink(missing_ok=True)

    def test_child_studio_edit_changes_admitted_geometry_camera_light_and_media(self):
        path=self.folder/"horizon.nwgraph"
        original=path.read_bytes()
        try:
            session=editor.GraphEditorSession.open(path)
            self.assertTrue(session.set_parameter("aster-main-ring","major_radius","0.81").valid)
            raw=json.loads(session.document.nodes["film"].params["scene"][0])
            raw["lights"][0]["intensity"]+=.25
            raw["cameras"][0]["shots"][0]["position_track"]["keys"][2]["value"][2]-=.1
            self.assertTrue(session.set_parameter("film","scene",[json.dumps(raw)]).valid)
            prod=json.loads(session.document.nodes["film"].params["production"][0])
            prod["media"]["volumes"][0]["density"]*=.925
            self.assertTrue(session.set_parameter("film","production",[json.dumps(prod)]).valid)
            session.save(path)
            edited=composition.read(editor.GraphEditorSession.open(self.graph).document)
            self.assertNotEqual(edited.clips[0].sources["graph"],self.film.clips[0].sources["graph"])
            self.assertEqual(edited.clips[1:],self.film.clips[1:])
            child,root=project.child_for(edited.clips[0])
            (_, recipes, _, scene, settings, _),_,_=nw13_film.admit_film(child,root)
            self.assertAlmostEqual(recipes["aster-main-ring"]["parameters"]["major_radius"],.81)
            self.assertEqual(settings["media"],prod["media"])
            self.assertAlmostEqual(scene.film_media.volumes[0].density,prod["media"]["volumes"][0]["density"],6)
            self.assertEqual(json.loads(root.params["scene"][0]),raw)
            self.assertEqual(edited.score,self.film.score)
        finally:path.write_bytes(original)

    def test_reject_actual_linked_shadow_moved_or_shrunk(self):
        path=self.folder/"horizon.nwgraph"
        original=path.read_bytes()
        try:
            session=editor.GraphEditorSession.open(path)
            self.assertTrue(session.set_parameter("shadow-sphere","radius","0.65").valid)
            session.save(path)
            with self.assertRaisesRegex(ValueError,"wrong canonical shadow scale"):
                project.inspect(self.graph)
        finally:path.write_bytes(original)

    def test_boundary_cut_is_physical_and_half_open(self):
        path=self.folder/"horizon.nwgraph"
        original=path.read_bytes()
        def checked(t):
            session=editor.GraphEditorSession.open(path)
            raw=json.loads(session.document.nodes["film"].params["scene"][0])
            shots=raw["cameras"][0]["shots"]
            shot=shots[3]
            shots[3:4]=[dict(shot,end_tick=t),
                        dict(shot,id="post-calibration",start_tick=t,
                             projection=dict(shot["projection"],fov_degrees=28.))]
            raw["cuts"].append(t)
            self.assertTrue(session.set_parameter("film","scene",[json.dumps(raw)]).valid)
            session.save(path)
            edited=composition.read(editor.GraphEditorSession.open(self.graph).document)
            child,root=project.child_for(edited.clips[0])
            (_,_,_,scene,_,_),dispatch,_=nw13_film.admit_film(child,root)
            return project.canonical_camera(scene,dispatch.extent)
        try:
            end=project.BENCH+5*project.RATE
            self.assertEqual(checked(end).fov_degrees,36.)
            path.write_bytes(original)
            with self.assertRaisesRegex(ValueError,"canonical camera needs one unbroken shot"):
                checked(end-1)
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
