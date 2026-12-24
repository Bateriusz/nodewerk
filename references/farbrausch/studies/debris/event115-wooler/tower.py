"""One independent selected source tower wall cohort on actual Event115 clock."""
from argparse import ArgumentParser
from hashlib import sha256
from math import dist,isfinite
from pathlib import Path
import json,sys

import nw03_compiler as cc,nw13_film as film,nw13_scene as sc,nw13_render as rend
import nw20_composition as cp,nw20_whole_film as whole
from film_wire_numeric import fp32

BASE='90adb787f75b55013fcf49142006c1c2ff70e86259d18f894baf540a8fe8ca94'
BRANCH=(2496,2494,2493,2491,2489,2486,2239,2238,2234,2232,2228,2218,2198,2176,13635,13633,13629,13623,13600,13588,13574)

def need(ok,error):
    if not ok: raise ValueError(error)


def authority(a):
    source=a.source.read_bytes()
    need(sha256(source).hexdigest()=='0e12c5a445e076f116b01861bd09ed1ea3447ab7f442eed5acab7914873441ee', 'wrong pinned Event115 author parser')
    src=source.decode();i=src.index('F=e[\'F\']');namespace={};original=sys.argv
    try:
        sys.argv=[original[0],'--repo',str(a.repo),'--inputs',str(a.inputs),'--out',str(a.out)]
        exec(compile(src[:i],str(a.source),'exec'),namespace)
    finally: sys.argv=original
    e=namespace['e'];proof=[]
    for name in e['NAMES']:
        o,c,rows,keys,live,animals=e['authority']((a.inputs/name).read_bytes(),name)
        need(all(y in c(x) for x,y in zip(BRANCH,BRANCH[1:])), 'wrong true chosen source branch')
        need(rows[115][0][:3]==(2496,576<<16,600<<16) and rows[115][2]==(0,0x3f800000,0), 'wrong original timeline')
        F=e['F']; words=lambda k:o[k][3];f=lambda k:tuple(map(F,words(k)))
        need((o[2218][0][0],o[2198][0][0],o[13623][0][0],o[13574][0][0])==(0xc2,0xc2,0x95,0x81), 'exact Scene Multiply/Mesh Multiply/Cube methods')
        need(f(2491)==(1,1,1,0,0,0,48,0,0) and f(2234)==(1,1,1,0,0,0,9,0,0) and f(2228)==(1,1,1,0,.25,0,12,0,18), 'actual origin and quarter-turn differ')
        need(f(2218)[:9]==(1,1,1,0,0,0,32,0,0) and words(2218)[9]==2, 'two distinct original groups')
        s=F(0x3f7d70a4)
        need(f(2198)[:9]==(s,s,s,0,0,0,0,48.75,0) and words(2198)[9]==3 and not words(2176), 'exact vertically stacked source offsets')
        need(f(13633)==(0,1.25,1.25,1.25,0,0,0,0,0,0) and f(13623)[:9]==(1,1,1,0,0,0,0,6.5,0) and words(13623)[9]==6 and not any(words(13623)[10:]), 'exact inherited uniform scale and six authored mesh-copy positions')
        need(words(13574)[:4]==(1,1,1,5) and f(13574)[4:]==(16,6.5,3.5,0,0,0,0,0,0), 'crease/bottom-Y does not delete any original cube face')
        need(words(13600)[-2:]==(5,5) and c(13588)==[13574,30319], 'original UV-only edge or material binding changed')
        need(animals[2493]==[((1,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(3271557120,)),((1,3,3,145,6,5,0,0),())], 'shared original X clock differs')
        need(all(o[k][0][10]==0 for k in BRANCH if k!=2493),'detected independent selected animation')
        proof.append((s,words(2477)[0],words(30319)[:11]))
    need(proof[0]==proof[1], 'source twins differ on original tower panel cohort')
    return proof[0]


def setting(raw,key):
    p='  param '+key+' ';line,=(l for l in raw.split('\n') if l.startswith(p));return line,json.loads(json.loads(line[len(p):]))


def put(raw,key,value):
    line,_=setting(raw,key)
    return raw.replace(line,'  param '+key+' '+json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)),1)


