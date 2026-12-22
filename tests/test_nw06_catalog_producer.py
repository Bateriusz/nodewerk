"""Private dry tables and ordinal schedule, not GPU or producer admission."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw06_catalog_producer as P

FHD=(1920,1080)


def fixture():
    # Typed facts of the separately measured stock-admitted Global36 leaf
    # (95ed7821…). No geometry/parser or shader source in this test module.
    return P.FixtureView(FHD,FHD,57271,(4,3),(128,64),(P.Prototype(1190,6144,2),),
        (P.Scene(-1,1,0,-1),P.Scene(0,1,0,-1),P.Scene(1,1,2,0)),
        (P.Group(0,2,0),),((P.Material(0,0,12,0,0,1),P.Material(1,1,12,0,0,65535)),),
        (P.Image(256,256,2),P.Image(256,256,2)),
        (P.Light(2,1),P.Light(1,1),P.Light(1,1),P.Light(2,1)),(1,),2,0)


def independent_global36_table():
    # Independent constant oracle reviewed against stock typed producer order;
    # neither calls candidate helpers nor computes roles from candidate census.
    header=(0x37545052,2,720,24,1,3,1,2,2,4,2,2,0,1920,1080,1024,1024,128,64,
            1,2,20,21,22,23,144,176,272,304,368,432,560,4,3,0,0)
    dirs=((0,60,61,1190,6144,2,0,0), (0,0,1,0,0,0,1,0),
          (1,1,1,0,0,0,2,0), (2,2,1,2,100,1,3,0),
          (0,0,2,0,2,0,2,100),
          (0,0,300,0,0,12,0,1), (1,1,301,0,1,13,0,65535),
          (0,300,256,256,9,87381,2,1), (1,301,256,256,9,87381,2,1),
          (0,2,1,0,0,0,0,0), (1,1,1,0,0,0,0,0),
          (2,1,1,0,0,0,0,0), (3,2,1,0,0,0,0,0))
    draws=((0,200,60,61,0,6144,0,1190,100,0,1,21,22,5,300,0,0,0,2,0),
           (1,200,60,61,0,6144,0,1190,100,0,1,23,24,6,301,0,0,1,2,1))
    return (struct.pack('<36I',*header)+b''.join(struct.pack('<8I',*r) for r in dirs)+
            b''.join(struct.pack('<20I',*r) for r in draws))


def stock_receive(*tables):
    # Separate pinned structural decoder only. No planner, renderer,
    # HLSL, package building or module from the candidate in this process.
    code="""
import sys,json,hashlib
from pathlib import Path
tools=Path(sys.argv[1]).resolve()/'tools'
path=tools/'nwp_raster_hierarchy.py'
data=path.read_bytes()
sha=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\\0'+data).hexdigest()
if sha!='faea27a8965697dbefcddbb71a499bf5cb82477e':
    raise ValueError('wrong stock receiver')
sys.path.insert(0,str(tools))
import nwp_raster_hierarchy as stock
result=[]
for raw in json.load(sys.stdin):
    t=stock.decode(bytes.fromhex(raw))
    result.append(dict(header=t.header, groups=t.groups, viewport=t.viewport,
                       resources=sorted(t.resource_ids),
                       draws=[[d.arguments,d.vs,d.ps,d.root,d.material_id] for d in t.draws]))
