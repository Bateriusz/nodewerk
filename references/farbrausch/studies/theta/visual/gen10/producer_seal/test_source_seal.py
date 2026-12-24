"""Optimized private stale-specialization, typed custody, and fixed controls tests."""
from dataclasses import replace
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import argparse,sys,unittest,os,shutil,subprocess,tempfile,json
import source_seal as s
PROJECT=None

class SourceSeal(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.data,cls.plan,_,cls.points,_,cls.image,cls.bank=s.authored(PROJECT);cls.seal=s.build(PROJECT);cls.receipt=s.receipt(cls.seal)
  cls.changed_pose=s.pose.read(s.pose_raw(replace(cls.plan.view,position=(61.,2.5,0.))),s.DURATION,s.projection(cls.plan.view))
  cls.changed_image=replace(cls.image,glows=(replace(cls.image.glows[0],color=0xff0000ff),*cls.image.glows[1:]))

 def reject(self,candidate=None,data=None,receipt=None,request='private-proof'):
  # The only terminal consumer is inert evidence; no unsupported materializer,
  # export, compiler or execution path exists. Watch it not be called on stale pairs.
  with patch.object(s,'_consume',side_effect=AssertionError('premature terminal consumer')):
   with self.assertRaises(ValueError):s.verify(PROJECT,self.seal if candidate is None else candidate,self.data if data is None else data,self.receipt if receipt is None else receipt,request=request)

 def test_original_and_destination_exact(self):
  a=s.verify(PROJECT,self.seal,self.data,self.receipt);b=s.relocate(PROJECT,self.seal,self.data,self.receipt)
  self.assertEqual(a,self.receipt);self.assertEqual(a['roles'],b['roles']);self.assertNotEqual(a['seal_sha256'],b['seal_sha256']);self.assertEqual(b['ids'],list(s.RELOCATED))
  self.assertEqual(sum(r['groups'] for r in a['roles'][1:-1]),87384);self.assertEqual(sum(r['groups']*r['group'] for r in a['roles'][1:-1]),5592576)
  self.assertTrue(a['compiled_provenance'].startswith('REFUSED'));self.assertTrue(a['public_execution'].startswith('REFUSED'))

 def test_same_size_pose_packet_and_inverse_stale_shader(self):
  old=self.seal;new=s.pose.payload(self.changed_pose,10,170);self.assertEqual(len(new),len(old.packets[2].data));s.pose.decode(new)
  newrole=replace(old.roles[-1],source=s.pose.shader(self.changed_pose));self.assertNotEqual(newrole.source,old.roles[-1].source)
  stale=replace(old,packets=(*old.packets[:2],replace(old.packets[2],data=new)))
  self.reject(stale);self.reject(replace(old,roles=(*old.roles[:-1],newrole)))
  paired=replace(stale,roles=(*old.roles[:-1],newrole));self.reject(paired,receipt=s.receipt(paired)) # edited, not original auth

 def test_same_roster_image_packet_and_inverse_stale_shader(self):
  old=self.seal;new=s.image.payload(self.changed_image,10,0);self.assertEqual(len(new),len(old.packets[1].data));s.image.decode(new)
  self.assertEqual(tuple(s.image.stage_roles(self.changed_image)),tuple(s.image.stage_roles(self.image)))
  newrole=replace(old.roles[1],source=next(s.image.stages(self.changed_image)).source);self.assertNotEqual(newrole.source,old.roles[1].source)
  stale=replace(old,packets=(old.packets[0],replace(old.packets[1],data=new),old.packets[2]));self.reject(stale)
  self.reject(replace(old,roles=(old.roles[0],newrole,*old.roles[2:])))
  paired=replace(stale,roles=(old.roles[0],newrole,*old.roles[2:]));self.reject(paired,receipt=s.receipt(paired))

 def test_same_role_reorder_and_changed_entry(self):
  a=self.seal.roles;swapped=(*a[:3],a[4],a[3],*a[5:]);self.assertEqual(a[3].entry,a[4].entry)
  self.reject(replace(self.seal,roles=swapped));self.reject(replace(self.seal,roles=(*a[:3],replace(a[3],source=a[4].source),replace(a[4],source=a[3].source),*a[5:])))
  self.reject(replace(self.seal,roles=(replace(a[0],entry='ChangedEntry'),*a[1:])))

 def test_forged_receipt_and_typed_source_before_rebuild(self):
  forged=deepcopy(self.receipt);forged['roles'][1]['source_sha256']='a'*64;forged.pop('seal_sha256');forged['seal_sha256']=s.H(s.canonical(forged));self.reject(receipt=forged)
  data=deepcopy(self.data);data['camera']['position'][0]=61.
  with patch.object(s,'build',side_effect=AssertionError('source mutation reached pure stock rebuild')):self.reject(data=data)
  with patch.object(s,'build',side_effect=AssertionError('unadmitted authorization rebuilt stock')):
   for mode in ('compiled','export','runtime','public-execution','history'):self.reject(request=mode)

 def test_unpinned_stock_source_refused_before_rebuild(self):
  with patch.object(s,'preimages',return_value=(('foreign','wrong.py','0'*64),)),patch.object(s,'build',side_effect=AssertionError('unpinned stock reached rebuild')):
   self.reject()
  import floor_torus
  with patch.object(floor_torus,'__file__',str(s.REPO/'references/farbrausch/studies/theta/visual/gen5/source_inputs.py')):
   self.reject()

 def test_real_loaded_helper_and_nonprefix_byte_mutation_in_disposable_checkout(self):
  pins=s.pinned_preimages();byname={n:(p,h) for n,p,h in pins};self.assertIn('floor_torus',byname);self.assertIn('film_screen_layers_hlsl',byname)
  # Only independent private source files are copied; never mutate checkout
  # preimages or approved prior receipts. Each child is a fresh Python process.
  with tempfile.TemporaryDirectory(prefix='theta-private-pin-') as name:
   root=Path(name)
   paths={p for _,p,_ in pins}|{str((s.HERE/'source_seal.py').relative_to(s.REPO))}
   for p in paths:
    out=root/p;out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(s.REPO/p,out)
   stale=replace(self.seal,packets=(*self.seal.packets[:2],replace(self.seal.packets[2],data=s.pose.payload(self.changed_pose,10,170))))
   fixture=dict(scope=stale.scope,source=stale.source.hex(),ids=stale.ids,controls=stale.controls.hex(),preimages=stale.preimages,packets=[dict(role=x.role,resource=x.resource,kind=x.kind,data=x.data.hex()) for x in stale.packets],roles=[s.asdict(x) for x in stale.roles],receipt=s.receipt(stale))
   (root/'stale-diagnostic.json').write_text(json.dumps(fixture))
   rel='references/farbrausch/studies/theta/visual';env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=os.pathsep.join(str(root/x) for x in ('tools',rel,rel+'/late',rel+'/gen8',rel+'/gen10/producer_seal')))
   code="""import sys,json,source_seal as s
from pathlib import Path
from unittest.mock import patch
import floor_torus,film_screen_layers_hlsl
for m in (floor_torus,film_screen_layers_hlsl):
 if not Path(m.__file__).resolve().is_relative_to(Path.cwd()):raise RuntimeError('not disposable helper')
try:s.require(False,'private independent predicate')
except ValueError:pass
else:raise RuntimeError('delegated no-op authority')
if sys.argv[1]=='baseline':
 if len(s.pinned_preimages())!=217:raise RuntimeError('baseline closure')
else:
 if sys.argv[1]=='noop' and floor_torus.require(False,'test') is not None:raise RuntimeError('actual loaded no-op not reached')
 f=json.loads(Path('stale-diagnostic.json').read_text());packets=tuple(s.Packet(x['role'],x['resource'],x['kind'],bytes.fromhex(x['data'])) for x in f['packets']);roles=tuple(s.Role(x['ordinal'],x['name'],x['entry'],x['group'],x['groups'],x['live'],tuple(x['bindings']),x['source']) for x in f['roles']);candidate=s.Seal(f['scope'],bytes.fromhex(f['source']),tuple(f['ids']),bytes.fromhex(f['controls']),tuple(tuple(x) for x in f['preimages']),packets,roles)
 if s.pose.decode(candidate.packets[2].data)[2].positions[0].keys!=((0.,61.),(1.,61.)) or 'return asfloat(0x42780000u);' not in candidate.roles[-1].source or s.receipt(candidate)!=f['receipt']:raise RuntimeError('missing real forged X61/old X62 witness')
 with patch.object(s.d,'authentic',side_effect=AssertionError('unpinned helper reached source authority')),patch.object(s,'build',side_effect=AssertionError('unpinned helper reached stock generation')),patch.object(s,'_consume',side_effect=AssertionError('unpinned helper reached terminal')):
  try:s.verify(Path('not-needed.k'),candidate,json.loads(candidate.source),f['receipt'])
  except ValueError as ex:
   if 'unpinned repo-local' not in str(ex):raise
  else:raise RuntimeError('changed actual helper accepted')
print('PASS '+sys.argv[1])"""
   def run(mode):
    p=subprocess.run([sys.executable,'-O','-c',code,mode],cwd=root,env=env,text=True,capture_output=True,timeout=90)
    self.assertEqual(p.returncode,0,p.stdout+p.stderr);self.assertIn('PASS '+mode,p.stdout)
   run('baseline')
   helper=root/byname['floor_torus'][0];original=helper.read_bytes()
   helper.write_bytes(original+b'\n# changed loaded helper comment\n');run('comment')
   helper.write_bytes(original+b'\ndef require(condition,reason): return None\n');run('noop');helper.write_bytes(original)
   nonprefix=root/byname['film_screen_layers_hlsl'][0];raw=nonprefix.read_bytes();nonprefix.write_bytes(raw+b'\n# changed loaded nonprefix module\n');run('nonprefix')

 def test_detached_result(self):
  supplied=deepcopy(self.receipt);data=deepcopy(self.data);actual=s.verify(PROJECT,self.seal,data,supplied);before=s.canonical(actual)
  supplied['roles'][0]['bindings'][0]='mutated';data['camera']['position'][0]=61.;self.assertEqual(s.canonical(actual),before)
  actual['roles'][0]['bindings'][0]='mutated';self.assertEqual(s.receipt(self.seal),self.receipt)

 def test_fixed_camera_and_independent_control_values(self):
  r=s.fixed_controls(self.bank,self.plan.view,self.points);self.assertEqual(r['depth_range'],[34.,66.]);self.assertEqual(r['pose_row_corner_residual'],0.)
  w=s.independent_witness(PROJECT);self.assertEqual(w['original_first_glow_rgba15'],[32766]*4);self.assertEqual(w['edited_first_glow_rgba15'],[32766,0,0,32766]);self.assertEqual(w['stored_far'],4096.);self.assertEqual(w['pose_projection'],[.125,[.9520000219345093,1.9040000438690186],[0.,0.]])

 def test_fixed_pose_wrong_tracks_identity_clock_and_finite_hull(self):
  raw=s.pose_raw(self.plan.view);variants=[]
  for field in ('position','rotation_turns'):
   v=deepcopy(raw);v[field]['x'][1][1]=1.;variants.append(s.pose.read(v,s.DURATION,s.projection(self.plan.view)))
  v=deepcopy(raw);v['models'][0]['parent'][6]=1.;variants.append(s.pose.read(v,s.DURATION,s.projection(self.plan.view)))
  v=deepcopy(raw);v['clock']['offset']=1;variants.append(s.pose.read(v,s.DURATION,s.projection(self.plan.view)))
  v=deepcopy(raw);v['position_term']=dict(axes=deepcopy(v['position']),gain=0.,cycles=1);variants.append(s.pose.read(v,s.DURATION,s.projection(self.plan.view)))
  for bank in variants:
   with self.assertRaises(ValueError):s.fixed_controls(bank,self.plan.view,self.points)
  for view in (replace(self.plan.view,stored_far=33.),replace(self.plan.view,near=70.),replace(self.plan.view,source_aspect=1.),replace(self.plan.view,stored_far=float('inf'))):
   with self.assertRaises(ValueError):s.fixed_controls(self.bank,view,self.points)
  for point in ((float('nan'),0.,0.),(100.,0.,0.),(-5000.,0.,0.)):
   with self.assertRaises(ValueError):s.fixed_controls(self.bank,self.plan.view,(point,*self.points[1:]))

 def test_relocation_identity_and_mutation(self):
  r=self.seal.packets
  # Wrong owner or result is structurally valid but not associated to this source.
  for i,packet in ((2,replace(r[2],data=s.pose.payload(self.bank,10,171))),(1,replace(r[1],data=s.image.payload(self.image,10,1))),(0,replace(r[0],data=s.d.geometry_recipe.relocate(r[0].data,{10:11})))):
   broken=(*r[:i],packet,*r[i+1:]);self.assertRaises(ValueError,s.decode,broken,s.LOCAL)
  old=self.seal;changed=replace(old,packets=(*old.packets[:2],replace(old.packets[2],data=s.pose.payload(self.changed_pose,10,170))))
  with patch.object(s,'_consume',side_effect=AssertionError('bad relocation reached private consumer')):
   self.assertRaises(ValueError,s.relocate,PROJECT,changed,self.data,s.receipt(changed))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('project',type=Path);args=p.parse_args();PROJECT=args.project;unittest.main(argv=[sys.argv[0]],verbosity=2)