def coords(s):
    """The actual GenScene::Exec_Scene_Multiply uses identity first, then accumulated SRT."""
    for side in range(2):
        scale=1.;y=0.
        for tower in range(3):
            for row in range(6):
                center=(-69/32,fp32(y+fp32((6.5*row+3.25)*1.25*scale))/32,(18-32*side)/32)
                dims=tuple(fp32(v*1.25*scale)/64 for v in (16.,6.5,3.5))
                yield f'wooler_panel_13574_{side}_{tower}_{row}',center,dims
            y=fp32(y+fp32(48.75*scale));scale=fp32(scale*s)


def make(a,auth):
    s,ambient,_=auth
    raw=a.leaf.read_text();need(sha256(raw.encode()).hexdigest()==BASE,'wrong exact current old Event115 leaf')
    _,old=setting(raw,'scene');_,prod=setting(raw,'production');scene=json.loads(json.dumps(old))
    anchor=next(x for x in scene['objects'] if x['id']=='wooler_post_00')['transform']['position']
    # Matte stand-in only for the material response: geometry and occurrence
    # count are from original material 30319's actual closed source pieces.
    color=(.335,.306,.283);illum=[((ambient>>bit)&255)/255 for bit in (16,8,0)]
    scene['materials'].append(dict(id='panel_matte_30319',base_color=[*color,1.],roughness=1.,specular=0.,metallic=0.,emission=[a*b for a,b in zip(color,illum,strict=True)]))
    recipes={}; transforms={}
    for name,p,half in coords(s):
        geom='wooler_tower_panel_'+name.split('_')[-2]
        if geom in recipes:need(recipes[geom]==half,'shared exact scaled primitive differs')
        recipes[geom]=half; transforms[name]=p
        scene['objects'].append(dict(id=name,geometry=geom,material='panel_matte_30319',parent='wooler_post_00',
                                     transform=dict(position=[x-y for x,y in zip(p,anchor,strict=True)],rotation=[0,-90,0])))
    need(len(transforms)==36 and len(recipes)==3 and scene['objects'][:24]==old['objects'], 'existing original source layer or occurrence count changed')
    material_policy=prod['point_shadow_casters']
    need(material_policy['exclude']==[] and material_policy['lights']==['point_2478'],'prior author policy differs')
    material_policy['exclude']=list(transforms)
    text=put(put(raw,'scene',scene),'production',prod);last=next(x for x in text.split('\n') if x.startswith('  input geometry ')).split()[-1];previous=last
    code=''
    for i,(ident,half) in enumerate(recipes.items()):
        code+=f'node {ident} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(str(v) for v in half)+'\n'
        bank=f'wooler_tower_library_{i}';code+=f'node {bank} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {previous}\n  input b {ident}.out\n';previous=bank+'.out'
    text=text.replace('  input geometry '+last+'\n','  input geometry '+previous+'\n',1).replace('node image ',code+'node image ',1)
    need(setting(text,'production')[1]==prod,'scope camera or material contract differs')
    return raw,text,transforms


def oracle(raw,name):
    d,errors=cc.parse_graph_text(raw,source_name=name);need(d is not None and not errors,str(errors));r,=cc._reachable_shader_roots(d)
    return film.FrameOracle(d,r)


