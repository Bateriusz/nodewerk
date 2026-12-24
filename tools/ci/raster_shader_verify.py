"""Closed raster-role replay using the existing authenticated DXC tool pair.

The caller first reconstructs the complete source-selected package program.
Only compiler-attribution metadata and the independently checked bitcode hash
line may differ across the pinned Windows/Linux pair. No other IR, signature,
resource, stage or container content is normalized.
"""
from __future__ import annotations

import hashlib
import re
import struct

import film_glare_wire
import film_surface_screen
import nwp_raster
import nw06_retained_layout as retained
from offline_shader_pack import validate_dxil_container
from solid_surface_shader_verify import IDENT, PARTS, sha


def need(condition, message):
    if not condition:
        raise ValueError("raster shader replay: " + message)


# These names are the actual finite compiler roles, not a configurable entry
# allowlist. The old SolidSurfaceReplay keeps its separate three-role grammar.
ROLES = {
    "SkinPaletteCS":("cs_6_0",(1,1,1),nwp_raster.SKIN),
    **{entry:("cs_6_0",(64,1,1),nwp_raster.SKIN) for entry in (
        "SkinControlsCS","SkinCentresCS","SkinEdgesEvenCS","SkinNormalsCS")},
    **{entry:("cs_6_0",(64,1,1),nwp_raster.INIT) for entry in (
        "RasterSeedCS","RasterSubdivideCS","RasterSubdivideStencilsCS","RasterMeshCS","RasterMeshTopologyCS","RasterSectionCS","RasterInstanceCS","RasterImageCS","RasterMipCS",
        "RasterWorkCS","RasterFilterCS","RasterStoreCS","RasterDisplaceCS","RasterBoundsCS","RasterCenterCS","RasterArgsCS",
        "RasterInstanceBankCS","RasterArgumentsCS")},
    "RasterVS":("vs_6_0",(1,1,1),nwp_raster.SURFACE),
    "RasterPS":("ps_6_0",(1,1,1),nwp_raster.SURFACE),
    "RasterOutputCS":("cs_6_0",(8,8,1),nwp_raster.OUTPUT),
    "RasterSpatialSeedCS":("cs_6_0",(8,8,1),nwp_raster.SPATIAL),
    "RasterSpatialTapCS":("cs_6_0",(8,8,1),nwp_raster.SPATIAL),
    "RasterSpatialTintCS":("cs_6_0",(8,8,1),nwp_raster.SPATIAL),
    **{entry:("cs_6_0",(64,1,1),retained.INIT) for entry in (
        "RetainedProducerCS","RetainedReceiverCS","RetainedAttenuationCS","RetainedPackCS","RetainedMipCS")},
    "RetainedArgsCS":("cs_6_0",(1,1,1),retained.INIT),
    "RetainedPoseCS":("cs_6_0",(64,1,1),retained.OUTPUT),
    "RetainedOutputCS":("cs_6_0",(8,8,1),retained.OUTPUT),
    **{entry:("vs_6_0",(1,1,1),retained.SURFACE) for entry in (
        "RetainedProducerVS","RetainedShadowVS","RetainedCameraVS")},
    **{entry:("ps_6_0",(1,1,1),retained.SURFACE) for entry in (
        "RetainedProducerPS","RetainedShadowPS","RetainedAmbientPS","RetainedLightPS","RetainedPostPS")},
    **{entry:("cs_6_0",(8,8,1),"compute.math_noise") for entry in (
        "CSMain","FilmPrepare","FilmRefit","FilmCompose",*film_surface_screen.ENTRIES,
        *film_surface_screen.DOF_ENTRIES,"FilmSurfaceFinalize",*film_glare_wire.STAGES)},
}
PROGRAM = {"cs_6_0":0x50060,"vs_6_0":0x10060,"ps_6_0":0x00060}


