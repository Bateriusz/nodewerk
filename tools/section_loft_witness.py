"""Reproduce the two-view comparison for the curved ceramic control (optional NumPy/Pillow/SciPy).

The ordinary CPU film render is untouched. Independent closed ring triangles
only supply a silhouette/flat-normal reference; no triangle or photograph is
ever emitted to the graph/package. Benchmark genuine stock CSG fields separately.
"""
import argparse
import collections
import itertools
import json
import math
from pathlib import Path
import statistics
import time

import numpy as np
from PIL import Image,ImageDraw
from scipy.spatial import ConvexHull
import nw03_compiler as compiler
import nw13_film as film
import nw13_geometry as geometry
import nw13_scene
import section_loft as loft
from section_loft_proof import CONTROL


def sampled_mesh(profile, intervals, sides):
    ys=[(1.-j/intervals)*a+j/intervals*b for a,b in zip(profile.knots,profile.knots[1:]) for j in range(intervals)]
    rings=[]
    for y in [*ys,profile.knots[-1]]:
        cx,cz,rx,rz=profile.at(y)
        rings.append([(cx+rx*math.cos(a*math.tau/sides),y,cz+rz*math.sin(a*math.tau/sides)) for a in range(sides)])
    polys=[]
    for i in range(len(rings)-1):
        for j in range(sides):
            k=(j+1)%sides
            a,b,c,d=rings[i][j],rings[i][k],rings[i+1][j],rings[i+1][k]
            polys.extend(((a,c,b),(b,c,d)))
    for j in range(1,sides-1):polys.extend(((rings[0][0],rings[0][j],rings[0][j+1]),
                                               (rings[-1][0],rings[-1][j+1],rings[-1][j])))
    return np.array(polys),np.array(rings)


