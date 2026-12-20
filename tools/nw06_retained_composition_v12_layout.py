"""Finite RDL12 directories and schedule for procedural surfaces and frame poses."""
from dataclasses import dataclass

import nw06_retained_layout as abi
import nw06_retained_composition_layout as inherited
import nwp_retained_spatial as spatial

TYPE, MAGIC, VERSION = abi.V12_TABLE_TYPE, abi.V12_DRAW_MAGIC, 12
INIT, SURFACE, OUTPUT = abi.V12_INIT, abi.V12_SURFACE, abi.V12_OUTPUT
FAMILIES = abi.V12_FAMILIES

LIT, UNLIT, OPAQUE, ADDITIVE = range(4)
ADD_STATE, SPECULAR_LIGHT_STATE = 0x186, 0x187
ADD_ROLE = 6
IDENTITY, FRAME_POSE, STATIC_INSTANCE = range(3)
PROGRAM, DOTS = 1, 2
SHELL, PROCEDURAL, OUTWARD, PROCEDURAL_TABLES = 3, 4, 5, 6
PROCEDURAL_ROOT, PROCEDURAL_TABLES_ROOT = 51, 53
PROCEDURAL_TABLES_BASE = 180
# Wire-only admission constants are part of the legacy curated reader roster.
PROCEDURAL_TABLES_TYPE = "retained_procedural_tables_v1"
PROCEDURAL_TABLES_NAME = "procedural_geometry_tables"
PROCEDURAL_TABLES_SLOT = 23
PROCEDURAL_TABLES_MAX_BYTES = 4 * (112 * 16384 + 16 + 32 * 64)
IMAGE_WORK_A, IMAGE_WORK_B = 124, 125
SHELL_WORK_A, SHELL_WORK_B = 174, 175
POSE_RECIPE, POSE_ROOT = 172, 55
ATTRIBUTES_SLOT, POSES_SLOT = 21, 22
IMAGE_IDS = tuple(100+3*i for i in range(8))
IMAGE_RECIPES = (160,161,162,163,164,165,167,168)
IMAGE_ROOTS = (90,91,92,93,94,95,101,102)
MAX_WORDS = 3328

Geometry = inherited.Geometry
_uint = inherited._uint
_rgb_words = inherited._rgb_words


@dataclass(frozen=True)
class Material:
    ident: int
    role: int
    image: int
    sampler: int
    cull: int
    base_rgb: tuple
    post_rgb: tuple
    specular: tuple = (0.,0.)


@dataclass(frozen=True)
class Batch:
    geometry: int
    material: int
    palette: tuple
    casts_shadow: bool


