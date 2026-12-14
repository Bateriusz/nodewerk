"""Neutral RDL8 full geometry and analytic stable-pixel preflight expectations."""
from hashlib import sha256
from itertools import product
import json
from math import floor, hypot
import struct

from retained_composition_proof_source import EXTENT
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_static_group as groups
import nwp_retained_geometry_recipe as geometry
from channels15_reference import hard_pixel


def write(path,value):
    path.write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+'\n',encoding='utf8',newline='\n')


def centered_cube(model, tick):
    stage,=model['stages']
    clock=model['clock']
    assert (clock['numerator'],clock['denominator'],clock['offset'],clock['remainder'])==(1,1,0,0)
    assert stage['scale']==(1,1,1) and stage['rotation_turns']==(0,0,0)
    term,=stage['terms']
    assert term['phase']==dict(multiply=1,add=0,repeat=False) and term['keys'][0]==(0,(0,0,0))
    p=min(1,tick/clock['span'])
    return tuple(orig + p*delta*term['gain'] for orig,delta in zip(stage['translation'],term['keys'][1][1],strict=True))


def screen(x,y,z):
    w,h=EXTENT
    return (w*(.5+.5*x/(z+12)), h/2-w*y/(2*(z+12)))


def point_on_plane(pixel,z):
    w,h=EXTENT
    x,y=pixel
    return ((x+.5-w/2)*2*(z+12)/w,(h/2-y-.5)*2*(z+12)/w,z)


def cube_box(center):
    x,y,z=center
    a,b=screen(x-.375,y+.375,z-.375)
    c,d=screen(x+.375,y-.375,z-.375)
    return (a,b,c,d)


def interior(pixel,box):
    x,y=(v+.5 for v in pixel)
    a,b,c,d=box
    return min(x-a,y-b,c-x,d-y)


def distance_to(box,pixel):
    a,b,c,d=box
    x,y=(v+.5 for v in pixel)
    return max(a-x,x-c,b-y,y-d)


def segment_box(start,end,bounds):
    """Independent straight-ray box clearance, truncated before self-hit."""
    lo,hi=0.,.999
    for a,b,(lower,upper) in zip(start,end,bounds,strict=True):
        step=b-a
        if step==0:
            if not lower<=a<=upper:
                return False
        else:
            x,y=sorted(((lower-a)/step,(upper-a)/step))
            lo,hi=max(lo,x),min(hi,y)
            if lo>hi:
                return False
    return lo<=hi


def attenuation(point, origin, distance):
    axis=[min(31,max(0,32*(.5+(a-b)/(2*distance))-.5)) for a,b in zip(point,origin,strict=True)]
    ix=[floor(x) for x in axis]
    frac=[x-i for x,i in zip(axis,ix,strict=True)]
    total=0.
    for bits in product((0,1),repeat=3):
        cell=[min(31,i+b) for i,b in zip(ix,bits,strict=True)]
        length=sum(((p-16)/15)**2 for p in cell)
        coeff=1.
        for f,b in zip(frac,bits,strict=True):
            coeff*=f if b else 1-f
        total+=coeff*round(max(1-length,0)*255)/255
    return total


def texel(image,x,y):
    return tuple((v>>7)/255 for v in hard_pixel(image,x%image['width'],y%image['height'])[:3])


def point_sample(image,uv):
    w,h=(image[k] for k in ('width','height'))
    u,v=uv
    return texel(image,floor(u*w),floor(v*h))


def linear_level0(image,uv):
    w,h=(image[k] for k in ('width','height'))
    u,v=(uv[0]*w-.5,uv[1]*h-.5)
    x,y=floor(u),floor(v)
    fx,fy=u-x,v-y
    rgba=[0.,0.,0.]
    for a,b in product((0,1),repeat=2):
        scale=(fx if a else 1-fx)*(fy if b else 1-fy)
        for i,value in enumerate(texel(image,x+a,y+b)):
            rgba[i]+=scale*value
    return rgba


def code(x):
    return floor(max(0,min(1,x))*255+.5)


def lit_rgb(point,lights,tex,shadow_blockers):
    rgb=[code(.125)/255]*3
    for light in lights:
        origin=light['position']
        if light['shadow']:
            assert not any(segment_box(origin,point,[(lo-.0625,hi+.0625) for lo,hi in box])
                           for box in shadow_blockers)
        axis=tuple(a-b for a,b in zip(origin,point,strict=True))
        diffuse=max(0,-axis[2]/hypot(*axis))*attenuation(point,origin,light['range'])*light['gain']
        rgb=[code(c+min(1,max(0,diffuse*d)))/255 for c,d in zip(rgb,light['rgb'],strict=True)]
    return [code(c*t) for c,t in zip(rgb,tex,strict=True)]


def geometry_rows(group):
    tables=groups.tables_for_group(group)
    if group.get('deformed'):
        _,evaluated=geometry.evaluate_deformed_group(tables,measure=True)
        for (instance,face),lane in zip(tables['TriangleFace'],tables['TriangleCorners'],strict=True):
            start,_,_=tables['FaceIndex'][face]
            point,uv,normal=evaluated[instance]
            for i in lane:
                key=tables['Corner'][start+i]
                yield (*point[key],*normal[key],*uv[key][:2])
    else:
        for placement in group['placements']:
            proto,=(p for p in group['prototypes'] if p['id']==placement['prototype'])
            for face,cell in enumerate(groups.topology(proto)):
                point,uv,normal=groups.evaluate_face(proto,face,cell,placement['steps'],group['transform'])
                for lane in range(2,len(point)):
                    for i in (0,lane-1,lane):
                        yield (*point[i],*normal[i],*uv[i][:2])


