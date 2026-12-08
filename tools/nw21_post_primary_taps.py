"""Sparse, diagnostic-only taps of the two published UHD primary kernels."""
from __future__ import annotations

from nw21_primary_diagnostic import one
import nw21_post_split_probe as post


BASE=132710768
WORDS=96
BYTES=4*WORDS
MAGIC=0x4e573231
REVISION=1
ROLES=("fused","producer","consumer")
WITNESSES={
    "post-aa":((14,0,"r",0x3ea10769,0x3ea1076a),),
    "post-ab":((1251,133,"nx",0xbeb51c2a,0x3f6c2739),(8,2,"depth",0x409484c8,0x409484c7)),
}
PINNED={
    "post-aa":{
        148:"43a4610cdfdb3cba9979033925ed8209097914f8edcf9112219b9cb8f12cdbb6",
        1:"97824525e6d2151df1f8e7c3b9f32e062db4b612608a6b7783ffac2a1d83c031",
    },
    "post-ab":{
        169:"d68a36dca6d7f0b079d5836cfa3ea3a4c00e6bdf658208b19b79091f4a3d5f54",
        1:"de29680e0d637f0e332ae56c79ec1572a2a0d0982f6e62905f3e71f63b0edfeb",
    },
}
# Raw uint32 words. Consumer ray and projection are diagnostic reconstruction,
# not live instructions in the previous native consumer.
INPUT_FIELDS=(
    "magic","version","role","sample","pixel_x","pixel_y","hit","tier",
    "object_id","tint","tag","depth","hit_distance","projection",
    "position_x","position_y","position_z","normal_x","normal_y","normal_z",
    "ray_x","ray_y","ray_z","eye_x","eye_y","eye_z",
    "right_x","right_y","right_z","up_x","up_y","up_z","forward_x","forward_y","forward_z",
)
ARITH_FIELDS=(
    "branch","material_r","effective_base_r",
    "light_delta_x","light_delta_y","light_delta_z","light_distance","attenuation",
    "toward_x","toward_y","toward_z","cosine","diffuse_amount","rim_amount","back_amount",
    "diffuse_r","rim_r","back_r","lobe_r","attenuated_lobe_r","response_r","fog_input_r",
    "fog_delta_x","fog_delta_y","fog_delta_z","fog_distance","fog_q","fog_amount",
    "fog_keep","fog_kept_r","fog_before_clamp_r","final_r",
)
FIELDS=(*INPUT_FIELDS,*ARITH_FIELDS)
assert len(INPUT_FIELDS)==35 and len(FIELDS)==67<=WORDS
DIAG_HEAD="3cd74b433ba136e137260b60649f6c52b2f7b3b9"
DIAG_ARTIFACT=15788088876

MODES=(
    "post-aa-fused-tap","post-aa-split-tap","post-aa-fused-arith","post-aa-split-arith",
    "post-ab-fused-tap","post-ab-split-tap",
)

DECLARATION=r"""
// Temporary Diagnostics 11 words. Only reached by a fixed witness lane
// after existing group barriers; no ordinary asset compiles this function.
uint postTapBase(uint sample,uint role){
    return 132710768u+(sample*3u+role)*384u;
}
void postTapPut(uint at,uint index,uint value){
    if(at!=0u)preparedScene.Store(at+4u*index,value);
}
void postTapVec(uint at,uint index,float3 value){
    if(at!=0u)preparedScene.Store3(at+4u*index,asuint(value));
}
void postTapInput(uint at,uint2 p,bool found,Hit hit,uint packet,float depth,
                  float distance,float projection,float3 ray,float3 eye,
                  float3 right,float3 up,float3 forward){
    if(at==0u)return;
    preparedScene.Store4(at,uint4(0x4e573231u,1u,POST_TAP_ROLE,(at-132710768u)/(3u*384u)));
    preparedScene.Store4(at+16u,uint4(p,found?1u:0u,POST_TAP_TIER));
    preparedScene.Store4(at+32u,uint4(hit.objectId,hit.sliceTint,packet,asuint(depth)));
    preparedScene.Store2(at+48u,uint2(asuint(distance),asuint(projection)));
    postTapVec(at,14u,hit.position);
    postTapVec(at,17u,hit.normal);
    postTapVec(at,20u,ray);
    postTapVec(at,23u,eye);
    postTapVec(at,26u,right);
    postTapVec(at,29u,up);
    postTapVec(at,32u,forward);
    [loop]for(uint i=35u;i<96u;++i)preparedScene.Store(at+4u*i,0u);
}
"""

