"""Disposable receiver controls using public NWP and the real portable planner.

Allocation values below are explicitly simulated controls, never GPU evidence.
The compiled engine supplies upload/descriptor/plan expectations independently
of the Python allocation receiver.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci/pr_focused"), str(ROOT / "tests")]
import nwp_package as nwp
import nwp_retained
import ordered_surfaces_links_allocation as allocation
import ordered_surfaces_source_controls as controls
from test_nw06_ordered_surfaces_wire import linked_program
from test_nw06_retained_wire import standalone


ADAPTER = dict(adapter_vendor_id=0x1414,adapter_device_id=0x8c,adapter_subsystem_id=0,
               adapter_luid_low=73,adapter_luid_high=-1,adapter_is_software=True,
               driver_version="simulated-test-query",windows_build_number=1)


@pytest.fixture(scope="module")
def native_probe(tmp_path_factory):
    cxx = shutil.which("g++")
    if not cxx:
        pytest.skip("independent portable engine allocation control requires g++")
    folder = tmp_path_factory.mktemp("allocation-native-plan")
    source = folder / "query.cpp"
    source.write_text(r'''
#include <cassert>
#include <fstream>
#include <iterator>
#include "player/package_player.cpp"
int main(int argc,char** argv) {
    assert(argc==2);std::ifstream in(argv[1],std::ios::binary);
    const std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(in)),{});
    nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
    assert(nw::package::DecodePackage(bytes.data(),bytes.size(),package,diagnostics,true));
    const auto plan=nw::player::BuildNonAliasedResourcePlan(package,nw::player::SimulateResourceAllocation,nullptr);
    assert(plan.exit_code==nw::player::ExitCode::Success);
    std::printf("{\"upload_width\":%llu,\"cbv\":%zu,\"sampler\":%zu,\"plan_bytes\":%llu,\"plan\":[",
        static_cast<unsigned long long>(nw::player::MaximumInitialUploadBytes(package)),
        nw::player::CountCbvSrvUavDescriptors(package),nw::player::CountSamplerDescriptors(package),
        static_cast<unsigned long long>(plan.plan.total_engine_bytes));
    bool comma=false;
    for(const auto& row:plan.plan.placements) {
        if(comma)std::putchar(',');comma=true;
        std::printf("{\"resource\":%u,\"frame_slot\":%u,\"aliased\":%s,\"bytes\":%llu,\"alignment\":%llu,\"offset\":%llu}",
            row.descriptor.resource_id,row.frame_slot_instance,row.aliased?"true":"false",
            static_cast<unsigned long long>(row.allocation_size_bytes),
            static_cast<unsigned long long>(row.allocation_alignment),
            static_cast<unsigned long long>(row.heap_offset_bytes));
    }
    std::puts("]}");
}
''', encoding="utf-8")
    binary = folder / "query"
    subprocess.run([cxx,"-std=c++20","-O1","-DNW_PROFILE_DEV=1","-ffunction-sections","-fdata-sections",
        "-Wl,--gc-sections","-I",str(ROOT/"src"),"-I",str(ROOT/"src/player"),"-I",str(ROOT/"src/package"),
        "-I",str(ROOT/"src/platform"),str(source),str(ROOT/"src/package/nwp_format.cpp"),
        str(ROOT/"src/player/resource_plan.cpp"),"-o",str(binary)], check=True, timeout=90)
    return binary


@pytest.fixture(scope="module")
def cases(tmp_path_factory, native_probe):
    folder = tmp_path_factory.mktemp("allocation-packages")
    document = controls.front_control()
    recipe = json.loads(document.nodes["body"].params["recipe"][0]);recipe["levels"] = 3
    controls.put_json(document,"body","recipe",recipe)
    direct = standalone(document=document)
    linked = linked_program(folder / "linked")[-1]
    result = {}
    for name,model in (("direct",direct),("linked",linked)):
        raw = nwp.encode_package(model)
        public = nwp.decode_package(raw,allow_dev=True)
        assert nwp.encode_package(public) == raw
        path = folder / (name+".nwp");path.write_bytes(raw)
        native = json.loads(subprocess.run([str(native_probe),str(path)],capture_output=True,text=True,
                                          check=True,timeout=10).stdout)
        result[name] = (public,sha256(raw).hexdigest(),native)
    return result


def evidence(case, frames):
    model,package_sha,native = case
    resources = {r.resource_id:r for r in model.resources}
    plan = {r["resource"]:r for r in native["plan"]}
    roles,source_banks = [],{}
    for p in model.parameters:
        if p.type != "retained_draws_v7":continue
        owner,rows = nwp_retained.decode(p.value)
        source_banks[str(owner)] = "b"*64
        entries = [("vertices",rows[0].vertex),("indices",rows[0].index)]
        entries += [("arguments_"+str(i),r.arguments) for i,r in enumerate(rows)]
        entries += [("image_"+str(i),next(r.retained for r in rows if r.image==i)) for i in range(4)]
        for role,rid in entries:
            roles.append(dict(owner=owner,resource=rid,bytes=resources[rid].size_bytes,role=role,
                              file=f"surface_{owner}_{role}.bin",sha256="c"*64))
    initial = dict(package_sha256=package_sha,buffers=sorted(roles,key=lambda r:(r["owner"],r["role"])),
                   source_banks=source_banks,numeric={k:dict(normal=0,uv=0) for k in source_banks})
    dimensions = {p.name:struct.unpack("<I",p.value)[0] for p in model.parameters
                  if p.name in ("nw05.present.width","nw05.present.height")}
    extent = dimensions["nw05.present.width"],dimensions["nw05.present.height"]
    record = dict(package_sha256=package_sha,plan_bytes=native["plan_bytes"],plan=deepcopy(native["plan"]),
        engine_upload_bytes=2*native["upload_width"],phase="frame" if frames else "initialization",
        tick=2000 if frames else None,frames_rendered=frames,using_aliased_plan=False,**ADAPTER,
        native_resources=[],uploads=[],alias_heap_bytes=0,alias_heap_alignment=0,
        descriptors=[],timestamp_readback=dict(buffer_width=16,bytes=65536,alignment=65536),
        timestamp_query_heap=dict(descriptor_source="successful_create_query_heap",
                                  type=1,count=2,node_mask=0,driver_storage_bytes=None),
        pipelines=[i.operands[0].value for i in model.initialization if i.opcode in
            ("init.create_pipeline","init.create_graphics_pipeline","init.create_graphics_pipeline_state")],
        shader_blob_bytes=sum(len(s.blob) for s in model.shaders),parameter_bytes=sum(len(p.value) for p in model.parameters),
        root_count=len(model.root_signatures),driver_pso_storage_bytes=None,descriptor_storage_bytes=None,
        display_texture_bytes=0,display_pipeline=True,display_root=True,swapchain_buffers=0,readbacks=[],
        fence_value=0,fence_completed=0,fence_retired=True)
    formats = {"DXGI_FORMAT_R8G8B8A8_UNORM":28,"DXGI_FORMAT_R32G32B32A32_FLOAT":2,
               "DXGI_FORMAT_R32_UINT":42,"DXGI_FORMAT_D32_FLOAT":40}
    for resource in model.resources:
        if resource.usage == "sampler":continue
        buffer = resource.kind == "buffer"
        record["native_resources"].append(dict(resource=resource.resource_id,frame_slot=0,
            dimension=1 if buffer else 3,width=resource.size_bytes if buffer else resource.width,
            height=1 if buffer else resource.height,depth_or_array=1 if buffer else resource.array_size,
            mips=1 if buffer else resource.mip_levels,format=0 if buffer else 39 if resource.usage=="dsv_srv" else formats[resource.format],
            samples=1,bytes=plan[resource.resource_id]["bytes"],alignment=plan[resource.resource_id]["alignment"]))
    record["engine_resource_bytes"] = sum(r["bytes"] for r in record["native_resources"])
    for slot in range(2):
        record["uploads"].append(dict(slot=slot,buffer_width=native["upload_width"],recorded_upload_size=native["upload_width"],
            bytes=native["upload_width"],alignment=65536,fence_value=0))
    heaps = [(0,native["cbv"]+1,1),(1,native["sampler"],1),
             (2,sum(r.usage in ("rtv","rtv_srv") for r in model.resources),0),
             (3,sum(r.usage in ("dsv","dsv_srv") for r in model.resources),0)]
    record["descriptors"] = [dict(type=kind,count=count,flags=flags,address_increment=32) for kind,count,flags in heaps if count]
    present, = {i.operands[0].value for i in model.frame if i.opcode == "frame.present"}
    observations = [(r["resource"],r["bytes"],0) for r in roles]
    observations += [(present,extent[0]*extent[1]*16,i+1) for i in range(frames)]
    for index,(rid,size,number) in enumerate(observations):
        fence = 100+2*index
        record["readbacks"].append(dict(resource=rid,offset=0,requested=size,
            bytes=(size+65535)//65536*65536,alignment=65536,fence_value=fence,fence_completed=fence,
            restored_state=8,frames_rendered=number))
    record["fence_value"] = record["fence_completed"] = fence
    kwargs = dict(package_sha=package_sha,adapter=ADAPTER,extent=extent,frames=frames,tick=record["tick"])
    return record,model,initial,kwargs


@pytest.mark.parametrize("name",["direct","linked"])
@pytest.mark.parametrize("frames",[0,1,3])
def test_source_bound_allocation_and_relocated_readback_accounting(cases,name,frames):
    record,model,initial,kwargs = evidence(cases[name],frames)
    result = allocation.verify(record,model,initial,**kwargs)
    assert result["upload_buffer_width"] == cases[name][2]["upload_width"]
    assert result["frame_readbacks"] == frames and result["init_readbacks"] == len(initial["buffers"])
    assert result["sampler_plan_only_bytes"] == 0
    assert result["root_count"] == len(model.root_signatures)
    assert set(result["opaque_driver_storage_bytes"]) == {"descriptor_heaps","pipeline_states","root_signatures","query_heaps"}
    assert all(value is None for value in result["opaque_driver_storage_bytes"].values())
    assert result["known_resident_resource_bytes"] == record["engine_resource_bytes"]+record["engine_upload_bytes"]+65536
    if name == "direct":assert result["upload_buffer_width"] > 65536
    if name == "linked":assert len(initial["source_banks"]) == 2


@pytest.mark.parametrize("mutation",[
    "package","adapter","plan-id","plan-duplicate","plan-overflow","plan-alias","plan-bool",
    "resource-query","resource-dimensions","missing-resource","missing-initial","initial-owner",
    "readback-order","readback-state","readback-extent","readback-missing","readback-fence","final-fence",
    "foreign-query","upload-width","upload-query","upload-fence","descriptor-count","pipeline","root-count",
    "shader-bytes","parameter-bytes","opaque-pso","opaque-descriptors","opaque-query","timestamp-width",
    "query-type","query-descriptor-source",
    "display","display-pipeline","extra-field","wrong-frame","wrong-tick",
])
def test_receiver_rejects_foreign_or_incomplete_accounting(cases,mutation):
    record,model,initial,kwargs = evidence(cases["linked"],3)
    if mutation == "package":record["package_sha256"] = "d"*64
    elif mutation == "adapter":record["adapter_luid_low"] += 1
    elif mutation == "plan-id":record["plan"][0]["resource"] += 1
    elif mutation == "plan-duplicate":record["plan"][1] = deepcopy(record["plan"][0])
    elif mutation == "plan-overflow":record["plan"][0]["bytes"] = (1 << 64)-2
    elif mutation == "plan-alias":record["plan"][0]["aliased"] = True
    elif mutation == "plan-bool":record["plan"][0]["frame_slot"] = False
    elif mutation == "resource-query":record["native_resources"][0]["bytes"] *= 2
    elif mutation == "resource-dimensions":record["native_resources"][0]["width"] += 1
    elif mutation == "missing-resource":record["native_resources"].pop()
    elif mutation == "missing-initial":initial["buffers"].pop()
    elif mutation == "initial-owner":initial["buffers"][0]["owner"] += 1
    elif mutation == "readback-order":record["readbacks"][0],record["readbacks"][1] = record["readbacks"][1],record["readbacks"][0]
    elif mutation == "readback-state":record["readbacks"][0]["restored_state"] = 0
    elif mutation == "readback-extent":record["readbacks"][-1]["requested"] -= 16
    elif mutation == "readback-missing":record["readbacks"].pop()
    elif mutation == "readback-fence":record["readbacks"][0]["fence_completed"] -= 1
    elif mutation == "final-fence":record["fence_completed"] -= 1
    elif mutation == "foreign-query":record["readbacks"][-1]["bytes"] *= 2
    elif mutation == "upload-width":record["uploads"][0]["buffer_width"] -= 65536
    elif mutation == "upload-query":record["uploads"][0]["bytes"] *= 2
    elif mutation == "upload-fence":record["uploads"][0]["fence_value"] = 1
    elif mutation == "descriptor-count":record["descriptors"][0]["count"] += 1
    elif mutation == "pipeline":record["pipelines"][0] += 1
    elif mutation == "root-count":record["root_count"] += 1
    elif mutation == "shader-bytes":record["shader_blob_bytes"] += 1
    elif mutation == "parameter-bytes":record["parameter_bytes"] += 1
    elif mutation == "opaque-pso":record["driver_pso_storage_bytes"] = 0
    elif mutation == "opaque-descriptors":record["descriptor_storage_bytes"] = 0
    elif mutation == "opaque-query":record["timestamp_query_heap"]["driver_storage_bytes"] = 0
    elif mutation == "timestamp-width":record["timestamp_readback"]["buffer_width"] = 32
    elif mutation == "query-type":record["timestamp_query_heap"]["type"] = 2
    elif mutation == "query-descriptor-source":record["timestamp_query_heap"]["descriptor_source"] = "GetDesc"
    elif mutation == "display":record["display_texture_bytes"] = 65536
    elif mutation == "display-pipeline":record["display_pipeline"] = False
    elif mutation == "extra-field":record["ignored"] = True
    elif mutation == "wrong-frame":record["frames_rendered"] += 1
    elif mutation == "wrong-tick":record["tick"] += 1
    with pytest.raises(ValueError):allocation.verify(record,model,initial,**kwargs)
