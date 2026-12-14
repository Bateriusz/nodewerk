"""Frozen four-package source and diagnostic lowering for the explicit NW-45 run."""
from dataclasses import replace
from hashlib import sha256
import json
import re
import struct
from pathlib import Path

import film_role_demand as demands
import nw20_whole_film as whole
import nw45_point_shadow_source as authority
import nw45_rounded_rect_native as legacy

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "fixtures/nw13/neutral-rounded-rect-swatches.nwgraph"
ENSEMBLE = ("neutral-ordinary","neutral-strip","wall-off-ordinary","wall-on-ordinary")
EXTENT = (160,90)
ENTRIES = ("CSMain","FilmPrepare","FilmRefit","FilmCompose")
need = legacy.need
FIXTURE_SHA = '3ffeec12cbf504879d66ecafa5508f72e991951bbc49a295e972e59370b85688'
SOURCE_SHA = (
    '1bc4d5abc683c586230245f32e9e4edba1f40dd62f17f5f167f405bfc48da6fb',
    '1bc4d5abc683c586230245f32e9e4edba1f40dd62f17f5f167f405bfc48da6fb',
    'cfeb7929bde394e0433a0e4ba6284360892d841cc4db4e9eb4dd4aa78aca9c51',
    '009636adbde9c05eb377d5637b8fd3fa32d505531170a1b5f3894b7188ad2568',
)
# Synthetic panel authoring inputs only. Received readback values and
# independent numeric expectations belong to the downstream reviewer.
NEUTRAL_RECIPE = (
    ((23, 12), ((0.125, 0, 0), (0, 0.125, 0)), (0.559935523, 0.500451908), 0.45, (0, 0), (0, 0)),
    ((61, 12), ((0.125, 0, 0), (0, 0.125, 0)), (0.438555087, 0.500426888), 0.45, (0, 0), (0, 0)),
    ((98, 12), ((0.125, 0, 0), (0, 0.125, 0)), (0.501444913, 0.560426888), 0.45, (0, 0), (0, 0)),
    ((136, 12), ((0.125, 0, 0), (0, 0.125, 0)), (0.500064477, 0.440451908), 0.45, (0, 0), (0, 0)),
    ((23, 34), ((0.125, 0, 0), (0, 0.125, 0)), (0.559948591, 0.501585878), 0, (0, 0), (0, 0)),
    ((61, 34), ((0.125, 0, 0), (0, 0.125, 0)), (0.558560876, 0.501576934), -0.45, (0, 0), (0, 0)),
    ((98, 34), ((0.125, 0, 0), (0, 0.125, 0)), (0.501439124, 0.501576934), 0.45, (0.02, 0.02), (0, 0)),
    ((136, 34), ((0.125, 0, 0), (0, 0.125, 0)), (-0.439948591, 0.501585878), 0.45, (0, 0), (0, 0)),
    ((23, 55), ((4, 1.2, 0), (0.8, 1.8, 0)), (0.543130479, 0.476834333), 0.45, (0, 0), (0, 0)),
    ((61, 55), ((6, 2, 0), (0.8, 1.8, 0)), (0.465691087, 0.468081754), 0.45, (0, 0), (0, 0)),
    ((98, 55), ((0.125, 0, 0), (0, 0.125, 0)), (0.561439124, 0.498423066), 0.45, (0, 0), (0.0625, 0)),
    ((136, 55), ((0.125, 0, 0), (0, 0.125, 0)), (0.560051409, 0.498414122), 0.45, (0.08, 0.08), (0, 0)),
    ((23, 77), ((2, 0.25, 0), (0.5, 1, 0)), (0.558064548, 0.496126831), 0.45, (0, 0), (0, 0)),
    ((61, 77), ((0.125, 0, 0), (0.125, 0.125, 0)), (0.498555087, 0.558128198), 0.45, (0, 0), (0, 0)),
    ((98, 77), ((0.125, 0, 0), (0, 0.125, 0)), (0.561444913, 0.499573112), 0.45, (0, 0), (0, 0)),
    ((136, 77), ((3.5, 1.1, 0), (0.9, 2, 0)), (0.557828579, 0.533233716), 0.45, (0, 0), (0, 0)),
)
WALL_OBJECTS = (
    'outer_es07_shell',
    'gallery_rib_11',
    'gallery_rib_10',
    'es07_closing_wall',
    'south_terminal_pier_4',
    'south_terminal_masonry',
    'terminal_reveal_panel',
    'north_terminal_masonry',
    'north_terminal_pier_4',
    'paired_ladder_back_1',
    'south_terminal_pier_5',
)
FIELDS = (
    'magic', 'schema', 'case', 'x', 'y',
    'sample', 'tick', 'status', 'object', 'eye_x',
    'eye_y', 'eye_z', 'hit_x', 'hit_y', 'hit_z',
    'depth', 'ray_x', 'ray_y', 'ray_z', 'Ng_x',
    'Ng_y', 'Ng_z', 'Ns_x', 'Ns_y', 'Ns_z',
    'u', 'v', 'Jx_u', 'Jx_v', 'Jy_u',
    'Jy_v', 'incidence', 'm', 'fade', 'direct_r',
    'direct_g', 'direct_b', 'shadow_result', 'signed_zero_witness',
)

