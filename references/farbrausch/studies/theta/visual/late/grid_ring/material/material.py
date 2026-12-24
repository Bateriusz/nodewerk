"""One original Gen12 ring material snapshot, with the six frustum-relevant original lights."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'texture'))
import inspect_grid as study
from inspect_grid import compiler,retained,require
import nw06_retained_composition_layout as layout
import nw06_retained_layout as abi

def visible_lamps(cam,rows):
    """Certify omitted source light spheres are wholly outside at this frozen sample."""
    p,y,r=(q*math.tau for q in cam['rotation_turns'])
    require(r==0,'unexpected camera roll')
    right=(math.cos(y),0,-math.sin(y)); fwd=(math.cos(p)*math.sin(y),-math.sin(p),math.cos(p)*math.cos(y))
    def dot(a,b):return sum(x*z for x,z in zip(a,b))
    tan=1/cam['zoom']; norm=math.hypot(1,tan)
    selected=[];omitted={}
    for row in rows:
        center=study.native(row['position']); rel=[x-z for x,z in zip(center,cam['position'])]
        d=dot(rel,fwd); side=(tan*d-abs(dot(rel,right)))/norm; margin=-min(side,d)-16*row['range']
        # Even allow two full texels per axis on a 32^3 attenuation volume,
        # plus matrix rounding reserve. No pruned source reaches the plane.
        reserve=(4*math.sqrt(3)/31)*(16*row['range'])+.001
        if margin>reserve:omitted[row['id']]=margin
        else:selected.append(row)
    require(len(selected)==6 and {x['id'] for x in selected}=={f'point_{owner}_{i}' for owner in (1795,1797) for i in (1,2,3)},
            'unexpected source-visible lamp set')
    return selected,omitted

def graph(source):
    raw=source.read_bytes()
    doc,errors=compiler.parse_graph_text(study.graph(source));require(not errors,'base primary surface')
    render=doc.nodes['render']
    def rget(k):return json.loads(render.params[k][0])
    def prop(n,k,v):n.params[k]=[json.dumps(v,allow_nan=False,separators=(',',':'))]
    camera=rget('camera')['keys'][0]
    name,links,m=study.parameters(raw,181816,0xd0)
    require(name=='mat.grid' and len(m)==64 and m[48:54]==(15,0,0,0x42000000,0xffffffff,0xff000000)
            and links==['tex.grid','','','','','','tex.griddark'] and
            m[4:8]==(0x1002,0,0,0) and m[8:21]==(0,0,0,0x10,0,0,0,0,0,0,0,0,0)
            and m[24]==0x3f800000 and m[0]==0,'not the original pass mask, material, sampler or cull')
    all_rows,strobo,pulse=study.gen12_lights.light_inputs(raw)
    keep,omitted=visible_lamps(camera,all_rows)
    lamps=rget('lights'); lamps['rows']=[]
    for l in keep:
        _,owner,i=l['id'].split('_');lamps['rows'].append(dict(id=int(owner)*10+int(i),position=study.native(l['position']),
            rgb=[c/255 for c in study.gen12_lights.color(l,strobo,pulse,0)],gain=l['intensity'],range=16*l['range'],shadow=l['shadow']))
    geo=json.loads(doc.nodes['mesh'].params['recipe'][0]);geo['version']=3
    doc.nodes['mesh'].version='3.0.0';prop(doc.nodes['mesh'],'recipe',geo)
    render.version='12.0.0';render.inputs={'geometry_0':('mesh','out'),'image_0':('pattern','out'),'model_0':('motion','out')}
    del render.params['receiver_materials'],render.params['sampling']
    # TEX0/SET at unit UV scale, no other base combiner inputs. RGB(109) in Color0 is not consumed.
    material=dict(id=1553,role='lit_mul2',image=0,base_rgb=[0]*3,post_rgb=[1]*3,sampling='uv0_wrap_trilinear_v1',cull='back')
    prop(render,'surface_program',dict(version=1,materials=[material],
         batches=[dict(geometry=0,material=1553,models=[0],casts_shadow=True)]))
    prop(render,'lights',lamps)
    return compiler.emit_semantic_graph_text(doc),omitted

def validate(text):
    doc,err=compiler.parse_graph_text(text);require(not err and not compiler.validate_graph_document(doc),'stock graph')
    s=retained.read(doc)
    require(s.version==8 and len(s.assembly)==len(s.image)==len(s.batches)==len(s.models)==len(s.materials)==1
            and s.assembly[0]['triangles']==1020 and len(s.assembly[0]['placements'])==85,'unexpected draw owners')
    mat,=s.materials;b,=s.batches
    require((mat.ident,mat.role,mat.sampler,mat.cull,mat.base_rgb,mat.post_rgb)==(1553,layout.LIT,layout.TRILINEAR,
            layout.BACK,(0.,0.,0.),(1.,1.,1.)) and b.casts_shadow and s.shadow_mask==7,'material/lighting mismatch')
    require([d[abi.ROLE] for d in s.plan.draws].count(abi.SHADOW_ROLE)==18 and len(s.plan.draws)==26,
            'three point shadow maps, six lights, base and post')
    program=retained.lower_program(doc)
    roles=[r.generated.entry_point for r in program.shaders]
    require('RetainedV8CameraVS' in roles and 'RetainedV8PostPS' in roles,'material not lowered')
    return len(roles),len(s.plan.draws),s.plan.header

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args();text,omitted=graph(a.source);roles,draws,head=validate(text)
    from material_controls import check
    err=check(compiler.parse_graph_text(text)[0],a.source,omitted)
    if a.out:
        with a.out.open('x',encoding='utf-8',newline='\n') as f:f.write(text)
    print(f'{roles} source roles; {draws} draws; max corner delta {err:.9g}; {omitted=}; sha256={hashlib.sha256(text.encode()).hexdigest()}')
