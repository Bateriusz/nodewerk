"""Nonregistered linked authority/handoff checks, no device or real DXC."""
from dataclasses import replace
import ast
import hashlib
import json
import struct
from hashlib import sha256
from pathlib import Path
import runpy
import sys
import tempfile
import time
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[2]
fx=runpy.run_path(str(Path(__file__).with_name("replay_control.py")))
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import production_distribution as shipping
import film_local_delivery as local
import retained_sampling_shader_verify as verify
import retained_v12_delivery as delivery
import raster_shader_verify as raster
import solid_surface_shader_verify as tools


def sha(raw):
    return sha256(raw).hexdigest()


def rejects(label, call):
    try:
        call()
    except ValueError:
        print("rejected",label)
    else:
        raise AssertionError("incorrectly admitted "+label)


class NeutralTooling:
    """Synthetic package bytes cannot stand in for accepted Windows DXIL."""
    def __init__(self, *, archive=None, expires=None):
        assert expires is None or expires>time.monotonic()
        self.expected=set()
        self.matched=0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def metrics(self):
        return dict(distinct_compiles=len(self.expected),matched_slots=self.matched,
                    peak_single_tool_rss_kib=0,wall_seconds_since_first_replay=0)

    def verify(self, *, hlsl, slot, actual_dxil, entry_point):
        self.expected.add((hlsl,entry_point))
        self.matched+=1
        return dict(windows_dxil_sha256=sha(actual_dxil),linux_dxil_sha256=sha(hlsl.encode()),
                    canonical_ir_sha256=sha(entry_point.encode()))

    def verify_layered_compositor(self, **args):
        return self.verify(**args,entry_point="FilmCompose")


class NeutralComparator:
    def __init__(self, tooling):
        self.tooling=tooling

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        self.tooling.expected.add((hlsl,entry_point,target,family,tuple(thread_group)))
        self.tooling.matched+=1
        return dict(windows_dxil_sha256=sha(actual_dxil),linux_dxil_sha256=sha(hlsl.encode()),
                    canonical_ir_sha256=sha(entry_point.encode()))


def load_helper(path,name):
    node=next(x for x in ast.parse((ROOT/path).read_text()).body if isinstance(x,ast.FunctionDef) and x.name==name)
    exec(compile(ast.Module(body=[node],type_ignores=[]),path,"exec"),globals())


def synthetic_package(film,lowered):
    resources,params,init,frames,roots,codes,_=lowered
    shader_roots=whole.shader_root_ids(init)
    stages={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}
    globals()["nwp"]=wire
    load_helper("tests/test_nw03_package_contract.py","make_dxil_container")
    load_helper("tests/test_nw06_raster_package.py","with_capability")
    shaders=tuple(wire.ShaderRecord(i,s.entry_point,s.target,make_dxil_container(shader_type=stages[s.target]),
        shader_roots[i],s.family,*s.thread_group) for i,s in enumerate(codes,1))
    model=with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint="sha256:v1:"+"8"*64,
        toolchain_dxc_version="1.8.2407.7",toolchain_identity="dxc:1.8.2407.7"),
        resources=resources,parameters=params,initialization=init,frame=frames,shaders=shaders,
        root_signatures=whole.program_roots(roots),audio_song=film.score,flags=wire.linked_film_flags(params)))
    raw=wire.encode_package(model)
    return wire.decode_package(raw,allow_dev=True),raw