def plan(geometries,dimensions,materials,batches,pose_rows,light_count,shadow_mask,aperture,table=abi.TABLE,
         *, post_resource=spatial.RESOURCE,pose_recipe=POSE_RECIPE):
    g,i,k,b=map(len,(geometries,dimensions,materials,batches))
    for value,lo,hi,label in ((g,1,8,"geometries"),(i,1,8,"images"),(k,1,8,"materials"),(b,1,12,"batches"),
                              (pose_rows,1,32,"frame poses"),(light_count,1,8,"lights"),
                              (shadow_mask,0,(1<<light_count)-1,"shadow mask")):
        _uint(value,lo,hi,label)
    if shadow_mask.bit_count()>4 or not table or len({table,post_resource,pose_recipe})!=3 or not pose_recipe or not post_resource:
        raise ValueError("RDL12 shadow or recipe capacity")
    geo=[]; images=[]; surfaces=[]; plans=[]; palette=[]
    stored=0
    modes={row.version for row in geometries}
    if PROCEDURAL in modes and PROCEDURAL_TABLES in modes:
        raise ValueError("RDL12 mixed literal and table producers")
    for ordinal,row in enumerate(geometries):
        for value,lo,hi,label in ((row.triangles,1,16384,"triangles"),(row.material,0,65535,"material"),
                                  (row.source_pass,0,65535,"source pass"),(row.prototypes,1,64,"prototypes"),
                                  (row.placements,1,2048,"placements"),(row.version,SHELL,PROCEDURAL_TABLES,"producer")):
            _uint(value,lo,hi,label)
        if row.version in (SHELL,OUTWARD) and (row.source_pass or row.prototypes!=1 or row.placements!=1
                or row.triangles not in (48,192,768)):
            raise ValueError("RDL12 canonical shell directory")
        span=3*row.triangles
        data=PROCEDURAL_TABLES_BASE+ordinal if row.version==PROCEDURAL_TABLES else 0
        geo.append((ordinal,150+ordinal,row.version,stored*3,span,stored*3,span,row.material,row.source_pass,
                    row.prototypes,row.placements,data))
        stored+=row.triangles
    if stored>16384 or sum(row.prototypes for row in geometries)>64:
        raise ValueError("RDL12 stored geometry capacity")
    if sum(row.version==SHELL for row in geometries)!=1:
        raise ValueError("RDL12 requires one inward shell owner")
    image_bytes=2*1024**2*8
    for ordinal,(w,h,kind) in enumerate(dimensions):
        _uint(w,2,1024,"width")
        _uint(h,2,1024,"height")
        _uint(kind,PROGRAM,DOTS,"image producer")
        if w!=h or w&(w-1):
            raise ValueError("RDL12 square power-of-two image required")
        image_bytes+=4*sum(x*y for _,x,y in abi.static_mip_layout(w,h))
        images.append((ordinal,IMAGE_IDS[ordinal],IMAGE_WORK_A,IMAGE_WORK_B,w,h,kind,w.bit_length()))
    if image_bytes>64*1024**2:
        raise ValueError("RDL12 retained image capacity")
    if sum(kind==DOTS for _,_,kind in dimensions)!=1:
        raise ValueError("RDL12 requires one Dots image owner")

    used_ids=set()
    used_images=set()
    for row in materials:
        _uint(row.ident,0,65535,"material ID")
        _uint(row.role,LIT,ADDITIVE,"material role")
        _uint(row.sampler,0,2,"material sampler")
        _uint(row.cull,0,1,"material cull")
        if row.ident in used_ids:
            raise ValueError("RDL12 duplicate material ID")
        used_ids.add(row.ident)
        if row.role==OPAQUE:
            if row.image!=abi.UINT_MAX or row.sampler or row.cull:
                raise ValueError("RDL12 opaque material must have no sampled image")
        else:
            _uint(row.image,0,i-1,"material image")
            used_images.add(row.image)
        if ((row.role==LIT and (row.cull or row.sampler==2)) or
                (row.role==UNLIT and row.sampler!=2) or (row.role==ADDITIVE and (row.cull or row.sampler!=1))):
            raise ValueError("RDL12 sampler/cull incompatible with material role")
        power,gain=row.specular
        if power or gain:
            if row.role!=LIT or not 8<=power<=60 or not 2**-16<=gain<=1:
                raise ValueError("RDL12 light-alpha specular controls")
        elif row.specular!=(0.,0.):
            raise ValueError("RDL12 reserved specular controls")
        import struct
        specular=struct.unpack("<2I",struct.pack("<2f",power,gain))
        surfaces.append((row.ident,row.role,row.image,row.sampler,row.cull,*_rgb_words(row.base_rgb),
                         *_rgb_words(row.post_rgb),*specular,0,0,0))
    if used_images!=set(range(i)):
        raise ValueError("RDL12 sampled image must have a live material owner")

    caster=[]; lit=[]; base=[]; post=[]; additive=[]
    mask=view=placements=submitted=0
    live_geometries=set(); live_materials=set(); live_poses=set(); factored_geometries=set()
    for ordinal,row in enumerate(batches):
        a=_uint(row.geometry,0,g-1,"batch geometry")
        m=_uint(row.material,0,k-1,"batch material")
        geometry,material=geometries[a],materials[m]
        if (type(row.casts_shadow) is not bool or not 1<=len(row.palette)<=32 or geometry.material!=material.ident
                or (row.casts_shadow and material.role!=LIT)):
            raise ValueError("RDL12 batch, material routing or caster role")
        start=len(palette)//2
        for kind,index in row.palette:
            _uint(kind,IDENTITY,STATIC_INSTANCE,"palette kind")
            if kind==IDENTITY:
                _uint(index,0,0,"identity index")
            elif kind==FRAME_POSE:
                live_poses.add(_uint(index,1,pose_rows-1,"pose index"))
            else:
                _uint(index,0,31,"static instance index")
            palette.extend((kind,index))
        n=len(row.palette)
        work=geometry.triangles*n
        view+=work
        factored=any(kind==STATIC_INSTANCE for kind,_ in row.palette)
        if factored and (n!=geometry.placements or any(pair!=(STATIC_INSTANCE,j) for j,pair in enumerate(row.palette))
                         or material.role!=ADDITIVE):
            raise ValueError("RDL12 static placement palette must cover its single additive seed")
        if factored:
            factored_geometries.add(a)
        placements+=n if factored else geometry.placements*n
        if material.role==LIT:
            lit.append(ordinal); submitted+=light_count*work
        if row.casts_shadow:
            mask |= 1<<ordinal; caster.append(ordinal); submitted+=6*shadow_mask.bit_count()*work
        if material.role!=ADDITIVE:
            base.append(ordinal); submitted+=work
        if material.role in (LIT,UNLIT):
            post.append(ordinal); submitted+=work
        if material.role==ADDITIVE:
            additive.append(ordinal); submitted+=work
        plans.append((ordinal,a,m,start,n,int(row.casts_shadow),0,0))
        live_geometries.add(a); live_materials.add(m)
    if (live_geometries!=set(range(g)) or live_materials!=set(range(k)) or live_poses!=set(range(1,pose_rows))
            or not lit or not caster or not shadow_mask or len(factored_geometries)>1):
        raise ValueError("RDL12 directory ownership or missing required lit/caster batch")
    draw_count=6*shadow_mask.bit_count()*len(caster)+len(base)+len(post)+len(lit)*light_count+len(additive)
    if draw_count>80 or view>131072 or placements>2048 or submitted>262144:
        raise ValueError("RDL12 visual work capacity")

    draws=[]
    def add(batch,role,root,state,*,light=0,face=0,depth=abi.DEPTH,image=abi.UINT_MAX):
        item=batches[batch]; geometry=geo[item.geometry]; material=materials[item.material]
        abi._append_row(draws,1,role,len(draws),image,abi.VERTICES,abi.INDICES,geometry[5],geometry[6],0,stored*3,abi.POSES,root,
                        abi.SHADOW_COLOR if role==abi.SHADOW_ROLE else abi.COLOR,depth,state,material.ident,
                        IMAGE_IDS[image] if image!=abi.UINT_MAX else 0,light,face,item.geometry)
        row=list(draws[-1]); row[abi.TABLE_REF]=table
        row[abi.INSTANCE_COUNT]=len(item.palette)
        row[abi.SOURCE_PASS],row[inherited.BATCH],row[inherited.MATERIAL_ORDINAL]=geometry[8],batch,item.material
        draws[-1]=tuple(row)

    for light in range(light_count):
        if shadow_mask&(1<<light):
            dense=(shadow_mask&((1<<light)-1)).bit_count()
            for face in range(6):
                for batch in caster:
                    add(batch,abi.SHADOW_ROLE,81,inherited.SHADOW_BACK,light=light+1,face=face,depth=40+6*dense+face)
    for batch in base:
        material=materials[batches[batch].material]
        add(batch,abi.AMBIENT_ROLE,80,inherited.BASE_FRONT if material.cull else inherited.BASE_BACK)
    for light in range(light_count):
        for batch in lit:
            material=materials[batches[batch].material]
            state=SPECULAR_LIGHT_STATE if material.specular[0] else inherited.LIGHT_BACK
            add(batch,abi.LIGHT_ROLE,inherited.light_root(light,shadow_mask),state,light=light+1)
    for batch in post:
        material=materials[batches[batch].material]
        add(batch,abi.POST_ROLE,IMAGE_ROOTS[material.image],inherited.POST_FRONT if material.cull else inherited.POST_BACK,image=material.image)
    for batch in additive:
        material=materials[batches[batch].material]
        add(batch,ADD_ROLE,IMAGE_ROOTS[material.image],ADD_STATE,image=material.image)

    at=(32,32+12*g,32+12*g+8*i,32+12*g+8*i+16*k,32+12*g+8*i+16*k+8*b,
        32+12*g+8*i+16*k+8*b+len(palette))
    total=at[-1]+32*draw_count
    if total>MAX_WORDS or draw_count!=len(draws):
        raise ValueError("RDL12 deterministic draw table extent")
    header=(MAGIC,VERSION,total,table,draw_count,g,i,k,pose_rows,b,len(palette)//2,light_count,shadow_mask,mask,
            stored,placements,view,submitted,*at,*aperture.header_words()[:6],post_resource,pose_recipe)
    return inherited.TablePlan(header,tuple(geo),tuple(images),tuple(surfaces),tuple(plans),tuple(palette),tuple(draws))


