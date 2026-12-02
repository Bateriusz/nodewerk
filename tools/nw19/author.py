#!/usr/bin/env python3
"""Regenerate the independently authored full Cube scene and NWAS score sources."""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler
import nw13_film
import nw13_audio
from nw15.model import World, ball, box, join, move, repeated, ring, scale as resize, shape, turn
from nw19.clock import BEAT_Q16, DURATION, END_BEAT, MUSIC_BEATS, RATE, SECTIONS, at_beat
from nw19.sopho_score import build as score
from nw19 import source_lattice, source_tilt


BASE = "productions/nw19/the-cube"
REV = "80db0278eb7389176d3695ad56f654f54fd3206d"
UPSTREAM = "8c8f82c2ae01133370e649bbc05916e7aceecadd"
REF_SOURCE=(f"https://github.com/farbrausch/fr_public/tree/{UPSTREAM}/altona_wz4/demos/the_cube")
ART_LICENSE="https://creativecommons.org/licenses/by-sa/3.0/"
VISUAL_REFS=("p08/s052","p09/s048","p09/s015","p09/s030","p10/s029","p11/s014","p11/s015","p10/s032",
             "p12/s000","p13/s021","p13/s045","p14/s002","p14/s029","p08/s081","p08/s018")
TEXT_REFS=("p15/s038","p15/s043","p15/s058","p15/s047","p15/s049","p15/s051","p15/s053","p15/s059")
MUSIC_PHASES=("introduce the bass contour", "four-on-the-floor and offbeat bass", "cave pads and restrained bass",
              "buildback with pitched air and rising stabs", "full groove / stronger hats and theme",
              "credit coda", "quiet synchronized fade")

# Stable ordered shot keys; each row is authored editorial data, not a
# renderer dispatch path. A common world builder instantiates each carrier.
PALETTES = {
    "magenta": [[.32,.055,.22], [.93,.025,.44]],
    "crimson": [[.38,.05,.045], [.92,.043,.039]],
    "plum": [[.17,.039,.25], [.74,.069,.51]],
    "salmon": [[.38,.14,.12], [.98,.32,.26]],
    "cave": [[.052,.20,.16], [.21,.84,.83]],
    "amber": [[.61,.14,.026], [.98,.58,.076]],
    "mint": [[.41,.63,.048], [.81,.98,.18]],
    "steel": [[.038,.20,.25], [.25,.88,.92]],
    "ivory": [[.29,.29,.26], [.75,.72,.62]],
    "deepteal": [[.025,.10,.118], [.06,.26,.27]],
}
# kind, palette, azimuth start/end, camera radius start/end, elevation,
# mask waveform/scale/window, source animation period in beats.
DESIGN = (
    ("entry","amber",.34,-.32,21.0,7.3,.30,"sine",1.48,[-.61,.67],7),
    ("lobed","amber",.30,1.3,10.4,8.2,.27,"repeat",2.16,[.13,.61],3),
    ("source_lattice","mint",-.37,.78,7.1,5.5,.20,"repeat",2.42,[.18,.67],5),
    ("source_tilt","mint",.34,2.05,9.4,5.9,.22,"sine",1.93,[-.27,.53],4),
    ("sway","ivory",-.85,1.76,8.9,9.7,.32,"sine",1.65,[-.35,.61],6),
    ("fractured","crimson",.75,2.72,7.1,6.1,.69,"sine",2.16,[-.37,.64],4),
    ("fractured","crimson",2.55,5.08,8.2,6.1,.41,"repeat",2.37,[.12,.64],9),
    ("sway","plum",.95,-.8,8.9,6.5,.20,"sine",1.67,[-.42,.34],5),
    ("cave","cave",-.18,.58,8.6,4.9,.10,"repeat",1.87,[.12,.66],8),
    ("fractured","mint",-1.27,1.48,8.2,5.8,.36,"repeat",2.30,[.16,.71],4),
    ("fractured","salmon",1.53,3.8,7.9,6.2,.32,"sine",1.67,[-.38,.70],5),
    ("halo","ivory",.24,-.25,8.4,6.1,.12,"repeat",2.35,[.10,.58],4),
    ("halo","steel",-.40,.28,9.8,7.1,.15,"repeat",3.00,[.08,.67],6),
    ("lobed","deepteal",1.5,3.06,8.0,12.8,.27,"sine",1.37,[-.31,.78],7),
    ("regular","deepteal",.44,-.65,8.6,15.2,.23,"sine",1.16,[-.64,.65],8),
)