def no_typed_source(document,film,extent,authority,expires):
    # Real stock sampled renderer9. The stock RDL12 shell-only source keeps
    # unused root 51, but that older package reader requires all roots used.
    child=compiler.load_graph(ROOT/"fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph")
    source=child.source_text
    shell=replace(film,clips=tuple(replace(cue,graph=source,sources={"graph":sha(source.encode())}) for cue in film.clips))
    lowered=delivery.lower_current(document,shell,whole.overlay_atlas(shell,extent),extent)
    m,_=synthetic_package(shell,lowered)
    selected,typed=verify._typed_rdl12_neutral_demands(document,shell,m,lowered,extent)
    assert selected and not typed
    with patch.object(tools,"SolidSurfaceReplay",NeutralTooling), patch.object(raster,"RasterShaderReplay",NeutralComparator):
        proof=shipping.verify_linked_programs(document,shell,m,lowered,extent,archive=None,sampled_remaining=80,expires=expires)
    roles=proof["roles"]
    rejects("neutral proof cannot enter the ordinary replay decoder",lambda:shipping.program_replay_roles(proof))
    rejects("neutral proof cannot enter the exact Theta envelope",lambda:shipping._campaign_replay_roles(proof))
    assert set(roles)=={delivery.SAMPLED}
    demand=delivery.prepare_join(authority=authority,binding=None,film=shell,extent=extent,selected=selected,
        typed=typed,expires=expires)
    delivery.join_prepared(roles,demand,expires=expires)
    rejects("no-typed source missing required sampled material",lambda:delivery.join_prepared({},demand,expires=expires))
    print("checked",len(selected),"actual stock renderer9 sampled-only records")


def synthetic_inventory(authority,args):
    receipt={k:authority[k] for k in ("repository","source","tree","run","attempt","plan")}
    receipt["target"]={"id":authority["target"]}
    profile=args["profile"]
    receipt["files"]={name:sha(args[field]) for name,field in (
        (args["graph_member"],"graph_raw"),(profile+"/film.nwp","package_raw"),
        (profile+"/nodewerk-player.exe","pe_raw"),(profile+"/composition.json","manifest_raw"))}
    raw=shipping.encode(receipt)
    return dict(authority,receipt_sha256=sha(raw)),dict(args,receipt_raw=raw)


def mixed_common(document,film,extent,authority,args,expires):
    def clip(template,path):
        child=compiler.load_graph(ROOT/path)
        # Promote only this offline synthetic fixture's admitted production extent.
        child.settings.update(nw05_output_width="1920",nw05_output_height="1080")
        root=next(n for n in child.nodes.values() if n.operator_id=="nw.shader.film")
        config=json.loads(root.params["production"][0])
        config["rendering"].update(width=1920,height=1080)
        root.params["production"]=[json.dumps(config,sort_keys=True)]
        source=compiler.emit_semantic_graph_text(child)
        return replace(template,graph=source,sources={"graph":sha(source.encode())})
    mixed=replace(film,clips=(film.clips[0],clip(film.clips[1],"fixtures/nw13/nw45-point-shadow-r3.nwgraph"),
        clip(film.clips[2],"fixtures/nw13/quad-fracture/neutral.nwgraph")))
    lowered=delivery.lower_current(document,mixed,whole.overlay_atlas(mixed,extent),extent)
    m,raw=synthetic_package(mixed,lowered)
    authority,raw_members=synthetic_inventory(authority,dict(args,package_raw=raw))
    bound=delivery.bind_current(authority,**raw_members)
    selected,typed=verify._typed_rdl12_neutral_demands(document,mixed,m,lowered,extent)
    common=delivery.project_common(mixed,m,lowered)
    assert typed and set(common)=={delivery.POINT,delivery.QUAD}
    with patch.object(tools,"SolidSurfaceReplay",NeutralTooling), patch.object(raster,"RasterShaderReplay",NeutralComparator):
        proof=shipping.verify_linked_programs(document,mixed,m,lowered,extent,archive=None,sampled_remaining=80,
                                             expires=expires,_campaign_rgt1=bound)
    roles=proof["roles"]
    rejects("neutral proof cannot enter the ordinary replay decoder",lambda:shipping.program_replay_roles(proof))
    rejects("neutral proof cannot enter the exact Theta envelope",lambda:shipping._campaign_replay_roles(proof))
    assert set(roles)=={delivery.POINT,delivery.QUAD,delivery.SAMPLED,delivery.ROLE}
    demand=delivery.prepare_join(authority=authority,binding=bound,film=mixed,extent=extent,selected=selected,
        typed=typed,common=common,expires=expires)
    delivery.join_prepared(roles,demand,expires=expires)
    for name in (delivery.POINT,delivery.QUAD):
        rejects("mixed omitted "+name,lambda:delivery.join_prepared(
            {k:v for k,v in roles.items() if k!=name},demand,expires=expires))
        rejects("mixed dummy "+name,lambda:delivery.join_prepared(dict(roles,**{name:{"fake":1}}),demand,expires=expires))
        changed=dict(roles[name],programs=[dict(roles[name]["programs"][0],windows_dxil_sha256="7"*64),
                                            *roles[name]["programs"][1:]])
        rejects("mixed donor SHA "+name,lambda:delivery.join_prepared(
            dict(roles,**{name:changed}),demand,expires=expires))
    print("checked mixed RGT1 + independent actual Common slot hashes",len(common[delivery.POINT]["programs"]),
          len(common[delivery.QUAD]["programs"]))