def roots(table, post):
    from nw06_retained_dots import RESOURCE_NAME as dots_name
    from nw06_retained_image_program import RESOURCE_NAME as image_name
    from nw06_retained_pose_bank import RESOURCE_NAME as pose_name, SLOT as pose_slot
    from nw06_retained_shell_wire import ROOT as shell_root

    draw_table = ('draw_table','srv',8,abi.TABLE)
    pose = ('poses','srv',9,abi.POSES)
    clock = ('time','cbv',0,abi.CLOCK)
    vertices = ('vertices','uav',0,abi.VERTICES)
    indices = ('indices','uav',1,abi.INDICES)
    attributes = ('attributes','uav',2,abi.ATTRIBUTES)
    typed=any(row[2]==PROCEDURAL_TABLES for row in table.geometries)
    procedure=(vertices,indices,attributes,draw_table,('procedural_geometry_recipe','srv',0,0))
    if typed:
        from nw06_retained_procedural_tables import RESOURCE_NAME
        procedure+=((RESOURCE_NAME,'srv',1,0),)
    result=[
        abi.RootRole(50,INIT,(draw_table,('arguments','uav',0,0))),
        abi.RootRole(PROCEDURAL_TABLES_ROOT if typed else PROCEDURAL_ROOT,INIT,procedure),
        abi.RootRole(52,INIT,(('attenuation','uav',0,abi.ATTENUATION),)),
        abi.RootRole(shell_root,INIT,(vertices,indices,('shell_input','uav',2,0),('shell_output','uav',3,0),
                                     draw_table,('subdivided_shell_recipe','srv',0,0))),
        abi.RootRole(POSE_ROOT,OUTPUT,(clock,(pose_name,'srv',0,POSE_RECIPE),('poses','uav',0,abi.POSES))),
    ]
    tick = (clock,draw_table,pose,('attributes','srv',10,abi.ATTRIBUTES))
    result.extend((abi.RootRole(80,SURFACE,tick,True),abi.RootRole(81,SURFACE,tick,True)))
    for light in range(table.header[11]):
        shadow=table.header[12]
        ident=inherited.light_root(light,shadow)
        if any(row.id==ident for row in result):
            continue
        bindings=(*tick,('attenuation','srv',1,abi.ATTENUATION))
        if shadow & (1<<light):
            offset=40+6*(shadow & ((1<<light)-1)).bit_count()
            bindings+=tuple((f'shadow{face}','srv',2+face,offset+face) for face in range(6))
        result.append(abi.RootRole(ident,SURFACE,bindings,True))
    for i,row in enumerate(table.images):
        image=row[1]
        recipe_name=dots_name if row[6]==DOTS else image_name
        bindings=(('image_work_a','uav',6,IMAGE_WORK_A),('image_work_b','uav',7,IMAGE_WORK_B),
                  ('image','uav',8,image),(recipe_name,'srv',0,IMAGE_RECIPES[i]))
        result.extend((abi.RootRole(60+i,INIT,bindings),
                       abi.RootRole(IMAGE_ROOTS[i],SURFACE,(*tick,('image','srv',1,image)),True)))
    scene = ('scene','srv',0,abi.COLOR)
    filtered = ('filtered','srv',1,0)
    target = ('destination','uav',1,0)
    bank = (spatial.RESOURCE_NAME,'srv',spatial.SLOT,spatial.RESOURCE)
    result.extend((abi.RootRole(spatial.COLOR_ROOT,OUTPUT,(scene,target)),
                   abi.RootRole(spatial.BLUR_ROOT,OUTPUT,(filtered,bank,target)),
                   abi.RootRole(spatial.MERGE_ROOT,OUTPUT,(scene,filtered,target)),
                   abi.RootRole(99,OUTPUT,(clock,('color','srv',1,post.final_merge),
                                           ('output','uav',0,abi.PRESENTED)))))
    if len({root.id for root in result}) != len(result):
        raise ValueError("RDL12 canonical root namespace collision")
    return tuple(result)