FOG_OLD=(
    "float3 surfaceFog(float3 color,float distance){\n"
    "float q=saturate((distance-16.3449993)/26.25);\n"
    "float amount=(2*q-q*q)*1.0;\n"
    "return saturate(color*(1-amount)+float3(1.0,1.0,1.0)*amount);}"
)
FOG_NEW=r"""
float3 surfaceFog(float3 color,float distance,uint at){
float q=saturate((distance-16.3449993)/26.25);
float amount=(2*q-q*q)*1.0;
float keep=1-amount;
float3 kept=color*keep;
float3 before=kept+float3(1.0,1.0,1.0)*amount;
float3 result=saturate(before);
if(at!=0u){
POST_FOG_WORDS
}
return result;}
""".strip()
FOG_NEW=FOG_NEW.replace(
    "POST_FOG_WORDS",
    "\n".join(f"    postTapPut(at,{FIELDS.index(key)}u,asuint({expr}));" for key,expr in (
        ("fog_distance","distance"),("fog_q","q"),("fog_amount","amount"),("fog_keep","keep"),
        ("fog_kept_r","kept.r"),("fog_before_clamp_r","before.r"),("final_r","result.r"))),
)
DIRECT_HEADER="float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {"
LIGHT_OLD=("{float3 delta=float3(0.0,0.0,0.0)-hit.position;float distance=length(delta);"
           "float attenuation=distance>0?saturate(1-distance/15.2049999):0;"
           "float3 toward=distance>0?delta/distance:float3(0,0,0);float cosine=dot(hit.normal,toward);"
           "response+=attenuation*(saturate(cosine)*float3(0.062745098,0.31372549,0.407843137)"
           "+saturate(1-abs(cosine))*float3(0.917647059,1.125,0.0)"
           "+saturate(-cosine)*float3(0.0,0.188235294,0.188235294));}")
LIGHT_NEW=r"""
{float3 delta=float3(0.0,0.0,0.0)-hit.position;
float distance=length(delta);
float attenuation=distance>0?saturate(1-distance/15.2049999):0;
float3 toward=distance>0?delta/distance:float3(0,0,0);
float cosine=dot(hit.normal,toward);
float diffuseAmount=saturate(cosine),rimAmount=saturate(1-abs(cosine)),backAmount=saturate(-cosine);
float3 diffuse=diffuseAmount*float3(0.062745098,0.31372549,0.407843137);
float3 rim=rimAmount*float3(0.917647059,1.125,0.0);
float3 back=backAmount*float3(0.0,0.188235294,0.188235294);
float3 lobe=diffuse+rim+back;
float3 attenuated=attenuation*lobe;
response+=attenuated;
POST_LIGHT_WORDS
}
""".strip()


def word(key,expr):
    return f"    postTapPut(at,{FIELDS.index(key)}u,asuint({expr}));"


def vec(key,expr):
    return f"    postTapVec(at,{FIELDS.index(key+'_x')}u,{expr});"


def arithmetic(source):
    """Expose the source red expression, without claiming the old machine DAG."""
    source=one(source,FOG_OLD,FOG_NEW)
    source=one(source,DIRECT_HEADER,DIRECT_HEADER.replace("uint stateBase","uint stateBase,uint at"))
    # The existing camera-eye subtraction and length remain the real fog input.
    old="    if(s.flat)return surfaceFog(base,length(hit.position-readPreparedCamera(stateBase).eye));"
    new=(
        word("material_r","base.r")+"\n"
        "    if(s.flat){\n"
        f"    postTapPut(at,{FIELDS.index('branch')}u,1u);\n"
        +word("effective_base_r","base.r")+"\n"
        +word("fog_input_r","base.r")+"\n"
        "    float3 fogDelta=hit.position-readPreparedCamera(stateBase).eye;\n"
        +vec("fog_delta","fogDelta")+"\n"
        "    return surfaceFog(base,length(fogDelta),at);\n    }"
    )
    source=one(source,old,new)
    source=one(source,"    if(tinted)base=SURFACE_TINT;","    if(tinted)base=SURFACE_TINT;\n"+
        f"    postTapPut(at,{FIELDS.index('branch')}u,2u);\n"+word("effective_base_r","base.r"))
    terms=[vec("light_delta","delta"),word("light_distance","distance"),word("attenuation","attenuation"),
           vec("toward","toward"),word("cosine","cosine"),word("diffuse_amount","diffuseAmount"),
           word("rim_amount","rimAmount"),word("back_amount","backAmount"),word("diffuse_r","diffuse.r"),
           word("rim_r","rim.r"),word("back_r","back.r"),word("lobe_r","lobe.r"),
           word("attenuated_lobe_r","attenuated.r")]
    source=one(source,LIGHT_OLD,LIGHT_NEW.replace("POST_LIGHT_WORDS","\n".join(terms)))
    source=one(source,"    return surfaceFog(base*response,length(hit.position-readPreparedCamera(stateBase).eye));",
        word("response_r","response.r")+"\n"
        "    float3 fogInput=base*response;\n"+word("fog_input_r","fogInput.r")+"\n"
        "    float3 fogDelta=hit.position-readPreparedCamera(stateBase).eye;\n"+vec("fog_delta","fogDelta")+"\n"
        "    return surfaceFog(fogInput,length(fogDelta),at);")
    return one(source,post.SHADE,post.SHADE.replace("t,stateBase)","t,stateBase,postAt)"))


