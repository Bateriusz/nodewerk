"""Portable checks of the distributable project, not reverse-engineered fixture bytes."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('nw30_barbarella_project', HERE / 'project.py')
project = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(project)


class BarbarellaSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.staging = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.staging.name)
        cls.graph = project.prepare(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.staging.cleanup()

    def test_graph_owns_score_clock_and_visual_transport(self):
        r = project.inspect(self.graph)
        self.assertEqual((r['clock'], r['score_end'], r['picture_end']), (48000, 10939392, 10939392))
        self.assertEqual(r['score_sha256'], project.SCORE_SHA)
        self.assertEqual(len(r['cues']), 12)
        self.assertEqual(len(r['chapters']),10)
        self.assertEqual(r['shots'],20)
        self.assertEqual(r['chapters'][0]['start'],0)
        self.assertEqual(r['chapters'][-1]['end'],project.END)

    def test_visible_crest_crossing_hits_the_unmodified_score_landmark(self):
        r = project.inspect(self.graph)
        self.assertEqual(r['cues']['independent_exit'], 6739680)
        self.assertLessEqual(abs(r['exit_crossing_tick'] - 6739680), 800)
        self.assertEqual(r['exit_arch_x'], 4.1)

    def test_dependency_closure_matches_native_loader(self):
        film = project.load(self.graph)
        for clip in film.clips:
            self.assertEqual(set(clip.sources),{'graph'})
            self.assertEqual(clip.sources['graph'],project.SHA((self.folder/clip.target).read_bytes()))
        self.assertEqual({p.name for p in self.folder.iterdir()},
                         {project.GRAPH, *project.VISUAL, project.SCORE, *project.BLOCKS})
        self.assertEqual(project.prepare(self.folder), self.graph)

    def test_delivered_motion_witnesses_span_real_story_beats(self):
        manifest = json.loads((HERE/'delivery.json').read_bytes())
        receipts = {item['chapter']:item for item in
                    json.loads((HERE/'evidence/motion.json').read_bytes())}
        self.assertEqual(set(receipts), {name for name,_,_ in project.REFERENCE_CLIPS})
        film = project.load(self.graph)
        windows = {Path(c.target).stem:(c.start,c.end) for c in film.clips}
        for name, first, count in project.REFERENCE_CLIPS:
            with self.subTest(chapter=name):
                row = receipts[name]
                ticks = project.reference_ticks(first,count)
                video = f'evidence/{name}.mp4'
                self.assertIn(video, manifest['evidence'])
                self.assertEqual(row['sha256'], project.SHA((HERE/video).read_bytes()))
                self.assertEqual(row['source'], project.SHA((HERE/(name+'.nwgraph')).read_bytes()))
                self.assertEqual((row['hz'], row['render_width']), (8,320))
                self.assertEqual(row['times'], [t/project.RATE for t in ticks])
                self.assertEqual(row['portable_oracle_checks'], 28*count)
                self.assertLessEqual(windows[name][0],ticks[0])
                self.assertLess(ticks[-1],windows[name][1])
        still = receipts['still_life']; phases = still['transport']
        self.assertEqual([phases[k] for k in ('hold_begin_tick','reverse_begin_tick','resume_tick')],
                         [4848000,4992000,5184000])
        self.assertLess(still['frame_ticks']['first'],phases['hold_begin_tick'])
        self.assertGreaterEqual(still['frame_ticks']['last'],phases['resume_tick']+2*project.RATE)
        self.assertEqual(phases['identical_hold_frames'],25)
        self.assertGreaterEqual(len(phases['recurring_rgb24']),3)
        arcade = receipts['the_violet_arcade']
        self.assertEqual(arcade['picture_beat']['independent_exit_tick'],project.CUES['independent_exit'])
        self.assertLess(arcade['frame_ticks']['first'],project.CUES['independent_exit']-project.RATE)
        self.assertGreater(arcade['frame_ticks']['last'],project.CUES['independent_exit']+3*project.RATE)
        corridor = receipts['after_the_threshold']
        self.assertEqual(corridor['picture_beat']['turn_starts_tick'], project.CUES['counterlight'])
        self.assertLess(corridor['frame_ticks']['first'], project.CUES['counterlight']-project.RATE)
        self.assertGreaterEqual(corridor['frame_ticks']['last'],168*project.RATE)

    def test_corridor_outsoles_contact_the_unchanged_solid_runner(self):
        support = project.corridor_grounding(self.graph)
        self.assertAlmostEqual(support['runner_top'],.035)
        self.assertEqual(support['actual_outsole_vertices'],16)
        for t in (7584000,7680000,7728000,7770000):
            for signed,bottom,top in support['supports_at_score_ticks'][str(t)]['comet']:
                self.assertGreater(signed,0)
                self.assertLess(bottom,.020)
                self.assertGreater(top,.015)
        self.assertTrue(all(v>0 for v in support['minimum_clearance'].values()))

    def test_all_joins_carry_the_authored_pose_and_the_shared_runner(self):
        joins = project.carried_poses(self.graph)
        self.assertEqual(len(joins),9)
        self.assertEqual(sum(row['shared_transforms'] for row in joins),1124)
        self.assertEqual([row['shared_action_tick'] for row in joins[-3:]],
                         [6816000,7920000,9456000])
        for child in ('the_violet_arcade','last_guest','the_register'):
            with self.subTest(child=child):
                actual = project.corridor_grounding(self.graph,child)
                self.assertAlmostEqual(actual['runner_top'],.035)
                self.assertTrue(all(v>0 for v in actual['minimum_clearance'].values()))
                if child=='last_guest':
                    for tick in ('8448000','9264000'):
                        left = actual['supports_at_score_ticks'][tick]['b'][0]
                        self.assertGreater(left[0],0)
                        self.assertLess(left[1],.020)

    def test_wrong_settled_pose_reproduces_runner_penetration(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            parent = project.prepare(folder)
            child = folder/'last_guest.nwgraph'
            lines = child.read_text().splitlines()
            i = next(i for i,v in enumerate(lines) if v.startswith('  param scene '))
            scene = json.loads(json.loads(lines[i][len('  param scene '):]))
            leg = next(x for x in scene['objects'] if x['id']=='b_l_thigh')
            curve = next(x for x in leg['tracks'] if x['channel']=='transform.rotation')
            for key in curve['keys']:
                if key['tick']>=7920000:
                    key['value'] = [-4.,0.,2.]
            lines[i] = '  param scene '+json.dumps(json.dumps(scene,sort_keys=True,separators=(',',':')))
            child.write_text('\n'.join(lines)+'\n')
            with self.assertRaisesRegex(ValueError,'carried pose jumps at the 8448000'):
                project.carried_poses(parent)
            with self.assertRaisesRegex(ValueError,'b_l_outsole enters the actual corridor runner at 8448000'):
                project.corridor_grounding(parent,'last_guest')

    def test_preparing_again_preserves_locally_modified_visuals(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            (path/'astrolabe.nwgraph').write_text('unsaved session backup')
            with self.assertRaisesRegex(ValueError, 'will not overwrite'):
                project.prepare(path)
            self.assertEqual((path/'astrolabe.nwgraph').read_text(), 'unsaved session backup')
            self.assertEqual(len(list(path.iterdir())), 1)


if __name__ == '__main__':
    unittest.main()