def _track(rows, channel="transform.position"):
    return {"channel":channel, "value_type":"vec3",
            "keys":[{"tick":t,"value":list(value),"interpolation":curve} for t,value,curve in rows]}


def _position(base, x=0, y=0, z=0):
    return [x,y,base+z]


def _slabs(kind):
    if kind=="source_lattice":
        return tuple(source_lattice.carrier())
    if kind=="source_tilt":
        return tuple(source_tilt.carrier())
    cross=3.0
    if kind in ("entry","lobed","wound","halo"):
        profile=resize(ball(1),3.7,2.64,3.3)
        skins=[]
        for axis,turns in (("z",0),("x",85),("y",90)):
            wafers=repeated(box(4.0,3.3,.028),(1,1,13),(1,1,.52))
            if kind=="wound":
                wafers=shape("bend", wafers, half_width=3.0, max_degrees=24)
            skins.append(shape("intersection",turn(wafers,axis,turns) if turns else wafers,profile))
        return tuple(skins)
    if kind=="half":
        return (repeated(box(cross,cross,.025),(1,1,7),(1,1,.92)),
                turn(repeated(box(cross,2.2,.028),(1,1,4),(1,1,1.2)),"y",90))
    if kind=="fractured":
        # Separate clean-room procedural plates, not an imported mesh or BSP port.
        plates=[]
        for i,(angle,tilt) in enumerate(((15,11),(-28,-20),(41,47),(-45,18),(65,-17),(82,5),(132,-33),(168,39))):
            a=box(2.4+.12*(i%3),2.6-.13*(i%5),.037+.007*(i%2))
            plates.append(move(turn(turn(a,"x",tilt),"y",angle),
                               1.15*math.sin(1.61*i),.51*math.cos(1.21*i),.86*math.sin(1.83*i)))
        return tuple(plates)
    if kind=="cave":
        natural=[]
        for i in range(6):
            layer=box(3.2,2.1-.12*(i%3),.065+.01*(i%2))
            if i%2==0:
                layer=shape("displace",layer,seed=6109+107*i,amplitude=.064,frequency=4+i*.44)
            natural.append(move(turn(turn(layer,"y",22*math.sin(i*2.15)),"z",15*math.cos(i*1.35)),
                                .3*math.sin(i),.48*math.cos(i*.8),i*1.04-2.6))
        # Ring sections and a wavy shell give the cave actual geometric depth.
        for i in range(5):
            rib=turn(ring(3.2-.1*i,.045+.022*i),"x",90+6*math.sin(1.7*i))
            natural.append(move(rib,0,.2*math.cos(i),-3.1+i*1.35))
        # A perforated rounded skin gives the sliding warm point light
        # a real layer of depth across cells, without any texture image.
        holes=repeated(ball(.092),(17,11,13),(.36,.38,.43))
        skin=resize(ball(1),3.12,2.1,2.56)
        natural.append(shape("subtract",skin,holes))
        return tuple(natural)
    flat=repeated(box(cross,cross,.033),(1,1,7),(1,1,.95))
    if kind=="sway":
        variants=[]
        for i in range(7):
            layer=box(cross,2.67+.12*math.sin(i),.044)
            variants.append(move(turn(turn(layer,"x",12*math.sin(i*.65)),"z",18*math.cos(i*.9)),
                                 .34*math.sin(i*.9),0,(i-3)*.95))
        return (join(*variants),turn(flat,"y",90),turn(flat,"x",90))
    return (flat,turn(flat,"y",90),turn(flat,"x",90))


def _field(kind, z, mode, scale, interval, period, tint):
    offsets=((-2.5,1.6,.7),(2.3,-1.4,-1.8),(.3,2.7,2.1),(.2,-1.6,2.2))
    directions=((1.3,-.4,.8),(.7,.82,-1.2),(1.2,.45,.83),(-.78,-.31,1.44))
    strengths=(1.1, .84, -.32, 1.07) if kind != "cave" else (1.3,-.7,.55,.72)
    sources=[{"center":_position(z,*p),"core":1.0+.12*(i%3),"strength":strengths[i],
              "motion":{"amplitude":list(directions[i]),"period_ticks":at_beat(period+(i%2)),
                        "phase_turns":i*.25}}
             for i,p in enumerate(offsets)]
    return {"sources":sources,"mode":mode,"scale":scale,"bias":.13 if kind!="cave" else -.18,
            "window":interval,"edge_width":.035 if kind=="regular" else .050,"edge_tint":tint}


