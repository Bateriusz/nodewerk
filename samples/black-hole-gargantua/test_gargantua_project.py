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

    def test_actual_luminous_disk_and_rigid_orbital_wheel(self):
        r=self.report
        self.assertEqual([p["media_count"] for p in r["structural_profiles"]],[2,2,2])
        self.assertTrue(all(p["apparent_bands"]=={"far":7,"lower":5} for p in r["structural_profiles"]))
        self.assertTrue(all(p["module_count"]==12 and p["controlled_radius_max"]<5.79
                            and p["sampled_path_travel"]>2. for p in r["endurance"]))
        observations=[q for fleet in r["endurance"] for q in fleet["midpoint_observations"]]
        self.assertGreaterEqual(len(observations),8)
        self.assertGreater(max(q["eye_depth"] for q in observations)-min(q["eye_depth"] for q in observations),8.)

    def test_open_docking_truss_and_off_axis_image_follow(self):
        for ship in self.report["endurance"]:
            self.assertEqual(len(ship["docking_openings"]),3)
            self.assertTrue(all(v["minimum_clearance"] > 0 and v["retained_wall_field"] < 0
                                for v in ship["docking_openings"].values()))
        axes=self.report["apparent_image_axis"]
        self.assertEqual(len(axes),15)
        self.assertTrue(all(q["sample_count"]==21 and q["max_angle_from_eye_ray"] < .25 for q in axes))

    def test_docking_guard_rejects_a_filled_connector(self):
        child,root=project.child_for(self.film.clips[0])
        raw=json.loads(root.params["scene"][0])
        obj=next(o for o in raw["objects"] if o["id"]=="pressure-connector-01")
        obj["geometry"]="connector-outer-frame"
        root.params["scene"]=[json.dumps(raw)]
        (_,recipes,_,scene,_,_),_,_=nw13_film.admit_film(child,root)
        with self.assertRaisesRegex(ValueError,"attached constructive"):
            project.probe_docking(scene,recipes)

    def test_orbit_guard_rejects_stationary_vehicle(self):
        child, root=project.child_for(self.film.clips[0])
        raw=json.loads(root.params["scene"][0])
        ship=next(o for o in raw["objects"] if o["id"]=="endurance-orbit")
        ship["transform"]["position"]=ship["tracks"][0]["keys"][0]["value"]
        del ship["tracks"][0]
        root.params["scene"]=[json.dumps(raw)]
        (_,recipes,_,scene,_,_),_,_=nw13_film.admit_film(child,root)
        with self.assertRaisesRegex(ValueError,"orbit is stationary"):
            project.probe_ship(scene,recipes,0)

    def test_orbit_guard_rejects_deformed_pressure_wheel(self):
        child, root=project.child_for(self.film.clips[0])
        raw=json.loads(root.params["scene"][0])
        next(o for o in raw["objects"] if o["id"]=="module-02")["transform"]["position"][0]+=.15
        root.params["scene"]=[json.dumps(raw)]
        (_,recipes,_,scene,_,_),_,_=nw13_film.admit_film(child,root)
        with self.assertRaisesRegex(ValueError,"rigid twelve-fold"):
            project.probe_ship(scene,recipes,0)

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
            self.assertTrue(session.set_parameter("axial-docking-band","major_radius","0.158").valid)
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
            self.assertAlmostEqual(recipes["axial-docking-band"]["parameters"]["major_radius"],.158)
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
            self.assertTrue(session.set_parameter("shadow-silhouette","radius","0.65").valid)
            session.save(path)
            with self.assertRaisesRegex(ValueError,"shadow silhouette scale changed"):
                project.inspect(self.graph)
        finally:path.write_bytes(original)

    def test_boundary_cut_is_physical_and_half_open(self):
        from nw13_scene import camera_state
        child,root=project.child_for(self.film.clips[0])
        (_,_,_,scene,_,_),_,_=nw13_film.admit_film(child,root)
        before,after = camera_state(scene,project.BENCH-1),camera_state(scene,project.BENCH)
        self.assertEqual((before.fov_degrees,after.fov_degrees),(40.,37.))
        self.assertGreater(abs(before.position[0]-after.position[0]),3.)
        self.assertGreater(abs(before.position[1]-after.position[1]),2.)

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
