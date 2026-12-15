"""Finite source-free composition directories, draw schedule and binding roles.

Source12 and source13 select explicit versions. Legacy retained banks keep
their existing encodings and ownership rules. Local IDs are relocated by NFS1;
the readers must authenticate complete ownership, not recognize IDs alone.
"""
from dataclasses import dataclass, replace
import math
import struct

import nw06_retained_layout as abi
import nwp_retained_spatial as spatial
from nw06_retained_aperture import Aperture

VERSION, MAGIC, TABLE_TYPE = 8, 0x384c4452, 'retained_draws_v8'
INIT, SURFACE, OUTPUT = (name + '.v8' for name in (abi.INIT, abi.SURFACE, abi.OUTPUT))
FAMILIES = frozenset((INIT, SURFACE, OUTPUT))
TABLE_TYPES = frozenset((TABLE_TYPE, abi.V9_TABLE_TYPE, abi.V10_TABLE_TYPE, abi.V11_TABLE_TYPE))
HEADER_WORDS = 32
TABLE_SLOT, RECIPE_SLOT = 8, 14
GEOMETRY, BATCH, MATERIAL_ORDINAL = 27, 29, 30
BASE_BACK, LIGHT_BACK, POST_BACK, SHADOW_BACK, BASE_FRONT, POST_FRONT = range(0x180, 0x186)
STATES = frozenset(range(0x180, 0x186))
LIT, UNLIT = 0, 1
ANISO4, TRILINEAR, POINT = 0, 1, 2
BACK, FRONT = 0, 1
MAX_WORDS = 3216


@dataclass(frozen=True)
class Geometry:
    triangles: int
    material: int
    source_pass: int
    prototypes: int
    placements: int
    version: int = 1


@dataclass(frozen=True)
class Material:
    ident: int
    role: int
    image: int
    sampler: int
    cull: int
    base_rgb: tuple
    post_rgb: tuple


@dataclass(frozen=True)
class Batch:
    geometry: int
    material: int
    models: tuple
    casts_shadow: bool


@dataclass(frozen=True)
class TablePlan:
    header: tuple
    geometries: tuple
    images: tuple
    materials: tuple
    batches: tuple
    instances: tuple
    draws: tuple

    @property
    def version(self):
        return self.header[1]

    @property
    def families(self):
        if self.version == 12:
            from nw06_retained_composition_v12_layout import INIT as v12_init, SURFACE as v12_surface, OUTPUT as v12_output
            return v12_init, v12_surface, v12_output
        if self.version in (10,11):
            return abi.V10_INIT, abi.V10_SURFACE, abi.V10_OUTPUT
        return (abi.V9_INIT, abi.V9_SURFACE, abi.V9_OUTPUT) if self.version == 9 else (INIT, SURFACE, OUTPUT)

    @property
    def aperture(self):
        return Aperture(self.header[24:26], self.header[26:28], self.header[28:30]) if self.version in (9,10,11,12) else None

    def with_aperture(self, aperture):
        magic,version = (abi.V10_DRAW_MAGIC,10) if self.version == 10 else (abi.V9_DRAW_MAGIC,9)
        return replace(self, header=(magic, version, *self.header[2:24], *aperture.header_words()))

    def with_spatial_post(self):
        if self.version != 10 or self.aperture is None:
            raise ValueError('RDLB spatial post requires the retained v10 aperture and draw layout')
        return replace(self, header=(abi.V11_DRAW_MAGIC, 11, *self.header[2:30], spatial.RESOURCE, 0))

    def encode(self):
        words = (*self.header, *(v for rows in (self.geometries, self.images, self.materials,
                 self.batches) for row in rows for v in row), *self.instances,
                 *(v for row in self.draws for v in row))
        limit = MAX_WORDS
        if self.version == 12:
            from nw06_retained_composition_v12_layout import MAX_WORDS as v12_limit
            limit = v12_limit
        if len(words) != self.header[2] or len(words) > limit:
            raise ValueError('RDL8 canonical table word count')
        return struct.pack('<' + 'I'*len(words), *words)


def _uint(value, low, high, at):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'RDL8 {at}: expected integer in [{low},{high}]')
    return value


