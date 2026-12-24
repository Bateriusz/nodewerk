"""Small bounded source, stock FHD and ownership controls for the Event82 study."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
import event82 as e


def set_param(text,key,value):
    prefix='  param '+key+' '
    token=json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False))
    return '\n'.join(prefix+token if v.startswith(prefix) else v for v in text.split('\n'))


def run(repo,inputs,frozen):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as compiler
    import nw13_film as film
    import nw13_scene as scenes
    import nw20_composition as comp
    import nw20_whole_film as whole
    import film_camera_optics as optics
    import film_finite_receivers as receiver
    import film_point_shadow_casters as casters
    leaf_text=e.entry(repo,inputs)
    e.need(leaf_text.encode()==frozen.read_bytes(),'unexpected frozen graph change')
    annex_scene=e.read_param(leaf_text,'scene')
    placements=[o for o in annex_scene['objects'] if o['id'].startswith('annex_')]
    prior_scene=dict(annex_scene,objects=[o for o in annex_scene['objects'] if o not in placements])
    text=set_param(leaf_text,'scene',prior_scene)

    def test_graph(raw,source):
        d,diag=compiler.parse_graph_text(raw,source_name=source)
        e.need(d is not None and not diag,'ordinary type parse failed')
        r,=compiler._reachable_shader_roots(d)
        return film.FrameOracle(d,r)
    ms02_centers=test_graph(text,frozen.name)
    D=ms02_centers.scene.duration_ticks
    e.need(D==352549 and len(ms02_centers.scene.objects)==109,'duration or shape count drift')
    # Full phase is an ordinary V3 path. Quantify the exact source
    # integer Buzz vs stock normalized phase; do not claim x87 identity.
    fp=lambda x:struct.unpack('<f',struct.pack('<f',x))[0]
    A,B=e.RANGE
    # Bound one new source cue's phase arithmetic only, no frame decode.
    largest=(-1,-1.)
    for i in range(D):
        original=(A+i)*147//160*65536//13496-(536<<16)
        q=fp(original/(24<<16))
        stock=fp(i/D)
        ab=abs(q-stock)
        if ab>largest[1]:largest=(i,ab)
    e.need(0<largest[1]<4.0e-6,'integer Buzz/normalized port diverges at full phase')

    def primary(v,t,x,y):
        veh=scenes.camera_state(v.scene,t)
        l,tp,w,h=v.scene.film_camera_optics.rectangle(*((1920,1080)))
        sample=v.sample(t,(x,y,x+1,y+1))
        if not (l<=x<l+w and tp<=y<tp+h):
            return None,sample[0][:3],sample[1][0]
        right=scenes._normalize(scenes._cross(veh.forward,veh.up))
        up=scenes._normalize(scenes._cross(right,veh.forward))
        a=(2*(x-l+.5)/w-1)*veh.vertical_tangent*veh.aspect
        b=(1-2*(y-tp+.5)/h)*veh.vertical_tangent
        direction=scenes._normalize(tuple(p+a*q+b*r for p,q,r in zip(veh.forward,right,up,strict=True)))
        projection=scenes._dot(direction,veh.forward)
        near=veh.near/projection
        origin=tuple(p+q*near for p,q in zip(veh.position,direction,strict=True))
        hit=v.renderer.trace(origin,direction,max_distance=min(veh.far/projection,v.renderer.max_distance)-near)
        q=sample[1][0]
        e.need((hit is None and math.isinf(q)) or
               (hit is not None and abs((hit.distance+near)*projection-q)<1e-10),
               'actual viewport vs source ray selection')
        return hit,sample[0][:3],q

    annex=test_graph(leaf_text,frozen.name)
    e.need(len(placements)==11 and len(annex.scene.objects)==120,'annex geometry count changed')
    expected_world={
        '20647_0':(1.75,2.267578125,5.6875),'20648_0':(1.625,2.1357421875,5.6875),
        '20574_0':(2.75390625,1.107421875,5.0625),'20574_1':(2.75390625,1.107421875,6.3125),
        '20590_0':(3.87890625,1.107421875,5.6875),
        '20575_0':(2.75390625,2.267578125,5.125),'20575_1':(2.75390625,2.267578125,6.25),
        '20592_0':(3.75390625,2.267578125,5.6875),
        '20593_0':(2.75390625,2.18408203125,5.6875),'20594_0':(2.75390625,2.32470703125,5.6875),
        '20600_0':(2.50390625,2.53564453125,5.421875),
    }
    world=[]
    for o in placements:
        owner=o['id']
        x,y,z=o['transform']['position']
        e.need((x,y,z)==expected_world[owner.removeprefix('annex_')],
               'annex center inherited a different source occurrence or axis')
        # Geometry support comes from the actual admitted graph cube, not the
        # published expected center, and the probe starts just above it.
        prefix='node '+o['geometry']+' '
        line=leaf_text.split(prefix,1)[1].splitlines()[1].removeprefix('  param half_extents ')
        hy=float(line.split()[1]); ray=(x,y+hy+.015625,z)
        h=annex.renderer.trace(ray,(0,-1,0)); old=ms02_centers.renderer.trace(ray,(0,-1,0))
        e.need(h is not None and h.object_id==owner and (old is None or h.distance+.01<old.distance),
               'annex bounded ownership lost')
        world.append(dict(owner=owner,start=ray,distance=h.distance,previous=old.object_id if old else 'miss'))
    hit,color,depth=primary(annex,180000,0,353)
    old,previous_rgb,previous_depth=primary(ms02_centers,180000,0,353)
    e.need(hit is not None and hit.object_id=='annex_20574_0' and abs(depth-3.192620529)<1e-8
           and old is None and math.isinf(previous_depth)
           and max(abs(a-b) for a,b in zip(color,previous_rgb,strict=True))>.15,
           'original annex wall must change the real left viewport edge')
    wrong_annex=e.read_param(leaf_text,'scene')
    for o in wrong_annex['objects']:
        if o['id'] in ('annex_20574_0','annex_20574_1'):
            o['transform']['position'][2]-=32.5/32
    wrong_annex_oracle=test_graph(set_param(leaf_text,'scene',wrong_annex),'annex-omit-z-center.nwgraph')
    aw,_,wrong_depth=primary(wrong_annex_oracle,180000,0,353)
    e.need(aw is not None and abs(wrong_depth-depth)>.9,'omitting original Z-centering did not move the ray depth')
    annex_witness=dict(tick=180000,pixel=[0,353],owner=hit.object_id,depth=depth,
                       rgb=color,previous='miss',previous_rgb=previous_rgb,
                       omitted_center=dict(owner=aw.object_id,depth=wrong_depth))

    centered=e.read_param(text,'scene')
    before_pairs=dict(centered,objects=[o for o in centered['objects']
                                        if not o['id'].startswith('ms02_pair_')])
    previous_pair_text=set_param(text,'scene',before_pairs)
    ms02_complete=test_graph(previous_pair_text,'without-ms02-centered-pairs.nwgraph')
    # Every pair still comprises two closed volumes. Test both true
    # centers in the chart, then distinguish a missed X-centering.
    for oracle in (ms02_centers,ms02_complete):
        oracle.sample(0,(24,169,25,170))
    centered_ids={o['id']:o for o in centered['objects']}
    ms02_center_world=[]
    for center,_,_,_,_,_,_,step in e.MS02_CENTERED:
        for i in (0,1):
            owner=f'ms02_pair_{center}_{i}'
            x,_,z=centered_ids[owner]['transform']['position']
            e.need(abs(z-(56+(.5-i)*step)/32)<1e-12,'wrong whole-pair X midpoint in world chart')
            ray=(x,8.,z)
            h=ms02_centers.renderer.trace(ray,(0,-1,0))
            prev=ms02_complete.renderer.trace(ray,(0,-1,0))
            e.need(h is not None and h.object_id==owner and (prev is None or h.distance+.01<prev.distance),
                   'a correctly centered source piece lost its world-space ownership')
            ms02_center_world.append(dict(start=ray,owner=owner,distance=h.distance,
                                          previous=prev.object_id if prev else 'miss'))
    ignored_center=e.read_param(text,'scene')
    strides={f'ms02_pair_{center}_{i}':step for center,_,_,_,_,_,_,step in e.MS02_CENTERED for i in (0,1)}
    for o in ignored_center['objects']:
        if o['id'] in strides:
            o['transform']['position'][2]-=strides[o['id']]/64
    wrong_centered=test_graph(set_param(text,'scene',ignored_center),'ignored-ms02-center.nwgraph')
    wrong_centered.sample(0,(24,169,25,170))
    first=ms02_center_world[0]
    wrong_hit=wrong_centered.renderer.trace(first['start'],(0,-1,0))
    e.need(wrong_hit is None or wrong_hit.object_id!=first['owner'],
           'omitting Mesh_Center did not change the first source pair')
    all_objects=e.read_param(previous_pair_text,'scene')
    before_ms02=dict(all_objects,objects=[o for o in all_objects['objects']
                                          if not o['id'].startswith('ms02_')])
    previous_ms02_text=set_param(previous_pair_text,'scene',before_ms02)
    full_candidate=test_graph(previous_ms02_text,'without-ms02.nwgraph')
    witnessed,color,depth=primary(ms02_complete,0,24,169)
    previous_ms02,previous_color,previous_depth=primary(full_candidate,0,24,169)
    e.need(witnessed is not None and witnessed.object_id=='ms02_18855'
           and depth+.01<previous_depth
           and max(abs(a-b) for a,b in zip(color,previous_color))>.03,
           'the authored MS02 side wall does not change the actual frame')
    ms02_camera=dict(tick=0,pixel=[24,169],owner=witnessed.object_id,depth=depth,color=color,
                     previous=previous_ms02.object_id if previous_ms02 else 'miss')
    ms02_world=[]
    for o in all_objects['objects']:
        if not o['id'].startswith('ms02_'):
            continue
        x,_,z=o['transform']['position']
        ray=(x,8.,z)
        h=ms02_complete.renderer.trace(ray,(0,-1,0))
        prev=full_candidate.renderer.trace(ray,(0,-1,0))
        e.need(h is not None and h.object_id==o['id'] and (prev is None or h.distance+.01<prev.distance),
               'the declared MS02 roof or wall does not own its world probe')
        ms02_world.append(dict(start=ray,owner=h.object_id,distance=h.distance,
                               previous=prev.object_id if prev else 'miss'))
    complete=e.read_param(previous_ms02_text,'scene')
    before_cluster=dict(complete,objects=[o for o in complete['objects']
                                          if not o['id'].startswith('village_')])
    previous_cluster_text=set_param(previous_ms02_text,'scene',before_cluster)
    candidate=test_graph(previous_cluster_text,'without-ms01-ms05.nwgraph')
    cluster_camera=[]
    for tick,x,y,owner,k,instance in ((0,20,295,5603,18132,1),(122500,85,294,5603,18133,1),
                                     (127500,0,527,5602,18138,0),(132500,93,522,5602,18137,1),
                                     (140000,113,506,5602,18153,1)):
        h,col,z=primary(full_candidate,tick,x,y)
        prev,pc,pz=primary(candidate,tick,x,y)
        e.need(h is not None and h.object_id==f'village_{owner}_{k}_{instance}' and z+.01<pz,
               'a distinct MS01/MS05 source box must own and change the observed sample')
        cluster_camera.append(dict(tick=tick,pixel=[x,y],owner=h.object_id,depth=z,color=col,
                                   previous=prev.object_id if prev else 'miss',
                                   max_rgb_delta=max(abs(a-b) for a,b in zip(col,pc))))
    e.need(max(row['max_rgb_delta'] for row in cluster_camera)>.01,'new cluster samples did not change RGB')
    cluster_world=[]
    for o in complete['objects']:
        if not o['id'].startswith('village_'):
            continue
        x,_,z=o['transform']['position']
        ray=(x,8.,z)
        h=full_candidate.renderer.trace(ray,(0,-1,0))
        prev=candidate.renderer.trace(ray,(0,-1,0))
        e.need(h is not None and h.object_id==o['id'] and (prev is None or h.distance+.01<prev.distance),
               'the declared MS01/MS05 roof or wall does not own its world probe')
        cluster_world.append(dict(start=ray,owner=h.object_id,distance=h.distance,
                                  previous=prev.object_id if prev else 'miss'))
    # Reproduce historical evidence in the identical pre-MS03 scene.
    # Older points can legitimately be occluded by this foreground house.
    sc=e.read_param(previous_cluster_text,'scene')
    before_ms03=dict(sc,objects=[o for o in sc['objects'] if not o['id'].startswith('ms03_')])
    legacy_text=set_param(previous_cluster_text,'scene',before_ms03)
    base=test_graph(legacy_text,'without-ms03.nwgraph')
    historical_now=[]
    wave=[(0,(440,342),'face_19625'),(58758,(20,286),'face_19627'),
          (117516,(384,342),'face_19624'),(D-1,(888,762),'road_0_1')]
    receipt=[]
    for t,(x,y),owner in wave:
        hit,col,z=primary(base,t,x,y)
        e.need(hit is not None and hit.object_id==owner,'source tower or road is not visually selected')
        receipt.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,color=col))
        after,_,nz=primary(candidate,t,x,y)
        e.need(after is not None and (after.object_id==owner or
               (after.object_id.startswith('ms03_') and nz+.01<z)),
               'a historical sample changed without a source MS03 foreground occluder')
        if after.object_id!=owner:
            historical_now.append(dict(tick=t,pixel=[x,y],previous=owner,owner=after.object_id,
                                       previous_depth=z,depth=nz))

    # Distinguish the extension from the previous 12-object study on real
    # authored camera rays. These are sample-level checks, not shot parity.
    ms03_camera=[]
    for tick,x,y,owner in ((0,180,545,'18695_0'),(0,162,129,'18712_0'),(0,313,362,'18670_1'),
                           (0,395,341,'18671_0'),(5000,73,361,'18691_0')):
        h,col,z=primary(candidate,tick,x,y)
        prev,other,pz=primary(base,tick,x,y)
        e.need(h is not None and h.object_id==f'ms03_{owner}' and z+.01<pz,
               'original MS03 occurrence must own its camera witness')
        ms03_camera.append(dict(tick=tick,pixel=[x,y],owner=h.object_id,depth=z,color=col,
                                previous=prev.object_id if prev else 'miss',
                                max_rgb_delta=max(abs(a-b) for a,b in zip(col,other))))
    e.need(max(row['max_rgb_delta'] for row in ms03_camera)>.01,'MS03 camera samples did not change RGB')
    ms03_world=[]
    for o in sc['objects']:
        if not o['id'].startswith('ms03_'):
            continue
        x,_,z=o['transform']['position']
        ray=(x,8.,z)
        h=candidate.renderer.trace(ray,(0,-1,0))
        prev=base.renderer.trace(ray,(0,-1,0))
        e.need(h is not None and h.object_id==o['id'] and (prev is None or h.distance+.01<prev.distance),
               'MS03 world-space owner is missing or misplaced')
        ms03_world.append(dict(start=ray,owner=h.object_id,distance=h.distance,
                               previous=prev.object_id if prev else 'miss'))
    # A common incorrect repeat keeps the initial translation and spins
    # only each local box. This must lose the source-authored second wall.
    local_spin=e.read_param(previous_cluster_text,'scene')
    by_id={o['id']:o for o in local_spin['objects']}
    for k in e.MS03_REPEATS:
        by_id[f'ms03_{k}_1']['transform']['position']=by_id[f'ms03_{k}_0']['transform']['position']
    wrong_spin=test_graph(set_param(text,'scene',local_spin),'ms03-wrong-local-repeat.nwgraph')
    unwitnessed,_,spin_depth=primary(wrong_spin,0,313,362)
    e.need(unwitnessed is None or (unwitnessed.object_id!='ms03_18670_1'
           and abs(spin_depth-ms03_camera[2]['depth'])>.01),'local-spin control did not remove the wall')
    sc=e.read_param(legacy_text,'scene')
    before_more=dict(sc,objects=[o for o in sc['objects'] if not o['id'].startswith('more_')])
    without_more=test_graph(set_param(text,'scene',before_more),'without-more01.nwgraph')
    # This wall enters from the right edge of the genuine selected camera.
    h,col,z=primary(base,0,1860,230)
    prior_h,prior_rgb,prior_z=primary(without_more,0,1860,230)
    e.need(h is not None and h.object_id=='more_19292' and z+.01<prior_z
           and max(abs(a-b) for a,b in zip(col,prior_rgb))>.01,
           'the new more01 shell must change the actual frame edge')
    more_camera=dict(tick=0,pixel=[1860,230],owner=h.object_id,depth=z,color=col,
                     previous=prior_h.object_id if prior_h else 'miss')
    # Bind every new rigid occurrence to an exposed world-space face.
    # This does NOT establish that all those faces are exposed to the camera.
    more_world=[]
    for o in sc['objects']:
        if not o['id'].startswith('more_'):
            continue
        x,_,z=o['transform']['position']
        if o['id']=='more_19287':
            x-=.4  # exposed lower-roof strip, not under cap 19284
        ray=(x,8.,z)
        h=base.renderer.trace(ray,(0,-1,0))
        prior_h=without_more.renderer.trace(ray,(0,-1,0))
        e.need(h is not None and h.object_id==o['id']
               and (prior_h is None or h.distance+.01<prior_h.distance),
               'the declared more01 roof/wall does not own its world witness')
        more_world.append(dict(start=ray,owner=h.object_id,distance=h.distance,
                               previous=prior_h.object_id if prior_h else 'miss'))
    before_stepped=dict(sc,objects=[o for o in sc['objects'] if not o['id'].startswith('stepped_')])
    previous=test_graph(set_param(text,'scene',before_stepped),'without-stepped-facade.nwgraph')
    # One real FHD camera ray per new source piece; all eight are exposed
    # at some point in the shot. Compare with the actual prior geometry.
    stepped=[]
    poses=[(165000,98,217,20198),(165000,136,424,20201),(172000,133,106,20184),
           (186000,235,66,20197),(193000,296,62,20200),(200000,326,67,20196),
           (214000,354,76,20199),(235000,227,74,20195)]
    for tick,x,y,source_id in poses:
        h,col,z=primary(base,tick,x,y)
        prev,other,prev_z=primary(previous,tick,x,y)
        e.need(h is not None and h.object_id==f'stepped_{source_id}' and math.isfinite(z)
               and z+.001<prev_z,
               'new source facade must own and change the observed sample')
        stepped.append(dict(tick=tick,pixel=[x,y],owner=h.object_id,depth=z,color=col,
                            previous=prev.object_id if prev else 'miss',
                            max_rgb_delta=max(abs(a-b) for a,b in zip(col,other))))
    e.need(max(row['max_rgb_delta'] for row in stepped)>.05,'no visible change vs prior study')
    # In 5733 only the vertical mesh gain differs from one. Removing it
    # changes the stepped silhouette independently of the town translation.
    unit_scene=e.read_param(legacy_text,'scene')
    for o in unit_scene['objects']:
        if o['id'].startswith('stepped_'):
            o['transform']['position'][1]/=1.125
            o['transform']['scale']=[1.,1/1.125,1.]
    unit=test_graph(set_param(text,'scene',unit_scene),'unit-height-5743.nwgraph')
    _,_,unit_depth=primary(unit,235000,227,74)
    e.need(math.isfinite(unit_depth) and abs(unit_depth-stepped[-1]['depth'])>.5,
           'incorrect unit Y scale must change the upper roof witness')
    old=dict(sc,objects=[o for o in sc['objects'] if not o['id'].startswith('town_')])
    prior=test_graph(set_param(text,'scene',old),'without-town-instances.nwgraph')
    added=[]
    poses=[(0,762,378,'town_5744_19623'),(176274,929,408,'town_5745_19623'),
           (176274,463,412,'town_5746_19623')]
    for tick,x,y,owner in poses:
        h,col,z=primary(base,tick,x,y)
        missing,other,old_z=primary(prior,tick,x,y)
        e.need(h is not None and h.object_id==owner and math.isfinite(z)
               and missing is None and math.isinf(old_z) and max(abs(a-b) for a,b in zip(col,other))>.01,
               'new town surface must replace a visible miss')
        added.append(dict(tick=tick,pixel=[x,y],owner=owner,depth=z,color=col,without='miss'))
    # The fourth address has no demonstrated camera sample. Cast an
    # independent world-space ray through its asymmetric positive-Z roof.
    for oracle in (base,prior):
        oracle.sample(0,(762,378,763,379))
    roof_ray=(5.564453125,8,5.078125)
    rh=base.renderer.trace(roof_ray,(0,-1,0))
    old_rh=prior.renderer.trace(roof_ray,(0,-1,0))
    e.need(rh and rh.object_id=='town_5741_19627' and old_rh and old_rh.object_id.startswith('road_')
           and old_rh.distance-rh.distance>1,'missing or misplaced -quarter-turn roof detail')
    # Substitute another genuine house gain, but *at the wrong source placement*.
    for o in sc['objects']:
        if o['id'].startswith('town_5744_'):
            tr=o['transform']
            ratio=1.25/1.375
            pivot=(-88/32,0,-28/32)
            tr['position']=[a+(b-a)*ratio for a,b in zip(pivot,tr['position'],strict=True)]
            tr['scale']=[1.,1.,1.]
    wrong=test_graph(set_param(text,'scene',sc),'wrong-source-house-scale.nwgraph')
    moved,col,wz=primary(wrong,0,762,378)
    e.need(moved and moved.object_id==added[0]['owner'] and abs(wz-added[0]['depth'])>.05
           and max(abs(a-b) for a,b in zip(col,added[0]['color']))>.0001,
           'copying the old scale preserved the new surface')
    pr=e.read_param(text,'production')
    pr['camera_optics']['keys']=[[t,eye,angles,1.25] for t,eye,angles,lens in pr['camera_optics']['keys']]
    unzoom=test_graph(set_param(legacy_text,'production',pr),'no-authored-zoom.nwgraph')
    unzoom_hit,_,unzoom_depth=primary(unzoom,D-1,888,762)
    e.need(abs(unzoom_depth-receipt[-1]['depth'])>.1,'stale fixed zoom indistinguishable')

    scene=e.read_param(legacy_text,'scene')
    for item in scene['objects']:
        if item['id'].startswith('face_'):
            p=item['transform']['position']
            p[0]+=50*1.25/32
            p[2]+=-39*1.25/32
    wrong_center=test_graph(set_param(text,'scene',scene),'ignored-integer-xz-center.nwgraph')
    hit,col,z=primary(wrong_center,0,440,342)
    e.need(hit is None or hit.object_id!='face_19625' or abs(z-receipt[0]['depth'])>1,
           'an omitted original Center mask looks like the same source')
    negative_center=dict(owner=hit.object_id if hit else 'empty',depth=z if not math.isinf(z) else None)
    hit,col,z=primary(base,0,960,22)
    e.need(hit is None and col==[0,0,0] and math.isinf(z),'authored 2:1 shutter aperture')
    # A finite road front UV trace refuses its rear and cannot cast a
    # point shadow when the one genuine source caster is selected.
    y=-.125/32
    stra=base.renderer.trace((2,1,1),(0,-1,0))
    rev=base.renderer.trace((2,-1,1),(0,1,0))
    occ=base.renderer.trace((2,1,1),(0,-1,0),point_occlusion=True)
    e.need(stra is not None and stra.normal==(0.,1.,0.)
           and stra.position[1]==y and stra.uv is not None and rev is None and occ is None,
           'authentic top road depth/finite UV and exclusions')
    tag=sha256(leaf_text.encode()).hexdigest()
    leaf_name='noise-82-town.nwgraph'
    _,_,d,source=comp._linked_graph(lambda *unused:leaf_text.encode(),leaf_name,1920,1080)
    e.need(d==D and source=={'graph':tag},'stock linked author admission')
    clip=comp.Clip('shot','Source Event82 town',leaf_name,0,D,0,leaf_text,source)
    _,scratch,generated,frame=whole.scene_program(clip,0,16,1,portable_scene=True)
    e.need(tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit') and
           [s.hlsl.count(optics.ZOOM_MARKER) for s in generated]==[1,1,0] and
           [s.hlsl.count(receiver.MARKER) for s in generated]==[1,0,0] and
           [s.hlsl.count(casters.MARKER_V2) for s in generated]==[1,0,0],
           'actual linked FHD role scope')
    desc={s.entry_point:dict(hlsl_sha256=s.hlsl_sha256,bytes=len(s.hlsl.encode())) for s in generated}
    return dict(graph=tag,absolute_source_window=e.RANGE,duration_ticks=D,
                phase_max_error_tick=largest[0],phase_max_error=largest[1],
                FHD_cpu=receipt,added_town_camera_samples=added,stepped_building_camera_samples=stepped,
                stepped_unit_y_negative_depth=unit_depth,
                more01_camera_sample=more_camera,more01_world_samples=more_world,
                ms03_camera_samples=ms03_camera,ms03_world_samples=ms03_world,
                ms03_occluded_prior_pixels=historical_now,
                ms01_ms05_camera_samples=cluster_camera,ms01_ms05_world_samples=cluster_world,
                ms02_camera_sample=ms02_camera,ms02_world_samples=ms02_world,
                ms02_centered_pair_world_samples=ms02_center_world,
                annex_camera_sample=annex_witness,annex_local_world_samples=world,
                ms02_wrong_no_center=wrong_hit.object_id if wrong_hit else None,
                ms03_wrong_local_repeat=dict(owner=unwitnessed.object_id if unwitnessed else None,
                                            depth=spin_depth if math.isfinite(spin_depth) else None),wrong_scale_depth=wz,
                roof_world_ray=dict(start=roof_ray,owner=rh.object_id,without=old_rh.object_id),
                negative_raw_center=negative_center,negative_fixed_zoom_depth=unzoom_depth,
                finite_top_test=dict(owner=stra.object_id,UV=stra.uv,y=y),
                role_receipt=desc,stock_prepared_bytes=scratch,frame_operations=len(frame))


if __name__=='__main__':
    a=ArgumentParser()
    for arg in ('repo','inputs','graph'):a.add_argument('--'+arg,type=Path,required=True)
    ns=a.parse_args()
    print(json.dumps(run(ns.repo,ns.inputs,ns.graph),indent=2))