def neutral_controller_proof(authority, members, extent, expires):
    """Five structural RGT1/Sampled slots for the isolated controller join."""
    from types import SimpleNamespace

    binding = delivery.bind_current(authority,**members)
    film = SimpleNamespace(digest="sha256:v1:"+sha(b"neutral controller composition"))
    tooling = NeutralTooling(expires=expires)
    checker = NeutralComparator(tooling)
    selected, typed, checked = [], [], []
    for index, ordinal in enumerate((0, 1, 2, 5, 6)):
        program = f"neutral generated kernel {ordinal}"
        code = SimpleNamespace(hlsl=program,hlsl_sha256=sha(program.encode()),
            entry_point="RetainedV12ProceduralGeometryTableCS",target="cs_6_0",
            family="procedural",thread_group=(64,1,1))
        row = SimpleNamespace(shader_id=31+index,root_signature_id=17,blob=f"neutral actual bytes {ordinal}".encode())
        occurrences = [[ordinal,sha(f"neutral owner {ordinal}".encode())]]
        owner, resource = 4+index, 40+index
        local_slot = 601 + ordinal
        selected.append((owner,occurrences,local_slot,code,row))
        typed.append(SimpleNamespace(table=owner,ordinal=ordinal,recipe=30+index,resource=resource,root=17,
            local_slot=local_slot,shader=row,code=code,upload=1,dispatch=2,occurrences=occurrences,
            recipe_sha256=sha(b"recipe"),table_sha256=sha(b"table"),root_sha256=sha(b"root"),
            windows_dxil_sha256=sha(row.blob)))
        checked.append(checker.verify(hlsl=code.hlsl,slot=row.shader_id,actual_dxil=row.blob,
            entry_point=code.entry_point,target=code.target,thread_group=code.thread_group,family=code.family))
    expected = delivery.prepare_join(authority=authority,binding=binding,film=film,extent=extent,
                                    selected=selected,typed=typed,expires=expires,common={})
    records = [delivery.project_record(demand,result) for demand,result in zip(typed,checked,strict=True)]
    proof = {"format":shipping._CAMPAIGN_FORMAT,"version":1,"roles":{
        delivery.ROLE:delivery.make_receipt(binding,film.digest,extent,records),
        delivery.SAMPLED:dict(source=film.digest,extent=list(extent),
            records=[{**slot,**result} for slot,result in zip(expected["sampled"],checked,strict=True)],
            seconds=0.0,metrics=tooling.metrics())}}
    return expected,proof