def role_contract(entry, target, group, family):
    expected=ROLES.get(entry) if type(entry) is str else None
    # Retained v2 has its own closed family while preserving the same finite
    # shader stages and entry-point grammar. Exact source replay still binds
    # every generated role; a v2 suffix on any unrelated family is rejected.
    if expected is not None and expected[2] in retained.FAMILIES and family==expected[2]+".v2":
        expected=(*expected[:2],family)
    static_entries = {"RetainedArgsCS", "RetainedAttenuationCS", "RetainedOutputCS",
                      "RetainedShadowVS", "RetainedCameraVS", "RetainedShadowPS",
                      "RetainedAmbientPS", "RetainedLightPS", "RetainedPostPS"}
    image_entries = {"RetainedStaticCS", "RetainedImageWorkCS", "RetainedImageBranchAffineCS",
                     "RetainedImageMergeCS", "RetainedImageBlurXCS", "RetainedImageBlurYCS",
                     "RetainedImageTransformCS", "RetainedImageStore15CS", "RetainedImageMip15CS"}
    if entry in static_entries and expected is not None and family == expected[2]+".v3":
        expected = (*expected[:2], family)
    if entry in image_entries:
        expected = ("cs_6_0", (64,1,1), retained.V3_INIT)
    # RDL4 has the ordinary retained INIT/FRAME stages plus its one sampled
    # producer PS and the closed source15 image stages. RDL3's StaticCS is not
    # an RDL4 role: producer geometry has its explicit RetainedProducerCS.
    if family in retained.V4_FAMILIES:
        original = ROLES.get(entry)
        if original is not None and original[2] in retained.FAMILIES:
            expected = (*original[:2],original[2]+".v4")
        elif entry == "RetainedSampledProducerPS":
            expected = ("ps_6_0",(1,1,1),retained.V4_SURFACE)
        elif entry in image_entries-{ "RetainedStaticCS" }:
            expected = ("cs_6_0",(64,1,1),retained.V4_INIT)
    # RDL5 reuses only the closed static source15 role grammar. Motion lives
    # in the existing camera/shadow vertex roles, never a new compute stage.
    if family in retained.V5_FAMILIES:
        original = ROLES.get(entry)
        if entry in static_entries and original is not None:
            expected = (*original[:2], original[2]+".v5")
        elif entry in image_entries:
            expected = ("cs_6_0", (64,1,1), retained.V5_INIT)
    if family in retained.V6_FAMILIES:
        original = ROLES.get(entry)
        if entry in static_entries and original is not None:
            expected = (*original[:2], original[2]+".v6")
        elif entry in (image_entries - {"RetainedStaticCS"}) | {"RetainedStaticGroupCS", "RetainedStaticGroupDeformedCS"}:
            expected = ("cs_6_0", (64,1,1), retained.V6_INIT)
    if family in retained.V7_FAMILIES:
        original = ROLES.get(entry)
        if entry in static_entries and original is not None:
            expected = (*original[:2], original[2]+".v7")
        elif entry in (image_entries - {"RetainedStaticCS"}) | {
                "RetainedStaticGroupCS", "RetainedBoxCS", "RetainedSphereCS"}:
            expected = ("cs_6_0", (64,1,1), retained.V7_INIT)
        elif entry in {"RetainedOpaquePS", "RetainedAdditivePS"}:
            expected = ("ps_6_0", (1,1,1), retained.V7_SURFACE)
    if family in retained.V8_FAMILIES | retained.V9_FAMILIES | retained.V10_FAMILIES:
        if family in retained.V10_FAMILIES:
            prefix, init, surface, output = "RetainedV10", retained.V10_INIT, retained.V10_SURFACE, retained.V10_OUTPUT
        elif family in retained.V9_FAMILIES:
            prefix, init, surface, output = "RetainedV9", retained.V9_INIT, retained.V9_SURFACE, retained.V9_OUTPUT
        else:
            prefix, init, surface, output = "RetainedV8", retained.V8_INIT, retained.V8_SURFACE, retained.V8_OUTPUT
        expected = {
            prefix+"ArgsCS": ("cs_6_0", (1,1,1), init),
            prefix+"OutputCS": ("cs_6_0", (8,8,1), output),
            **{name: ("cs_6_0", (64,1,1), init) for name in
               (image_entries - {"RetainedStaticCS"}) | {
                   "RetainedAttenuationCS", prefix+"StaticGroupCS", prefix+"DeformedGroupCS"}},
            **{name: ("vs_6_0", (1,1,1), surface) for name in
               (prefix+"CameraVS", prefix+"ShadowVS")},
            **{name: ("ps_6_0", (1,1,1), surface) for name in
               (prefix+"BasePS", prefix+"LightPS", prefix+"PostPS", "RetainedShadowPS")},
        }.get(entry)
        if family in retained.V10_FAMILIES:
            if entry in {"RetainedV10ShellSeedCS", "RetainedV10ShellEmitCS", "RetainedV10DotsClear15CS",
                         "RetainedV10ShellStep1CS", "RetainedV10ShellStep2CS", "RetainedV10ShellStep3CS"}:
                expected = ("cs_6_0", (64,1,1), init)
            elif entry == "RetainedV10DotsScatter15CS":
                expected = ("cs_6_0", (1,1,1), init)
            elif entry == "RetainedV10ShellCameraVS":
                expected = ("vs_6_0", (1,1,1), surface)
            elif entry in {"RetainedSpatialColorCS", "RetainedSpatialBlurCS", "RetainedSpatialMergeCS", "RetainedSpatialOutputCS"}:
                expected = ("cs_6_0", (8,8,1), output)
    if family in retained.V12_FAMILIES:
        init,surface,output=retained.V12_INIT,retained.V12_SURFACE,retained.V12_OUTPUT
        expected={
            "RetainedV12ArgsCS":("cs_6_0",(1,1,1),init),
            "RetainedV10DotsScatter15CS":("cs_6_0",(1,1,1),init),
            "RetainedV12FramePoseCS":("cs_6_0",(1,1,1),output),
            **{name:("cs_6_0",(64,1,1),init) for name in (
                "RetainedAttenuationCS","RetainedV12ProceduralGeometryCS","RetainedV12ProceduralGeometryTableCS",
                "RetainedV12OutwardEmitCS",
                "RetainedV10ShellSeedCS","RetainedV10ShellStep1CS","RetainedV10ShellStep2CS","RetainedV10ShellStep3CS",
                "RetainedV10ShellEmitCS","RetainedV10DotsClear15CS","RetainedImageStore15CS","RetainedImageMip15CS",
                *(f"RetainedImageProgram{stage}CS" for stage in ("Glow","Seed","Fade","Copy","Affine","Store","Mip")))},
            **{name:("cs_6_0",(8,8,1),output) for name in (
                "RetainedSpatialColorCS","RetainedSpatialBlurCS","RetainedSpatialMergeCS","RetainedSpatialOutputCS")},
            **{name:("vs_6_0",(1,1,1),surface) for name in ("RetainedV12CameraVS","RetainedV12ShadowVS")},
            **{name:("ps_6_0",(1,1,1),surface) for name in (
                "RetainedShadowPS","RetainedV12BasePS","RetainedV12LightPS","RetainedV12PostPS","RetainedV12AdditivePS")},
        }.get(entry)
    need(expected==(target,tuple(group),family),
         "unsupported entry, target, thread group or family")
    return entry.encode("ascii")


