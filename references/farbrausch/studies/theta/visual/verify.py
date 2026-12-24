"""Focused, off-catalog checks for the editable Theta visual study."""
from pathlib import Path
import hashlib
import json
import math
import shlex
import struct
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import prepare
import subtract_keys
import gen5_motion
import matte_peers

ROOT = prepare.SAMPLES.parent
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw13_audio as audio
import nw13_film as film


def field(graph, name):
    lines = graph.read_text(encoding="utf-8").splitlines()
    offset, = (i for i, line in enumerate(lines) if line.startswith(f"  param {name} "))
    return lines[:offset] + lines[offset + 1:], json.loads(shlex.split(lines[offset])[2])


def scene(graph):
    return field(graph, "scene")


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
        cls.pre_gen7_lights = prepare.prepare(Path(temp.name) / "pre-gen7-lights", source_gen7_lights=False)
        cls.pre_gen8_arc = prepare.prepare(Path(temp.name) / "pre-gen8-arc", source_gen8_arc=False)
        cls.pre_gen8_plates = prepare.prepare(Path(temp.name) / "pre-gen8-plates", source_gen8_plates=False)
        cls.pre_gen8_light = prepare.prepare(Path(temp.name) / "pre-gen8-light", source_gen8_light=False)
        cls.pre_gen8 = prepare.prepare(Path(temp.name) / "pre-gen8", source_gen8=False)
        cls.pre_gen7 = prepare.prepare(Path(temp.name) / "pre-gen7", source_gen7_pose=False)
        cls.point_only = prepare.prepare(Path(temp.name) / "gen6-point-only", source_gen6_cylinder=False)
        cls.camera_only = prepare.prepare(Path(temp.name) / "gen6-camera-only", source_gen6_points=False)
        cls.historical = prepare.prepare(Path(temp.name) / "pre-gen6", source_gen6_pose=False)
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
        for name in set(expected["children"] + expected["titles"]) - {"generation9.nwgraph"} - matte_peers.PINS.keys():
            if name in subtract_keys.CUES:
                oldlines, original = field(prepare.THETA / name, "screen_layers")
                newlines, edited = field(self.master.parent / name, "screen_layers")
                self.assertEqual(oldlines, newlines)
                self.check_only_subtract_changed(edited, original)
            else:
                self.assertEqual((self.master.parent / name).read_bytes(), (prepare.THETA / name).read_bytes())
        self.assertEqual(self.master.read_text(encoding="utf-8")
                         .replace("visual_clock.song.json", "theta_marker_clock.song.json")
                         .replace(prepare.SILENCE_SHA, prepare.MARKER_SHA),
                         (prepare.THETA / "theta.nwgraph").read_text(encoding="utf-8"))

    def check_only_subtract_changed(self, edited, original):
        def target(binding):
            layer, = (r for r in binding["layers"] if r["blend"] == "subtract"
                      and r["rect_q16"] == [0, 0, 65536, 65536])
            return layer
        # Exact byte timing is checked against the pinned source separately.
        self.assertNotEqual(target(edited)["offset_track"], target(original)["offset_track"])
        target(edited)["offset_track"] = target(original)["offset_track"]
        self.assertEqual(edited, original)

    def test_six_connected_peer_bands_and_unchanged_sources(self):
        # Actual staged graphs, not an expectation that all original scenes use Common.
        t_for={"red_wells":333913,"interlock":166956,"orbital_transit":500869,
               "long_runway":166956,"highway_lattice":667826,"generation5":333913}
        self.assertEqual({name+".nwgraph" for name in t_for},matte_peers.PINS.keys())
        gen9=field(self.study,"production")[1]["screen_layers"]["layers"][-4:]
        self.assertEqual(matte_peers.root_bands(),gen9)
        for stem,tick in t_for.items():
            name=stem+".nwgraph"; source=prepare.THETA/name; staged=self.historical.parent/name if stem in ("orbital_transit","long_runway","highway_lattice") else self.master.parent/name
            with self.subTest(peer=name):
                lines,prior=field(source,"production"); newlines,changed=field(staged,"production")
                # Every graph line except the two precisely checked JSON parameters is identical.
                sans_scene = lambda rows: [line for line in rows if not line.startswith("  param scene ")]
                self.assertEqual(sans_scene(lines), sans_scene(newlines))
                self.assertEqual(changed["screen_layers"]["layers"][-4:],gen9)
                self.assertEqual(changed["screen_layers"]["version"],2)
                del changed["screen_layers"]["layers"][-4:]
                changed["screen_layers"]["version"]=prior["screen_layers"]["version"]
                if name in subtract_keys.CUES:
                    self.check_only_subtract_changed(changed["screen_layers"], prior["screen_layers"])
                self.assertEqual(changed,prior)  # all settings except the checked subtract track
                # Isolate the matte from the separately tested focal length: keep the
                # exact old camera on both arms when asserting the center is unchanged.
                keep_lens = self.master.parent.parent / ("framed-old-lens-" + name)
                contents = staged.read_text(encoding="utf-8").splitlines()
                si, = (i for i, line in enumerate(contents) if line.startswith("  param scene "))
                contents[si], = (line for line in lines if line.startswith("  param scene "))
                keep_lens.write_text("\n".join(contents)+"\n", encoding="utf-8")
                before,after=oracle(source),oracle(keep_lens)
                for y in (8,120,540,1000,1060):
                    crop=(960,y,961,y+1)
                    a=before.render_crop(tick,crop); b=after.render_crop(tick,crop)
                    if y==540:
                        self.assertEqual(a,b)
                    else:
                        self.assertGreater(max(a[:3]),.001)
                        self.assertEqual(tuple(b),(0.,0.,0.,1.))
                with self.assertRaisesRegex(ValueError,"source changed"):
                    matte_peers.apply(name,staged.read_text(encoding="utf-8"))
        # The two stock whole-film title layers end before all six affected cuts.
        import nw20_composition
        composition = nw20_composition.read(compiler.load_graph(self.master))
        last_title = max(title.end for title in composition.titles)
        self.assertEqual(sorted(title.end for title in composition.titles), [417392, 1085218])
        self.assertEqual(matte_peers.PINS.keys(), matte_peers.EVENTS.keys())
        for name, (_, _, start, end) in matte_peers.EVENTS.items():
            clip, = (c for c in composition.clips if c.node == name.removesuffix(".nwgraph"))
            sample = lambda beat: (beat * 480000 + 22) // 23
            self.assertEqual((clip.start, clip.end, clip.local_start), (sample(start), sample(end), 0))
            self.assertLess(last_title, clip.start)

    def test_gen5_lattice_moves_on_source_clock_only(self):
        from nw13_scene import object_world_position

        stock = prepare.THETA / "generation5.nwgraph"
        new = self.master.parent / stock.name
        _, original = field(stock, "scene")
        _, staged = field(new, "scene")
        # Remove the independent lenses; the motion may only add a single track.
        staged["cameras"] = original["cameras"]
        track, = staged["objects"][0].pop("tracks")
        self.assertEqual(staged, original)
        self.assertEqual(track["channel"], "transform.position")
        ticks = [row["tick"] for row in track["keys"]]
        self.assertEqual((ticks[0], ticks[-1]), (0, 667826))
        self.assertEqual(ticks, sorted(set(ticks)))
        self.assertTrue(all(k["interpolation"] == "linear" and
                            k["value"][0] == k["value"][2] == .5 for k in track["keys"]))

        control = self.master.parent.parent / "gen5-without-motion.nwgraph"
        lines = new.read_text(encoding="utf-8").splitlines()
        index, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
        isolated = json.loads(shlex.split(lines[index])[2])
        del isolated["objects"][0]["tracks"]
        lines[index] = "  param scene " + json.dumps(json.dumps(isolated, sort_keys=True, separators=(",", ":")))
        control.write_text("\n".join(lines)+"\n", encoding="utf-8")
        before, after = oracle(control), oracle(new)
        actor = after.scene.objects["field"].tracks["transform.position"]

        # A literal piecewise reference on the original 16:16 beat register;
        # no calls back into the author's knot selection or spline evaluator.
        reference = [(0.,0.),(.046875,.1909814029932022),(.05859375,-.0023578107357025146),
                     (.10546875,.08278753608465195),(.1953125,0.),(.998046875,0.)]
        flt = struct.Struct("<f")
        def f32(x):
            return flt.unpack(flt.pack(x))[0]
        def y_at(x):
            for (p,a), (q,b) in zip(reference, reference[1:]):
                if p <= x < q:
                    return f32(a + f32(f32((x-p)/(q-p)) * f32(b-a)))
            return 0.

        worst = 0.
        for tick in range(667827):
            beat = f32(((6010435 + tick)*5888//1875) / 65536)
            a = y_at((beat/2) % 1)
            b = y_at(f32(beat/2+.5) % 1)
            expected = .5 - f32(a+f32(b*f32(.3)))/4
            worst = max(worst, abs(expected-actor.value_at(tick)[1]))
        self.assertLessEqual(worst, gen5_motion.Y_TOLERANCE)
        active = ((85435, 495, 558, .04, .06), (106304, 1377, 820, .30, .34))
        for tick, x, y, minimum, maximum in active:
            self.assertLess(object_world_position(after.scene,"field",tick)[1], .5)
            self.assertEqual(object_world_position(before.scene,"field",tick), (.5, .5, .5))
            crop = (x,y,x+1,y+1)
            delta = after.render_crop(tick,crop)[0] - before.render_crop(tick,crop)[0]
            self.assertTrue(minimum < delta < maximum, (tick, delta))
        self.assertEqual(object_world_position(after.scene,"field",93913), (.5,.5,.5))
        self.assertEqual(after.render_crop(93913,(960,540,961,541)),
                         before.render_crop(93913,(960,540,961,541)))

    def test_six_direct_lenses_preserve_shots_and_change_interior_projection(self):
        import nw13_scene
        # Independently recorded original ZoomX = ZoomY; stock shot counts and
        # fixed presentation coordinates where the lens-only control discriminates.
        cases = {
            "red_wells":       (.755, 1,   270000, 1190, 370, .30, .32),
            "interlock":       (.5,   320, 166956,  910, 720, -.03, -.02),
            "orbital_transit": (1.,   1,   500869,  910, 720, -.30, -.28),
            "long_runway":     (.32,  8,   166956, 1190, 370, .97, .99),
            "highway_lattice": (.44,  1,   667826,  910, 720, .04, .05),
            "generation5":     (1.,   1,   110000, 1240, 780, -.27, -.25),
        }
        self.assertEqual({name+".nwgraph" for name in cases}, matte_peers.VIEWPORTS.keys())
        for stem, (zoom, count, tick, x, y, lo, hi) in cases.items():
            name = stem + ".nwgraph"
            with self.subTest(peer=name):
                stock = prepare.THETA / name
                staged = (self.historical if stem in ("orbital_transit","long_runway","highway_lattice") else self.master).parent / name
                _, old = field(stock, "scene")
                _, updated = field(staged, "scene")
                oldshots = [s for c in old["cameras"] for s in c["shots"]]
                shots = [s for c in updated["cameras"] for s in c["shots"]]
                self.assertEqual(len(shots), count)
                for previous, candidate in zip(oldshots, shots, strict=True):
                    proj = candidate["projection"]
                    focal = 1 / math.tan(math.radians(proj["fov_degrees"])/2)
                    self.assertAlmostEqual(focal/proj["aspect"], zoom, places=7)
                    self.assertAlmostEqual(focal, zoom*2*960/1080, places=7)
                    proj["fov_degrees"] = previous["projection"]["fov_degrees"]
                if stem == "generation5":
                    # Test the lens without the later independent object motion.
                    del updated["objects"][0]["tracks"]
                self.assertEqual(updated, old)  # unchanged apart from the two isolated inputs
                lines = staged.read_text(encoding="utf-8").splitlines()
                si, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
                if stem == "generation5":
                    optics_only = self.master.parent.parent / "new-lens-without-object-motion.nwgraph"
                    lens_scene = json.loads(shlex.split(lines[si])[2])
                    del lens_scene["objects"][0]["tracks"]
                    lines[si] = "  param scene " + json.dumps(json.dumps(lens_scene, sort_keys=True, separators=(",", ":")))
                    optics_only.write_text("\n".join(lines)+"\n", encoding="utf-8")
                else:
                    optics_only = staged
                lines[si], = (l for l in stock.read_text(encoding="utf-8").splitlines()
                              if l.startswith("  param scene "))
                control = self.master.parent.parent / ("isolated-lens-" + name)
                control.write_text("\n".join(lines)+"\n", encoding="utf-8")
                before, after = oracle(control), oracle(optics_only)
                camera = nw13_scene.camera_state(after.scene, tick, action_tick=after.timing.at(tick)["action_tick"])
                # Full-frame angular scale, observed through the ordinary active shot.
                self.assertAlmostEqual(math.tan(math.radians(camera.fov_degrees)/2)*camera.aspect, 1/zoom, places=6)
                crop = (x, y, x+1, y+1)
                delta = after.render_crop(tick, crop)[0] - before.render_crop(tick, crop)[0]
                self.assertLess(lo, delta)
                self.assertLess(delta, hi)
                for arm in (before, after):
                    self.assertEqual(tuple(arm.render_crop(tick, (1200,120,1201,121))), (0.,0.,0.,1.))

    def test_gen6_direct_camera_changes_only_one_staged_pose(self):
        import hashlib
        import nw13_scene
        from gen6 import orbital_camera as gen6
        files = {path.name for path in self.master.parent.iterdir()}
        self.assertEqual(files, {path.name for path in self.historical.parent.iterdir()})
        name = "orbital_transit.nwgraph"
        self.assertEqual([f for f in files if (self.pre_gen7.parent/f).read_bytes() !=
                          (self.historical.parent/f).read_bytes()], [name])
        old, new = self.historical.parent/name,self.camera_only.parent/name
        self.assertEqual(hashlib.sha256(old.read_text().encode()).hexdigest(),
                         "0461957de63397813caab1f2d3e97107d601caaadfa8dd35edd02e5b3bfdeac1")
        rest0,s0=field(old,"scene");rest1,s1=field(new,"scene")
        self.assertEqual(rest1,rest0)
        shot0=s0["cameras"][0]["shots"][0];shot1=s1["cameras"][0]["shots"][0]
        record=json.loads(gen6.ASSET.read_text())
        self.assertEqual({k:shot1[k] for k in record},record)
        for k in record: shot1[k]=shot0[k]
        self.assertEqual(s0,s1)
        self.assertEqual(len(record["position_track"]["keys"]),128)
        self.assertEqual(len(record["target_track"]["keys"]),128)
        before,after=oracle(old),oracle(new)
        self.assertEqual(after.timing.at(265000)["action_tick"],265000)
        state=nw13_scene.camera_state(after.scene,0,action_tick=0)
        self.assertLess(math.dist(state.position,(-5.957078,1.8367075,1.353189)),1e-5)
        self.assertLess(math.dist(state.target,(-5.000447,1.8994971,1.0687316)),1e-5)
        for player,expected in ((before,.40740339),(after,.05007145)):
            self.assertAlmostEqual(player.render_crop(265000,(960,540,961,541))[0],expected,places=5)
            self.assertEqual(tuple(player.render_crop(265000,(800,90,801,91))),(0.,0.,0.,1.))

    def test_gen6_point_job_update_is_one_light_bank_only(self):
        name = "orbital_transit.nwgraph"
        old, new = self.camera_only.parent/name, self.point_only.parent/name
        self.assertEqual(hashlib.sha256(old.read_bytes()).hexdigest(),
                         "af29e94ccf77b7ccb7a8a782c824a09a0e89ac79ceaccbc646a9381692f703b0")
        self.assertEqual(hashlib.sha256(new.read_bytes()).hexdigest(),
                         "6d04b2ed9f825662a033a6354f8800feece3b06da2b545da99853e2b74b8db19")
        self.assertEqual({f.name for f in old.parent.iterdir()}, {f.name for f in new.parent.iterdir()})
        for f in old.parent.iterdir():
            if f.name != name:
                self.assertEqual(f.read_bytes(), (new.parent/f.name).read_bytes())
        rest0,s0=field(old,"scene");rest1,s1=field(new,"scene")
        self.assertEqual(rest1,rest0)
        lights0,lights1=s0.pop("lights"),s1.pop("lights")
        self.assertEqual(s0,s1)
        self.assertEqual([l["id"] for l in lights0], ["primary","steam","tracking"])
        self.assertEqual([l["id"] for l in lights1], ["orbital_point_"+str(i) for i in range(5)])
        self.assertTrue(all(len(l["position_track"]["keys"])==575 for l in lights1))
        actual=oracle(new)
        self.assertAlmostEqual(actual.render_crop(800000,(500,800,501,801))[0],.02937922,places=7)
        self.assertEqual(tuple(actual.render_crop(265000,(800,90,801,91))), (0.,0.,0.,1.))

    def test_gen6_closed_hull_changes_one_staged_peer(self):
        old, new = self.point_only.parent, self.pre_gen7.parent
        name="orbital_transit.nwgraph"
        self.assertEqual({f.name for f in old.iterdir()},{f.name for f in new.iterdir()})
        self.assertEqual([f.name for f in new.iterdir() if f.read_bytes()!=(old/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((new/name).read_bytes()).hexdigest(),
                         "0e4ab6b1047a068dcfb3db0e1a1280318fa9e9c153a18a5577eb61efdc59c272")
        _,s=field(new/name,"scene");_,prev=field(old/name,"scene")
        obj=s["objects"].pop();mat=s["materials"].pop()
        self.assertEqual(s,prev);self.assertEqual(obj["material"],mat["id"])
        self.assertEqual(len(obj["tracks"]),2);self.assertEqual(mat["specular"],0)
        _,production=field(new/name,"production");_,oldprod=field(old/name,"production")
        patch,=production.pop("finite_patches")["prototypes"]
        self.assertEqual(production,oldprod)
        self.assertEqual(patch["geometry"],obj["geometry"])
        self.assertEqual(([f["corners"] for f in patch["faces"]].count(4),
                          [f["corners"] for f in patch["faces"]].count(3)),(19,38))
        self.assertTrue(all(f["sides"]=="front" for f in patch["faces"]))
        renderer=oracle(new/name)
        result,depth,_=renderer.sample(880000,(991,559,992,560))
        self.assertEqual(result,[1.,1.,1.,1.]);self.assertAlmostEqual(depth[0],.72680198,places=6)
        result,depth,_=renderer.sample(880000,(902,449,903,450))
        self.assertAlmostEqual(result[0],.56856389,places=6);self.assertAlmostEqual(depth[0],2.57767022,places=6)

    def test_gen7_source_camera_changes_only_one_staged_pose(self):
        from gen7 import runway_camera
        a,b=self.pre_gen7.parent,self.pre_gen8.parent
        name="long_runway.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),runway_camera.PRIOR)
        self.assertEqual(hashlib.sha256((b/name).read_bytes()).hexdigest(),
                         "6b6fd85547d33404f158be200fd2003583ce8c0eed19c6ebaa5b9b20efe0f86f")
        lines0,old=field(a/name,"scene");lines1,new=field(b/name,"scene")
        self.assertEqual(lines0,lines1)
        oldcam,=old.pop("cameras");newcam,=new.pop("cameras");self.assertEqual(new,old)
        self.assertEqual(oldcam["id"],newcam["id"]);self.assertEqual(len(oldcam["shots"]),8)
        shot,=newcam["shots"]
        self.assertEqual((shot["start_tick"],shot["end_tick"]),(0,runway_camera.D))
        self.assertEqual(shot["projection"],oldcam["shots"][0]["projection"])
        self.assertEqual((len(shot["position_track"]["keys"]),len(shot["target_track"]["keys"])),(10,583))
        renderer=oracle(b/name);rgba,depth,_=renderer.sample(123456,(880,640,881,641))
        self.assertAlmostEqual(depth[0],2.126539,places=5)
        self.assertAlmostEqual(rgba[0],.129994,places=5)
        # Both legitimate checkouts imply exactly the same published master peer.
        table=runway_camera.SOURCE.read_bytes();table=table.replace(b"\r\n",b"\n")
        testfile=b.parent/"gen7-source-checkout.json"
        with patch.object(runway_camera,"SOURCE",testfile):
            for d in (table,table[:-1]+b"\r\n"):
                testfile.write_bytes(d);self.assertEqual(runway_camera.apply((a/name).read_text()),(b/name).read_text())
            testfile.write_bytes(table+b"\n")
            with self.assertRaisesRegex(ValueError,"control digest"):runway_camera.apply((a/name).read_text())

    def test_original_gen8_camera_and_terminal_marker(self):
        from gen8 import highway
        import hashlib
        a,b=self.pre_gen8.parent,self.pre_gen8_light.parent
        name="highway_lattice.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),highway.PRIOR)
        self.assertEqual(hashlib.sha256((b/name).read_bytes()).hexdigest(),
                         "5c8150bb51cb34bf33eafdce50606470ef508bc722cd149266ed5b5bad02cb95")
        _,old=field(a/name,"scene");_,new=field(b/name,"scene")
        oldcam,=old.pop("cameras");cam,=new.pop("cameras")
        shot,=cam["shots"]
        self.assertEqual((shot["start_tick"],shot["end_tick"]),(0,highway.D))
        self.assertEqual((len(shot["position_track"]["keys"]),len(shot["target_track"]["keys"])),(1446,3619))
        self.assertEqual(shot["projection"],oldcam["shots"][0]["projection"])
        self.assertEqual(new["objects"].pop()["id"],highway.NAME)
        self.assertEqual(new["materials"].pop()["id"],highway.NAME+"_white")
        self.assertEqual(new["bounds"]["maximum"][:2],old["bounds"]["maximum"][:2])
        self.assertGreater(new["bounds"]["maximum"][2],old["bounds"]["maximum"][2])
        new["bounds"]["maximum"][2]=old["bounds"]["maximum"][2]
        self.assertEqual(new,old)
        self.assertEqual(field(a/name,"production")[1],field(b/name,"production")[1])
        renderer=oracle(b/name);rgba,depth,_=renderer.sample(1230000,(1028,550,1029,551))
        self.assertEqual(rgba,[1.,1.,1.,1.]);self.assertAlmostEqual(depth[0],1.706931,places=5)
        rgba,_,_=renderer.sample(600000,(995,25,996,26));self.assertEqual(rgba,[0.,0.,0.,1.])

    def test_original_gen8_direct_viewport_light(self):
        from gen8 import highway_light
        a,b=self.pre_gen8_light.parent,self.pre_gen8_plates.parent
        name="highway_lattice.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),highway_light.PRIOR)
        self.assertEqual(hashlib.sha256((b/name).read_bytes()).hexdigest(),
                         "eb09ac45944681e1f9908e18351f63313a43044fde076aa25df44b4ebff991e7")
        _,old=field(a/name,"scene");_,new=field(b/name,"scene")
        self.assertEqual(len(old.pop("lights")),3)
        light,=new.pop("lights");self.assertEqual(new,old)
        shot,=new["cameras"][0]["shots"]
        self.assertEqual(light,dict(id="source_viewport_fallback",type="point",color=[120/255]*3,
                         intensity=1,range=2,position=shot["position"],position_track=shot["position_track"]))
        _,old=field(a/name,"production");_,new=field(b/name,"production")
        self.assertIs(old["rendering"].pop("shadows"),True)
        self.assertIs(new["rendering"].pop("shadows"),False);self.assertEqual(old,new)
        with self.assertRaisesRegex(ValueError,"unexpected lighting receiver"):
            highway_light.apply((a/name).read_text()+"\n")
        baseline,actual=oracle(a/name),oracle(b/name)
        for t,x,y,changed in ((333913,960,850,True),(333913,910,720,True),
                              (333913,600,500,False),(333913,995,25,False),
                              (1230000,1028,550,False)):
            old,depth,_=baseline.sample(t,(x,y,x+1,y+1))
            new,actual_depth,_=actual.sample(t,(x,y,x+1,y+1))
            self.assertEqual(depth,actual_depth)
            if changed:self.assertGreater(max(abs(i-j) for i,j in zip(old,new)),.001)
            else:self.assertEqual(old,new)

    def test_original_gen8_white_plates(self):
        from gen8 import white_plates
        a,b=self.pre_gen8_plates.parent,self.pre_gen8_arc.parent
        name="highway_lattice.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),white_plates.PRIOR)
        self.assertEqual(hashlib.sha256((b/name).read_bytes()).hexdigest(),
                         "932ad3c6b3bd7b838d176a9739a3f815e75f308448b0dc4c396a6b188efbac59")
        _,old=field(a/name,"scene");_,new=field(b/name,"scene")
        owners=new["objects"][-18:]; del new["objects"][-18:];self.assertEqual(new,old)
        # Independent literal derivation of the x reflection and nested translations.
        expected=[[-(13.625-k)/16,(11.375+9*k)/16,(-19.875+j*121.67900085449219)/16]
                  for j in range(6) for k in range(3)]
        self.assertEqual([o["transform"]["position"] for o in owners],expected)
        _,old=field(a/name,"production");_,new=field(b/name,"production")
        patch,=new.pop("finite_patches")["prototypes"];self.assertEqual(new,old)
        self.assertEqual(patch['geometry'],white_plates.NAME+'_enclosure')
        self.assertEqual({o['geometry'] for o in owners},{patch['geometry']})
        self.assertEqual(len(patch['faces']),6)
        half=[.5,.25,.030000004917383194/32]
        # Independent corner inventory: exactly the eight source cube corners,
        # no corner of the padded broadphase enclosure appears in a face.
        corners=set()
        for face in patch['faces']:
            self.assertEqual((face['corners'],face['corner2'],face['sides']),(4,[1,1],'front'))
            for i,j in ((0,0),(1,0),(1,1),(0,1)):
                corners.add(tuple(v+i*u+j*w for v,u,w in zip(face['origin'],face['u'],face['v'])))
        import itertools
        self.assertEqual(corners,set(itertools.product(*[(-h,h) for h in half])))
        # Source float32 accumulated Z translations can round individual
        # vertices. Bound the ideal authored plate's deviation explicitly.
        f32=lambda v:struct.unpack('<f',struct.pack('<f',v))[0]
        step=121.67900085449219; offset=0.; error=0.
        for j in range(6):
            for sign in (-1,1):
                local=sign*.030000004917383194/2
                authored=(-19.875+j*step+local)/16
                source=f32(f32(-19.875+local)+offset)/16
                error=max(error,abs(authored-source))
            offset=f32(offset+step)
        self.assertLess(error,2e-6)
        baseline,actual=oracle(a/name),oracle(b/name)
        def slab(t,x,y,pad=0):
            camera=actual.renderer.depth_camera(t)
            # Non-normalized forward+screen ray has unit forward projection;
            # its slab parameter directly gives camera-space depth.
            from nw13_render import _cross,_dot,_normalize
            forward=_normalize(camera.forward);right=_normalize(_cross(forward,camera.up));up=_normalize(_cross(right,forward))
            tangent=math.tan(math.radians(camera.fov_degrees/2))
            nx=(2*(x+.5)/1920-1)*tangent*camera.aspect;ny=(1-2*(y+.5)/1080)*tangent
            ray=[f+r*nx+u*ny for f,r,u in zip(forward,right,up)]
            times=[]
            for center in expected:
                bounds=[]
                for p,e,h,v in zip(center,camera.position,half,ray):
                    h+=pad
                    bounds.append(tuple(sorted(((p-h-e)/v,(p+h-e)/v))) if v else
                                  ((-math.inf,math.inf) if p-h<=e<=p+h else (math.inf,-math.inf)))
                lo=max(camera.near,*(r[0] for r in bounds));hi=min(camera.far,*(r[1] for r in bounds))
                if lo<=hi:times.append(lo)
            return min(times,default=math.inf)
        for t,x,y in ((50000,820,487),(50000,817,450),(50000,786,509),(100000,1040,452)):
            want=slab(t,x,y);old,od,_=baseline.sample(t,(x,y,x+1,y+1));new,nd,_=actual.sample(t,(x,y,x+1,y+1))
            self.assertLess(want,od[0]);self.assertAlmostEqual(nd[0],want,places=5)
            self.assertEqual(new,[1.,1.,1.,1.]);self.assertNotEqual(new,old)
        # A boundary ray intersects the padded box only: using it as actual
        # geometry would create a spurious foreground plate.
        self.assertTrue(math.isinf(slab(50000,780,460)))
        self.assertLess(slab(50000,780,460,.01),math.inf)
        for t,x,y in ((50000,780,460),(50000,820,505),(50000,995,25),(1230000,1028,550)):
            self.assertEqual(actual.sample(t,(x,y,x+1,y+1))[:2],baseline.sample(t,(x,y,x+1,y+1))[:2])
        with self.assertRaisesRegex(ValueError,"unexpected source-light Highway peer"):
            white_plates.apply((a/name).read_text()+"\n")

    def test_gen7_seven_source_lights_replace_only_proxy_lamps(self):
        from gen7 import runway_points
        a,b=self.pre_gen7_lights.parent,self.master.parent
        name="long_runway.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),runway_points.PRIOR)
        p0,old=field(a/name,"scene");p1,new=field(b/name,"scene")
        self.assertEqual(p0,p1)
        self.assertEqual([l['id'] for l in old.pop('lights')],['overhead','ground_line','forward'])
        lights=new.pop('lights');self.assertEqual(new,old)
        self.assertEqual(len(lights),7)
        self.assertEqual([l['range']*16 for l in lights],[6.25,57.625,4.125,4.375,4.375,4.375,4.375])
        self.assertEqual(lights[2]['color'],[71/255,0,0])
        base,after=oracle(a/name),oracle(b/name)
        for t,x,y,wanted in ((123456,880,640,.05756841),(220000,960,750,.02936),
                             (123456,960,540,None),(80000,100,10,None)):
            x0,z0,_=base.sample(t,(x,y,x+1,y+1));x1,z1,_=after.sample(t,(x,y,x+1,y+1))
            self.assertEqual(z0,z1)
            if wanted is None:self.assertEqual(x0,x1)
            else:
                self.assertAlmostEqual(x1[0],wanted,places=6)
                self.assertGreater(max(abs(i-j) for i,j in zip(x0,x1)),.025)
        with self.assertRaisesRegex(ValueError,'exact qualified receivers'):
            runway_points.apply((a/name).read_text()+'\n')

    def test_original_gen8_black_arc(self):
        from gen8 import black_arc
        a,b=self.pre_gen8_arc.parent,self.pre_gen7_lights.parent
        name="highway_lattice.nwgraph"
        self.assertEqual({f.name for f in a.iterdir()},{f.name for f in b.iterdir()})
        self.assertEqual([f.name for f in b.iterdir() if f.read_bytes()!=(a/f.name).read_bytes()],[name])
        self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),black_arc.PRIOR)
        self.assertEqual(hashlib.sha256((b/name).read_bytes()).hexdigest(),
                         "e055d6125d6a103be98f09550726d3a3db4eb465a445c6717e777efc176a38d6")
        _,old=field(a/name,"scene");_,new=field(b/name,"scene")
        owners=new["objects"][-6:]; del new["objects"][-6:];material=new["materials"].pop();self.assertEqual(new,old)
        self.assertEqual(material['base_color'],[0,0,0,1]);self.assertEqual(material['emission'],[0]*3)
        _,old=field(a/name,"production");_,new=field(b/name,"production")
        patch=new["finite_patches"]["prototypes"].pop();self.assertEqual(new,old)
        self.assertEqual({o['geometry'] for o in owners},{patch['geometry']})
        self.assertEqual({o['material'] for o in owners},{material['id']})
        self.assertEqual(len(patch['faces']),36)
        # Independent mathematical source geometry: five 4-point rings, four
        # extrusions and both caps, with the two SRTs simplified explicitly.
        points=[];inner=.22300000488758087
        for i in range(5):
            for j in range(4):
                phi=math.tau*(j+.5)/4;angle=math.pi*i/4;r=math.sin(phi)*inner-1
                x=r*math.cos(angle);y=inner*(1-math.cos(phi));z=-r*math.sin(angle)
                points.append((14*x/16,(192*z-2.875)/16,(32*y-17.625)/16))
        faces=[(i*4+j,(i+1)*4+j,(i+1)*4+(j+1)%4,i*4+(j+1)%4) for i in range(4) for j in range(4)]+[(0,1,2,3),(16,17,18,19)]
        def dist(p,q):return math.dist(p,q)
        for n,o in enumerate(owners):
            pos=o['transform']['position'];expected=[(x,y,z+n*121.67900085449219/16) for x,y,z in points]
            for face in patch['faces']:
                self.assertEqual((face['corners'],face['sides']),(3,'front'))
                for i,j in ((0,0),(1,0),(0,1)):
                    p=[v+i*u+j*w+t for v,u,w,t in zip(face['origin'],face['u'],face['v'],pos)]
                    self.assertLess(min(dist(p,q) for q in expected),2e-6)
            # Every original vertex has a represented corner, including caps.
            for q in expected:
                self.assertLess(min(dist(q,[v+i*u+j*w+t for v,u,w,t in zip(face['origin'],face['u'],face['v'],pos)])
                         for face in patch['faces'] for i,j in ((0,0),(1,0),(0,1))),2e-6)
        baseline,actual=oracle(a/name),oracle(b/name)
        from nw13_render import _cross,_dot,_normalize
        sub=lambda a,b:tuple(x-y for x,y in zip(a,b))
        def triangle(o,r,p,q,s):
            e1,e2=sub(q,p),sub(s,p);h=_cross(r,e2);det=_dot(e1,h)
            if abs(det)<1e-12:return math.inf
            v=sub(o,p);u=_dot(v,h)/det;k=_cross(v,e1);w=_dot(r,k)/det;t=_dot(e2,k)/det
            return t if t>0 and u>=0 and w>=0 and u+w<=1 else math.inf
        def depth(t,x,y):
            camera=actual.renderer.depth_camera(t);f=_normalize(camera.forward);r=_normalize(_cross(f,camera.up));u=_normalize(_cross(r,f))
            tangent=math.tan(math.radians(camera.fov_degrees/2));nx=(2*(x+.5)/1920-1)*tangent*camera.aspect;ny=(1-2*(y+.5)/1080)*tangent
            ray=[a+b*nx+c*ny for a,b,c in zip(f,r,u)];times=[]
            for n in range(6):
                p=[(x,y,z+n*121.67900085449219/16) for x,y,z in points]
                for i,j,k,l in faces:
                    for tri in ((i,j,k),(i,k,l)):times.append(triangle(camera.position,ray,*(p[i] for i in tri)))
            return min(times)
        for x,y in ((1021,259),(949,273),(931,345),(1047,556),(995,305)):
            old,od,_=baseline.sample(100000,(x,y,x+1,y+1));new,nd,_=actual.sample(100000,(x,y,x+1,y+1))
            self.assertTrue(math.isinf(od[0]));self.assertAlmostEqual(nd[0],depth(100000,x,y),places=5)
            self.assertEqual(new,[.025,.025,.025,1.]);self.assertNotEqual(old,new)
        for t,x,y in ((100000,960,540),(1230000,1028,550)):
            self.assertTrue(math.isinf(depth(t,x,y)))
            self.assertEqual(actual.sample(t,(x,y,x+1,y+1))[:2],baseline.sample(t,(x,y,x+1,y+1))[:2])
        # Source arc reaches this matte row; black masking must still win.
        new,nd,_=actual.sample(100000,(995,25,996,26))
        self.assertEqual(new,[0.,0.,0.,1.]);self.assertAlmostEqual(nd[0],depth(100000,995,25),places=5)
        with self.assertRaisesRegex(ValueError,"unexpected source-plate peer"):
            black_arc.apply((a/name).read_text()+"\n")

    def test_changed_stock_peer_refuses_staging_before_output_creation(self):
        with tempfile.TemporaryDirectory() as temp:
            stock = Path(temp) / "source"
            stock.mkdir()
            # Copy only the master's file closure, never modify a stock source.
            names = {path.name for path in self.master.parent.iterdir()} - {"visual_clock.song.json"}
            for name in sorted(names | {"theta_marker_clock.song.json"}):
                shutil.copyfile(prepare.THETA / name, stock / name)
            with (stock / "generation5.nwgraph").open("a", encoding="utf-8") as file:
                file.write("\n")
            output = Path(temp) / "editable"
            with patch.object(prepare, "THETA", stock):
                with self.assertRaisesRegex(ValueError, "generation5.nwgraph: source changed"):
                    prepare.prepare(output)
            self.assertFalse(output.exists())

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

    def test_gen9_finite_grid_with_actual_ordered_overlay(self):
        from copy import deepcopy
        import film_finite_patches as patches
        from film_screen_layers import apply_pixel
        g = compiler.load_graph(self.study); n = g.nodes["film"]
        arm = film.FrameOracle(g,n)
        _,_,cost = film.admit_film(g,n)
        self.assertEqual((cost["finite_patch_candidate_tests"],cost["finite_patch_faces"],
                          cost["finite_patch_objects"],cost["finite_patch_construction_bytes"]),(1,1,1,9688))
        self.assertEqual(cost["screen_layer_frame_work"],1088*1920*1080)
        self.assertGreater(cost["finite_patch_candidate_work"],0)
        layers = arm.scene.film_screen_layers
        self.assertEqual(len(layers),6)
        for t,x,y,wanted,z,rev in (
            (600000,840,540,(1,)*3,.6816128557,None),(600000,240,684,(1,)*3,.3579837606,None),
            (145000,840,540,(.17106172,.18838088,.20742770),.5446075203,None),
            (505000,1200,612,(.22881286,.25008771,.27467250),.2575697280,None),
            (600000,1390,655,(.025,)*3,.5388313647,None),(600000,840,925,(0,)*3,.2722154310,None),
            (650000,840,540,(1,)*3,.4859207238,.8549019608),
            (650000,240,684,(.1664705882,)*3,.4543808514,.1454171473),
            (655000,840,540,(1,)*3,.3648288874,.6156862745),
            (665000,840,956,(0,)*3,.0841130150,.1184159938)):
            crop = (x,y,x+1,y+1)
            rgba,depth,_=arm.sample(t,crop)
            self.assertLess(max(abs(a-b) for a,b in zip(wanted,rgba[:3],strict=True)),1e-6)
            self.assertAlmostEqual(depth[0],z,7)
            if rev is not None:
                ungraded,raw_depth=arm.renderer.render_region(t,crop)
                self.assertEqual(depth,raw_depth)
                wrong=apply_pixel(layers[::-1],ungraded[:3],x,y,1920,1080,t)
                self.assertAlmostEqual(wrong[0],rev,7)
                if (x,y)==(240,684):
                    early=apply_pixel(layers,ungraded[:3],x,y,1920,1080,600000)
                    self.assertAlmostEqual(early[0],.025,7)
        raw=json.loads(n.params["production"][0])
        def changed(edit):
            doc=deepcopy(g);r=deepcopy(raw);edit(r)
            doc.nodes["film"].params["production"]=[json.dumps(r)]
            return film.FrameOracle(doc,doc.nodes["film"])
        face=arm.scene.film_finite_patches.prototypes["grid_956_enclosure"].faces[0]
        self.assertLess(face.normal[1],0)
        self.assertEqual(face.points,((-.25,0,-.75),(.25,0,-.75),(.25,0,.75),(-.25,0,.75)))
        backstop=changed(lambda r:r["finite_patches"]["prototypes"][0]["faces"][0].update(sides="front"))
        rgba,depth,_=backstop.sample(600000,(840,540,841,541))
        self.assertAlmostEqual(rgba[0],.025,7);self.assertAlmostEqual(depth[0],.927774835,7)
        for edit in (lambda r:r["rendering"].update(shadows=True), lambda r:r.update(effects={}),
                     lambda r:r.update(transport_script={}), lambda r:r["rendering"].update(samples=2),
                     lambda r:r["rendering"].update(reflection_bounces=1)):
            with self.assertRaisesRegex(ValueError,"finite_patches:"):
                changed(edit)
        # Shared multi-entry source: existing layer helper is compiled for CSMain only.
        # Non-primary entries retain their original common text, no patch specialization.
        base=film.emit(g,n,entry_point="CSMain",point_shadow_primary=False)
        primary=film.specialize_common_role(base,arm.scene,"CSMain",(1920,1080))
        site="color=nwSLApply(color,pixel.xy,t);"
        self.assertEqual(primary.count(site),1);self.assertIn(patches.MARKER,primary)
        # Exact boundary: the pre-patch primary fits, the final combined text
        # must not escape the same byte ceiling just because layers came first.
        limit=len(primary.encode("utf-8"))-1
        self.assertLess(len(base.encode("utf-8")),limit)
        with patch("nwp_package.MAX_BLOB_BYTES",limit):
            with self.assertRaisesRegex(ValueError,"finite patch full generated shader source bytes"):
                film.specialize_common_role(base,arm.scene,"CSMain",(1920,1080))
        for role in ("FilmPrepare","FilmRefit"):
            self.assertEqual(film.specialize_common_role(base,arm.scene,role,(1920,1080)),base)
            start=base.index("void "+role+"(");end=base.index("{",start); level=1
            for j in range(end+1,len(base)):
                level += (base[j]=="{")-(base[j]=="}")
                if not level:break
            body=base[end:j+1]
            self.assertNotIn("nwSLApply",body);self.assertNotIn("trace(",body)
            self.assertNotIn(patches.MARKER,base)
        with self.assertRaisesRegex(ValueError,"source changed"):
            prepare.gen9_join(self.study.read_text(encoding="utf-8"),"")

    def test_only_declared_scene_and_presentation_fields_changed(self):
        lines, source = scene(self.original)
        other_lines, candidate = scene(self.study)
        strip = lambda seq: [line for line in seq if not line.startswith("  param production ")]
        # Undo only the independently expected finite declaration/binding for
        # the historical city-only comparison, never a wildcard node prune.
        extra = ["node grid_956_enclosure nw.geom.box@1.0.0 frequency=initialization residency=logical",
                 "  param half_extents 0.4 0.125 0.9",
                 "node joined_grid_city nw.geom.library@1.0.0 frequency=initialization residency=logical",
                 "  input a city_library.out","  input b grid_956_enclosure.out",
                 "layout grid_956_enclosure 960 1320","layout joined_grid_city 1200 1320"]
        for line in extra:
            self.assertEqual(other_lines.count(line),1);other_lines.remove(line)
        edge = "  input geometry joined_grid_city.out"
        self.assertEqual(other_lines.count(edge),1)
        other_lines[other_lines.index(edge)] = "  input geometry city_library.out"
        self.assertEqual(strip(other_lines), strip(lines))
        self.assertEqual(candidate["objects"].pop(),dict(id="grid_956",geometry="grid_956_enclosure",
            material="mat_white",transform=dict(position=[2,.12549999356269836,-2.5],rotation=[0]*3,scale=[1]*3)))
        self.assertEqual(candidate["materials"].pop(),dict(id="mat_white",base_color=[0,0,0,1],
            roughness=1,metallic=0,specular=0,emission=[.975]*3))
        _, oldprod = field(self.original, "production")
        _, prod = field(self.study, "production")
        self.assertEqual(prod.pop("finite_patches"),dict(version=1,prototypes=[
            dict(geometry="grid_956_enclosure",faces=[dict(origin=[-.25,0,-.75],u=[.5,0,0],v=[0,0,1.5],
                 corners=4,corner2=[1,1],sides="both")])]))
        additions = prod["screen_layers"]["layers"][2:]
        self.assertEqual([x["blend"] for x in additions], ["subtract"]*2 + ["multiply"]*2)
        self.assertEqual([x["base_rgb_q16"] for x in additions], [[65280]*3]*2 + [[0]*3]*2)
        self.assertEqual(prod["screen_layers"]["version"], 2)
        del prod["screen_layers"]["layers"][2:]
        prod["screen_layers"]["version"] = 1
        self.assertEqual(prod, oldprod)
        ground, = (obj for obj in candidate["objects"] if obj["material"] == "black_floor")
        self.assertEqual((ground["id"], ground["geometry"]), ("ground_0", "ground"))
        black = candidate["materials"].pop()
        self.assertEqual(black, dict(id="black_floor", base_color=[0, 0, 0, 1],
                         roughness=1, metallic=0, specular=0, emission=[0, 0, 0]))
        ground["material"] = "silver"
        camera = candidate["cameras"][0]["shots"][0]
        old = source["cameras"][0]["shots"][0]
        # For a 16:9 presentation, X slope=source ZoomX and Y slope=ZoomY*2*8/9.
        focal = 1/math.tan(math.radians(camera["projection"]["fov_degrees"])/2)
        self.assertAlmostEqual(focal/(16/9), .6399999856948853, places=7)
        self.assertAlmostEqual(focal, .6399999856948853*2*960/1080, places=7)
        camera["projection"]["fov_degrees"] = old["projection"]["fov_degrees"]
        light, = candidate["lights"]
        self.assertEqual(light, dict(id="viewport_headlight", type="point",
                         color=[0.47058823704719543]*3, intensity=1, range=2,
                         position=camera["position"], position_track=camera["position_track"]))
        candidate["lights"] = source["lights"]
        for name in ("position_track", "target_track"):
            a, b = old[name]["keys"], camera[name]["keys"]
            self.assertEqual((len(a), len(b)), (129, 792))
            ticks = [k["tick"] for k in b]
            self.assertEqual(ticks, sorted(set(ticks)))
            self.assertTrue({k["tick"] for k in a}.issubset(ticks))
            self.assertTrue(all(k["interpolation"] == "linear" for k in b))
            camera[name] = old[name]
        for name in ("position", "target"):
            self.assertTrue(all(abs(x-y) < 1e-6 for x,y in zip(camera[name],old[name],strict=True)))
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
                                  (168960, 960, 850, True), (83479, 1280, 920, False),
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

    def test_presentation_boundaries_and_isolated_lens(self):
        actual = oracle(self.study)
        from film_screen_layers import parse
        bands = parse(field(self.study, "production")[1]["screen_layers"], 667826)[2:]
        for width, height in ((1920,1080), (2560,1440), (3840,2160)):
            h = width//2
            pad = (height-h)//2
            cuts = ((pad+9*h//10,pad+h), (pad,pad+h//10), (0,pad), (pad+h,height))
            self.assertEqual([b.bounds(width,height) for b in bands],
                             [(0,lo,width,hi) for lo,hi in cuts])
            generated, errors = compiler.lower_to_fused_hlsl(
                compiler.load_graph(self.study), portable_scene=True,
                composition_extent=None if width == 1920 else (width,height))
            self.assertFalse(errors)
            shader, = generated
            self.assertEqual((shader.entry_point, shader.target), ("CSMain", "cs_6_0"))
            guards = [f"pixel.x>=0u && pixel.x<{width}u && pixel.y>={lo}u && pixel.y<{hi}u"
                      for lo,hi in cuts]
            order = [shader.hlsl.index(g) for g in guards]
            self.assertEqual(order, sorted(order))
        # Original event 37 makes this interior white: a visible ordering test.
        for y in (0,59,60,155,156,923,924,1019,1020,1079):
            rgb = actual.render_crop(0, (960,y,961,y+1))[:3]
            self.assertEqual(tuple(rgb), ((1.,)*3 if 156 <= y < 924 else (0.,)*3))
        lines = self.study.read_text(encoding="utf-8").splitlines()
        i, = (i for i,l in enumerate(lines) if l.startswith("  param scene "))
        camera = json.loads(shlex.split(lines[i])[2])
        camera["cameras"][0]["shots"][0]["projection"]["fov_degrees"] = 90
        lines[i] = "  param scene " + json.dumps(json.dumps(camera, sort_keys=True, separators=(",", ":")))
        path = self.master.parent.parent / "old-fov.nwgraph"
        path.write_text("\n".join(lines)+"\n", encoding="utf-8")
        previous = oracle(path)
        for t,x,y,lo,hi in ((500870,960,850,-.11,-.09), (500870,900,800,.01,.03),
                            (502873,960,540,-.00001,.00001)):
            crop = (x,y,x+1,y+1)
            delta = actual.render_crop(t,crop)[0] - previous.render_crop(t,crop)[0]
            self.assertLess(lo,delta)
            self.assertLess(delta,hi)

    def test_nonuniform_source_pose_and_coupled_light(self):
        from nw13_scene import camera_state
        renderer = oracle(self.study)
        # Independently decoded original Hermite position/orientation and pulse.
        for t, eye, direction in (
                (0, (-5.55518293,.20896704,6.85608006),(.26010076,.07532681,-.96263880)),
                (169499, (-4.98462057,.33934308,5.49400949),(.99714379,-.01668248,-.07366113)),
                (466830, (-.34205210,.24503208,.48414940),(.72049668,.01290061,-.69333838)),
                (502873, (.05178834,.61089855,-.48299152),(.39639487,.03908011,-.91724798)),
                (667825, (2.15928388,.19060516,-1.82880962),(-.45040602,-.68454317,-.57317979))):
            camera = camera_state(renderer.scene,t)
            self.assertLess(math.dist(camera.position,eye),1/1024)
            self.assertLess(math.dist(camera.forward,direction),math.radians(.022))
            self.assertEqual(renderer.scene.lights["viewport_headlight"].position_track.value_at(t),
                             camera.position)
        # Two sides of the same corrected framing edge, not predicates on an image source.
        for x,y,lo,hi in ((960,770,.0249,.0251),(1320,800,.20,.21),(1440,724,.0249,.0251)):
            red = renderer.render_crop(466830,(x,y,x+1,y+1))[0]
            self.assertLess(lo,red)
            self.assertLess(red,hi)


if __name__ == "__main__":
    unittest.main()