def independent_mask(tri,camera,width,height):
    f=np.array(camera.forward);f/=np.linalg.norm(f);r=np.cross(f,camera.up);r/=np.linalg.norm(r)
    up=np.cross(r,f);tan=math.tan(math.radians(camera.fov_degrees)*.5)
    delta=tri-camera.position;z=delta@f
    if np.min(z)<=0:raise ValueError("control mesh outside camera near plane")
    xy=np.stack(((.5+.5*(delta@r)/(z*tan*width/height))*width,(.5-.5*(delta@up)/(z*tan))*height),-1)
    cover=np.zeros((height,width),bool);depth=np.full(cover.shape,np.inf);normals=np.zeros((height,width,3))
    fn=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);fn/=np.linalg.norm(fn,axis=1)[:,None]
    for i,(a,b,c) in enumerate(xy):
        mn=np.maximum(np.ceil(np.min((a,b,c),0)-.5).astype(int),(0,0))
        mx=np.minimum(np.floor(np.max((a,b,c),0)-.5).astype(int),(width-1,height-1))
        if np.any(mx<mn):continue
        y,x=np.mgrid[mn[1]:mx[1]+1,mn[0]:mx[0]+1];x=x+.5;y=y+.5
        sides=[(d[0]-e[0])*(y-e[1])-(d[1]-e[1])*(x-e[0]) for e,d in ((a,b),(b,c),(c,a))]
        fill=(np.minimum.reduce(sides)>=0)|(np.maximum.reduce(sides)<=0)
        sl=np.s_[mn[1]:mx[1]+1,mn[0]:mx[0]+1];cover[sl]|=fill
        area=(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
        if abs(area)<1e-11:continue
        inv=(sides[1]/z[i,0]+sides[2]/z[i,1]+sides[0]/z[i,2])/area
        d=np.divide(1.,inv,out=np.full_like(inv,np.inf),where=inv>0.)
        better=fill&(d<depth[sl])
        depth[sl][better]=d[better];normals[sl][better]=fn[i]
    return cover,normals


def stock_csg(rings):
    """Union of convex slabs, each made of actual stock oriented finite boxes."""
    seq=itertools.count()
    def g(op,p,*cs):return dict(id='s'+str(next(seq)),operator='nw.geom.'+op,version='1.0.0',parameters=p,children=list(cs))
    def tree(op,x):
        if len(x)==1:return x[0]
        m=len(x)//2;return g(op,{},tree(op,x[:m]),tree(op,x[m:]))
    solids=[]
    for first,last in zip(rings,rings[1:]):
        pts=np.concatenate((first,last));center=pts.mean(0);hh=4*np.max(np.linalg.norm(pts-center,axis=1));planes={}
        for *norm,d in ConvexHull(pts).equations:
            key=tuple(round(float(x),9) for x in (*norm,d))
            if key in planes:continue
            n=np.array(norm);a=math.degrees(math.asin(n[2]));b=math.degrees(math.atan2(-n[0],n[1]))
            q=g('box',{'half_extents':[float(hh)]*3})
            if abs(a)>1e-8:q=g('rotate',{'axis':'x','degrees':a},q)
            if abs(b)>1e-8:q=g('rotate',{'axis':'z','degrees':b},q)
            offset=center+n*(-d-n.dot(center)-hh)
            planes[key]=g('translate',{'offset':offset.tolist()},q)
        solids.append(tree('intersection',list(planes.values())))
    root=tree('union',solids)
    return root,next(seq)


def run(out):
    doc=compiler.load_graph(CONTROL);root,=compiler._reachable_shader_roots(doc)
    rows=doc.nodes['vessel_sections'].params['sections'][0];p=loft.parse(rows)
    width,height=160,90
    prod=json.loads(root.params['production'][0]);prod['rendering'].update(width=width,height=height)
    root.params['production']=[json.dumps(prod,separators=(',',':'),sort_keys=True)]
    doc.settings.update(nw05_output_width=str(width),nw05_output_height=str(height))
    x=film.FrameOracle(doc,root);mesh,rings=sampled_mesh(p,5,32);metrics=[];imgs=[]
    for tick in (0,7200):
        hits=[];original=x.renderer.trace
        def recorded(*a,**kw):
            hit=original(*a,**kw)
            if not kw.get('ignore'):hits.append([*hit.normal,1.] if hit else [0.,0.,0.,0.])
            return hit
        x.renderer.trace=recorded
        rgba=x.render(tick)
        x.renderer.trace=original
        img=Image.fromarray(np.rint(255*np.clip(np.array(rgba).reshape(height,width,4)[:,:,:3],0,1)).astype(np.uint8))
        a0=np.array(hits).reshape(height,width,4);actual=a0[:,:,3]>0;na=a0[:,:,:3]
        ref,nr=independent_mask(mesh,nw13_scene.camera_state(x.scene,tick),width,height)
        overlay=np.zeros((height,width,3),np.uint8)
        overlay[actual&ref]=[160,180,185];overlay[actual&~ref]=[255,171,31];overlay[~actual&ref]=[62,183,242]
        numeric={'tick':tick,'loft_pixels':int(actual.sum()),'reference_pixels':int(ref.sum()),
                 'silhouette_iou':round(np.count_nonzero(actual&ref)/np.count_nonzero(actual|ref),5)}
        if numeric['silhouette_iou']<.985:raise ValueError(f'control silhouette disagrees: {numeric}')
        intersection=actual&ref
        dots=np.einsum('ijk,ijk->ij',na,nr);difference=np.degrees(np.arccos(np.clip(dots[intersection],-1,1)))
        numeric['flat_vs_gradient_normal_angle_deg_p50_p95']=[round(float(t),3) for t in np.percentile(difference,[50,95])]
        def normal_image(data,mask):
            dst=np.zeros((height,width,3),np.uint8);dst[mask]=np.rint((data[mask]+1)*127.5).clip(0,255).astype(np.uint8)
            return Image.fromarray(dst)
        metrics.append(numeric);imgs.extend((img,Image.fromarray(overlay),normal_image(na,actual),normal_image(nr,ref)))
    q=Image.new('RGB',(width*4,(height+20)*2),'#141b20');d=ImageDraw.Draw(q)
    for i,img in enumerate(imgs):
        xx=(i%4)*width;yy=(i//4)*(height+20);q.paste(img,(xx,yy))
        d.text((xx+4,yy+height+3),['Common | '+['front','high'][i//4],'ring mask overlap','section gradient normals','flat triangle normals'][i%4],fill='white')
    out.mkdir(parents=True,exist_ok=True);q.save(out/'two-views.png')
    stock,count=stock_csg(rings)
    query=[(float(v[0]),float(v[1]),float(v[2])) for v in rings[1:-1:2,::6,:].reshape(-1,3)]
    def measured(fn):
        t=[]
        for _ in range(3):
            start=time.process_time();values=[fn(v) for v in query];t.append(time.process_time()-start)
        return statistics.median(t),values
    stock_s,sv=measured(lambda v:geometry.evaluate_node(stock,v));new_s,nv=measured(p.field)
    if max(map(abs,sv))>.00001 or max(map(abs,nv))>.00001:raise ValueError('station sample positions differ')
    receipt=dict(raster=[width,height],views=metrics,stock_nodes=count,loft_nodes=1,
                 reference_triangles=len(mesh),field_queries=len(query),stock_field_cpu_s=round(stock_s,6),loft_field_cpu_s=round(new_s,6))
    (out/'two-views.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    return receipt
if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('output',type=Path)
    print(json.dumps(run(a.parse_args().output),indent=2))