def attach(source,cue,role,arith=False):
    post.require(not arith or cue.key=="post-aa" and role in ("fused","consumer"),
                 "arithmetic tier only belongs to AA direct")
    rid=ROLES.index(role)
    # Hit and the prepared UAV are declared before surfaceFog; the latter is
    # the earliest point used by the arithmetic tier.
    decl=f"#define POST_TAP_ROLE {rid}u\n#define POST_TAP_TIER {int(arith)}u\n"+DECLARATION
    definition="float3 surfaceFog(float3 color,float distance){"
    result=one(source,definition,decl+"\n"+definition)
    slot="    uint postAt=0u;\n" + "".join(
        f"    if(all(pixel.xy==uint2({x}u,{y}u)))postAt=postTapBase({i}u,{rid}u);\n"
        for i,(x,y,*_) in enumerate(WITNESSES[cue.key]))
    primary="void CSMain(uint3 pixel:SV_DispatchThreadID, uint3 group:SV_GroupID, uint lane:SV_GroupIndex) {"
    before,begin,remainder=result.partition(primary)
    post.require(bool(begin),"missing exact diagnostic entry point")
    body,after,rest=remainder.partition("\n[numthreads(GROUP_X,GROUP_Y,1)]\nvoid ")
    # Use the exact matching opcode source; never rewrite another entry point.
    real,tail=body.split("\n}",1)
    camera="    float projection=dot(ray,forward),depth=cam.lens.w;\n"
    real=one(real,camera,camera+slot)
    tag={"fused":"0xffffffffu","producer":"packet","consumer":"packet"}[role]
    distance="0.0" if role=="consumer" else "hit.distance"
    def log(found,hit,packet,dist):
        return (f"        postTapInput(postAt,pixel.xy,{found},{hit},{packet},depth,"
                f"{dist},projection,ray,cam.eye,right,up,forward);\n")
    hit_log=log("true","hit",tag,distance)
    missing=("    }else if(postAt!=0u){\n        Hit absent=(Hit)0; absent.objectId=0xffffffffu;\n"
             +log("false","absent",tag,"0.0")+"    }\n")
    if role=="producer":
        calc="        packet=(hit.objectId<<1)|(hit.sliceTint&1u);\n"
        real=one(real,calc+"    }\n",calc+hit_log+missing)
    else:
        real=one(real,post.SHADE,hit_log+post.SHADE)
        real=one(real,post.NORMAL+"    }\n",post.NORMAL+missing)
    result=before+begin+real+"\n}"+tail+after+rest
    return arithmetic(result) if arith else result


def variants(cue,source):
    producer,consumer=post.sources(source)
    result={
        cue.key+"-fused-tap":{cue.primary:attach(source,cue,"fused")},
        cue.key+"-split-tap":{cue.primary:attach(producer,cue,"producer"),1:attach(consumer,cue,"consumer")},
    }
    if cue.key=="post-aa":
        result[cue.key+"-fused-arith"]={cue.primary:attach(source,cue,"fused",True)}
        result[cue.key+"-split-arith"]={1:attach(consumer,cue,"consumer",True)}
    return result


def inventory(cue,receipt):
    old_flags=receipt["handoff_bytes"]
    end=BASE+len(WITNESSES[cue.key])*len(ROLES)*BYTES
    post.require(old_flags["future_ao"][1]==BASE and end<=BASE+(3840*2160//4)*4,
                 "tap words overlap the live position, normal, or tag packet")
    return {
        "source_head":DIAG_HEAD,"source_artifact_id":DIAG_ARTIFACT,
        "tap_buffer":7,"begin":BASE,"end":end,"stride":BYTES,"magic":f"{MAGIC:08x}",
        "abi":REVISION,"roles":list(ROLES),"words":WORDS,"fields":list(FIELDS),
        "pinned_split":{str(i):value for i,value in PINNED[cue.key].items()},
        "witnesses":[{"x":x,"y":y,"component":ch,"ordinary":f"{a:08x}","split":f"{b:08x}"}
                     for x,y,ch,a,b in WITNESSES[cue.key]],
        "consumer_reconstruction":["ray","projection"],
        "unrepresented_consumer_inputs":["hit_distance"],
    }
