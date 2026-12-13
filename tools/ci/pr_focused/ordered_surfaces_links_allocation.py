"""Independent receipt checks for the disposable ordinary Studio observer.

The caller supplies the public-decoded, source-bound package and its completed
INIT receipt. Adapter query values are observations, not simulated allocation
sizes. The selected host forces committed resources and two upload slots.
Opaque driver objects have counts only; their storage is never inferred.
"""
from __future__ import annotations

from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import nw06_retained_layout as abi
import nwp_retained

U64 = (1 << 64)-1
U32 = (1 << 32)-1
HASH = re.compile(r"[0-9a-f]{64}\Z")
ADAPTER = ("adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id", "adapter_luid_low",
           "adapter_luid_high", "adapter_is_software", "driver_version", "windows_build_number")
FIELDS = set(ADAPTER) | {
    "package_sha256", "plan_bytes", "engine_resource_bytes", "engine_upload_bytes", "phase", "tick",
    "frames_rendered", "using_aliased_plan", "plan", "native_resources", "uploads", "alias_heap_bytes",
    "alias_heap_alignment", "descriptors", "timestamp_readback", "timestamp_query_heap", "pipelines",
    "shader_blob_bytes", "parameter_bytes", "root_count", "driver_pso_storage_bytes", "descriptor_storage_bytes",
    "display_texture_bytes", "display_pipeline", "display_root", "swapchain_buffers", "readbacks",
    "fence_value", "fence_completed", "fence_retired",
}
FORMATS = {"DXGI_FORMAT_R8G8B8A8_UNORM": 28, "DXGI_FORMAT_R32G32B32A32_FLOAT": 2,
           "DXGI_FORMAT_R32_UINT": 42, "DXGI_FORMAT_D32_FLOAT": 40}
BPE = {"DXGI_FORMAT_R8G8B8A8_UNORM": 4, "DXGI_FORMAT_R32G32B32A32_FLOAT": 16,
       "DXGI_FORMAT_R32_UINT": 4, "DXGI_FORMAT_D32_FLOAT": 4}


def need(condition, reason):
    if not condition:
        raise ValueError("ordered source allocation: " + reason)


def integer(value, label, *, minimum=0, maximum=U64):
    need(type(value) is int and minimum <= value <= maximum, "invalid integer " + label)
    return value


def shape(value, fields, label):
    need(type(value) is dict and set(value) == set(fields), "foreign fields in " + label)


def sequence(value, count, label):
    need(type(value) is list and len(value) == count, "incomplete " + label)


def total(values, label):
    result = 0
    for value in values:
        result += integer(value, label)
        need(result <= U64, "overflow in " + label)
    return result


def roundup(value, alignment):
    result = (value+alignment-1)//alignment*alignment
    return integer(result, "rounded upload")


def query(row, minimum, label):
    size = integer(row["bytes"], label+" allocation", minimum=1, maximum=U64-1)
    integer(row["alignment"], label+" alignment", minimum=1)
    need(size >= minimum, "query is smaller than the resource: " + label)
    return size


def descriptor(resource):
    """The actual MakeResourceDesc fields exposed by the private observer."""
    if resource.kind == "buffer":
        return dict(dimension=1, width=resource.size_bytes, height=1, depth_or_array=1,
                    mips=1, format=0, samples=1)
    need(resource.kind in ("texture2d", "texture3d") and resource.format in FORMATS,
         "unsupported package allocation descriptor")
    return dict(dimension=3 if resource.kind == "texture2d" else 4, width=resource.width,
        height=resource.height, depth_or_array=resource.array_size if resource.kind == "texture2d" else resource.depth,
        mips=resource.mip_levels, format=39 if resource.usage == "dsv_srv" else FORMATS[resource.format], samples=1)


def upload_width(model, resources):
    """Independent interpretation of the ordinary initialization upload bound."""
    histories = {h.state_id:h for h in model.history}
    largest_history = max((len(h.initial_state) for h in histories.values()), default=0)
    maximum = roundup(largest_history, 65536)*len(histories) if largest_history else 0
    integer(maximum, "history upload ring")
    for instruction in model.initialization:
        if instruction.opcode == "init.upload_history_state":
            history = histories[instruction.operands[1].value]
            maximum = max(maximum, len(history.initial_state))
        elif instruction.opcode == "init.upload_resource":
            resource = resources[instruction.operands[0].value]
            size = resource.size_bytes
            if resource.kind == "texture2d":
                need(resource.format in BPE, "unknown uploaded texture format")
                size = roundup(resource.width*BPE[resource.format], 256)*resource.height
            maximum = max(maximum, integer(size, "initial upload"))
    return roundup(maximum, 65536)