def layout(raw, target):
    need(target in PROGRAM and len(raw)>=56 and struct.unpack_from("<I",raw,28)==(6,),
         "unexpected target or part count")
    stock=validate_dxil_container(raw,allow_test_container=False,reject_debug_reflection=True)
    need(stock["shader_model"]==target and stock["feature_flags"]==0,
         "container does not implement the demanded Common shader stage")
    pos=56
    parts=[]
    for expected,offset in zip(PARTS,struct.unpack_from("<6I",raw,32),strict=True):
        need(pos==offset and pos+8<=len(raw),"noncontiguous part or invalid offset")
        name,size=struct.unpack_from("<4sI",raw,pos)
        need(name==expected,"unknown, missing, reordered or duplicate part")
        start=pos+8;pos=start+size
        need(pos<=len(raw) and pos%4==0,"invalid part length/alignment")
        parts.append(raw[start:pos])
    need(pos==len(raw),"trailing container bytes")
    dxil=parts[-1]
    need(len(dxil)>=28,"truncated program")
    program,words,magic,version,offset,size=struct.unpack_from("<II4sIII",dxil)
    need((program,magic,version,offset)==(PROGRAM[target],b"DXIL",0x100,16)
         and words*4==len(dxil),"unexpected stage program header/version")
    end=24+size
    need(dxil[24:28]==b"BC\xc0\xde" and 0<=len(dxil)-end<4 and not any(dxil[end:]),
         "invalid bitcode extent, padding or magic")
    digest=hashlib.md5(dxil[24:end],usedforsecurity=False).digest()
    need(parts[-2]==bytes(4)+digest,"shader HASH flags/digest mismatch")
    return tuple(parts[:4]),digest.hex().encode("ascii")


