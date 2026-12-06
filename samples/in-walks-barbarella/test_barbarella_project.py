"""Portable checks of the distributable project, not reverse-engineered fixture bytes."""
import importlib.util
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
