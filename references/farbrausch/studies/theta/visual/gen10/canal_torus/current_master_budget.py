"""Retrospective portable FHD census of exact 13-cut stock study master.
Not pre-emission extension proof, GPU allocation, active-materializer budget,
actual history admission or compiled shader/package evidence.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse,json
import nw03_compiler as cc
import nw20_composition as comp
import nw20_whole_film as whole
import nwp_package as nwp

HERE=Path(__file__).resolve().parent
PINS={
 'counterorbit.nwgraph':'75890e517039e6d6bc835930d783ecde795c368b150e259b6010cbdf68525dbd',
 'generation11.nwgraph':'cbcce56620b50be86b236e49af2f1507e54ed6c5fa4668af4b2af65d4bf6823a',
 'generation5.nwgraph':'4a0ab76d58f83f975785036f576ccdd2e4aa7b7f13199f4d068364c202d57d59',
 'generation9.nwgraph':'46ad3380c2982186e2153e8e4b83f9f13f44de953d1d8f0306f5c756101b66a4',
 'grid_cascade.nwgraph':'63512c1efa8029465b209d97ea849b5270162958a599be22e49be0aa6f019198',
 'highway_lattice.nwgraph':'e055d6125d6a103be98f09550726d3a3db4eb465a445c6717e777efc176a38d6',
 'interlock.nwgraph':'b76d2c2e960ee2f2a0e093bca0ca704ea527dd0400b488f3ae90569c216c5020',
 'long_runway.nwgraph':'6b6fd85547d33404f158be200fd2003583ce8c0eed19c6ebaa5b9b20efe0f86f',
 'orbital_transit.nwgraph':'0e4ab6b1047a068dcfb3db0e1a1280318fa9e9c153a18a5577eb61efdc59c272',
 'red_wells.nwgraph':'632383be0885aa984a6409c747ded7065ed2593af44b35d7342c7df6999a2fb7',
 'theta.nwgraph':'1e930661d4ed592e01c80a65399dec0becf2ca2daec3c9ffa97924b568ec9e0d',
 'tripod_array.nwgraph':'58dfd5afbf3299094ddae10a3bce522ee6c393f75356123a8f76f8901c72f4e0',
 'visual_clock.song.json':'5b6a49707e97f787ec9e25bf55a122a9d0be75d9b04b48ed45f5f9414effa94b',
 'white_flash.json':'887e76c5f3f4b51bb3c33c2b2430c49be7d526077e89f9288e89b75a5ba03ec1',
 'wormhole.nwgraph':'701cc5674e4f5ceba2f91a4568f92eace72d4a69887152be8bb47d3b6994c49f'}


def need(ok,msg):
 if not ok:raise ValueError(msg)


def census(path):
 need(path.name=='theta.nwgraph','exact staged master only')
 for name,digest in PINS.items():
  need(sha256(path.with_name(name).read_bytes()).hexdigest()==digest,('staged source pin',name))
 deps=[];observations=[];extent=(1920,1080)
 doc=cc.load_graph(path);film=comp.read(doc,observe_source=deps.append,observe_budget=observations.append)
 need(len(film.clips)==13 and film.end==7346087 and len(deps)==14,'exact current clock/source census')
 need(all(PINS.get(dep.name)==dep.sha256 for dep in deps),'unexpected source dependency')
 atlas=whole.overlay_atlas(film,extent)
 resources,params,init,frames,roots,shaders,max_sdf=whole.lower_program(doc,film,atlas,extent,observe_budget=observations.append)
 flags=nwp.linked_film_flags(params,mixed_glare=film.glare is not None)
 costs=Counter();counts=Counter()
 for p in params:
  counts[p.type]+=1
  costs[p.type]+=40+len(p.value)+sum(len(s.encode('utf-8')) for s in (p.name,p.type,p.phase,p.timeline_interpolation))
 parm=nwp.parameter_section_bytes(params);need(6+sum(costs.values())==parm,'PARM cost arithmetic')
 return dict(scope='retrospective portable stock FHD lowering only',master_sha256=PINS[path.name],extent=list(extent),clip_count=len(film.clips),end_tick=film.end,
             source_reads=len(deps),source_bytes=sum(d.size for d in deps),sources=[dict(name=d.name,bytes=d.size,sha256=d.sha256) for d in deps],
             parameter_section_bytes=parm,parameter_bound=nwp.MAX_LINKED_FILM_PARAMETER_BYTES if flags&nwp.LINKED_FILM_EXTENSION_FLAG else nwp.MAX_SECTION_BYTES,
             parameter_types=dict(counts),parameter_record_bytes_by_type=dict(costs),linked_flags=flags,
             record_counts=dict(RES=len(resources),PARM=len(params),INIT=len(init),FRAM=len(frames),RSIG=len(roots),SHDR=len(shaders)),
             declared_resource_bytes=sum(r.size_bytes for r in resources),resource_kinds=dict(Counter(r.kind for r in resources)),maximum_sdf_scratch_bytes=max_sdf,
             source_plan_receipt_count=len(observations))

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('master',type=Path);p.add_argument('--write',type=Path);a=p.parse_args()
 result=census(a.master)
 if a.write:
  with a.write.open('x',encoding='utf-8') as out:out.write(json.dumps(result,sort_keys=True,indent=2)+'\n')
 else:need(result==json.loads((HERE/'current_master_budget.json').read_text(encoding='utf-8')),'current master baseline differs')
 print(json.dumps({key:result[key] for key in ('scope','parameter_section_bytes','parameter_bound','record_counts','declared_resource_bytes','maximum_sdf_scratch_bytes','source_plan_receipt_count')},sort_keys=True))