def stencil_ir(dump, count):
    """Independently require the bounded raw table and the precise scalar loop."""
    need(type(count) is int and 8 <= count <= 4098, "missing or invalid stencil position extent")
    binding_lines = [tuple(row.split()) for row in dump.splitlines() if
                     re.match(rb"^;\s+(texture|UAV|cbuffer|sampler)\s", row)]
    need(binding_lines == [
        (b";", b"texture", b"byte", b"r/o", b"T0", b"t0", b"1"),
        (b";", b"UAV", b"u32", b"buf", b"U0", b"u2", b"1"),
        (b";", b"UAV", b"u32", b"buf", b"U1", b"u7", b"1"),
    ], "stencil DXIL binding inventory differs")
    handles = {tuple(key): value for value, *key in re.findall(
        rb"(%[0-9]+) = call %dx.types.Handle @dx.op.createHandle\(i32 57, i8 ([01]), i32 ([01]), i32 ([027]), i1 false\)", dump)}
    need(set(handles) == {(b"0", b"0", b"0"), (b"1", b"0", b"2"), (b"1", b"1", b"7")}
         and dump.count(b"call %dx.types.Handle @dx.op.createHandle(") == 3, "stencil DXIL handles differ")
    load = re.findall(rb"@dx.op.bufferLoad.i32\(i32 68, %dx.types.Handle (%[0-9]+), i32 (%[0-9]+), i32 undef\)", dump)
    store = re.findall(rb"@dx.op.bufferStore.i32\(i32 69, %dx.types.Handle (%[0-9]+),", dump)
    raw, previous, current = (handles[key] for key in ((b"0", b"0", b"0"), (b"1", b"0", b"2"), (b"1", b"1", b"7")))
    need([handle for handle, _ in load] == [raw]*4 + [previous]*3 and store == [current]*3,
         "stencil DXIL must read only the four raw words and write the three destination coordinates")
    row_start, row_end, term_index, term_weight = (address for _, address in load[:4])
    add = {dest: (src, int(delta)) for dest, src, delta in re.findall(
        rb"(%[0-9]+) = add i32 (%[0-9]+), ([0-9]+)", dump)}
    shifts = {dest: int(power) for dest, power in re.findall(
        rb"(%[0-9]+) = shl i32 %[0-9]+, ([0-9]+)", dump)}
    base = 4*(count+1)
    need(shifts.get(row_start) == 2 and add.get(row_end) == (row_start, 4)
         and term_index in add and term_weight in add
         and shifts.get(add[term_index][0]) == 3
         and add[term_index][1] == base and add[term_weight] == (add[term_index][0], base+4)
         and re.search(rb"icmp ugt i32 %[0-9]+, "+str(count-1).encode()+rb"\n", dump),
         "stencil DXIL row/term address, stride or bound differs")
    fp = re.findall(rb" = (f(?:add|mul|sub|div|rem) .+)", dump)
    need(len(fp) == 6 and all(op.startswith((b"fmul float ", b"fadd float ")) for op in fp)
         and sum(op.startswith(b"fmul ") for op in fp) == 3
         and not re.search(rb"(?im)(^@|\b(?:fma|fmad|fast|reassoc|contract)\b)", dump),
         "stencil DXIL contains shader-local data or non-precise arithmetic")