def proof(raw,text,centers):
    before=oracle(raw,'event115-existing.nwgraph'); after=oracle(text,'event115-wall-cohort.nwgraph')
    need(after.scene.duration_ticks==before.scene.duration_ticks==352549 and tuple(after.scene.objects)[:24]==tuple(before.scene.objects),'timing or old authored order changed')
    witnessed=[]
    for t in (0,60000,100000,176274,220000,290000,352548):
        c=sc.camera_state(after.scene,t);need(c==sc.camera_state(before.scene,t),'camera drift')
        before.sample(t,(960,540,961,541));after.sample(t,(960,540,961,541))
        fw=rend._normalize(c.forward);rt=rend._normalize(rend._cross(fw,c.up));u=rend._normalize(rend._cross(rt,fw));l,top,w,h=after.scene.film_camera_optics.rectangle(1920,1080)
        for name,position in centers.items():
            v=tuple(row[3] for row in sc.world_matrix(after.scene,name,t)[:3]); expected=(position[0]+4*t/352549,*position[1:]);need(dist(v,expected)<1e-12,'incorrect inherited actual X movement')
            d=tuple(x-y for x,y in zip(v,c.position,strict=True));depth=rend._dot(d,fw)
            if depth<=c.near:continue
            x=l+(1+rend._dot(d,rt)/(depth*c.vertical_tangent*c.aspect))*w/2-.5
            y=top+(1-rend._dot(d,u)/(depth*c.vertical_tangent))*h/2-.5
            for dx,dy in ((0,0),(-8,0),(8,0),(0,-8),(0,8),(-22,0),(22,0),(0,-22),(0,22)):
                xx,yy=round(x)+dx,round(y)+dy
                if not(l<=xx<l+w and top<=yy<top+h):continue
                X=(2*(xx-l+.5)/w-1)*c.vertical_tangent*c.aspect;Y=(1-2*(yy-top+.5)/h)*c.vertical_tangent
                ray=rend._normalize(tuple(a+X*b+Y*j for a,b,j in zip(fw,rt,u,strict=True)));v=rend._dot(ray,fw);start=c.near/v
                o=tuple(a+start*b for a,b in zip(c.position,ray,strict=True));hit=after.renderer.trace(o,ray,max_distance=c.far/v-start)
                if hit is None or hit.object_id not in centers:continue
                crop=(xx,yy,xx+1,yy+1);_,depth_new,_=after.sample(t,crop);_,depth_old,_=before.sample(t,crop)
                if isfinite(depth_new[0]) and (not isfinite(depth_old[0]) or depth_new[0]<depth_old[0]-1e-4):
                    witnessed.append(dict(tick=t,pixel=[xx,yy],actual_new_owner=hit.object_id,depth=depth_new[0],previous_depth=depth_old[0] if isfinite(depth_old[0]) else None));break
            else:continue
            break
    need(len(witnessed)>=2,'no actual camera-visible distinct wall contribution')
    name='event115-tower-wall-cohort.nwgraph';sha=sha256(text.encode()).hexdigest();_,_,d,source=cp._linked_graph(lambda *unused:text.encode(),name,1920,1080)
    need(d==352549 and source=={'graph':sha},'stock saved cohort fails admission')
    clip=cp.Clip('wooler_tower','Wooler selected tower wall',name,0,d,0,text,source)
    _,prepared,shaders,_=whole.scene_program(clip,0,16,1)
    need([s.entry_point for s in shaders]==['CSMain','FilmPrepare','FilmRefit'],'wrong real stock linked source roles')
    return dict(graph_sha256=sha,base_leaf_sha256=BASE,source_window=[8461166,8813715],scene_occurrence_chain=BRANCH,material_source_owner=30319,emitted_source_pieces=len(centers),camera_positive_vs_old=witnessed,
                prepared_bytes=prepared,roles=[c.entry_point for c in shaders],scope='selected moving authored tower wall, explicitly matte and receiver-only; no unrelated tower caps, window/detail material, road/grid/sky, parity or master proof')


def main():
    t=ArgumentParser()
    for n in ('repo','leaf','inputs','source','out'):t.add_argument('--'+n,type=Path,required=True)
    a=t.parse_args();old,graph,centers=make(a,authority(a));verified=proof(old,graph,centers);a.out.write_text(graph);print(json.dumps(verified,indent=2,sort_keys=True))
if __name__=='__main__':main()
