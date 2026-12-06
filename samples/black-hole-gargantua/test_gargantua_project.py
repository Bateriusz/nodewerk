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
        self.assertAlmostEqual(report["inclination_degrees"],6.5,5)
        self.assertEqual(report["shadow_radius"],1.)
        self.assertEqual(report["shadow_center"],(0.,0.,0.))
        self.assertEqual(report["disk_normal"],(0.,1.,0.))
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

    def check_saved_optical_edit(self, *, radius=None, edit=None, rejection=None):
        path=self.folder/"horizon.nwgraph"
        original=path.read_bytes()
        try:
            session=editor.GraphEditorSession.open(path)
            if radius is not None:
                self.assertTrue(session.set_parameter("shadow-sphere","radius",str(radius)).valid)
            if edit is not None:
                raw=json.loads(session.document.nodes["film"].params["scene"][0])
                edit(raw)
                self.assertTrue(session.set_parameter("film","scene",[json.dumps(raw)]).valid)
            session.save(path)
            self.assertNotEqual(path.read_bytes(),original)
            reopened=editor.GraphEditorSession.open(self.graph)
            self.assertEqual(composition.read(reopened.document).score,self.film.score)
            if rejection is not None:
                with self.assertRaisesRegex(ValueError,rejection):project.inspect(self.graph)
            else:
                return project.inspect(self.graph)
        finally:path.write_bytes(original)

    def test_canonical_optics_measure_admitted_shadow_radius_and_world_transform(self):
        def shadow(scene):
            return next(o for o in scene["objects"] if o["id"]=="shadow")
        cases = (
            ({"radius":.65},"wrong canonical shadow scale"),
            ({"edit":lambda s:shadow(s)["transform"].update(scale=[.65]*3)},"wrong canonical shadow scale"),
            ({"edit":lambda s:shadow(s)["transform"].update(scale=[1.,.65,1.])},"uniform scale"),
            ({"edit":lambda s:shadow(s)["transform"].update(position=[.2,0.,0.])},"not centered"),
            ({"edit":lambda s:shadow(s).update(geometry="rim")},"unsupported canonical primitive"),
        )
        for params, rejection in cases:
            with self.subTest(rejection=rejection):
                self.check_saved_optical_edit(**params,rejection=rejection)
        # Reparameterizing the same supported sphere preserves the true
        # world radius. A validator pinned to the original knobs cannot pass.
        report=self.check_saved_optical_edit(radius=.5,
                    edit=lambda s:shadow(s)["transform"].update(scale=[2.]*3))
        self.assertAlmostEqual(report["silhouette_fraction"],.28,5)
        self.assertEqual(report["shadow_radius"],1.)

    def test_canonical_optics_follow_actual_disk_plane_not_world_up(self):
        def tilt(scene, degrees, only_first=False):
            for o in scene["objects"]:
                if o["id"].startswith("disk-bed-"):
                    o["transform"]["rotation"][0]+=degrees
                    if only_first:break
        self.check_saved_optical_edit(edit=lambda s:tilt(s,3.),rejection="wrong canonical disk inclination")
        self.check_saved_optical_edit(edit=lambda s:tilt(s,1.,True),rejection="not coplanar")

    def test_canonical_camera_detects_subframe_motion_and_changed_optics(self):
        def shot(scene):
            return scene["cameras"][0]["shots"][0]
        def subframe(scene):
            # Neither changed key lands on a 24-fps comparison boundary.
            position=shot(scene)["position_track"]["keys"]
            bump=dict(position[2],tick=project.BENCH+200,value=[.15,1.2494377,10.9661737])
            restore=dict(position[2],tick=project.BENCH+400)
            position[3:3]=[bump,restore]
        for edit, rejection in (
            (subframe,"canonical camera pose or optics changed"),
            (lambda s:shot(s).update(up=[.16,1.,0.]),"camera roll"),
            (lambda s:shot(s)["projection"].update(aspect=1.6),"camera aspect"),
            (lambda s:shot(s)["projection"].update(fov_degrees=28.),"wrong canonical shadow scale"),
            (lambda s:shot(s)["projection"].update(near=10.2),"shadow is clipped"),
        ):
            with self.subTest(rejection=rejection):
                self.check_saved_optical_edit(edit=edit,rejection=rejection)

    def test_canonical_camera_accepts_exact_exclusive_cut_but_rejects_last_tick_change(self):
        end=project.BENCH+5*project.RATE
        def split(scene,tick,*,lens_change=False,blend=0):
            shots=scene["cameras"][0]["shots"]
            shot,=shots
            projection=shot["projection"]
            if lens_change:
                projection=dict(projection,fov_degrees=28.)
            shots[:]=[dict(shot,end_tick=tick,id="before-cut"),
                      dict(shot,start_tick=tick,id="after-cut",projection=projection,
                           transition="smoothstep" if blend else "cut",transition_ticks=blend)]
            scene["cuts"].append(tick)

        # Each edited boundary touches the interval independently, but does
        # not change any camera pose or projection inside the comparison.
        for tick, lens_change in ((project.BENCH,False),(end,True)):
            with self.subTest(valid_boundary=tick):
                valid=self.check_saved_optical_edit(edit=lambda s:split(s,tick,lens_change=lens_change))
                self.assertAlmostEqual(valid["silhouette_fraction"],.28,5)
                self.assertEqual(valid["camera_fov_degrees"],36.)
        self.check_saved_optical_edit(edit=lambda s:split(s,end-1,lens_change=True),
                                     rejection="canonical camera needs one unbroken shot")
        self.check_saved_optical_edit(edit=lambda s:split(s,project.BENCH-100,blend=200),
                                     rejection="canonical camera must not be in a blended transition")

        def move_before_boundary(scene):
            track=scene["cameras"][0]["shots"][0]["position_track"]["keys"]
            # The last included integer tick is between encoded frames. It
            # must still be checked when a track ramps into the boundary.
            track[3:3]=[dict(track[2],tick=end-2)]
            track[4]["interpolation"]="linear"
            track[4]["value"]=[.15,1.2494377,10.9661737]
        self.check_saved_optical_edit(edit=move_before_boundary,
                                     rejection="canonical camera pose or optics changed")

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