def mesh_topology_ir(dump, shape):
    """Check role-specific raw bindings in addition to full canonical replay."""
    from nwp_raster_mesh_topology import layout, uses_table
    need(type(shape) is tuple and len(shape) == 5 and all(type(x) is int for x in shape),
         "missing mesh-topology shape")
    slot, positions, vertices, indices, normal_mode = shape
    need(slot in (0,1,2,7) and normal_mode in (0,1) and uses_table(layout(
        positions, vertices, indices, bool(normal_mode))[-1]), "invalid mesh-topology shape")
    lines = [row.split() for row in dump.splitlines() if re.match(rb"^;\s+(texture|UAV|cbuffer|sampler)\s", row)]
    typed = {b"u" + str(slot).encode(), b"u4"}
    need(len(lines) == 4 and all(len(row) == 7 and row[-1] == b"1" for row in lines) and
         {row[-2] for row in lines if row[1:4] == [b"UAV", b"u32", b"buf"]} == typed and
         len([row for row in lines if row[1:4] == [b"texture", b"byte", b"r/o"] and row[-2] == b"t0"]) == 1 and
         len([row for row in lines if row[1:3] == [b"UAV",b"byte"] and row[-2] == b"u3"]) == 1,
         "mesh-topology DXIL binding inventory differs")
    for count in (vertices, indices):
        need(re.search(rb"icmp (?:ult i32 %[0-9]+, "+str(count).encode()+rb"|ugt i32 %[0-9]+, "+
                       str(count-1).encode()+rb")\n", dump),
             "mesh-topology vertex or index lane bound differs")
    need(not re.search(rb"(?im)(^@|\b(?:fma|fmad|reassoc|contract)\b)", dump),
         "mesh-topology DXIL retains globals or contract/reassociation flags")
    fast = [row.strip() for row in dump.splitlines() if re.search(rb"\bfast\b", row)]
    if normal_mode:
        need(not fast, "zero-normal topology unexpectedly uses fast arithmetic")
    else:
        # Legacy final normalization was never precise: the confirmed
        # stock shape is one terminal validity compare and three multiplications
        # by that normalization's own rsqrt. No loop term is exempted.
        need(len(fast) == 4, "unexpected fast operations in ordered mesh topology")
        compare = re.fullmatch(rb"%[0-9]+ = fcmp fast oge float (%[0-9]+), 0x3EF0000000000000", fast[0])
        last = [re.fullmatch(rb"%[0-9]+ = fmul fast float (%[0-9]+), (%[0-9]+)", row) for row in fast[1:]]
        need(compare is not None and all(last), "fast operations are not solely stock terminal normalization")
        squared = re.escape(compare[1])
        common = last[0][1]
        accum = [m[2] for m in last]
        need(len(set(accum)) == 3 and all(m[1] == common for m in last)
             and re.search(rb"(?m)^\s*" + re.escape(common) +
                 rb" = call float @dx.op.unary.f32\(i32 25, float " + squared + rb"\)", dump),
             "terminal normalization does not use its guarded squared length")
        args = rb"".join(rb", float " + re.escape(x) for x in (*accum,*accum))
        need(re.search(rb"(?m)^\s*" + squared + rb" = call float @dx.op.dot3.f32\(i32 55" +
                       args + rb"\)", dump), "terminal normalization does not use the three ordered accumulators")