def main():
    scratch=Path(sys.argv[1]).resolve(strict=True)
    original=Path(sys.argv[2]).resolve(strict=True)
    for name,pin in fx["PINS"].items():
        member=scratch/name
        assert member.is_file() and not member.is_symlink() and sha(member.read_bytes())==pin,name
    import os
    os.environ["NODEWERK_NW03_TEST_DIGEST"]="1"
    compiler._NW02_DIGEST_BINARY=False
    graph_raw=(scratch/"linked/master.nwgraph").read_bytes()
    package_raw=(scratch/"linked-typed.nwp").read_bytes()
    document=compiler.load_graph(scratch/"linked/master.nwgraph")
    film=composition.read(document)
    extent=(1920,1080)
    lowered=delivery.lower_current(document,film,whole.overlay_atlas(film,extent),extent)
    model=wire.decode_package(package_raw,allow_dev=True)
    # This attribution is only the synthetic comparator's input contract.
    cap=replace(model.capability,toolchain_dxc_version="1.8.2407.7",toolchain_identity="dxc:1.8.2407.7")
    model=replace(model,capability=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint()))
    package_raw=wire.encode_package(model)
    authority={"repository":"Bateriusz/nodewerk","source":"a"*40,"tree":"b"*40,"run":"19","attempt":"1",
               "target":"sample.neutral","profile":"FHD","plan":"f"*64,"artifact":{"id":"3","sha256":"d"*64}}
    args=dict(target=authority["target"],profile="FHD",graph_member="source/neutral.nwgraph",graph_raw=graph_raw,
              package_raw=package_raw,pe_raw=b"synthetic PE identity only",manifest_raw=b"synthetic manifest identity")
    authority,args=synthetic_inventory(authority,args)
    receipt_raw=args["receipt_raw"]
    sealed=json.loads(receipt_raw)
    binding=delivery.bind_current(authority,**args)
    ctx=dict(authority,plan_id=authority["plan"])
    assert local._candidate_profile_authority(ctx,sealed["target"]["id"],sha(receipt_raw),authority["artifact"])==authority
    rejects("no authenticated original archive",lambda:delivery.bind_current(
        {k:v for k,v in authority.items() if k!="artifact"},**args))
    rejects("stale planned source in sealed receipt",lambda:delivery.bind_current(dict(authority,source="e"*40),**args))
    rejects("stale planned attempt in sealed receipt",lambda:delivery.bind_current(dict(authority,attempt="2"),**args))
    rejects("wrong receipt custody",lambda:delivery.bind_current(authority,**dict(args,receipt_raw=b"other")))
    rejects("changed archived PE under unchanged receipt",lambda:delivery.bind_current(
        authority,**dict(args,pe_raw=b"foreign")))
    before=time.monotonic()+80
    with patch.object(tools,"SolidSurfaceReplay",NeutralTooling), patch.object(raster,"RasterShaderReplay",NeutralComparator):
        proof=shipping.verify_linked_programs(document,film,model,lowered,extent,archive=None,
                     sampled_remaining=80,expires=before,_campaign_rgt1=binding)
    roles=proof["roles"]
    rejects("neutral proof cannot enter the ordinary replay decoder",lambda:shipping.program_replay_roles(proof))
    rejects("neutral proof cannot enter the exact Theta envelope",lambda:shipping._campaign_replay_roles(proof))
    typed,sampled=roles[delivery.ROLE],roles[shipping.RETAINED_SAMPLING_PROGRAMS]
    assert set(roles)=={delivery.ROLE,shipping.RETAINED_SAMPLING_PROGRAMS}
    assert [r["slot"] for r in typed["records"]]==[15,22,91,98]
    selected,expected=verify._typed_rdl12_neutral_demands(document,film,model,lowered,extent)
    values=dict(authority=authority,binding=binding,film=film,extent=extent,selected=selected,typed=expected,expires=before)
    prepared=delivery.prepare_join(**values)
    delivery.join_prepared(roles,prepared,expires=before)
    empty=delivery.prepare_join(**dict(values,binding=None,selected=[],typed=[]))
    delivery.join_prepared({},empty,expires=before)
    rejects("omitted rather than explicit empty demand",lambda:shipping.join_profile_rgt1_proof(None,None,before))
    rejects("explicit empty result with unexpected sampled role",lambda:delivery.join_prepared(
        {delivery.SAMPLED:sampled},empty,expires=before))
    with tempfile.TemporaryDirectory(prefix="rgt1-neutral-demand-") as directory:
        root=Path(directory)
        request_raw=shipping.encode({"profile":"FHD","input":authority["receipt_sha256"]})
        shipping.seal_profile_rgt1_demand(root,request_raw,prepared)
        admitted=shipping.receive_profile_rgt1_demand(root,request_raw,authority,{"extent":list(extent)})
        delivery.join_prepared(proof["roles"],admitted,expires=before)
        rejects("foreign retired source-demand request",lambda:shipping.receive_profile_rgt1_demand(
            root,b"foreign",authority,{"extent":list(extent)}))
        rejects("retired demand bound to another run",lambda:shipping.receive_profile_rgt1_demand(
            root,request_raw,dict(authority,run="999"),{"extent":list(extent)}))
    for label,alternate in (
        ("omitted required typed role",None),
        ("foreign typed binding",dict(typed,binding=dict(binding,artifact={"id":"4","sha256":"2"*64}))),
        ("omitted owner",dict(typed,records=typed["records"][1:])),
        ("wrong actual typed SHA",dict(typed,records=[dict(typed["records"][0],windows_dxil_sha256="7"*64),
                                                      *typed["records"][1:]])),
    ):
        rejects(label,lambda:delivery.join_prepared(
            {delivery.SAMPLED:sampled,**({delivery.ROLE:alternate} if alternate is not None else {})},
            prepared,expires=before))
    rejects("omitted peer/actual sampled slot",lambda:delivery.join_prepared(
        dict(roles,**{delivery.SAMPLED:dict(sampled,records=sampled["records"][1:])}),prepared,expires=before))
    rejects("expired parent replay",lambda:delivery.join_prepared(roles,prepared,expires=time.monotonic()-1))
    rejects("unversioned typed role",lambda:shipping.program_replay_roles({delivery.ROLE:typed}))
    rejects("offline join is not campaign authority",lambda:shipping.verify_profile_rgt1_join(
        sealed["target"],scratch,{"name":"FHD"},None,proof,authority,before))
    no_typed_source(document,film,extent,authority,before)
    mixed_common(document,film,extent,authority,args,before)
    origin={k:delivery._HISTORIC[k] for k in delivery._KEYS | {"verifier_job"}}
    original_zip=original.read_bytes()
    with zipfile.ZipFile(original) as z:
        old={"target":"sample.theta","profile":"FHD","receipt_raw":z.read("receipt.json"),
             "graph_raw":z.read("source/theta.nwgraph"),"package_raw":z.read("FHD/film.nwp"),
             "pe_raw":z.read("FHD/nodewerk-player.exe"),"manifest_raw":z.read("FHD/composition.json"),
             "read_source":lambda name,size:z.read("source/"+name)}
        delivery.historical_member_check(origin,original_zip,**old)
        rejects("historical other profile",lambda:delivery.historical_member_check(origin,original_zip,**dict(old,profile="QHD")))
        rejects("historical modified manifest",lambda:delivery.historical_member_check(origin,original_zip,**dict(old,manifest_raw=b"new")))
        rejects("historic exact tuple without original ZIP",lambda:delivery.historical_member_check(origin,None,**old))
        rejects("historic exact original ZIP but other staged source",lambda:delivery.historical_member_check(
            origin,original_zip,**dict(old,read_source=lambda name,size:b"foreign")))
        rejects("historical source without accepted run",lambda:delivery.historical_member_check(dict(origin,run="1"),original_zip,**old))
        try:
            shipping.verify_film(None,None,None,None,_historical_archive=origin)
        except TypeError:
            print("rejected direct-call historical bypass in ordinary endpoint")
        else:
            raise AssertionError("ordinary verifier accepts historical mode")
        def reopen(*args,**kwargs):
            delivery.historical_member_check(*kwargs["_original_history_input"],**old)
            return document,film,model,extent,lowered,(),(),b"",b"",scratch,None
        with patch.object(shipping,"_reopen_film_structure",reopen), patch.object(shipping,"verify_linked_programs",return_value=sampled):
            result=shipping.verify_historical_theta_fhd(None,None,None,None,authenticated_origin=origin,
                original_zip=original_zip,expires=before)
            rejects("historic endpoint without actual ZIP",lambda:shipping.verify_historical_theta_fhd(
                None,None,None,None,authenticated_origin=origin,original_zip=None,expires=before))
            assert result["qualifies_current"] is False
            rejects("historic audit result submitted as qualifying receipt",lambda:shipping.program_replay_roles(result))
    with tempfile.TemporaryDirectory(prefix="rgt1-clock-") as directory:
        bad=Path(directory)/"sampled-clock.json"
        bad.write_bytes(b" "*257)
        rejects("oversize retired sampled clock",lambda:verify.sampled_usage([bad]))

    print("PASS linked authority/worker-parent receipt, synthetic comparison only")


if __name__=="__main__":
    main()