def _rgb_words(values):
    if type(values) not in (tuple, list) or len(values) != 3:
        raise ValueError('RDL8 material RGB shape')
    words = []
    for raw in values:
        if type(raw) not in (int, float):
            raise ValueError('RDL8 material RGB type')
        try:
            packed = struct.pack('<f', raw)
        except (OverflowError, struct.error):
            raise ValueError('RDL8 material RGB outside binary32') from None
        value = struct.unpack('<f', packed)[0]
        if not math.isfinite(value) or not 0 <= value <= 1 or (value and abs(value) < 2**-126):
            raise ValueError('RDL8 material RGB domain')
        words.append(struct.unpack('<I', packed)[0])  # Keep authored signed zero.
    return tuple(words)


def image_id(ordinal):
    return 100 + 3*ordinal


def recipe_id(ordinal):
    return 150 + ordinal


def dots_recipe_id(ordinal):
    return 160 + ordinal


def shell_shape(row):
    levels={48:1,192:2,768:3}.get(row[4]//3)
    if row[2]!=3 or levels is None or row[4]%3:
        raise ValueError('RDL10 canonical shell directory shape')
    return levels,6*((1<<levels)+1)**2


def shadow_depths(mask):
    return tuple(range(40, 40 + 6*mask.bit_count()))


def light_root(ordinal, mask):
    return 83 + (mask & ((1 << ordinal)-1)).bit_count() if mask & (1 << ordinal) else 82


def plan(geometries, dimensions, materials, batches, model_count, light_count, shadow_mask, *, table=abi.TABLE, version=8):
    """Validate the finite directories and construct their canonical draw bank.

    Geometry counts are independently checked against actual recipe packets by
    each package reader. This planner never accepts baked runtime vertices.
    """
    g, i, k, b = map(len, (geometries, dimensions, materials, batches))
    if version not in (8,10):
        raise ValueError('composition planner requires an explicit RDL8 or RDL10 source')
    _uint(light_count, 1, 8, 'lights')
    for value, low, high, at in ((g,1,4,'geometries'), (i,1,4,'images'), (k,1,4,'materials'),
            (b,1,12,'batches'), (model_count,1,8,'models'),
            (shadow_mask,0,(1 << light_count)-1,'shadow mask'), (table,1,abi.UINT_MAX,'owner')):
        _uint(value, low, high, at)
    if shadow_mask.bit_count() > 4:
        raise ValueError('RDL8 shadow count')
    geo, image_rows, material_rows, batch_rows, palette = [], [], [], [], []
    cursor = 0
    for ordinal, row in enumerate(geometries):
        for value, low, high, at in ((row.triangles,1,16384,'triangles'), (row.material,0,65535,'material'),
                (row.source_pass,0,65535,'source pass'), (row.prototypes,1,64,'prototypes'),
                (row.placements,1,2048,'placements'), (row.version,1,3 if version == 10 else 2,'recipe version')):
            _uint(value, low, high, at)
        if row.version == 3 and (row.source_pass or row.prototypes != 1 or row.placements != 1 or row.triangles not in (48,192,768)):
            raise ValueError('RDL10 shell geometry directory')
        count = 3*row.triangles
        geo.append((ordinal, recipe_id(ordinal), row.version, cursor, count, cursor, count,
                    row.material, row.source_pass, row.prototypes, row.placements, 0))
        cursor += count
    stored = sum(row.triangles for row in geometries)
    if stored > 16384 or sum(row.prototypes for row in geometries) > 64:
        raise ValueError('RDL8 stored geometry capacity')
    image_bytes = 0
    for ordinal, dimension in enumerate(dimensions):
        if len(dimension) != 3:
            raise ValueError('RDL8 image dimensions')
        w, h, branches = dimension
        _uint(w, 2, 1024, 'image width'); _uint(h, 2, 1024, 'image height')
        _uint(branches, 1, 2 if version == 10 else 1, 'image producer' if version == 10 else 'image branch')
        if w != h or w & (w-1):
            raise ValueError('RDL8 square power-of-two image')
        levels = abi.static_mip_layout(w, h)
        image_bytes += 16*w*h + 4*sum(x*y for _, x, y in levels)
        rid = image_id(ordinal)
        image_rows.append((ordinal, rid, rid+1, rid+2, w, h, branches, len(levels)))
    if image_bytes > 64*1024*1024:
        raise ValueError('RDL8 aggregate image capacity')
    seen_materials = set()
    for row in materials:
        for value, low, high, at in ((row.ident,0,65535,'material ID'), (row.role,0,1,'material role'),
                (row.image,0,i-1,'material image'), (row.sampler,0,2,'sampler'), (row.cull,0,1,'cull')):
            _uint(value, low, high, at)
        if row.ident in seen_materials:
            raise ValueError('RDL8 duplicate material ID')
        seen_materials.add(row.ident)
        if (row.role == LIT and (row.sampler not in (ANISO4, TRILINEAR) or row.cull != BACK)
                or row.role == UNLIT and row.sampler != POINT):
            raise ValueError('RDL8 material sampler/cull role')
        material_rows.append((row.ident, row.role, row.image, row.sampler, row.cull,
                              *_rgb_words(row.base_rgb), *_rgb_words(row.post_rgb), 0, 0, 0, 0, 0))
    used_geo, used_materials, used_models = set(), set(), set()
    caster_mask, lit_batches, caster_batches = 0, [], []
    view, placements, cast_work, lit_work = 0, 0, 0, 0
    for ordinal, row in enumerate(batches):
        _uint(row.geometry,0,g-1,'batch geometry'); _uint(row.material,0,k-1,'batch material')
        if type(row.models) not in (tuple, list) or not 1 <= len(row.models) <= 32 or type(row.casts_shadow) is not bool:
            raise ValueError('RDL8 instance count or caster type')
        for model in row.models:
            _uint(model,0,model_count-1,'model ordinal')
        geometry, material = geometries[row.geometry], materials[row.material]
        if geometry.material != material.ident or (material.role == UNLIT and row.casts_shadow):
            raise ValueError('RDL8 batch material range or unlit caster')
        count = len(row.models)
        batch_rows.append((ordinal, row.geometry, row.material, len(palette), count, int(row.casts_shadow), 0, 0))
        palette.extend(row.models)
        used_geo.add(row.geometry); used_materials.add(row.material); used_models.update(row.models)
        work = geometry.triangles*count
        view += work; placements += geometry.placements*count
        if material.role == LIT:
            lit_batches.append(ordinal); lit_work += work
        if row.casts_shadow:
            caster_mask |= 1 << ordinal; caster_batches.append(ordinal); cast_work += work
    if (used_geo != set(range(g)) or used_materials != set(range(k)) or used_models != set(range(model_count))
            or {row.image for row in materials} != set(range(i)) or not lit_batches):
        raise ValueError('RDL8 every directory owner must be live and a batch lit')
    if version == 10:
        shell = [j for j,row in enumerate(geometries) if row.version == 3]
        dots = [j for j,row in enumerate(dimensions) if row[2] == 2]
        if len(shell) != 1 or len(dots) != 1:
            raise ValueError('RDL10 exactly one live shell and ordered Dots owner required')
        owners = [row for row in batches if row.geometry == shell[0]]
        if len(owners) != 1:
            raise ValueError('RDL10 shell has one batch owner')
        owner = owners[0]; material = materials[owner.material]
        if (tuple(owner.models) != (0,) or owner.casts_shadow or
                (material.role,material.image,material.sampler,material.cull) != (UNLIT,dots[0],POINT,BACK) or
                sum(row.material == owner.material for row in batches) != 1 or
                sum(row.image == dots[0] for row in materials) != 1):
            raise ValueError('RDL10 shell/Dots/material/identity-model ownership')
    submitted = 6*shadow_mask.bit_count()*cast_work + 2*view + light_count*lit_work
    draw_count = 6*shadow_mask.bit_count()*len(caster_batches) + 2*b + light_count*len(lit_batches)
    if placements > 2048 or view > 131072 or submitted > 262144 or draw_count > 80:
        raise ValueError('RDL8 placement, triangle work or draw capacity')
    rows = []

    def add(batch, role, root, state, *, light=0, face=0, depth=abi.DEPTH, image=abi.UINT_MAX):
        item = batches[batch]; geometry = geo[item.geometry]; material = materials[item.material]
        abi._append_row(rows, 1, role, len(rows), image, abi.VERTICES, abi.INDICES,
            geometry[5], geometry[6], 0, cursor, 0, root,
            abi.SHADOW_COLOR if role == abi.SHADOW_ROLE else abi.COLOR, depth, state, material.ident,
            image_id(image) if image != abi.UINT_MAX else 0, light, face, item.geometry)
        row = list(rows[-1]); row[abi.TABLE_REF] = table
        row[abi.INSTANCE_COUNT] = len(item.models)
        row[abi.SOURCE_PASS], row[BATCH], row[MATERIAL_ORDINAL] = geometry[8], batch, item.material
        rows[-1] = tuple(row)

    for light in range(light_count):
        if shadow_mask & (1 << light):
            dense = (shadow_mask & ((1 << light)-1)).bit_count()
            for face in range(6):
                for batch in caster_batches:
                    add(batch, abi.SHADOW_ROLE, 81, SHADOW_BACK, light=light+1, face=face, depth=40+6*dense+face)
    for batch, row in enumerate(batches):
        add(batch, abi.AMBIENT_ROLE, 80, BASE_FRONT if materials[row.material].cull else BASE_BACK)
    for light in range(light_count):
        for batch in lit_batches:
            add(batch, abi.LIGHT_ROLE, light_root(light, shadow_mask), LIGHT_BACK, light=light+1)
    for batch, row in enumerate(batches):
        material = materials[row.material]
        add(batch, abi.POST_ROLE, 90+material.image, POST_FRONT if material.cull else POST_BACK, image=material.image)
    assert len(rows) == draw_count
    offsets = (32, 32+12*g, 32+12*g+8*i, 32+12*g+8*i+16*k,
               32+12*g+8*i+16*k+8*b, 32+12*g+8*i+16*k+8*b+len(palette))
    header = (abi.V10_DRAW_MAGIC if version == 10 else MAGIC, version, offsets[-1]+32*draw_count, table, draw_count, g, i, k,
              model_count, b, len(palette), light_count, shadow_mask, caster_mask,
              stored, placements, view, submitted, *offsets, *(0,)*8)
    return TablePlan(header, tuple(geo), tuple(image_rows), tuple(material_rows),
                     tuple(batch_rows), tuple(palette), tuple(rows))


def roots(table, post=None):
    lights, shadow, casters = table.header[11:14]
    init, surface, output = table.families
    result = [
        abi.RootRole(50, init, (('draw_table','srv',8,abi.TABLE), ('arguments','uav',0,0))),
        abi.RootRole(51, init, (('vertices','uav',0,abi.VERTICES), ('indices','uav',1,abi.INDICES),
            ('draw_table','srv',8,abi.TABLE), ('geometry_recipe','srv',0,0))),
        abi.RootRole(52, init, (('attenuation','uav',0,abi.ATTENUATION),)),
    ]
    if table.version == 10:
        import nw06_retained_shell_wire as shell
        result.append(abi.RootRole(shell.ROOT,init,(('vertices','uav',0,abi.VERTICES),
            ('indices','uav',1,abi.INDICES),('shell_input','uav',2,0),('shell_output','uav',3,0),
            ('draw_table','srv',8,abi.TABLE),('subdivided_shell_recipe','srv',0,0))))
    tick_table = (('time','cbv',0,abi.CLOCK), ('draw_table','srv',8,abi.TABLE))
    result.append(abi.RootRole(80, surface, tick_table, True))
    if shadow and casters:
        result.append(abi.RootRole(81, surface, tick_table, True))
    for light in range(lights):
        ident = light_root(light, shadow)
        if any(row.id == ident for row in result):
            continue
        bindings = (*tick_table, ('attenuation','srv',1,abi.ATTENUATION))
        if shadow & (1 << light):
            start = 40+6*(shadow & ((1 << light)-1)).bit_count()
            bindings += tuple((f'shadow{face}','srv',2+face,start+face) for face in range(6))
        result.append(abi.RootRole(ident, surface, bindings, True))
    for i, row in enumerate(table.images):
        image = row[1]
        bindings=(('image_work_a','uav',6,image+1),('image_work_b','uav',7,image+2),('image','uav',8,image))
        if table.version == 10 and row[6] == 2:
            bindings+=(('ordered_dots_recipe','srv',0,dots_recipe_id(i)),)
        result.extend((abi.RootRole(60+i, init, bindings),
            abi.RootRole(90+i, surface, (*tick_table, ('image','srv',1,image)), True)))
    present = ('color','srv',0,abi.COLOR)
    if post is not None:
        scene = ('scene','srv',0,abi.COLOR)
        filtered = ('filtered','srv',1,0)
        target = ('destination','uav',1,0)
        bank = (spatial.RESOURCE_NAME,'srv',spatial.SLOT,spatial.RESOURCE)
        result.extend((abi.RootRole(spatial.COLOR_ROOT,output,(scene,target)),
                       abi.RootRole(spatial.BLUR_ROOT,output,(filtered,bank,target)),
                       abi.RootRole(spatial.MERGE_ROOT,output,(scene,filtered,target))))
        present = ('color','srv',1,post.final_merge)
    result.append(abi.RootRole(99, output, (('time','cbv',0,abi.CLOCK), present,
                                           ('output','uav',0,abi.PRESENTED))))
    return tuple(result)


def computes(table, chains, extent, post=None):
    if len(chains) != len(table.images):
        raise ValueError('RDL8 live image chain count')
    prefix = f'RetainedV{table.version}'
    result = [abi.ComputeRole(500+r[abi.DRAW_ID], 50, prefix+'ArgsCS', 'init', (1,1,1),
        (1,1,1), (abi.TABLE,r[abi.ARGUMENT]), 'arguments', r[abi.DRAW_ID]) for r in table.draws]
    result.append(abi.ComputeRole(600,52,'RetainedAttenuationCS','init',(64,1,1),(512,1,1),
                                  (abi.ATTENUATION,), 'attenuation'))
    for i, row in enumerate(table.geometries):
        if table.version == 10 and row[2] == 3:
            import nw06_retained_shell_wire as shell
            levels,aliases=shell_shape(row)
            def shell_role(ident,entry,count,role,source,target,level=0):
                result.append(abi.ComputeRole(ident,shell.ROOT,entry,'init',(64,1,1),((count+63)//64,1,1),
                    (abi.VERTICES,abi.INDICES,source,target,abi.TABLE,row[1]),role,i,level))
            shell_role(610,prefix+'ShellSeedCS',2*aliases,'shell_seed',shell.WORK_B,shell.WORK_A)
            source,target=shell.WORK_A,shell.WORK_B
            for level in range(1,levels+1):
                count=12*((1<<level)+1)**2
                shell_role(610+level,prefix+f'ShellStep{level}CS',count,'shell_step',source,target,level)
                source,target=target,source
            shell_role(614,prefix+'ShellEmitCS',row[4],'shell_emit',source,target)
            continue
        entry = prefix+('StaticGroupCS' if row[2] == 1 else 'DeformedGroupCS')
        result.append(abi.ComputeRole(601+i,51,entry,'init',(64,1,1),((row[4]+63)//64,1,1),
            (abi.VERTICES,abi.INDICES,abi.TABLE,row[1]), 'group', i))
    for i, stages in enumerate(chains):
        if not 1 <= len(stages) <= 29:
            raise ValueError('RDL8 image stage count')
        image = image_id(i)
        for j, stage in enumerate(stages):
            dots = table.version == 10 and table.images[i][6] == 2
            group = 1 if dots and j == 1 else 64
            resources=(image+1,image+2,image)+((dots_recipe_id(i),) if dots else ())
            result.append(abi.ComputeRole(700+32*i+j,60+i,stage.entry,'init',(group,1,1),
                ((stage.threads+group-1)//group,1,1), resources, 'chain', i, j))
    return (*result, *frame_computes(table.version, extent, post))


def frame_computes(version, extent, post=None):
    def dispatch(ident, root, entry, shape, resources, role, index=0):
        w, h = shape
        return abi.ComputeRole(ident,root,entry,'frame',(8,8,1),((w+7)//8,(h+7)//8,1),resources,role,index)

    result = []
    source = abi.COLOR
    entry = f'RetainedV{version}OutputCS'
    if post is not None:
        result.append(dispatch(880,spatial.COLOR_ROOT,'RetainedSpatialColorCS',post.storage,
                               (abi.COLOR,spatial.WORK_A),'spatial_color'))
        source, target = spatial.WORK_A, spatial.WORK_B
        for index in range(len(post.stages)):
            result.append(dispatch(881+index,spatial.BLUR_ROOT,'RetainedSpatialBlurCS',post.storage,
                                   (source,spatial.RESOURCE,target),'spatial_blur',index))
            source, target = target, source
        result.append(dispatch(889,spatial.MERGE_ROOT,'RetainedSpatialMergeCS',post.active,
                               (abi.COLOR,source,target),'spatial_merge'))
        source = target
        entry = 'RetainedSpatialOutputCS'
    result.append(dispatch(900,99,entry,extent,(abi.CLOCK,source,abi.PRESENTED),'output'))
    return tuple(result)