def digest(raw):
    return sha256(raw).hexdigest()

def rewrite(raw, scene, settings):
    return legacy.rewrite(raw, {"  param scene": legacy.encode(legacy.encode(scene)),
                                "  param production": legacy.encode(legacy.encode(settings))})


def neutral_source():
    raw=FIXTURE.read_bytes()
    need(digest(raw)==FIXTURE_SHA,"neutral source fixture changed")
    _,_,scene,settings=legacy.parsed(raw)
    settings["rendering"]["epsilon"]=.00002
    scene["lights"]=[dict(id="key",kind="point",position=[4,3,3],color=[1,.9,.8],range=20,intensity=4)]
    for material in scene["materials"]:
        material.update(base_color=[.62,.42,.27,1],emission=[0,0,0])
    solid=settings["solid_surface"]
    solid["version"]=4
    for i,(_,axes,phase,height,flat_half,offset) in enumerate(NEUTRAL_RECIPE):
        editable=solid["materials"][f"phase_{i:02}"]
        editable["rounded_relief"]=dict(height=height,flat_half=flat_half,inverse_edge=[4,6],phase_offset=offset)
        editable["postlight"]["course"].update(
            axes=axes,
            phase=phase,
            flat_half=[.1,.1],inverse_edge=[8,8],columns=1,rows=1,column_step=[0,0],row_step=[0,0],
            low=[1,1,1],high=[1,1,1])
    return rewrite(raw,scene,settings)


def wall_source(raw):
    _,_,original,_=legacy.parsed(raw)
    small=legacy.room_observer(raw)
    _,_,scene,settings=legacy.parsed(small)
    scene["cameras"]=original["cameras"]
    ids=WALL_OBJECTS
    scene["objects"]=[row for row in scene["objects"] if row["id"] in ids]
    need(len(scene["objects"])==len(ids)==11 and len(scene["lights"])==6,"source wall context changed")
    used={row["material"] for row in scene["objects"]}
    scene["materials"]=[row for row in scene["materials"] if row["id"] in used]
    solid=settings["solid_surface"]
    solid["materials"]={name:row for name,row in solid["materials"].items() if name in used}
    return rewrite(small,scene,settings)


def sources():
    live=(ROOT / authority.SOURCE).read_bytes()
    need(digest(live)==authority.RELIEF_SHA,"unexpected live editable wall source")
    neutral=neutral_source()
    result=(neutral,neutral,wall_source(authority.prior_gallery(live)),wall_source(live))
    need(tuple(map(digest,result))==SOURCE_SHA,
         "ordinary observer source no longer matches reviewed matrix")
    return dict(zip(ENSEMBLE,result,strict=True))


def once(source,old,new):
    need(source.count(old)==1,"missing or ambiguous diagnostic anchor: "+old[:90])
    return source.replace(old,new,1)


def writes(fields, values):
    need(len(fields)==len(values),"probe field assignment cardinality differs")
    return "\n".join(f"    if(nwField=={f}u)nwWord={v};" for f,v in zip(fields,values,strict=True))