def _camera(id, start, end, cell, theta0, theta1, radius0, radius1, lift, kind):
    if kind=="source_lattice":
        keys=tuple(source_lattice.camera_keys(start,end,cell))
        projection=source_lattice.projection()
        source_lattice.prove_inside_culled_box(((x,y,z-cell) for _,(x,y,z),_ in keys),
                                               projection["near"],projection["aspect"],projection["fov_degrees"])
        return {"id":id,"start_tick":keys[0][0],"end_tick":keys[-1][0],
                "position":list(keys[0][1]),"target":list(keys[0][2]),"up":[0,1,0],
                "position_track":_track((t,eye,"linear") for t,eye,_ in keys),
                "target_track":_track((t,aim,"linear") for t,_,aim in keys),
                "projection":projection}
    if kind=="source_tilt":
        begin,finish=at_beat(start),at_beat(end)
        source_tilt.prove_omitted_surfaces(cell)
        eye,target,final=source_tilt.pose(cell)
        return {"id":id,"start_tick":begin,"end_tick":finish,"position":list(eye),"target":list(target),"up":[0,1,0],
                "position_track":_track([(begin,eye,"linear"),(finish,eye,"linear")]),
                "target_track":_track([(begin,target,"linear"),(finish,final,"linear")]),
                "projection":source_tilt.projection()}
    eyes=[]
    aims=[]
    for i in range(13):
        amount=i/12
        angle=theta0+(theta1-theta0)*amount
        travel=amount
        if kind=="entry":
            # Into the shell, through the first layer, then a short retreat.
            travel=1-(1-amount)**3.6
        r=radius0+(radius1-radius0)*travel
        y=r*(lift+.09*math.sin(amount*math.pi))
        t=at_beat(Fraction(start*(12-i)+end*i,12))
        eyes.append((t,_position(cell,r*math.sin(angle),y,-r*math.cos(angle)),"linear"))
        aims.append((t,_position(cell,.4*math.sin(3*amount),.25*math.cos(5*amount),.2*math.sin(amount*4)),"linear"))
    out={"id":id,"start_tick":at_beat(start),"end_tick":at_beat(end),
         "position":eyes[0][1],"target":aims[0][1],"up":[0,1,0],
         "position_track":_track(eyes),"target_track":_track(aims),
         "projection":{"fov_degrees":44 if kind!="cave" else 64,"near":.04,"far":50,"aspect":16/9}}
    return out


def _shell(world, id, cell, start, end, *, closing=False):
    base=world.material(id+"_shell",(.075,.064,.071),roughness=.88,specular=.04,emission=(.018,.015,.017))
    shell=id+"_solid_shell"
    world.add(shell,base,box(3,3,3),_position(cell))
    points=(
        [(at_beat(start),_position(cell,0,-13,0),"linear"),
         (at_beat(start+1),_position(cell,0,-13,0),"linear"),
         (at_beat(start+7),_position(cell),"smoothstep")]
        if closing else
        [(at_beat(start),_position(cell),"linear"),(at_beat(start+9),_position(cell),"linear"),
         (at_beat(start+16),_position(cell,0,-13,0),"smoothstep")]
    )
    world.objects[-1]["tracks"].append(_track(points))

    # Separate clean-room beveled-looking planes keep the shot’s three
    # readable face values without copying a mesh, material or bitmap.
    for suffix,rgb,emission,position,dimensions in (
        ("_lid",(.055,.175,.185),(.018,.056,.065),(0,3.027,0),(2.996,.023,2.996)),
        ("_blue",(.059,.215,.23),(.017,.072,.077),(3.027,0,0),(.023,2.996,2.996)),
        ("_front",(.114,.077,.088),(.032,.024,.027),(0,0,-3.027),(2.996,2.996,.023)),
    ):
        mat=world.material(id+suffix+"_mat",rgb,roughness=.89,specular=.03,emission=emission)
        world.add(id+suffix,mat,box(*dimensions),position,parent=shell)