def program(dump, platform, digest, *, entry, target, group, family, stencil_count=None, mesh_shape=None):
    name=role_contract(entry,target,group,family)
    if entry == "RasterSubdivideStencilsCS":
        stencil_ir(dump, stencil_count)
    if entry == "RasterMeshTopologyCS":
        mesh_topology_ir(dump, mesh_shape)
    lines=dump.split(b"\n")
    def metadata_root(label):
        rows=[line for line in lines if line.startswith(label+b" = ")]
        need(len(rows)==1,"missing or repeated "+label.decode())
        match=re.fullmatch(re.escape(label)+rb" = !\{(![0-9]+)\}",rows[0])
        need(match is not None,"unexpected "+label.decode()+" shape")
        return match.group(1)
    ident=metadata_root(b"!llvm.ident")
    leaf=ident+b' = !{!"'+IDENT[platform]+b'"}'
    need(lines.count(leaf)==1 and len(re.findall(re.escape(ident)+rb"(?![0-9])",dump))==2,
         "unexpected or shared compiler identity")
    hline=b"; shader hash: "+digest
    need([line for line in lines if line.startswith(b"; shader hash:")]==[hline],
         "disassembled digest differs from checked container")
    stage=target[:2].encode("ascii")
    model=metadata_root(b"!dx.shaderModel")
    need(lines.count(model+b' = !{!"'+stage+b'", i32 6, i32 0}')==1,"wrong shader-model metadata")
    entry_id=metadata_root(b"!dx.entryPoints")
    pattern=re.escape(entry_id)+rb' = !\{void \(\)\* @'+name+rb', !"'+name+rb'", (?:null|![0-9]+), (?:null|![0-9]+), (?:null|![0-9]+)\}'
    need(lines.count(b"define void @"+name+b"() {")==1
         and sum(re.fullmatch(pattern,line) is not None for line in lines)==1,
         "not the source-selected single entry")
    threads=[line for line in lines if line.startswith(b"; NumThreads=")]
    if target=="cs_6_0":
        need(threads==[("; NumThreads=(%d,%d,%d)"%tuple(group)).encode("ascii")],"wrong compute thread group")
    else:
        need(not threads and lines.count(b"; "+({"vs_6_0":b"Vertex","ps_6_0":b"Pixel"}[target])+b" Shader")==1,
             "wrong graphics stage metadata")
    lines[lines.index(leaf)]=ident+b' = !{!"pinned compiler pair"}'
    lines[lines.index(hline)]=b"; shader hash: checked against own bitcode"
    return b"\n".join(lines)


class RasterShaderReplay:
    """Share one existing pinned installer/isolated validator for all films."""
    def __init__(self, tooling):
        self.tooling=tooling
        self.compiled={}

    def signature(self, raw, path, platform, checked, role):
        parts,digest=checked
        path.write_bytes(raw)
        need(self.tooling._run([self.tooling.validator,path])==b"","native DXIL validator emitted diagnostics")
        dump=self.tooling._run([self.tooling.dxc,"-dumpbin",path])
        return parts,program(dump,platform,digest,**role)

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family, stencil_count=None, mesh_shape=None):
        """Shipping entry point: actual bytes must have pinned Windows attribution."""
        receipt = self._verify(hlsl=hlsl, slot=slot, actual_dxil=actual_dxil, entry_point=entry_point,
                               target=target, thread_group=thread_group, family=family,
                               stencil_count=stencil_count, actual_platform="windows", mesh_shape=mesh_shape)
        receipt["windows_dxil_sha256"] = receipt.pop("actual_dxil_sha256")
        return receipt

    def _verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family, stencil_count,
                actual_platform, mesh_shape=None):
        need(type(slot) is int and slot>=0 and type(hlsl) is str and bool(hlsl)
             and type(actual_dxil) is bytes,"invalid source, slot or sealed bytes")
        group=tuple(thread_group)
        role_contract(entry_point,target,group,family)
        checked=layout(actual_dxil,target)
        self.tooling._setup()
        role=dict(entry=entry_point,target=target,group=group,family=family,stencil_count=stencil_count,mesh_shape=mesh_shape)
        key=(hlsl,entry_point,target,group,family,stencil_count,mesh_shape)
        if key not in self.compiled:
            stem=f"raster-{slot}"
            path=self.tooling.work/(stem+".dxil")
            path.unlink(missing_ok=True)
            (self.tooling.work/(stem+".hlsl")).write_bytes(hlsl.encode("utf-8"))
            need(self.tooling._run([self.tooling.dxc,"-T",target,"-E",entry_point,"-HV","2021","-O2",
                "-Qstrip_reflect","-Qstrip_debug","-Fo",path.name,stem+".hlsl"])==b"",
                "compiler emitted diagnostics")
            expected=path.read_bytes()
            self.compiled[key]=(self.signature(expected,path,"linux",layout(expected,target),role),sha(expected))
            self.tooling.compile_count+=1
        signature,linux_sha=self.compiled[key]
        actual=self.signature(actual_dxil,self.tooling.work/"raster-sealed.dxil",actual_platform,checked,role)
        need(signature==actual,"sealed "+entry_point+" differs from independently compiled program")
        self.tooling.checked_slots+=1
        return {"actual_dxil_sha256":sha(actual_dxil),"linux_dxil_sha256":linux_sha,
                "canonical_ir_sha256":sha(signature[1])}