def check_neutral_layout(raw, source):
    """Derive ownership and all selector literals from the fixed authored graph."""
    need(digest(raw)==SOURCE_SHA[0],"unexpected neutral source")
    _,_,scene,settings=legacy.parsed(raw)
    rows=settings["solid_surface"]["materials"]
    expected={}
    for i,material in enumerate(scene["materials"]):
        row=rows[material["id"]]
        course=row["postlight"]["course"]
        profile=row["rounded_relief"]
        need(course["rows"]==course["columns"]==1 and
             course["row_step"]==course["column_step"]==[0,0],"unexpected neutral layout")
        if profile["height"]:
            expected[i]=[(*axis,phase) for axis,phase in zip(course["axes"],course["phase"],strict=True)]
            expected[i].extend((profile["flat_half"],profile["inverse_edge"],
                                profile["phase_offset"],(profile["height"],)))
    need(list(expected)==[i for i in range(16) if i!=4],"wrong live slot set")
    need(re.findall(r"solidReliefNormal(\d+)\(",source)==["0","0"] and
         source.count("[noinline] void solidReliefNormal0(")==1 and
         source.count("float2 solidReliefGradient0(")==1,"wrong helper inventory")
    labels="\n".join(f"    case {i}u:" for i in expected)
    need(source.count("switch(word(sceneObject(hit.objectId)+8u)){\n"+labels+
                      "solidReliefNormal0(stateBase,hit.objectId,")==1,"wrong outer dispatch")
    _,found,inner=source.partition("switch(word(sceneObject(objectId)+8u)){\n")
    inner,closed,_=inner.partition("    default:return;\n    }")
    need(found and closed,"missing immutable slot selector")
    cases=re.findall(r"    case (\d+)u:\n(.*?)        break;\n",inner,re.S)
    need([int(i) for i,_ in cases]==list(expected),"wrong inner slot inventory")
    for i,block in cases:
        fields=re.findall(r"(\w+)=([^;]+);",block)
        need([name for name,_ in fields]==["rowU","rowV","flatHalf","inverseEdge","phaseOffset","reliefHeight"],
             "wrong selected fields")
        for (_,value),numbers in zip(fields,expected[int(i)],strict=True):
            bits=[int(x,16) for x in re.findall(r"asfloat\(0x([0-9a-f]{8})u\)",value)]
            need(bits==[struct.unpack("<I",struct.pack("<f",x))[0] for x in numbers],
                 "wrong neutral material bits")
    taps=re.findall(r"tap(\d)=solidReliefGradient0\(phase\+\((.*?)\),flatHalf,inverseEdge\);",source)
    need(taps==[("0","-dx-dy"),("1","-dx+dy"),("2","dx-dy"),("3","dx+dy")],"wrong tap order")
    # Bind the complete ordinary program too, including arithmetic between
    # anchors, the stock scanner and the one-cell row and column literals.
    need(digest(source.encode("ascii"))=="be7f07d32b3324a3f4b7ea1376536369be70e844abd656bbfd60f0d758f03d75",
         "neutral ordinary shader source changed")


def instrument(source):
    """Expose actual v4 producer values and replace only the CSMain entry tail."""
    names=FIELDS
    idx=names.index
    def fstat(name,expr):
        return f"if(nwField=={idx(name)}u)nwWord={expr};"
    def floats(names,expressions):
        return writes([idx(k) for k in names],["asuint("+e+")" for e in expressions])
    around="    int2 corner=int2(group.xy)*int2(GROUP_X,GROUP_Y)-BLOOM_RADIUS;"
    body,found,tail=source.partition(around)
    entry="void CSMain(uint3 pixel:"
    need(found and source.count(around)==1 and body.count(entry)==1 and
         body[body.index(entry):].count("GroupMemoryBarrierWithGroupSync();")==1 and
         tail.count("GroupMemoryBarrierWithGroupSync();")==2 and tail.count("outputImage.Store4(")==2,
         "ordinary SDF setup/tail has changed")
    strip_params=",uint nwField,inout uint nwWord"
    start=body.index("[noinline] void solidReliefNormal0(")
    end=body.index("\n}\n",start)+3
    scoped=once(body[start:end],"out float nx,out float ny,out float nz) {",
                f"out float nx,out float ny,out float nz{strip_params}) {{")
    scoped=once(scoped,"    precise float2 span=abs(jx)+abs(jy);",
        floats(("Jx_u","Jx_v","Jy_u","Jy_v","incidence"),
               ("jx.x","jx.y","jy.x","jy.y","incidence"))+"\n"
        "    precise float2 span=abs(jx)+abs(jy);")
    scoped=once(scoped,"    if(!isfinite(risk) || risk>=1)return;",
                "    "+fstat("m","asuint(risk)")+"\n"
                "    if(!isfinite(risk) || risk>=1){"+fstat("status","3u")+"return;}")
    scoped=once(scoped,"    precise float2 phase=solidReliefWrap(uv)",
                floats(("u","v","fade"),("uv.x","uv.y","fade"))+"\n"
                "    precise float2 phase=solidReliefWrap(uv)")
    scoped=once(scoped,"    if(!any(filtered))return;",
                "    if(!any(filtered)){"+fstat("status","4u")+"return;}\n"
                "    "+fstat("status","1u"))
    body=body[:start]+scoped+body[end:]

    body=once(body,"float3 up,inout float3 normal){",f"float3 up,inout float3 normal{strip_params}){{")
    body=once(body,"normal.x,normal.y,normal.z);return true;","normal.x,normal.y,normal.z,nwField,nwWord);return true;")
    direct="float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase,Camera cam,float3 forward,float3 right,float3 up"
    body=once(body,direct+") {",direct+strip_params+") {")
    call="solidRelief(hit,ray,stateBase,cam,forward,right,up,shadingNormal"
    body=once(body,call+");",
              call+",nwField,nwWord);\n"
              "    if(!reliefSelected){"+fstat("status","2u")+"}\n"
              "    "+fstat("shadow_result","0u")+"\n"
              +floats(("Ns_x","Ns_y","Ns_z"),("shadingNormal.x","shadingNormal.y","shadingNormal.z")))
    sample="float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth"
    body=once(body,sample+") {",sample+",uint nwField,out uint nwWord) {\n    nwWord=0xffffffffu;")
    old="        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase,cam,forward,right,up);"
    hit_writes=floats(("eye_x","eye_y","eye_z","hit_x","hit_y","hit_z","ray_x","ray_y","ray_z","Ng_x","Ng_y","Ng_z"),
                     ("cam.eye.x","cam.eye.y","cam.eye.z","hit.position.x","hit.position.y","hit.position.z",
                      "ray.x","ray.y","ray.z","hit.normal.x","hit.normal.y","hit.normal.z"))
    body=once(body,old, hit_writes+"\n    "+fstat("object","hit.objectId")+"\n"
              +old.replace("up);","up,nwField,nwWord);")+"\n"
              +floats(("direct_r","direct_g","direct_b"),("color.x","color.y","color.z")))
    body=once(body,"        depth=hit.distance*projection;",
              "        depth=hit.distance*projection;\n    "+fstat("depth","asuint(depth)"))
    body=once(body,"        }\n        color=accumulated+throughput*color;",
              "        }\n        color=accumulated+throughput*color;\n    }else{"+fstat("status","0u")+"\n    ")
    # A zero-reflection production graph still contains the unreachable
    # loop syntax. Pass the explicitly absent diagnostic field there.
    reflected="            hit=nextHit;color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase,cam,forward,right,up);"
    body=once(body,reflected,reflected.replace("up);","up,0xffffffffu,nwWord);"))
    normal_call="        float d;color+=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d);depth=min(depth,d);"
    body=once(body,normal_call,"        uint unusedProbe;\n"+normal_call.replace("ARG d);","ARG d,0xffffffffu,unusedProbe);"))

    pixels=[row[0] for row in NEUTRAL_RECIPE]+[(0,0)]
    coords=",".join(f"int2({x},{y})" for x,y in pixels)
    macros=writes(tuple(map(idx,("magic","schema","case","x","y","sample","tick","signed_zero_witness"))),
                  ("0x3452574eu","2u","pixel.y","uint(coord.x)","uint(coord.y)","0u","t","0x80000000u"))
    suffix=f"""
    if(pixel.x>=FRAME_WIDTH || pixel.y>=FRAME_HEIGHT)return;
    uint nwField=pixel.x, nwWord=0, tag=0;
    if(pixel.y<{len(pixels)}u && nwField<{len(names)}u){{
        static const int2 coords[{len(pixels)}]={{{coords}}};
        int2 coord=coords[pixel.y];
        float diagnosticDepth;
        sceneSample(coord,float2(.5,.5),cam,t,stateBase,FILM_OBJECT_ARG diagnosticDepth,nwField,nwWord);
{macros}
        tag=1u+nwField+FRAME_WIDTH*pixel.y;
    }}
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,
                       asuint(float4(float(nwWord&65535u),float(nwWord>>16),float(tag),1)));
}}
"""
    return body+suffix