def extent(positions):
    return tuple((min(p[i] for p in positions),max(p[i] for p in positions)) for i in range(3))


def geometry_reference(scene, output):
    rows=[tuple(geometry_rows(g)) for g in scene.assembly]
    output.mkdir(exist_ok=False)
    current=tuple(row for arm in rows for row in arm)
    (output/'vertices.bin').write_bytes(b''.join(struct.pack('<8f',*row) for row in current))
    (output/'indices.bin').write_bytes(b''.join(struct.pack('<I',i) for i in range(len(current))))
    assert tuple(len(arm) for arm in rows)==tuple(row[4] for row in scene.plan.geometries)
    return rows


def derive(source, output):
    documents=[compiler.load_graph(source/f'{arm}.nwgraph') for arm in ('a','b')]
    scenes=[retained.read(doc) for doc in documents]
    images={i:json.loads(documents[0].nodes[f'image{i}'].params['recipe'][0]) for i in (2,3)}
    rows=geometry_reference(scenes[0],output)
    assert all(tuple(geometry_rows(g))==rows[i] for i,g in enumerate(scenes[1].assembly))
    deformed=[extent([r[:3] for r in rs]) for rs in rows[:2]]
    entries=[]
    centers={}
    for arm,index,tick in (('a0',0,0),('a800',0,800),('b800',1,800)):
        scene=scenes[index]
        lights=scene.lights['rows']
        models=[centered_cube(model,tick) for model in scene.models[1:]]
        centers[arm]=models
        boxes=[cube_box(c) for c in models]
        own=[]
        for i,(center,box) in enumerate(zip(models,boxes,strict=True)):
            cx,cy,_=center
            sample=screen(cx + .075,cy,-.375)
            p=tuple(map(floor,sample))
            x,y,z=point_on_plane(p,-.375)
            uv=(.5+(x-cx)/.75,.5-(y-cy)/.75)
            texture=linear_level0(images[2],uv)
            alternate=point_sample(images[2],uv)
            geometry_margin=interior(p,box)
            assert geometry_margin>2
            assert all(distance_to(second,p)>2 for j,second in enumerate(boxes) if j!=i)
            footprint_margin=min(distance_to(second,p) for j,second in enumerate(boxes) if j!=i)
            other_boxes=[tuple((v-.375,v+.375) for v in c) for j,c in enumerate(models) if j!=i]
            blockers=deformed+other_boxes
            expected=lit_rgb((x,y,z),lights,texture,blockers)
            alt_rgb=lit_rgb((x,y,z),lights,alternate,blockers)
            derivative=8*2*11.625/EXTENT[0]/.75
            assert derivative<1
            own.append(dict(model=i+1,pixel=p,expected_rgb8=expected,point_instead_rgb8=alt_rgb,
                            box_px=box,geometry_margin_px=geometry_margin,other_footprint_margin_px=footprint_margin,
                            uv=uv,texel_derivative=derivative))
        entries.append(dict(arm=arm,palette=own))
    for i,(first,next_) in enumerate(zip(centers['a0'],centers['a800'],strict=True)):
        assert abs(screen(*first)[1]-screen(*next_)[1])>2
    a,b=entries[1]['palette'][0],entries[2]['palette'][0]
    assert a['pixel']==b['pixel'] and max(abs(x-y) for x,y in zip(a['expected_rgb8'],b['expected_rgb8'],strict=True))>=16
    shifted=[e['palette'][2] for e in entries[1:]]
    assert shifted[0]['pixel']!=shifted[1]['pixel']
    assert distance_to(shifted[1]['box_px'],shifted[0]['pixel'])>2
    assert distance_to(shifted[0]['box_px'],shifted[1]['pixel'])>2
    # At the back of the enclosing front-culled box this ray avoids every live
    # geometry. The sample is deliberately inside a point texel, within the
    # neighboring linear footprint, and away from face or geometry edges.
    p=(815,588)
    x,y,z=point_on_plane(p,16)
    assert max(abs(x),abs(y))<16
    for arm in centers.values():
        blockers=deformed+[tuple((v-.375,v+.375) for v in center) for center in arm]
        assert not any(segment_box((0,0,-12),(x,y,z),box) for box in blockers)
    uv=(.5-x/32,.5-y/32)
    texture=point_sample(images[3],uv)
    linear=linear_level0(images[3],uv)
    shell=dict(pixel=p,uv=uv,expected_rgb8=[code(.5*x) for x in texture],linear_instead_rgb8=[code(.5*x) for x in linear],
               edge_margin_px=min(16-abs(x),16-abs(y))*EXTENT[0]/56)
    assert shell['edge_margin_px']>2
    assert max(abs(x-y) for x,y in zip(shell['expected_rgb8'],shell['linear_instead_rgb8'],strict=True))>4
    assert all(any(abs(a-b)>4 for a,b in zip(p['expected_rgb8'],p['point_instead_rgb8'],strict=True))
               for p in entries[1]['palette'])
    case_summary=dict(arms=entries,centers=centers,shell=shell,frame_ticks={'a':[0,800],'b':[800],'linked':[800,2400,4000]},
        exactly_equal_frame_groups=[['a:800','linked:800','linked:4000'],['b:800','linked:2400']],
        third_light_rgb8_delta=[a-b for a,b in zip(a['expected_rgb8'],b['expected_rgb8'],strict=True)],
        geometry_sizes=[len(r) for r in rows],expected_present_alpha=1,color_absolute_code_tolerance=2,
        independent_geometry_bounds=deformed,source={arm:sha256((source/f'{arm}.nwgraph').read_bytes()).hexdigest()
                       for arm in ('a','b','linked')},capture_bytes=6*EXTENT[0]*EXTENT[1]*16)
    write(output/'reference.json',case_summary)
    return case_summary
