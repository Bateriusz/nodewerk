"""Private source-owner scoped preflight negatives, never runtime/CI."""
from dataclasses import replace
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import argparse,unittest,sys
import source_manifest as m

PROJECT=None

class Preflight(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.data=m.source_data(PROJECT);cls.expected=m.build(cls.data,m.load_tube_witness())

 def reject(self,pattern,**updates):
  with self.assertRaisesRegex(ValueError,pattern):m.preflight(replace(self.expected,**updates),self.expected)

 def test_known_actual_is_preflight_before_any_materialization(self):
  with patch.object(m.mesh,'assembly_faces',side_effect=AssertionError('premature geometry materialization')),patch.object(m.texture,'payload',side_effect=AssertionError('premature wire write')),patch.object(m.texture,'stages',side_effect=AssertionError('premature shader emission')):
   plan=m.build(m.source_data(PROJECT),m.load_tube_witness());r=m.preflight(plan,self.expected)
   self.assertEqual(r['known_resource_peak_bytes'],2*1024**2*8+4*sum((1024>>i)**2 for i in range(11)))
   self.assertEqual(r['checker_pixel_visits'],5*1024**2+sum((1024>>i)**2 for i in range(1,11)))
   self.assertEqual(r['submitted_triangles_upper'],3*52)
   with self.assertRaisesRegex(ValueError,'FULL_PHASE_REFUSED'):m.preflight(plan,self.expected,complete=True)

 def test_exact_owner_pin_profile_scope_and_clock(self):
  for key,val in (('profile','FHD'),('scope','whole-view'),('source_sha256','0'*64),('base_sha','0'*40),('design_sha256','0'*64)):
   self.reject('wrong source/profile/scope',**{key:val})
  self.reject('wrong source phase/clock',event=(352,416,m.B(352)+1,m.B(416),238476,1175))

 def test_missing_duplicate_owner_and_dependency(self):
  owners=self.expected.source_owners
  self.reject('missing/duplicate',source_owners=owners[:-1])
  self.reject('missing/duplicate',source_owners=owners[:-1]+(owners[0],))
  self.reject('unknown/cyclic',source_owners=(replace(owners[0],dependencies=('missing',)),)+owners[1:])
  self.reject('unknown/cyclic',source_owners=(replace(owners[0],dependencies=('wall',)),)+owners[1:])
  self.reject('wrong actual view',source_owners=(replace(owners[0],view_occurrence=139948),)+owners[1:])

 def test_resource_alias_and_retirement(self):
  a,b,image=self.expected.resources
  self.reject('resource identity/alias',resources=(a,replace(b,storage_id=a.storage_id),image))
  self.reject('use outside live',resources=(replace(a,retire_after=13),b,image))
  self.reject('retirement after exact last use',resources=(replace(a,retire_after=15),b,image))
  self.reject('use outside live',resources=(replace(a,reserve_at=1),b,image))
  self.reject('exact source work/resource format',resources=(replace(a,samples=2),b,image))
  self.reject('finite power-of-two extent',resources=(replace(a,width=2048),b,image))
  self.reject('exact source work/resource format',resources=(a,b,replace(image,mips=10)))

 def test_order_and_image_initialization(self):
  ops=self.expected.operations
  self.reject('ordered operation',operations=(ops[1],ops[0])+ops[2:])
  self.reject('read before initialized',operations=(replace(ops[0],reads=('B',)),)+ops[1:])
  self.reject('exact mip order',operations=ops[:4]+(replace(ops[4],image_level=1),)+ops[5:])
  self.reject('retained image incomplete',operations=ops[:5]+(replace(ops[5],reads=('image',)),)+ops[6:])
  self.reject('orphan image level',operations=(replace(ops[0],image_level=0),)+ops[1:])

 def test_exact_prospective_cost(self):
  self.reject('actual isolated wall cardinality',geometry_triangles=51)
  self.reject('actual known checker cost',image_recipe_bytes=523)
  self.reject('actual known checker cost',image_pixel_visits=5592404)
  self.reject('unknown local metadata',local_parameter_fields=('other',)+self.expected.local_parameter_fields[1:])
  for f,args in ((m.add,(m.MAX,1)),(m.mul,(m.MAX,2)),(m.mul,(-1,)),(m.integer,(True,))):
   with self.assertRaisesRegex(ValueError,'bounded nonnegative integer'):f(*args)

 def test_stale_plan_and_no_zero_missing_obligations(self):
  o=self.expected.source_owners
  self.reject('stale or changed prospective',source_owners=(replace(o[0],control_sha256='0'*64),)+o[1:])
  self.reject('stale or changed prospective',unknown_obligations=())
  self.reject('stale or changed prospective',tube_demand_witness={})
  with self.assertRaisesRegex(ValueError,'FULL_PHASE_REFUSED'):m.preflight(self.expected,self.expected,complete=True)

 def test_noncanonical_python_numeric_equality_rejected_before_stock(self):
  p=self.expected;a,b,image=p.resources;ops=p.operations
  cases=(replace(p,geometry_triangles=52.0),replace(p,event=(352.0,*p.event[1:])),replace(p,operations=(replace(ops[0],ordinal=0.0),*ops[1:])),replace(p,operations=(replace(ops[0],ordinal=False),*ops[1:])),replace(p,resources=(replace(a,width=1024.0),b,image)),replace(p,resources=(replace(a,samples=True),b,image)),replace(p,resources=(replace(a,mips=True),b,image)),replace(p,resources=(replace(a,retire_after=14.0),b,image)),replace(p,source_owners=list(p.source_owners)))
  receipt=m.preflight(p,p)
  with patch.object(m.mesh,'assembly_faces',side_effect=AssertionError('premature geometry materialization')),patch.object(m.texture,'payload',side_effect=AssertionError('premature wire write')),patch.object(m.texture,'stages',side_effect=AssertionError('premature shader emission')):
   for altered in cases:
    with self.subTest(altered=altered):
     with self.assertRaises(ValueError):m.preflight(altered,p)
     with self.assertRaises(ValueError):m.verify_known(altered,self.data,receipt,PROJECT)

 def test_stale_token_and_changed_data_no_stock_execution(self):
  p=self.expected;receipt=m.preflight(p,p)
  data=deepcopy(self.data);data['camera']['position'][0]+=1
  numeric_data=deepcopy(self.data);numeric_data['wall']['version']=2.0
  stale=deepcopy(receipt);stale['manifest_sha256']='0'*64
  changed_cost=deepcopy(receipt);changed_cost['known_resource_peak_bytes']=float(changed_cost['known_resource_peak_bytes'])
  with patch.object(m.mesh,'assembly_faces',side_effect=AssertionError('premature geometry materialization')),patch.object(m.texture,'payload',side_effect=AssertionError('premature wire write')),patch.object(m.texture,'stages',side_effect=AssertionError('premature shader emission')):
   with self.assertRaises(ValueError):m.verify_known(replace(p,geometry_triangles=999999),self.data,receipt,PROJECT)
   for bad in (data,numeric_data):
    with self.assertRaisesRegex(ValueError,'changed or noncanonical materialization source data'):m.verify_known(p,bad,receipt,PROJECT)
   for bad in (stale,changed_cost):
    with self.assertRaisesRegex(ValueError,'stale or changed preflight receipt'):m.verify_known(p,self.data,bad,PROJECT)

 def test_detached_preflight_and_verified_receipt_snapshots(self):
  p=deepcopy(self.expected);expected=deepcopy(self.expected);r=m.preflight(p,expected);verified=m.verify_known(p,self.data,r,PROJECT)
  r_before=m.canonical(r);v_before=m.canonical(verified)
  # Caller and external expected plan mutations cannot alter previously
  # returned source facts under the old manifest digest.
  p.tube_demand_witness['unconditional_triangle_upper']=1
  expected.tube_demand_witness['conditional_triangle_upper']=1
  self.assertEqual(m.canonical(r),r_before);self.assertEqual(m.canonical(verified),v_before)
  self.assertEqual(r['tube_witness']['unconditional_triangle_upper'],14028)
  self.assertEqual(verified['tube_witness']['unconditional_triangle_upper'],14028)
  with patch.object(m.mesh,'assembly_faces',side_effect=AssertionError('premature geometry materialization')),patch.object(m.texture,'payload',side_effect=AssertionError('premature wire write')):
   with self.assertRaises(ValueError):m.verify_known(p,self.data,r,PROJECT)
  # A mutation of the supplied raw receipt after verified readback likewise
  # cannot change the returned verified snapshot or source plan.
  r['tube_witness']['unconditional_triangle_upper']=2
  self.assertEqual(m.canonical(verified),v_before)
  self.assertEqual(self.expected.tube_demand_witness['unconditional_triangle_upper'],14028)
  self.assertEqual(verified['manifest_sha256'],'aa3a26acb43a03dc992b74d782675548e3d48c6cf751a8394dbe76c8196bd21d')

 def test_post_preflight_known_stock_readback(self):
  with patch.object(m.texture,'stages',side_effect=AssertionError('no HLSL generation')):
   r=m.verify_known(self.expected,self.data,m.preflight(self.expected,self.expected),PROJECT)
   self.assertEqual(r['checker_packet_sha256'],'10acd61b774d378b8fb1461ca4b0b7df0c688751b53410aae4588ef6cc9f5581')
   self.assertEqual(r['stock_geometry_range']['index_count'],156)
   self.assertFalse(r['full_phase_admitted'])

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('project',type=Path);args=p.parse_args();PROJECT=args.project;unittest.main(argv=[sys.argv[0]],verbosity=2)