def _titles():
    def layer(id,text,start,end,*,x=.030,y=.825,h=.065,fade_in=1,fade_out=2,alpha=1):
        width=(6*len(text)-1)*h*9/112*.77
        return {"id":id,"text":text,"rect":[x,y,x+width,y+h],"color":[.91,.96,1,alpha],
                "start_tick":at_beat(start),"end_tick":at_beat(end),
                "fade_in_ticks":at_beat(start+fade_in)-at_beat(start),
                "fade_out_ticks":at_beat(end)-at_beat(end-fade_out)}
    return [layer("group","farbrausch",4,16,y=.711,h=.076),
            layer("title","fr-062: the cube",8,32,h=.080),
            *(layer(f"credit_{who}",who,start,500,y=.470+i*.079,h=.065,fade_out=4)
              for i,(who,start) in enumerate((("chaos",472),("ryg",474),("paniq",476),("kb",478),("fiver2",480)))),
            layer("recreation","nodewerk / independently authored",484,500,y=.874,h=.042,fade_out=3,alpha=.86)]


def _refs_and_cues(titles):
    start_beats=[start for start,_ in SECTIONS]
    stop_beats=start_beats[1:]+[END_BEAT]
    sampled=[at_beat(Fraction(3*a+b,4)) for a,b in zip(start_beats,stop_beats,strict=True)]
    # The standard export automatically proves every cut and light window
    # onset as well. Choose two of the per-shot samples exactly at their
    # cut; reserve independent controls for the opening, build and fade.
    samples_by_id={"approach":10,"near_grid":192,"departure":440,"credits":492}
    for i,(_,id) in enumerate(SECTIONS):
        if id in samples_by_id:
            sampled[i]=at_beat(samples_by_id[id])
    fixed=sorted({*sampled,at_beat(32)-1,at_beat(304),at_beat(500),DURATION})
    return {"format":"nw19.cue-ledger","version":1,"tick_rate_hz":RATE,"reference_bps_q16":BEAT_Q16,
            "duration_beats":END_BEAT,"duration_ticks":DURATION,"fixed_evidence_ticks":fixed,
            "visual":[{"id":id,"reference":ref,"start_beat":start,"end_beat":stop,
                       "start_tick":at_beat(start),"end_tick":at_beat(stop),"sample_tick":fixed_tick,
                       "carrier":design[0],"palette":design[1],"phase_remap":design[7],
                       "cut":start!=0}
                      for (start,id),stop,design,ref,fixed_tick in zip(SECTIONS,stop_beats,DESIGN,VISUAL_REFS,sampled,strict=True)],
            "music":[{"phase":label,"start_beat":a,"end_beat":b,"start_tick":at_beat(a),"end_tick":at_beat(b)}
                     for a,b,label in zip(MUSIC_BEATS[:-1],MUSIC_BEATS[1:],MUSIC_PHASES,strict=True)],
            "titles":[{**layer,"reference":ref} for layer,ref in zip(titles,TEXT_REFS,strict=True)]}