def init_states(model, resources):
    """Follow actual upload/compute binding transitions before the observation."""
    states = {rid:1024 if r.usage == "readback" else 0 for rid,r in resources.items()}
    roots = {r.root_signature_id:r for r in model.root_signatures}
    active, bound = None, []
    working = {"uav":8, "uav_srv":8, "cbv":1, "srv":64, "rtv_srv":64,
               "rtv":4, "dsv":16, "readback":1024}
    for instruction in model.initialization:
        args = instruction.operands
        if instruction.opcode in ("init.upload_resource", "init.upload_history_state"):
            rid = args[0].value
            states[rid] = working.get(resources[rid].usage, 0)
        elif instruction.opcode == "init.set_root_signature":
            active, bound = roots[args[0].value], []
        elif instruction.opcode == "init.set_descriptor_table":
            need(active is not None, "INIT descriptor has no root")
            raster = active.family == "compute.nw06.raster_init" or active.family.startswith("compute.nw06.retained_init")
            binding = next((b for b in active.bindings if b.root_parameter == args[0].value), None)
            bound.append((args[2].value, 64 if raster and binding is not None and binding.usage == "srv" else 8))
        elif instruction.opcode == "init.dispatch":
            states.update(bound)
    return states


def initial_roles(model, resources, initial, package_sha):
    need(type(initial) is dict and initial.get("package_sha256") == package_sha,
         "foreign source INIT receipt")
    ordered, owners = [], []
    for parameter in model.parameters:
        if parameter.type != abi.V7_TABLE_TYPE:
            continue
        owner, rows = nwp_retained.decode(parameter.value)
        need(owner == parameter.parameter_id and rows, "foreign RDL7 owner")
        owners.append(str(owner))
        roles = [("vertices", rows[0].vertex), ("indices", rows[0].index)]
        roles += [("arguments_"+str(i), row.arguments) for i,row in enumerate(rows)]
        for index in range(4):
            ids = {row.retained for row in rows if row.image == index}
            need(len(ids) == 1, "ambiguous image resource")
            roles.append(("image_"+str(index), next(iter(ids))))
        ordered += [dict(owner=owner, resource=rid, bytes=resources[rid].size_bytes, role=role,
                         file=f"surface_{owner}_{role}.bin") for role,rid in roles]
    need(owners and len(set(owners)) == len(owners), "missing or duplicate RDL7 bank")
    for field in ("source_banks", "numeric"):
        need(type(initial.get(field)) is dict and set(initial[field]) == set(owners), "incomplete "+field)
    need(all(type(v) is str and HASH.fullmatch(v) for v in initial["source_banks"].values()),
         "foreign source bank digest")
    buffers = initial.get("buffers")
    sequence(buffers, len(ordered), "completed INIT buffers")
    expected = {(r["owner"],r["role"]):r for r in ordered}
    seen = set()
    for row in buffers:
        shape(row, {"owner","resource","bytes","role","file","sha256"}, "completed INIT buffer")
        integer(row["owner"], "INIT owner", minimum=1, maximum=U32)
        need(type(row["role"]) is str, "invalid INIT role")
        key = row["owner"],row["role"]
        need(key in expected and key not in seen and {k:v for k,v in row.items() if k != "sha256"} == expected[key],
             "missing, duplicate or foreign completed INIT buffer")
        need(type(row["sha256"]) is str and HASH.fullmatch(row["sha256"]), "invalid INIT buffer digest")
        seen.add(key)
    return ordered


