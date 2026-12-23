"""One exact current source sample, open versus body and a safe real edit."""
from hashlib import sha256
from pathlib import Path
import json,unittest
from math import isinf
from check_object import ray
from nw06_raster import rotation
from unittest.mock import patch

import numpy as np
import rock_open_edge_study as study

HERE=Path(__file__).resolve().parent
SOURCE=(HERE/'rock-entry.authoring.json').read_bytes()


def as_wire(x):return json.dumps(x,separators=(',',':'),allow_nan=False).encode()


def digest(x):return sha256(x).hexdigest()


class RockSourceTwoStreams(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.actual=study.admit(SOURCE,construction_limit=study.MAX_STUDY_CONSTRUCTION)

    def test_exact_native_order_and_independent_geometry(self):
        v=self.actual
        self.assertEqual((v.source_tick,v.edge.owner,v.body.owner),(2269040,'rock-MPP_THICKLINES-0','rock-MPP_DYNAMIC-1'))
        self.assertEqual((len(v.edge.vertices),len(v.edge.indices),len(v.body.vertices),len(v.body.indices)),(150016,28128,18816,14064))
        self.assertEqual(digest(v.edge.indices),'2c333587161f77085a540a5984e70801b03afd035589eed850b4f8f8c3134df8')
        self.assertEqual(digest(v.edge.vertices),'32550a4822f2fdde6ca545a2e2f7c24564122c3ef532936ae4419f256a0db34e')
        self.assertEqual(digest(v.body.vertices),'731e7c14235727d74f9ef9b5991594dc8d9633019b094c78d9a9672bb2f5359a')
        self.assertEqual(digest(v.body.indices),'4fcf73a556bbb39e2840c49e0a8884ab5b63c8c17ea0040164a68ead4ce2010e')
        self.assertEqual(v.edge_order_sha256,'b9d2313a7268ce79fa9b782b72bfac814e1b048a12155c5ffa5d90b0fd88503e')
        self.assertFalse(hasattr(v,'package') or hasattr(v,'graphics_pipeline'))

    def test_actual_same_camera_open_edge_ray_body_misses(self):
        v=self.actual
        eye,angles,zoom=v.camera
        basis=np.array(rotation(angles,turns=False))
        world=np.array(v.common)
        probe=(669.5,391.5)
        projection=(zoom,zoom*float(np.float32(1.333)))
        def front_back(stream):
            xyz=np.frombuffer(stream.vertices,dtype='<f4').reshape(-1,8)[:,:3]
            indices=np.frombuffer(stream.indices,dtype='<u4').reshape(-1,3)
            wp=(np.column_stack([xyz,np.ones(len(xyz))])@world)[:,:3]
            return ray(((wp-eye)@basis.T/4)[indices],probe,projection)
        edge=front_back(v.edge)
        body=front_back(v.body)
        self.assertAlmostEqual(edge[0],2.229380438141506,places=7)
        self.assertTrue(all(isinf(d) for d in body))

    def test_real_independent_edit_thickness_changes_edges_only(self):
        d=json.loads(SOURCE);d['edge']['size_q16']+=1
        v=study.admit(as_wire(d),construction_limit=study.MAX_STUDY_CONSTRUCTION)
        self.assertNotEqual(v.edge.vertices,self.actual.edge.vertices)
        self.assertEqual(v.edge.indices,self.actual.edge.indices)
        self.assertEqual(v.body,self.actual.body)
        self.assertEqual(v.edge_order_sha256,self.actual.edge_order_sha256)

    def test_reject_before_expensive_source_decode(self):
        raw=json.loads(SOURCE)
        with patch.object(study.cage4,'_read_wire',side_effect=AssertionError('unexpected full decode')):
            with self.assertRaisesRegex(ValueError,'reservation before decode'):
                study.admit(SOURCE,construction_limit=1)
            with self.assertRaisesRegex(ValueError,'immutable source'):
                study.admit(bytearray(SOURCE),construction_limit=study.MAX_STUDY_CONSTRUCTION)
            bad={**raw,'sample':2269041}
            with self.assertRaisesRegex(ValueError,'explicitly retained source pose'):
                study.admit(as_wire(bad),construction_limit=study.MAX_STUDY_CONSTRUCTION)
            bad={**raw,'edge':{**raw['edge'],'size_q16':0}}
            with self.assertRaisesRegex(ValueError,'editable thick-line widths'):
                study.admit(as_wire(bad),construction_limit=study.MAX_STUDY_CONSTRUCTION)
            with self.assertRaisesRegex(ValueError,'malformed unique JSON'):
                study.admit(SOURCE.replace(b'"edge": {',b'"edge": {}, "edge": {',1),construction_limit=study.MAX_STUDY_CONSTRUCTION)

    def test_unadmitted_eye_rejected_not_clipped_silently(self):
        d=json.loads(SOURCE);d['camera']['eye_q16'][2]=-20*65536
        with self.assertRaisesRegex(ValueError,'near domain'):
            study.admit(as_wire(d),construction_limit=study.MAX_STUDY_CONSTRUCTION)


if __name__=='__main__':unittest.main()