def build_lowerings(directory, arms=ENSEMBLE):
    controls=sources()
    siblings={}
    for arm in arms:
        raw=controls[arm]
        folder=directory/arm
        folder.mkdir(parents=True,exist_ok=True)
        child=folder/"source.nwgraph"
        if child.exists():
            need(child.read_bytes()==raw,"received source differs from authenticated derivation")
        else:
            child.write_bytes(raw)
        document,program=legacy.observer_source(child)
        atlas=whole.overlay_atlas(program,EXTENT,observer=True)
        lowering=whole.lower_program(document,program,atlas,EXTENT,observer=True)
        _,_,_,frame,_,generated,_=lowering
        roles=demands.resolve(frame,generated,tuple(demands.authored_cues(program)),
                             known_markers=demands.known_material_markers())
        tick=tick_for(arm)
        cue,=program.clips
        need(tuple(s.entry_point for s in generated)==ENTRIES and
             tuple(r.entry for r in roles)==("FilmPrepare","FilmRefit","CSMain") and
             [i.operands[0].value for i in frame if i.opcode=="frame.present"]==[whole.OUTPUT] and
             cue.start==cue.local_start==0 and cue.start<=tick<cue.end and atlas[4:8]==bytes(4),
             "native scope differs from ordinary single-cue SDF present")
        if arm.startswith("neutral-"):
            check_neutral_layout(raw,generated[0].hlsl)
        if arm=="neutral-strip":
            primary,*rest=generated
            shader=replace(primary,hlsl=instrument(primary.hlsl))
            lowering=(*lowering[:5],[shader,*rest],lowering[6])
        siblings[arm]=(document,program,atlas,lowering)
    return siblings


def tick_for(arm):
    return 0 if arm.startswith("neutral-") else 470000