def descriptor_counts(model):
    constants = {i.operands[1].value for i in (*model.initialization,*model.frame)
                 if i.opcode in ("init.set_root_constants", "frame.set_root_constants", "frame.set_graphics_root_constants")}
    cbv = sum(2 if r.usage == "uav_srv" else int(r.usage in ("srv","uav","rtv_srv","dsv_srv") or
              (r.usage == "cbv" and r.resource_id not in constants)) for r in model.resources)
    counts = [(0, cbv+1, 1), (1, sum(r.usage == "sampler" for r in model.resources), 1),
              (2, sum(r.usage in ("rtv","rtv_srv") for r in model.resources), 0),
              (3, sum(r.usage in ("dsv","dsv_srv") for r in model.resources), 0)]
    return [dict(type=kind,count=count,flags=flags) for kind,count,flags in counts if count]


def verify(record, model, initial, *, package_sha, adapter, extent, frames, tick):
    """Verify a closed actual observation; return separated queried accounting."""
    shape(record, FIELDS, "allocation report")
    need(type(package_sha) is str and HASH.fullmatch(package_sha) and record["package_sha256"] == package_sha,
         "foreign package allocation")
    shape(adapter, ADAPTER, "adapter identity")
    for key in ADAPTER:
        need(record[key] == adapter[key] and type(record[key]) is type(adapter[key]), "foreign adapter "+key)
    need(adapter["adapter_is_software"] is True and type(adapter["driver_version"]) is str and adapter["driver_version"],
         "missing observed WARP identity")
    for key in ("adapter_vendor_id","adapter_device_id","adapter_subsystem_id","adapter_luid_low"):
        integer(adapter[key], key, maximum=U32)
    integer(adapter["adapter_luid_high"],"adapter LUID high", minimum=-(1 << 31), maximum=(1 << 31)-1)
    integer(adapter["windows_build_number"], "Windows build", minimum=1, maximum=U32)
    frames = integer(frames, "expected frames")
    need(type(extent) in (tuple,list) and len(extent) == 2, "invalid expected extent")
    width,height = [integer(v, "expected extent", minimum=1, maximum=U32) for v in extent]
    output_bytes = integer(width*height*16, "output readback bytes", minimum=1)
    need(record["frames_rendered"] == frames and type(record["frames_rendered"]) is int and
         record["phase"] == ("frame" if frames else "initialization"), "foreign frame phase")
    if frames:
        integer(tick, "expected tick")
        need(type(record["tick"]) is int and record["tick"] == tick, "foreign frame tick")
    else:
        need(tick is None and record["tick"] is None, "zero-frame profile claims a frame")
    need(record["using_aliased_plan"] is False and record["alias_heap_bytes"] == 0 and
         record["alias_heap_alignment"] == 0, "ordinary Studio observer does not use an alias heap")
    for key in ("alias_heap_bytes","alias_heap_alignment","display_texture_bytes","swapchain_buffers"):
        need(integer(record[key],key) == 0, "headless observer has foreign display/alias storage")
    # CreateSwapChainAndFrames creates the fixed display PSO/root whenever a
    # package has frame.present, including headless capture. The actual display
    # texture and swapchain remain absent because no window is created.
    need(record["display_pipeline"] is True and record["display_root"] is True and
         record["driver_pso_storage_bytes"] is None and record["descriptor_storage_bytes"] is None,
         "opaque driver storage was claimed or fixed display objects are missing")

    resources = {r.resource_id:r for r in model.resources}
    need(len(resources) == len(model.resources), "duplicate package resource")
    sequence(record["plan"], len(resources), "queried resource plan")
    plans = {}
    for row,resource in zip(record["plan"], model.resources, strict=True):
        shape(row, {"resource","frame_slot","aliased","bytes","alignment","offset"}, "plan placement")
        need(type(row["resource"]) is int and row["resource"] == resource.resource_id and
             integer(row["frame_slot"],"plan frame slot") == 0 and row["aliased"] is False and
             integer(row["offset"],"plan offset") == 0, "foreign or duplicated committed placement")
        query(row, resource.size_bytes, "package plan")
        plans[resource.resource_id] = row
    plan_bytes = total((r["bytes"] for r in record["plan"]), "package plan")
    need(integer(record["plan_bytes"],"plan total") == plan_bytes, "plan total disagrees with queries")
    realized = [r for r in model.resources if r.usage != "sampler"]
    sequence(record["native_resources"], len(realized), "actual native resources")
    for row,resource in zip(record["native_resources"], realized, strict=True):
        wanted = dict(resource=resource.resource_id, frame_slot=0, **descriptor(resource))
        shape(row, set(wanted)|{"bytes","alignment"}, "native resource")
        need(all(type(row[k]) is int and row[k] == v for k,v in wanted.items()), "native descriptor differs from package")
        query(row, resource.size_bytes, "actual package resource")
        need((row["bytes"],row["alignment"]) == (plans[resource.resource_id]["bytes"],plans[resource.resource_id]["alignment"]),
             "actual query differs from selected placement")
    package_bytes = total((r["bytes"] for r in record["native_resources"]), "realized package resources")
    need(integer(record["engine_resource_bytes"],"engine resources") == package_bytes,
         "live resource accounting differs from actual committed allocations")

    ring_width = upload_width(model, resources)
    sequence(record["uploads"], 2 if ring_width else 0, "ordinary upload slots")
    for slot,row in enumerate(record["uploads"]):
        shape(row, {"slot","buffer_width","recorded_upload_size","bytes","alignment","fence_value"}, "upload slot")
        need(integer(row["slot"],"upload slot") == slot and integer(row["buffer_width"],"upload width") == ring_width and
             integer(row["recorded_upload_size"],"recorded upload width") == ring_width and
             integer(row["fence_value"],"drained upload fence") == 0, "foreign upload ring or unretired slot")
        query(row, ring_width, "actual upload buffer")
    need(integer(record["engine_upload_bytes"],"engine upload") == 2*ring_width, "upload accounting differs from INIT maxima")
    if ring_width:
        need((record["uploads"][0]["bytes"],record["uploads"][0]["alignment"]) ==
             (record["uploads"][1]["bytes"],record["uploads"][1]["alignment"]), "identical upload descriptors have different queries")
    upload_bytes = total((r["bytes"] for r in record["uploads"]), "queried upload allocations")

    expected_descriptors = descriptor_counts(model)
    sequence(record["descriptors"], len(expected_descriptors), "descriptor heaps")
    for row,wanted in zip(record["descriptors"], expected_descriptors, strict=True):
        shape(row, {"type","count","flags","address_increment"}, "descriptor heap")
        need(all(type(row[k]) is int and row[k] == v for k,v in wanted.items()), "descriptor inventory differs")
        integer(row["address_increment"], "descriptor stride", minimum=1, maximum=U32)
    created_roots = [i.operands[0].value for i in model.initialization if i.opcode == "init.create_root_signature"]
    need(len(set(created_roots)) == len(created_roots) and set(created_roots) == {r.root_signature_id for r in model.root_signatures},
         "root creation closure differs from package")
    pipelines = [i.operands[0].value for i in model.initialization if i.opcode in
                 ("init.create_pipeline","init.create_graphics_pipeline","init.create_graphics_pipeline_state")]
    need(type(record["pipelines"]) is list and all(type(v) is int for v in record["pipelines"]) and
         record["pipelines"] == pipelines, "pipeline inventory differs from actual creation instructions")
    for field,value in (("root_count",len(created_roots)), ("shader_blob_bytes",total((len(s.blob) for s in model.shaders),"shaders")),
                        ("parameter_bytes",total((len(p.value) for p in model.parameters),"parameters"))):
        need(integer(record[field],field) == value, "package inventory differs: "+field)
    timestamp = record["timestamp_readback"]
    timestamp_bytes = 0
    if timestamp is not None:
        shape(timestamp, {"buffer_width","bytes","alignment"}, "timestamp readback")
        need(integer(timestamp["buffer_width"],"timestamp width") == 16, "foreign timestamp buffer")
        timestamp_bytes = query(timestamp, 16, "actual timestamp buffer")
    heap = record["timestamp_query_heap"]
    if heap is None:
        need(timestamp is None, "timestamp readback without its query heap")
    else:
        shape(heap, {"descriptor_source","type","count","node_mask","driver_storage_bytes"}, "timestamp query heap")
        need(heap["descriptor_source"] == "successful_create_query_heap" and
             integer(heap["type"],"query heap type") == 1 and integer(heap["count"],"query count") == 2 and
             integer(heap["node_mask"],"query node") == 0 and heap["driver_storage_bytes"] is None,
             "foreign timestamp query heap or opaque storage claim")

    ordered = initial_roles(model, resources, initial, package_sha)
    states = init_states(model, resources)
    presents = [i.operands[0].value for i in model.frame if i.opcode == "frame.present"]
    # Whole-film cue bodies can contain more than one present instruction;
    # their validated output resource is shared by the final global output.
    need(len(set(presents)) == 1 and model.frame[-1].opcode == "frame.present", "ambiguous presented output")
    present = presents[0]
    need(resources[present].kind == "buffer" and resources[present].usage == "uav" and
         resources[present].size_bytes >= output_bytes, "output extent exceeds actual buffer")
    dimensions = {p.name:struct.unpack("<I",p.value)[0] for p in model.parameters
                  if p.name in ("nw05.present.width","nw05.present.height") and len(p.value) == 4}
    need(dimensions == {"nw05.present.width":width,"nw05.present.height":height}, "profile presentation extent differs")
    tail = model.frame[-3:]
    need(tail[0].opcode == "frame.barrier" and [v.value for v in tail[0].operands] == [4,present] and
         tail[1].opcode == "frame.dispatch", "ordinary output does not finish in its declared UAV state")
    sequence(record["readbacks"], len(ordered)+frames, "retired readback history")
    previous, seen_queries = 0, {}
    for index,row in enumerate(record["readbacks"]):
        shape(row, {"resource","offset","requested","bytes","alignment","fence_value","fence_completed",
                    "restored_state","frames_rendered"}, "readback history")
        if index < len(ordered):
            role = ordered[index]
            wanted = dict(resource=role["resource"],offset=0,requested=role["bytes"],
                          restored_state=states[role["resource"]],frames_rendered=0)
        else:
            wanted = dict(resource=present,offset=0,requested=output_bytes,restored_state=8,
                          frames_rendered=index-len(ordered)+1)
        need(all(type(row[k]) is int and row[k] == v for k,v in wanted.items()), "readback source/order/state differs")
        query(row, wanted["requested"], "actual readback")
        pair = row["bytes"],row["alignment"]
        need(seen_queries.setdefault(row["requested"],pair) == pair, "identical readback descriptors have different queries")
        fence = integer(row["fence_value"],"copy fence",minimum=1,maximum=U64-1)
        need(fence > previous and integer(row["fence_completed"],"completed copy fence",minimum=1,maximum=U64-1) == fence,
             "copy fence is stale, foreign or unretired")
        previous = fence
    need(record["fence_retired"] is True and integer(record["fence_value"],"last fence",minimum=1,maximum=U64-1) == previous and
         integer(record["fence_completed"],"completed last fence",minimum=1,maximum=U64-1) == previous, "final readback fence not retired")
    readback_peak = max(row["bytes"] for row in record["readbacks"])
    known_resident = total((package_bytes,upload_bytes,timestamp_bytes), "known resident resource allocations")
    return dict(package_sha256=package_sha, phase=record["phase"], tick=tick, frames=frames,
        package_plan_bytes=plan_bytes, realized_package_resource_bytes=package_bytes,
        sampler_plan_only_bytes=plan_bytes-package_bytes, committed_resource_count=len(realized), alias_heap_bytes=0,
        upload_slots=len(record["uploads"]), upload_buffer_width=ring_width, queried_upload_bytes=upload_bytes,
        timestamp_readback_bytes=timestamp_bytes, descriptor_count=sum(r["count"] for r in record["descriptors"]),
        pipeline_count=len(pipelines), pipeline_count_meaning="registered shader-ID slots; equal compute programs may share a driver PSO",
        root_count=len(created_roots), display_pipeline_count=1, display_root_count=1,
        init_readbacks=len(ordered), frame_readbacks=frames,
        readback_cumulative_bytes=total((r["bytes"] for r in record["readbacks"]), "cumulative readback allocations"),
        maximum_live_readback_bytes=readback_peak, known_resident_resource_bytes=known_resident,
        observed_known_resource_peak_bytes=total((known_resident,readback_peak), "known resource peak"),
        final_retired_fence=previous, shader_blob_bytes=record["shader_blob_bytes"], parameter_bytes=record["parameter_bytes"],
        opaque_driver_storage_bytes={name:None for name in ("descriptor_heaps","pipeline_states","root_signatures","query_heaps")},
        scope="actual queried resource allocations; opaque driver object storage is unqueried; no adapter-memory ceiling or physical claim")