def computes(table, image_sequences, extent, post):
    """Plans bind one image root across each whole ordered scratch lifetime."""
    from nw06_retained_pose_bank import ENTRY as pose_entry
    from nw06_retained_shell_wire import ROOT as shell_root

    if len(image_sequences)!=len(table.images):
        raise ValueError("RDL12 image owner count")
    result = [abi.ComputeRole(500+r[abi.DRAW_ID],50,'RetainedV12ArgsCS','init',(1,1,1),
        (1,1,1),(abi.TABLE,r[abi.ARGUMENT]),"arguments",r[abi.DRAW_ID]) for r in table.draws]
    result.append(abi.ComputeRole(600,52,'RetainedAttenuationCS','init',(64,1,1),(512,1,1),
                                  (abi.ATTENUATION,),'attenuation'))
    for i,row in enumerate(table.geometries):
        if row[2] in (SHELL,OUTWARD):
            levels,aliases=inherited.shell_shape((row[0],row[1],SHELL,*row[3:]))
            def shell_role(j,entry,count,role,source,target,level=0):
                result.append(abi.ComputeRole(1100+8*i+j,shell_root,entry,'init',(64,1,1),((count+63)//64,1,1),
                    (abi.VERTICES,abi.INDICES,source,target,abi.TABLE,row[1]),role,i,level))
            shell_role(0,'RetainedV10ShellSeedCS',2*aliases,'shell_seed',SHELL_WORK_B,SHELL_WORK_A)
            source,target=SHELL_WORK_A,SHELL_WORK_B
            for level in range(1,levels+1):
                count=12*((1<<level)+1)**2
                shell_role(level,f'RetainedV10ShellStep{level}CS',count,'shell_step',source,target,level)
                source,target=target,source
            entry = 'RetainedV12OutwardEmitCS' if row[2]==OUTWARD else 'RetainedV10ShellEmitCS'
            shell_role(4,entry,row[4],'outward_emit' if row[2]==OUTWARD else 'shell_emit',source,target)
        else:
            typed=row[2]==PROCEDURAL_TABLES
            resources=(abi.VERTICES,abi.INDICES,abi.ATTRIBUTES,abi.TABLE,row[1])
            if typed:
                resources+=(row[11],)
            result.append(abi.ComputeRole(601+i,PROCEDURAL_TABLES_ROOT if typed else PROCEDURAL_ROOT,
                'RetainedV12ProceduralGeometryTableCS' if typed else 'RetainedV12ProceduralGeometryCS',
                'init',(64,1,1),((row[4]+63)//64,1,1),resources,
                'procedural_tables' if typed else 'procedural',i))
    for i, sequence in enumerate(image_sequences):
        # Each item is (entry, threads) and a repeated Fade shares one role.
        # Deriving identity by ordered typed operation enables the package readers
        # to reconstruct the exact loop without inspecting HLSL or trusting IDs.
        ordinal = {}
        for j,(entry,threads) in enumerate(sequence):
            key = (entry, None if entry == 'RetainedImageProgramFadeCS' else j)
            ident=3000+256*i+ordinal.setdefault(key,len(ordinal))
            group = 1 if entry=='RetainedV10DotsScatter15CS' else 64
            result.append(abi.ComputeRole(ident,60+i,entry,'init',(group,1,1),((threads+group-1)//group,1,1),
                (IMAGE_WORK_A,IMAGE_WORK_B,table.images[i][1],IMAGE_RECIPES[i]),'image',i,j))
    result.append(abi.ComputeRole(870,POSE_ROOT,pose_entry,'frame',(1,1,1),(1,1,1),
                                  (abi.CLOCK,POSE_RECIPE,abi.POSES),'pose'))
    result.extend(inherited.frame_computes(VERSION,extent,post))
    return tuple(result)