def _mappings():
    base="wz4:altona_wz4/wz4/wz4frlib/"
    def rule(feature,refs,operator,*,samples=(),audio_tracks=()):
        return {"feature":feature,"provenance":"independently_authored","source_page":REF_SOURCE,
                "shot":refs[0],"reachable_dependencies":list(refs),
                "catalog_entries":[operator] if isinstance(operator,str) else list(operator),
                "scene_objects":list(samples),"audio_tracks":list(audio_tracks),"license":"CC-BY-SA-3.0"}
    return [rule("World-space coverage and moving tint edge",("p08/s024","p11/s008","p12/s017"),
                 base+"fr062_ops.ops:ModShader.SphereSlicer",samples=("approach_web_00","cavern_web_00")),
            rule("Animated field phase in editable material",("p08/s012","p11/s000","p12/s024"),
                 base+"fr062_ops.ops:Wz4Render.ModSlice",samples=("fractured_pivot_web_02",)),
            rule("Reference-informed regular carrier and centered lattice_b layers",
                 ("p06/s018","p06/s019","p06/s022","p06/s020","p06/s024","p06/s032"),
                 ("wz4:altona_wz4/altona/main/wz4lib/basic_ops.ops:AnyType.Store",
                  *(base+"wz4_mesh_ops.ops:Wz4Mesh."+n for n in ("Grid","Multiply","Transform","Cube"))),
                 samples=("lattice_b_web_00","lattice_b_web_02")),
            rule("Reference-informed lattice_b camera and field phase",("p09/s015","p09/s022","p09/s018","p09/s028"),
                 (base+"wz4_demo2_ops.ops:Wz4Render.Clip",base+"wz4_demo2_ops.ops:Wz4Render.Camera",
                  base+"fr062_ops.ops:Wz4Render.ModSlice",base+"fr062_ops.ops:ModShader.SphereSlicer"),
                 samples=("lattice_b_web_01",)),
            rule("Reference-informed unshadowed front, middle and back diffuse lighting",
                 ("p09/s026","p09/s063","p09/s023"),
                 (base+"wz4_demo2_ops.ops:Wz4Render.Render",base+"wz4_modmtrl_ops.ops:Wz4Render.ModLight",
                  base+"wz4_modmtrlmod_ops.ops:ModShader.Phong"),samples=("lattice_b_web_00",)),
            rule("Tilt carrier transform, target camera and three-center coverage",
                 ("p09/s030","p09/s033","p09/s038","p09/s034","p09/s044"),
                 (base+"wz4_demo2_ops.ops:Wz4Render.Clip",base+"wz4_demo2_ops.ops:Wz4Render.Transform",
                  base+"wz4_demo2_ops.ops:Wz4Render.Camera",base+"fr062_ops.ops:Wz4Render.ModSlice",
                  base+"fr062_ops.ops:ModShader.SphereSlicer"),samples=("tilt_web_00","tilt_web_01","tilt_web_02")),
            rule("Tilt diffuse lobes, camera fog and cyan bloom approximation",
                 ("p09/s043","p09/s066","p09/s036","p06/s028","p09/s010"),
                 (base+"wz4_modmtrl_ops.ops:Wz4Render.ModLight",base+"wz4_modmtrlmod_ops.ops:ModShader.Lambert",
                  base+"wz4_modmtrl_ops.ops:Wz4Render.ModLightEnv",base+"wz4_mesh_ops.ops:Wz4Mesh.Cube",
                  base+"tron_ops.ops:Wz4Render.Bloom"),samples=("tilt_web_00",)),
            rule("Depth and cell silhouettes via bounded geometry displacement",("p12/s032",),
                 base+"wz4_modmtrlmod_ops.ops:ModShader.Displace",samples=("cavern_web_00","cavern_web_02")),
            rule("Original procedural normalized lettering",
                 ("p15/s000","p15/s027","p15/s016","p15/s008","p15/s012","p15/s020","p15/s024","p15/s054"),
                 base+"wz3_bitmap_ops.ops:GenBitmap.Text"),
            rule("One sample/shot/arrangement clock",("p05/s001",),
                 base+"wz4_demo2_ops.ops:Wz4Render.Beat",audio_tracks=("kick","build_stabs","outro_glass"))]


def _authored_precision(value):
    # Art transforms are published at nanounit precision. Do not bind the
    # editable source to the low bits of a platform's local sin/cos library.
    if type(value) is float:
        return round(value,9) or 0.0
    if isinstance(value,dict):
        return {key:_authored_precision(item) for key,item in value.items()}
    if isinstance(value,(list,tuple)):
        return [_authored_precision(item) for item in value]
    return value