print(json.dumps(result))
"""
    p=subprocess.run([sys.executable,'-IB','-c',code,os.environ.get('NW_CAT_STOCK',str(ROOT))],
                     text=True,input=json.dumps([s.hex() for s in tables]),
                     capture_output=True,check=False,timeout=20)
    if p.returncode:raise AssertionError(p.stderr)
    return json.loads(p.stdout)


class DryParts(unittest.TestCase):
    def test_exact_global36_parts_golden_schedule_and_census(self):
        plan=P.dry_plan(fixture())
        self.assertEqual(plan.table,independent_global36_table())
        self.assertEqual((len(plan.table),plan.draw_offset,plan.placements),(720,560,1))
        self.assertEqual(plan.draw_offset//4+5,145)
        self.assertEqual(plan.counts,(13,11,8,112,29,43))
        expected=[('RasterInstanceBankCS',1,'bank',0,0),('RasterArgumentsCS',2,'placement',0,0)]
        for index in (0,1):
            expected.append(('RasterImageCS',3+index,'image',index,0))
            expected.extend(('RasterMipCS',3+index,'image',index,level) for level in range(1,9))
        expected+= [('RasterVS',5,'draw',0,0),('RasterPS',5,'draw',0,0),
                    ('RasterVS',6,'draw',1,0),('RasterPS',6,'draw',1,0),
                    ('RasterSpatialSeedCS',7,'post',0,0),('RasterSpatialTapCS',7,'post',1,0),
                    ('RasterSpatialTapCS',7,'post',2,1),('RasterSpatialTintCS',7,'post',3,0),
                    ('RasterOutputCS',8,'out',0,0)]
        roles=list(P.roles(plan))
        self.assertEqual([(r.entry,r.root,r.domain,r.owner,r.ordinal) for r in roles],expected)
        self.assertEqual([r.shader for r in roles],list(range(1,30)))
        self.assertEqual([r.target for r in roles[20:24]],['vs_6_0','ps_6_0']*2)
        self.assertEqual(roles[1].threads,(64,1,1))
        self.assertTrue(all(r.threads==(8,8,1) for r in roles[24:]))

    def test_stock_decoder_and_same_prototype_two_groups(self):
        v=fixture()
        multi=v._replace(scenes=v.scenes+(P.Scene(1,1,2,1),),
                         groups=v.groups+(P.Group(0,3,1),),bank_placements=(1,2))
        baseline=P.dry_plan(v)
        plan=P.dry_plan(multi)
        got,larger=stock_receive(baseline.table, plan.table)
        self.assertEqual(got['header'][4:11],[1,3,1,2,2,4,2])
        self.assertEqual(got['viewport'],[240,0,1440,1080])
        self.assertEqual(got['draws'],[[200,21,22,5,0],[200,23,24,6,1]])
        self.assertEqual(got['resources'],[1,2,20,21,22,23,24,60,61,100,200,300,301])
        self.assertEqual(larger['header'][4:11],[1,4,2,2,2,4,6])
        self.assertEqual([g[1] for g in larger['groups']],[0,0])
        self.assertEqual([g[7] for g in larger['groups']],[100,101])
        self.assertEqual([r[0] for r in larger['draws']],[200,200,201,201,202,202])
        self.assertEqual([r[-1] for r in larger['draws']],[0,1,0,1,0,1])
        self.assertEqual(len([r for r in P.roles(plan) if r.entry=='RasterArgumentsCS']),3)
        self.assertEqual(plan.counts.frame,67)  # same mesh bind across both groups

    def test_specialization_only_changes_authored_table_extent(self):
        v=fixture()
        base=P.dry_plan(v)
        wide=P.dry_plan(v._replace(extent=(2560,1440)))
        self.assertEqual(wide.schedule,base.schedule)
        a=list(struct.unpack('<36I',base.table[:144]))
        b=list(struct.unpack('<36I',wide.table[:144]))
        self.assertEqual([i for i in range(36) if a[i]!=b[i]],[13,14])
        self.assertEqual(wide.table[144:],base.table[144:])
        self.assertEqual(plan_widths(stock_receive(wide.table)),[2560,1440])
        with self.assertRaises(P.Refusal):P.dry_plan(v._replace(author_extent=(2560,1440)))
        with self.assertRaises(P.Refusal):P.dry_plan(v._replace(extent=(1280,720)))

    def test_exact_precharge_before_packed_builder(self):
        v=fixture()
        got=P.dry_plan(v)
        self.assertEqual(got.live_backing,3044)
        self.assertEqual(P.dry_plan(v,backing_limit=got.live_backing),got)
        with patch.object(P,'_Writer',side_effect=AssertionError('allocation before debit')) as w:
            with self.assertRaisesRegex(P.Refusal,'backing limit'):
                P.dry_plan(v,backing_limit=got.live_backing-1)
            w.assert_not_called()
        self.assertIs(type(got.table),bytes)
        self.assertIs(type(got.schedule),bytes)

    def test_wire_ceiling_independent_of_stock_bindings_cap(self):
        self.assertEqual(P._layout((4,12,8,8,8,4,64))[1],6672)
        for dims in ((4,12,8,8,8,4,65),(4,13,8,8,8,4,64),(0,1,1,1,1,1,1)):
            with self.assertRaises(P.Refusal):P._layout(dims)
        v=fixture()
        large=v._replace(prototypes=v.prototypes*4,
            materials=tuple((P.Material(2*i,0,4,0,0,1),P.Material(2*i+1,1,4,0,0,1))
                            for i in range(4)),images=v.images*4,
            scenes=tuple(P.Scene(-1,1,0,i) for i in range(8)),
            groups=tuple(P.Group(i%4,i,i) for i in range(8)),bank_placements=(4,)*8)
        with patch.object(P,'_Writer',side_effect=AssertionError) as w:
            with self.assertRaisesRegex(P.Refusal,'binding capacity'):
                P.dry_plan(large)
            w.assert_not_called()

    def test_wrong_owner_version_or_role_refused(self):
        v=fixture()
        cases=(v._replace(groups=(P.Group(0,1,0),)), # leaf mismatch
               v._replace(bank_placements=(33,)),
               v._replace(scenes=(v.scenes[0]._replace(bank=0),*v.scenes[1:])),
               v._replace(scenes=v.scenes+(P.Scene(1,1,0,1),),
                          groups=v.groups+(P.Group(0,2,1),),bank_placements=(1,1)),
               v._replace(scenes=v.scenes+(P.Scene(1,1,0,-1),)),
               v._replace(taps=9),
               v._replace(prototypes=(P.Prototype(1190,6143,2),)),
               v._replace(materials=((v.materials[0][0],v.materials[0][1]._replace(image=0)),)),
               v._replace(images=(v.images[0]._replace(width=255),v.images[1])),
               v._replace(images=(v.images[0]._replace(version=7),v.images[1])),
               v._replace(aspect=(8,6)),
               v._replace(prototypes=iter(v.prototypes)))
        with patch.object(P,'_Writer',side_effect=AssertionError) as w:
            for view in cases:
                with self.assertRaises(P.Refusal):P.dry_plan(view)
            w.assert_not_called()
        plan=P.dry_plan(v)
        with self.assertRaises(P.Refusal):list(P.roles(plan._replace(schedule=b'\0'+plan.schedule[1:])))


def plan_widths(decoded):
    return decoded[0]['header'][13:15]


if __name__=='__main__':unittest.main()
