"""Private DirectOwner exact-source authority, projection and association controls."""
from dataclasses import replace
from copy import deepcopy
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse,struct,sys,unittest
import source_direct as d
import nw06_retained_composition_v12_layout as v12
from nw06_retained_aperture import Aperture
import nw06_multipart as multipart

PROJECT=None

class Direct(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.auth=d.authentic(PROJECT);cls.plan=d.build(cls.auth);cls.data=cls.auth[0]

 def guards(self):
  s=ExitStack()
  for obj,name in ((d.g.group,'payload'),(d.g.group,'evaluate_face'),(d.g,'proof'),(d.m.texture,'payload'),(d.m.texture,'stages'),(d.layout,'plan'),(d.layout,'roots'),(d.layout,'computes'),(d.layout.TablePlan,'encode')):
   s.enter_context(patch.object(obj,name,side_effect=AssertionError('premature stock consumer / forbidden emission: '+name)))
  return s

 def test_known_preflight_and_denied_authorities_before_stock(self):
  with self.guards():
   r=d.preflight(self.plan,PROJECT);self.assertEqual(r['known_component_sum_not_liveness'],22511008);self.assertFalse(r['public_emission_admitted']);self.assertFalse(r['history_admitted']);self.assertFalse(r['full_phase_admitted'])
   for request in ('complete-phase','public-emission','history'):
    with self.assertRaisesRegex(ValueError,'REFUSED_'+request.upper()):d.preflight(self.plan,PROJECT,request=request)
   with self.assertRaises(ValueError):d.preflight(self.plan,PROJECT,request='runtime')

 def test_exact_typed_view_material_and_component_inputs(self):
  p=self.plan;c0,c1=p.components;view=p.view;mat=p.material;light=p.light
  changed=(replace(p,owner=10.0),replace(p,base_sha='0'*40),replace(p,source_sha256='0'*64),replace(p,design_sha256='0'*64),replace(p,geometry_triangles=52.0),replace(p,source_manifest_sha256='0'*64),replace(p,components=[c0,c1]),replace(p,components=(replace(c0,resource=150.0),c1)),replace(p,components=(replace(c0,ordinal=False),c1)),replace(p,components=(replace(c0,resource=c1.resource),c1)),replace(p,components=(replace(c0,payload_type=c1.payload_type),c1)),replace(p,components=(c0,replace(c1,prior_packet_sha256='0'*64))),replace(p,view=replace(view,source_aspect=2)),replace(p,view=replace(view,perspective_q=True)),replace(p,view=replace(view,perspective_q=1.0001)),replace(p,view=replace(view,source_aspect=4/3)),replace(p,view=replace(view,source_constant_shift=False)),replace(p,view=replace(view,d3d12_pixel_center_correction=False)),replace(p,view=replace(view,target_configuration='guessed known target')),replace(p,material=replace(mat,sampler_flags=2)),replace(p,material=replace(mat,pass_number=1)),replace(p,material=replace(mat,historical_target_alpha='opaque')),replace(p,material=replace(mat,source_alpha_operands=('ONE','ONE','ONE'))),replace(p,light=replace(light,shadow=True)),replace(p,unresolved=()),replace(p,known_component_bytes=p.known_component_bytes[:-1]))
  receipt=d.preflight(p,PROJECT)
  with self.guards():
   for tampered in changed:
    with self.subTest(tampered=tampered):
     with self.assertRaisesRegex(ValueError,'changed/noncanonical'):d.preflight(tampered,PROJECT)
     with self.assertRaises(ValueError):d.verify_known(PROJECT,tampered,self.data,receipt)

 def test_stale_data_receipt_guard(self):
  p=self.plan;r=d.preflight(p,PROJECT);bad=deepcopy(self.data);bad['camera']['position'][0]+=1
  wrong_type=deepcopy(self.data);wrong_type['wall']['version']=2.0
  stale=deepcopy(r);stale['source_plan_sha256']='0'*64
  changed=deepcopy(r);changed['known_sizes']['RGR1 local geometry packet']=3424.0
  with self.guards():
   for a in (bad,wrong_type):
    with self.assertRaisesRegex(ValueError,'changed/noncanonical source data'):d.verify_known(PROJECT,p,a,r)
   for a in (stale,changed):
    with self.assertRaisesRegex(ValueError,'stale/changed DirectOwner preflight receipt'):d.verify_known(PROJECT,p,self.data,a)

 def test_local_relocation_strict_bijection(self):
  p=self.plan;valid=((10,20),(150,250),(160,260));self.assertEqual(d.relocation(p,valid),{10:20,150:250,160:260})
  for changed in (valid[:-1],valid+((170,270),),((10,20),(150,20),(160,260)),((10,20),(150,250),(150,260)),((10,20),(150,250),(160,260.0)),((10,20),(150,250),(False,260)),((10,0),(150,250),(160,260)),list(valid)):
   with self.assertRaises(ValueError):d.relocation(p,changed)

 def test_independent_stock_typed_component_reader_negatives(self):
  d.preflight(self.plan,PROJECT) # before any local packet materialization
  src=deepcopy(self.data['wall']);src['version']=3;g=d.g.group.payload(d.g.group.assembly(src),0,10);program=d.m.texture.read(self.data['image']);i=d.m.texture.payload(program,10,0)
  good={150:(d.g.wire.TYPE,g),160:(d.m.texture.TYPE,i)};d.component_association(self.plan,good)
  for bad in ({150:good[150]},{150:good[150],160:good[160],170:good[160]},{150:good[150],170:good[160]},{150:(d.m.texture.TYPE,g),160:good[160]},{150:good[150],160:(d.m.texture.TYPE,i[:-4])},{150:good[150],160:(d.m.texture.TYPE,d.m.texture.payload(program,11,0))},{150:good[150],160:(d.m.texture.TYPE,d.m.texture.payload(program,10,1))},{150:(d.g.wire.TYPE,d.geometry_recipe.relocate(g,{10:11})),160:good[160]}):
   with self.assertRaises(ValueError):d.component_association(self.plan,bad)
  with self.assertRaises(ValueError):d.component_association(self.plan,good,((10,20),(150,20),(160,260)))

 def test_detached_verified_result_and_projection(self):
  r=d.preflight(self.plan,PROJECT);data=deepcopy(self.data)
  # Any native/root/descriptor/table/compute/shader emission is forbidden.
  with ExitStack() as guard:
   for obj,name in ((d.layout,'roots'),(d.layout,'computes'),(d.layout.TablePlan,'encode'),(d.m.texture,'stages')):
    guard.enter_context(patch.object(obj,name,side_effect=AssertionError('forbidden public emission')))
   actual=d.verify_known(PROJECT,self.plan,data,r)
  before=d.m.canonical(actual);r['known_sizes']['RGR1 local geometry packet']=1;data['camera']['position'][0]=0.;self.assertEqual(d.m.canonical(actual),before)
  project=actual['source_projection'];self.assertEqual(project['actual_source_corners'],104);self.assertEqual(project['source_forward_depth_range'],[34.,66.]);self.assertLess(project['independent_max_clip_residual'],1e-5);self.assertLess(project['d3d12_pixel_offset_residual'],1e-4)
  self.assertEqual(set(project['projection_negatives']),{'finite_depth','viewport_ratio_as_source_aspect','omitted_source_shift','omitted_d3d12_pixel_shift'});self.assertEqual(actual['old_inert_roles'],[2,3,4]);self.assertEqual(actual['old_inert_shape_header'][14:18],[52,1,52,156]);self.assertFalse(actual['history_admitted'])

 def test_old_families_still_refuse_actual_missing_typed_roles(self):
  # Old RDL8 image grammar is not widened to actual channels15@4 and old
  # RDL10/RDL12 mandatory source/fixture contracts remain denials.
  with self.assertRaises(ValueError):multipart.image_recipe(self.data['image'],'2.0.0')
  geo=d.layout.Geometry(52,433,0,1,1,1);mat=d.layout.Material(433,d.layout.LIT,0,d.layout.ANISO4,d.layout.BACK,(0.,0.,0.),(1.,1.,1.));batch=d.layout.Batch(0,0,(0,),False)
  with self.assertRaisesRegex(ValueError,'exactly one live shell and ordered Dots'):d.layout.plan((geo,),((1024,1024,1),),(mat,),(batch,),1,1,0,version=10)
  # Hypothetical RDL12 shape control only: never pretend RGR1 is RPG1.
  with self.assertRaisesRegex(ValueError,'requires one inward shell owner'):
   v12.plan((v12.Geometry(52,433,0,1,1,v12.PROCEDURAL),),((1024,1024,v12.PROGRAM),),(v12.Material(433,v12.LIT,0,0,0,(0.,0.,0.),(1.,1.,1.),(0.,0.)),),(v12.Batch(0,0,((v12.IDENTITY,0),),False),),1,1,0,Aperture((1024,512),(1024,512),(2,1)))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('project',type=Path);args=p.parse_args();PROJECT=args.project;unittest.main(argv=[sys.argv[0]],verbosity=2)
