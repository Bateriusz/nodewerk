"""Nonregistered linked authority/handoff checks, no device or real DXC."""
from dataclasses import replace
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
        return dict(distinct_compiles=len(self.expected),matched_slots=self.matched)


class NeutralComparator:
    def __init__(self, tooling):
        self.tooling=tooling

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        self.tooling.expected.add((hlsl,entry_point,target,family,tuple(thread_group)))
        self.tooling.matched+=1
        return dict(windows_dxil_sha256=sha(actual_dxil),linux_dxil_sha256=sha(hlsl.encode()),
                    canonical_ir_sha256=sha(entry_point.encode()))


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
    assert not shipping._LINKED_RGT1_ENABLED
    lowered=delivery.lower_current(document,film,whole.overlay_atlas(film,extent),extent)
    model=wire.decode_package(package_raw,allow_dev=True)
    # This attribution is only the synthetic comparator's input contract.
    cap=replace(model.capability,toolchain_dxc_version="1.8.2407.7",toolchain_identity="dxc:1.8.2407.7")
    model=replace(model,capability=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint()))
    package_raw=wire.encode_package(model)
    authority={"repository":"Bateriusz/nodewerk","source":"a"*40,"tree":"b"*40,"run":"19","attempt":"1",
               "target":"sample.neutral","profile":"FHD","plan":"f"*64,"artifact":{"id":"3","sha256":"d"*64}}
    sealed={k:authority[k] for k in ("repository","source","tree","run","attempt","plan")}
    sealed["target"]={"id":authority["target"]}
    receipt_raw=shipping.encode(sealed)
    authority["receipt_sha256"]=sha(receipt_raw)
    args=dict(target=authority["target"],profile="FHD",receipt_raw=receipt_raw,graph_raw=graph_raw,
              package_raw=package_raw,pe_raw=b"synthetic PE identity only",manifest_raw=b"synthetic manifest identity")
    binding=delivery.bind_current(authority,**args)
    ctx=dict(authority,plan_id=authority["plan"])
    assert local._candidate_rgt1_authority(ctx,sealed["target"],sha(receipt_raw),authority["artifact"])==authority
    rejects("no authenticated original archive",lambda:delivery.bind_current(
        {k:v for k,v in authority.items() if k!="artifact"},**args))
    rejects("stale planned source in sealed receipt",lambda:delivery.bind_current(dict(authority,source="e"*40),**args))
    rejects("stale planned attempt in sealed receipt",lambda:delivery.bind_current(dict(authority,attempt="2"),**args))
    rejects("wrong receipt custody",lambda:delivery.bind_current(authority,**dict(args,receipt_raw=b"other")))
    before=time.monotonic()+80
    with patch.object(tools,"SolidSurfaceReplay",NeutralTooling), patch.object(raster,"RasterShaderReplay",NeutralComparator):
        proof=shipping.verify_linked_programs(document,film,model,lowered,extent,archive=None,
                     sampled_remaining=80,expires=before,rgt1_binding=binding)
    roles=shipping.program_replay_roles(proof)
    typed,sampled=roles[delivery.ROLE],roles[shipping.RETAINED_SAMPLING_PROGRAMS]
    assert set(roles)=={delivery.ROLE,shipping.RETAINED_SAMPLING_PROGRAMS}
    assert [r["slot"] for r in typed["records"]]==[15,22,91,98]
    selected,expected=verify._typed_rdl12_neutral_demands(document,film,model,lowered,extent)
    values=dict(binding=binding,film=film,extent=extent,selected=selected,typed=expected,expires=before)
    delivery.join_receipt(typed,sampled,**values)
    prepared=delivery.prepare_join(**values)
    with tempfile.TemporaryDirectory(prefix="rgt1-neutral-demand-") as directory:
        root=Path(directory)
        request_raw=shipping.encode({"profile":"FHD","input":authority["receipt_sha256"]})
        shipping.seal_profile_rgt1_demand(root,request_raw,prepared)
        admitted=shipping.receive_profile_rgt1_demand(root,request_raw,authority,{"extent":list(extent)})
        shipping.join_profile_rgt1_proof(admitted,proof,before)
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
        rejects(label,lambda:delivery.join_receipt(alternate,sampled,**values))
    rejects("omitted peer/actual sampled slot",lambda:delivery.join_receipt(
        typed,dict(sampled,records=sampled["records"][1:]),**values))
    rejects("expired parent replay",lambda:delivery.join_receipt(typed,sampled,**dict(values,expires=time.monotonic()-1)))
    rejects("unversioned typed role",lambda:shipping.program_replay_roles({delivery.ROLE:typed}))
    with patch.object(shipping,"_LINKED_RGT1_ENABLED",True), patch.object(shipping,"_reopen_film_structure",
            return_value=(document,film,model,lowered,extent,binding)):
        shipping.verify_profile_rgt1_join(sealed["target"],scratch,{"name":"FHD"},None,proof,authority,before)
        rejects("missing typed parent envelope",lambda:shipping.verify_profile_rgt1_join(
            sealed["target"],scratch,{"name":"FHD"},None,sampled,authority,before))
    origin={k:delivery._HISTORIC[k] for k in delivery._KEYS | {"verifier_job"}}
    historic=delivery.admit_historical_archive(origin,original.read_bytes())
    with zipfile.ZipFile(original) as z:
        old={"target":"sample.theta","profile":"FHD","receipt_raw":z.read("receipt.json"),
             "graph_raw":z.read("source/theta.nwgraph"),"package_raw":z.read("FHD/film.nwp"),
             "pe_raw":z.read("FHD/nodewerk-player.exe"),"manifest_raw":z.read("FHD/composition.json")}
        delivery.historical_member_check(historic,**old)
        rejects("historical other profile",lambda:delivery.historical_member_check(historic,**dict(old,profile="QHD")))
        rejects("historical modified manifest",lambda:delivery.historical_member_check(historic,**dict(old,manifest_raw=b"new")))
    rejects("historical source without accepted run",lambda:delivery.admit_historical_archive(dict(origin,run="1"),original.read_bytes()))
    print("PASS linked authority/worker-parent receipt, synthetic comparison only")


if __name__=="__main__":
    main()