def _surround(world, id, cell, kind, palette):
    warm=palette in ("amber","crimson","salmon")
    if kind in ("entry","lobed","wound","sway","halo") and palette!="deepteal":
        base=(.34,.046,.023) if warm else ((.17,.23,.22) if kind=="halo" else (.11,.26,.23))
        material=world.material(id+"_hoops",base,roughness=.65,specular=.24,
                                emission=tuple(.004+.31*c for c in base))
        # Shared curved lattice elements, instanced off the authored axis.
        # In the opening they are behind the solid cube until it clears.
        distances=(.58,1.25,1.98,2.88,3.98,5.20,6.68,8.15,10.00)
        for j,depth in enumerate(distances):
            r=1.0+.19*math.sin(j*.42)
            pos=_position(cell,.20*math.sin(j*.62),.1*math.cos(j),depth-2)
            if kind=="entry":pos[2]+=7
            visible_pos=pos
            if kind=="entry":
                hidden=[pos[0],pos[1]-16,pos[2]]
                world.add(f"{id}_hoop_{j:02}",material,"cube_back_hoop",hidden,rotation=(j*4,4+j*3,-j*.7),
                          size=(r,r,1))
                world.objects[-1]["tracks"].append(_track([(0,hidden,"step"),
                    (at_beat(15),hidden,"step"),(at_beat(16),visible_pos,"smoothstep")]))
            else:
                world.add(f"{id}_hoop_{j:02}",material,"cube_back_hoop",visible_pos,
                          rotation=(j*4,4+j*3,-j*.7),size=(r,r,1))
        if kind in ("entry","lobed","wound","halo"):
            hot=(.85,.29,.045) if warm else ((.36,.51,.60) if kind=="halo" else (.20,.41,.06))
            gain=tuple(.95*c for c in hot)
            material=world.material(id+"_core",hot,roughness=.58,specular=.22,emission=gain)
            size=(.78,.76,.80) if kind=="entry" else (1.55,1.28,1.48)
            world.add(id+"_warm_seed",material,"cube_core_seed",_position(cell,0,.03,0),size=size)


def _roll_carriers(objects, lights, start, end):
    """Author a roll of the visible frame by rotating its cell about its Z-facing axis.

    This is world-space authored transform data on the existing clock, not a
    camera-up track or a post-import override of the native camera model.
    """
    span=end-start
    keys=[(at_beat(start+span*phase),angle) for phase,angle in (
        (0,-12),(Fraction(1,4),29),(Fraction(1,2),73),(Fraction(3,4),101),(1,126))]
    def positions(origin):
        x,y,z=origin
        return [(t,[x*math.cos(math.radians(a))-y*math.sin(math.radians(a)),
                    x*math.sin(math.radians(a))+y*math.cos(math.radians(a)),z],"smoothstep") for t,a in keys]
    for entry in objects:
        transform=entry["transform"]
        if entry["parent"] or entry["tracks"]:
            raise ValueError("a rolling authoring cell expects independent statically staged carriers")
        x,y,z=transform["rotation"]
        entry["tracks"].extend((_track(positions(transform["position"])),
                                _track([(t,[x,y,z+a],"smoothstep") for t,a in keys],"transform.rotation")))
    for entry in lights:
        entry["position_track"]=_track(positions(entry["position"]))


