"""One actual source-sampled CPU leaf, not executable or a master cue."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json
import math
import sys

BEGIN, END = 2350324, 2585357
DURATION = END-BEGIN


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def source(repo, inputs):
    base=Path(__file__).parent.parent
    sys.path[:0]=[str(base/'event72-first-exposure'),str(base/'event72-road-first'),str(repo/'tools')]
    import derive
    import road_first
    first, corroborating=[derive.inspect((inputs/name).read_bytes(),name) for name in derive.NAMES]
    need(first==corroborating,'actual Event72 source twins disagree')
    verify=[road_first.read_road((inputs/name).read_bytes(),name,derive) for name in derive.NAMES]
    need(verify[0]==verify[1],'actual four source road branches differ across twins')
    actual=repo/road_first.BEG/'event72-road-first'/'event72-road-first.nwgraph'
    text,origins=road_first.construct(repo,verify[0])
    need(text.encode()==actual.read_bytes(),'previous one-tick road and camera changed')
    scene,prod=(road_first.param(text,key) for key in ('scene','production'))
    rows,raw_keys,words=first
    need(rows[72]==(160,176,0x3d99999a,0x3f800000),'wrong source phase or absolute ownership')
    F=derive.F
    d=verify[0]['raw']
    need(d[7743][:6]==(0x3f800000,0x3f800000,0x3f800000,0,0,0) and d[7743][6:9]==(0,0,0),
         'source actor outer phase translation no longer starts at its declared origin')
    outer=tuple(map(F,words[7728])); need(outer[:4]==(1,1,1,0) and outer[5]==0.,'source rigid parent changed')
    scene['duration_ticks']=DURATION
    shot=scene['cameras'][0]['shots'][0]
    shot.update(id='source_event72_cpu',end_tick=DURATION,
                position=[-raw_keys[0][2]/32,*[k/32 for k in raw_keys[0][3:5]]],
                up=[0,1,0])
    shot['target']=[shot['position'][0],shot['position'][1],shot['position'][2]+1]
    shot['projection']['fov_degrees']=math.degrees(2*math.atan(.5))
    scene['objects'][0]['transform']=dict(position=[0,0,0])
    receivers=[]
    for obj in scene['objects'][1:]:
        a,z=map(int,obj['id'].rsplit('_',2)[-2:])
        obj['transform']['position']=[-(256*a-128-260)/32,0,(256*z-128)/32]
        receivers.append(obj['id'])
    for light in scene['lights'][1:]:
        x,y,z=map(F,words[int(light['id'].split('_')[-1])][3:6])
        light['position']=[-x/32,y/32,z/32]
    prod['source_sample_phase']=dict(version=1,absolute=[BEGIN,END],beat_window=[160,176],samples_per_beat=13496,
                                      crop=[F(rows[72][2]),F(rows[72][3])])
    prod['source_pose']=dict(version=1,actor='cube_7676',point_lights=['point_7706','point_7707'],receivers=receivers,
        motion=dict(turns_per_phase=[.25,.25,.25],bob=[1.5,1.75],outer_y_turn=outer[4],
                    source_origin=outer[6:9],source_z_per_phase=64))
    shaker=tuple(map(F,words[7693])); need(words[7693][0]==35,'not the original Mode35')
    keys=[[t,[-x/32,y/32,z/32],[rx,ry,rz],zoom] for _,t,x,y,z,rx,ry,rz,zoom in raw_keys]
    prod['camera_optics']=dict(version=5,mode='layered_zoom_sample_crop',content_aspect=[2,1],
        phase=[0,1,DURATION],keys=keys,layers=[dict(mode=35,amplitude=shaker[4:7],frequency=shaker[10:13])])
    return road_first.set_param(road_first.set_param(text,'production',prod),'scene',scene),first,verify[0]


if __name__=='__main__':
    a=ArgumentParser()
    for arg in ('repo','inputs'):a.add_argument('--'+arg,type=Path,required=True)
    opts=a.parse_args()
    print(source(opts.repo,opts.inputs)[0],end='')