def documents(width=1920,height=1080):
    world=World("fr-062: the cube | nodewerk", DURATION/RATE)
    world.recipes["cube_back_hoop"]=turn(ring(5.2,.122),"x",90)
    world.recipes["cube_core_seed"]=shape("intersection",ball(1),
                                          repeated(box(1.05,1.05,.068),(1,1,7),(1,1,.28)))
    flashes=[]
    for i,((start,id),design) in enumerate(zip(SECTIONS,DESIGN,strict=True)):
        kind,palette,az0,az1,r0,r1,height_curve,mode,scale,interval,period=design
        stop=SECTIONS[i+1][0] if i+1<len(SECTIONS) else END_BEAT
        z=96*i
        object_offset,light_offset=len(world.objects),len(world.lights)
        color,tint=PALETTES[palette]
        mat=world.material(id+"_carrier",color,roughness=.43 if kind!="cave" else .64,
                           metallic=.12, specular=.30,emission=tuple(.003+(.13 if kind=="cave" else .42)*c for c in color))
        if kind=="source_lattice":
            world.materials[-1].update(base_color=[1.,1.,1.,1.],emission=[0.,0.,0.],
                                       metallic=0.,specular=0.,
                                       diffuse_lobes=source_lattice.lighting(z,id,world),
                                       surface_mask=source_lattice.surface_mask(z,start,stop))
        elif kind=="source_tilt":
            world.materials[-1].update(base_color=[1.,1.,1.,1.],emission=[0.,0.,0.],
                                       metallic=0.,specular=0.,diffuse_lobes=source_tilt.lighting(z,id,world),
                                       surface_mask=source_tilt.surface_mask(z,at_beat(start),at_beat(stop)))
        else:
            world.materials[-1]["surface_mask"]=_field(kind,z,mode,scale,interval,period,tint)
        solids = _slabs(kind)
        for j,solid in enumerate(solids):
            name=f"{id}_web_{j:02}"
            world.add(name,mat,solid,_position(z),rotation=(0,0,0) if kind in ("source_lattice","source_tilt") else (3,8,2),
                      size=((source_tilt.SCALE,)*3 if kind=="source_tilt" else
                            (1,)*3 if i not in (0,len(SECTIONS)-1) else (.86,)*3))
            if kind=="source_tilt":
                # p09/s033 child time drives one X turn and one unit of
                # world translation (reflected X). This is not a clock edit.
                begin,finish=at_beat(start),at_beat(stop)
                world.objects[-1]["tracks"].extend((
                    _track([(begin,(0.,0.,z),"linear"),(finish,(source_tilt.TRAVEL_X,0.,z),"linear")]),
                    _track([(begin,(0.,0.,0.),"linear"),(finish,(360.,0.,0.),"linear")],"transform.rotation")))
            elif kind in ("wound","sway","fractured","cave"):
                world.objects[-1]["tracks"].append(_track([
                    (at_beat(start),(3,8,2),"linear"),
                    (at_beat(Fraction(start+stop,2)),(10,11+3*math.sin(j),4.3*math.cos(j)),"smoothstep"),
                    (at_beat(stop),(3,14,2),"smoothstep"),
                ], "transform.rotation"))
        # Contrast the mostly shadowed carriers with moving coloured light
        # accents and small visible sources, sized in scene units.
        _surround(world,id,z,kind,palette)
        if kind in ("entry", "lobed", "wound", "cave") and palette!="deepteal":
            hot=([.9,.4,.11],(.30,.09,.013)) if kind in ("entry","lobed") else (
                ([.072,.79,.91],(.008,.22,.29)) if kind=="cave" else ([.44,.74,.15],(.08,.15,.02)))
            lamp_shape=world.material(id+"_glint",hot[0],roughness=.59,specular=.24,emission=hot[1])
            guide=turn(ring(1.02 if kind=="lobed" else .72,.043),"x",70 if kind=="lobed" else 90)
            world.add(id+"_luminous_ring",lamp_shape,guide,_position(z,0,.10,.55))
        warm=palette in ("amber","crimson","salmon")
        if kind in ("source_lattice","source_tilt"):
            pass  # The source-backed model bound its named lights above.
        elif kind=="cave":
            world.lamp(id+"_key",_position(z,2.9,1.0,-3.15),[1,.31,.033],118,12)
            world.lights[-1]["position_track"]=_track([
                (at_beat(start),_position(z,2.9,1.0,-3.15),"linear"),
                (at_beat(start+24),_position(z,1.8,.6,-3.85),"smoothstep"),
                (at_beat(start+56),_position(z,-.3,1.6,-4.05),"smoothstep"),
                (at_beat(stop),_position(z,2.8,1.1,-3.35),"smoothstep")])
            world.lamp(id+"_fill",_position(z,-4.8,1.7,-3.3),[.12,.54,.73],20,17)
        else:
            near=kind in ("entry","lobed","wound","halo") and palette!="deepteal"
            world.lamp(id+"_key",_position(z,2.4,3.1,-3.8) if near else _position(z,3.7,5.9,-6.5),
                       [1,.74,.42] if warm else [.71,1,.92],73 if near else 47,20)
            world.lamp(id+"_fill",_position(z,-4.8,1.7,-3.3),[.97,.30,.15] if warm else [.30,.52,1],29,17)
        flashes.extend({"light":id+suffix,"cue":id,"duration_ticks":at_beat(stop)-at_beat(start)}
                       for suffix in ("_key","_fill"))
        if id=="orbit":
            _roll_carriers(world.objects[object_offset:],world.lights[light_offset:],start,stop)
        if i in (0,len(SECTIONS)-1):
            _shell(world,id,z,start,stop,closing=i!=0)
        world.shots.append(_camera(id,start,stop,z,az0,az1,r0,r1,height_curve,kind))
        world.cues.append({"id":id,"tick":at_beat(start)})
    geometry,scene=world.documents()
    cues=_refs_and_cues(_titles())
    scene["bounds"]={"minimum":[-26,-40,-27],"maximum":[26,28,96*(len(SECTIONS)-1)+28]}
    file_names={key:BASE+ext for key,ext in {
        "graph":".nwgraph","geometry":".geometry.json","scene":".scene.json","song":".song.json"}.items()}
    manifest={"format":"nw13.production","version":1,"id":"nw19.the_cube",
              "title":world.name,"implementation_base":REV,**file_names,
              "rendering":{"width":width,"height":height,"work_profile":"production-v1",
                           "samples":1,"max_steps":112,"max_distance":50,"epsilon":.002,
                           "prepare_mask_centers":True,
                           "shadows":True,"reflection_bounces":0,"miss_radiance":[.0007,.00045,.001],
                           "environment":{"sky_radiance":[0,0,0],"ambient_floor":.003},
                           "tolerances":{"max_abs_channel_error":.035,"rmse":.013},
                           "regions":[{"name":"carrier","rect":[.22,.15,.78,.85],
                                       "minimum_luma":0,"maximum_luma":1.5}]},
              "flashes":flashes,
              "effects":{"shot_atmosphere":[source_tilt.atmosphere("tilt")],"title_layers":_titles(),"scene_fade":{"start_tick":at_beat(500),"end_tick":DURATION},"bloom":{"threshold":.28,"intensity":.46,"radius":max(1,round(width/640))},
                         "tonemap":{"exposure":1.15,"gamma":1.82,"operator":"reinhard"}},
              "fixed_ticks":cues["fixed_evidence_ticks"],
              "mappings":_mappings(),"optional_requests":["dxr_inline_ray_query"],
              "presentation":{"mode":"native-client"},
              "provenance":{"artistic_license":"CC-BY-SA-3.0","artistic_license_url":ART_LICENSE,
                            "source_production":"fr-062: the cube (the ultimate meeting 2009)",
                            "source_production_url":REF_SOURCE,"source_commit":UPSTREAM,
                            "source_authors":["Farbrausch","chaos","paniq","fiver2","ryg","kb"],
                            "source_music":"sopho (edited), by paniq",
                            "modifications":"New procedural geometry, camera and material parameters, original glyphs and an independently sequenced and synthesized new arrangement; no original code, texture, recording or font in the recreation.",
                            "farbrausch_code_copied":False,"farbrausch_assets_copied":False},
             }
    return _authored_precision(manifest),_authored_precision(geometry),_authored_precision(scene),score()


def authored(width=1920,height=1080):
    manifest,geometry,scene,song=documents(width,height)
    graph=nw13_film.import_graph(geometry,scene,manifest,source_name=manifest["graph"])
    encode=lambda item: json.dumps(item,indent=2,ensure_ascii=True,allow_nan=False)+"\n"
    outputs={manifest["graph"]:graph,manifest["geometry"]:encode(geometry),manifest["scene"]:encode(scene),
             manifest["song"]:encode(song),BASE+".production.json":encode(manifest),
             BASE+".cues.json":encode(_authored_precision(_refs_and_cues(_titles())))}
    return outputs


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    outputs=authored()
    inputs,diagnostics=nw03_compiler.parse_graph_text(outputs[BASE+".nwgraph"],source_name=BASE+".nwgraph")
    if inputs is None or diagnostics:
        raise ValueError(f"generated graph diagnostics: {diagnostics}")
    film=inputs.nodes["film"]
    (_,_,_,scene,settings,_),shape,usage=nw13_film.admit_film(inputs,film)
    timing,lights=nw13_film.film_timing(scene,settings)
    ticks=nw13_film.native_proof_ticks(_refs_and_cues(_titles())["fixed_evidence_ticks"],timing,lights)
    audio=nw13_film.compile_film_song(json.loads(outputs[BASE+".song.json"]),inputs)
    summary=nw13_audio.decode_nwas(audio)
    for name,value in outputs.items():
        dest=args.out/name
        if args.check:
            if not dest.is_file() or dest.read_bytes()!=value.encode():
                raise SystemExit(f"stale generated production source: {name}")
        else:
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text(value,encoding="utf-8",newline="\n")
    print(json.dumps({"raster":shape.extent,"work":usage["work_units"],
                      "beats":END_BEAT,"native_proof_ticks":len(ticks),"audio_notes":len(summary["notes"]),"audio_ticks":summary["duration_ticks"]}))


if __name__=="__main__":
    main()
