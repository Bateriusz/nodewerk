"""Disposable allocation receipt on the ordinary RDL7 Studio observer.

No renderer, resource descriptor, command stream, frame order or PSO state is
changed. The ordinary surface-init command writes an allocation receipt and
zero-frame stats. Each completed ordinary render refreshes the receipt after
its real output readback, before the completion event. Profiles with no frames
therefore report initialization only. Driver PSO storage is unqueried.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).parent)]
import nw08_authoring_runtime_overlay as ordinary
import ordered_surfaces_source_overlay as first


METHOD = r'''
bool PackagePlayer::surfaceAllocationObservation(std::string* output) {
    if (output == nullptr || !config_.observe_retained_surfaces || !initialized_ ||
        config_.profile_gpu_stages)
        return false;
#if defined(_WIN32) && NW08_AUTHORING_RUNTIME
    auto* state = platform_.get();
    if (state == nullptr || state->device == nullptr || state->fence == nullptr ||
        WaitForAllFrames("source_allocation_observation") != ExitCode::Success)
        return false;
    const auto identity=authoringAdapterIdentity();
    if (!identity.available || !state->deferred_readbacks.empty()) return false;
    const auto number=[](auto value){return std::to_string(value);};
    std::string out="{\"package_sha256\":\""+package_sha256_+"\",\"plan_bytes\":"+
        number(plan_.total_engine_bytes)+",\"engine_resource_bytes\":"+number(stats_.engine_resource_bytes)+
        ",\"engine_upload_bytes\":"+number(stats_.engine_upload_bytes)+
        ",\"phase\":\""+(stats_.frames_rendered==0u?"initialization":"frame")+"\",\"tick\":"+
        (stats_.frames_rendered==0u?std::string("null"):number(last_tick_))+
        ",\"frames_rendered\":"+number(stats_.frames_rendered)+
        ",\"using_aliased_plan\":"+(using_aliased_plan_?"true":"false")+
        ",\"adapter_vendor_id\":"+number(identity.vendor_id)+
        ",\"adapter_device_id\":"+number(identity.device_id)+
        ",\"adapter_subsystem_id\":"+number(identity.subsystem_id)+
        ",\"adapter_luid_low\":"+number(identity.luid_low)+
        ",\"adapter_luid_high\":"+number(identity.luid_high)+
        ",\"adapter_is_software\":"+(identity.software?"true":"false")+
        ",\"driver_version\":\""+JsonEscape(capabilities_.driver_version)+
        "\",\"windows_build_number\":"+number(capabilities_.windows_build_number)+",\"plan\":[";
    bool comma=false;
    for (const auto& p:plan_.placements) {
        if(comma)out+=",";comma=true;
        out+="{\"resource\":"+number(p.descriptor.resource_id)+",\"frame_slot\":"+number(p.frame_slot_instance)+
            ",\"aliased\":"+(p.aliased?"true":"false")+",\"bytes\":"+number(p.allocation_size_bytes)+
            ",\"alignment\":"+number(p.allocation_alignment)+",\"offset\":"+number(p.heap_offset_bytes)+"}";
    }
    out+="],\"native_resources\":[";comma=false;
    for (const auto& row:state->resources) {
        // The current ordinary player never retains per-resource uploads;
        // its actual upload ring is queried below. Refuse an incomplete report
        // if that realization changes instead of silently omitting storage.
        if(row.upload!=nullptr)return false;
        if(row.resource==nullptr)continue;
        // ResourceSlot is keyed by ID; ordinary resource creation resolves
        // exactly this first placement. Do not invent extra native objects
        // for other frame-slot instances that only occur in the plan.
        const auto* placement=plan_.Find(row.resource_id);
        if(placement==nullptr)return false;
        const auto desc=row.resource->GetDesc();
        const auto info=state->device->GetResourceAllocationInfo(0u,1u,&desc);
        if(info.SizeInBytes==0u || info.SizeInBytes==UINT64_MAX || info.Alignment==0u)return false;
        if(comma)out+=",";comma=true;
        out+="{\"resource\":"+number(row.resource_id)+",\"frame_slot\":"+number(placement->frame_slot_instance)+
            ",\"dimension\":"+number(desc.Dimension)+
            ",\"width\":"+number(desc.Width)+",\"height\":"+number(desc.Height)+
            ",\"depth_or_array\":"+number(desc.DepthOrArraySize)+",\"mips\":"+number(desc.MipLevels)+
            ",\"format\":"+number(desc.Format)+",\"samples\":"+number(desc.SampleDesc.Count)+
            ",\"bytes\":"+number(info.SizeInBytes)+",\"alignment\":"+number(info.Alignment)+"}";
    }
    out+="],\"uploads\":[";comma=false;
    for(std::size_t i=0u;i<state->frames.size();++i) {
        const auto& row=state->frames[i];
        if(row.upload==nullptr) {
            if(row.upload_size!=0u)return false;
            continue;
        }
        if(row.upload_size==0u)return false;
        const auto desc=row.upload->GetDesc();
        const auto info=state->device->GetResourceAllocationInfo(0u,1u,&desc);
        if(desc.Dimension!=D3D12_RESOURCE_DIMENSION_BUFFER || desc.Width!=row.upload_size ||
           info.SizeInBytes==0u || info.SizeInBytes==UINT64_MAX || info.Alignment==0u)return false;
        if(comma)out+=",";comma=true;
        out+="{\"slot\":"+number(i)+",\"buffer_width\":"+number(desc.Width)+
            ",\"recorded_upload_size\":"+number(row.upload_size)+",\"bytes\":"+number(info.SizeInBytes)+
            ",\"alignment\":"+number(info.Alignment)+",\"fence_value\":"+number(row.fence_value)+"}";
    }
    std::uint64_t heap_bytes=0u,heap_alignment=0u;
    if(state->package_heap!=nullptr) {
        const auto desc=static_cast<ID3D12Heap*>(state->package_heap)->GetDesc();
        heap_bytes=desc.SizeInBytes;heap_alignment=desc.Alignment;
    }
    out+="],\"alias_heap_bytes\":"+number(heap_bytes)+",\"alias_heap_alignment\":"+number(heap_alignment)+
        ",\"descriptors\":[";comma=false;
    auto descriptor=[&](ID3D12DescriptorHeap* heap) {
        if(heap==nullptr)return;
        const auto desc=heap->GetDesc();
        if(comma)out+=",";comma=true;
        out+="{\"type\":"+number(desc.Type)+",\"count\":"+number(desc.NumDescriptors)+
            ",\"flags\":"+number(desc.Flags)+",\"address_increment\":"+
            number(state->device->GetDescriptorHandleIncrementSize(desc.Type))+"}";
    };
    descriptor(state->cbv_srv_uav_heap);descriptor(state->sampler_heap);descriptor(state->rtv_heap);
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    descriptor(state->package_rtv_heap);descriptor(state->package_dsv_heap);
#endif
    // Debug timestamp storage is player-owned and not represented by the
    // package plan or its resource accounting. Query the actual live buffer;
    // the driver-owned query-heap allocation has no byte-size query API.
    out+="],\"timestamp_readback\":";
    if(state->timestamp_readback!=nullptr) {
        const auto desc=state->timestamp_readback->GetDesc();
        const auto info=state->device->GetResourceAllocationInfo(0u,1u,&desc);
        if(desc.Dimension!=D3D12_RESOURCE_DIMENSION_BUFFER || desc.Width==0u ||
           info.SizeInBytes==0u || info.SizeInBytes==UINT64_MAX || info.Alignment==0u)return false;
        out+="{\"buffer_width\":"+number(desc.Width)+",\"bytes\":"+number(info.SizeInBytes)+
            ",\"alignment\":"+number(info.Alignment)+"}";
    } else out+="null";
    out+=",\"timestamp_query_heap\":";
    if(state->timestamp_heap!=state->surface_timestamp_heap_identity)return false;
    if(state->timestamp_heap!=nullptr) {
        // ID3D12QueryHeap has no GetDesc. These are the exact input fields
        // retained only after successful creation of this live object.
        const auto& desc=state->surface_timestamp_heap_desc;
        out+="{\"descriptor_source\":\"successful_create_query_heap\",\"type\":"+
            number(desc.Type)+",\"count\":"+number(desc.Count)+
            ",\"node_mask\":"+number(desc.NodeMask)+",\"driver_storage_bytes\":null}";
    } else out+="null";
    out+=",\"pipelines\":[";comma=false;
    for(const auto& row:state->pipelines) {
        if(row.pipeline_state==nullptr)return false;
        if(comma)out+=",";comma=true;
        out+=number(row.shader_id);
    }
    std::uint64_t shaders=0u,parameters=0u;
    for(const auto& shader:package_.shaders)shaders+=shader.blob.size();
    for(const auto& parameter:package_.parameters)parameters+=parameter.value.size();
    const auto completed=state->fence->GetCompletedValue();
    const auto signaled=next_fence_value_-1u;
    if(completed==UINT64_MAX || completed<signaled)return false;
    for(const auto& row:state->root_signatures)if(row.root_signature==nullptr)return false;
    out+="],\"shader_blob_bytes\":"+number(shaders)+",\"parameter_bytes\":"+number(parameters)+
        ",\"root_count\":"+number(state->root_signatures.size())+",\"driver_pso_storage_bytes\":null"+
        ",\"descriptor_storage_bytes\":null,\"display_texture_bytes\":"+number(state->display_texture_allocation_bytes)+
        ",\"display_pipeline\":"+(state->display_pipeline!=nullptr?"true":"false")+
        ",\"display_root\":"+(state->display_root_signature!=nullptr?"true":"false")+
        ",\"swapchain_buffers\":"+number(state->backbuffers.size())+",\"readbacks\":["+
        surface_allocation_readbacks_+"],\"fence_value\":"+number(signaled)+
        ",\"fence_completed\":"+number(completed)+",\"fence_retired\":true}";
    *output=std::move(out);return true;
#else
    return false;
#endif
}
'''


READBACK = r'''    if (config_.observe_retained_surfaces) {
        // This is reached only after the actual copy fence and successful
        // Map/Unmap. Failed or deferred readbacks cannot become observations.
        if (!surface_allocation_readbacks_.empty()) surface_allocation_readbacks_ += ",";
        surface_allocation_readbacks_ += "{\"resource\":" + std::to_string(id) +
            ",\"offset\":" + std::to_string(offset) +
            ",\"requested\":" + std::to_string(readback_bytes) + ",\"bytes\":" +
            std::to_string(readback_allocation.SizeInBytes) + ",\"alignment\":" +
            std::to_string(readback_allocation.Alignment) + ",\"fence_value\":" +
            std::to_string(fence_value) + ",\"fence_completed\":" +
            std::to_string(state->fence->GetCompletedValue()) + ",\"restored_state\":" +
            std::to_string(previous_state) + ",\"frames_rendered\":" +
            std::to_string(stats_.frames_rendered) + "}";
    }
'''


HOST_METHOD = r'''bool CaptureSurfaceAllocation(nw::player::PackagePlayer* player,
                              const std::string& directory) {
    std::string allocation;
    if (!player->surfaceAllocationObservation(&allocation)) return false;
    allocation += "\n";
    const std::vector<std::uint8_t> bytes(allocation.begin(), allocation.end());
    return WriteReadback(directory + "/allocation.json", bytes);
}

'''


def generate(repo: Path, directory: Path):
    ordinary.generate(repo, directory)
    header = (directory / "package_player.h").read_text(encoding="utf-8")
    cpp = (directory / "package_player.cpp").read_text(encoding="utf-8")
    host = (repo / "src/studio/nw_studio_preview_host.cpp").read_text(encoding="utf-8")
    header = first.replace(header,
        "    ExitCode readbackSurfaceObservation(std::size_t index, std::vector<std::uint8_t>* bytes);\n",
        "    ExitCode readbackSurfaceObservation(std::size_t index, std::vector<std::uint8_t>* bytes);\n"
        "    bool surfaceAllocationObservation(std::string* output);\n", "allocation API")
    header = first.replace(header, "    bool PrepareSurfaceObservation();\n",
        "    bool PrepareSurfaceObservation();\n    std::string surface_allocation_readbacks_;\n", "allocation fields")
    cpp = first.replace(cpp, "bool PackagePlayer::PrepareSurfaceObservation() {",
        METHOD+"\nbool PackagePlayer::PrepareSurfaceObservation() {", "allocation report")
    cpp = first.replace(cpp, "    ID3D12QueryHeap* timestamp_heap = nullptr;\n",
        "    ID3D12QueryHeap* timestamp_heap = nullptr;\n"
        "    D3D12_QUERY_HEAP_DESC surface_timestamp_heap_desc{};\n"
        "    ID3D12QueryHeap* surface_timestamp_heap_identity = nullptr;\n",
        "query heap creation custody fields")
    cpp = first.replace(cpp,
        "        state->timestamp_heap != nullptr) {\n",
        "        state->timestamp_heap != nullptr) {\n"
        "        state->surface_timestamp_heap_desc = query_heap_desc;\n"
        "        state->surface_timestamp_heap_identity = state->timestamp_heap;\n",
        "successful query heap creation custody")
    cpp = first.replace(cpp, "    surface_observation_buffers_.clear();\n",
        "    surface_observation_buffers_.clear();\n    surface_allocation_readbacks_.clear();\n",
        "allocation trace reset")
    # Observe the real successful allocation query already used by the bounded
    # ordinary buffer readback after retirement. Scope the splice to this
    # method: the display-texture path contains a similar allocation/release.
    start = cpp.index("ExitCode PackagePlayer::ReadbackOutputBuffer(")
    end = cpp.index("\nExitCode PackagePlayer::readbackDisplayOutput(", start)
    readback = first.replace(cpp[start:end],
        "    readback->Unmap(0u, &empty);\n    release_now();\n    return ExitCode::Success;",
        "    readback->Unmap(0u, &empty);\n"+READBACK+"    release_now();\n    return ExitCode::Success;",
        "retired readback allocation query")
    cpp = cpp[:start]+readback+cpp[end:]
    host = first.replace(host, "bool CaptureSurfaceInit(", HOST_METHOD+"bool CaptureSurfaceInit(",
        "allocation host API")
    host = first.replace(host, "                surface_init_captured = CaptureSurfaceInit(player, options.capture_dir);",
        """                surface_init_captured = CaptureSurfaceInit(player, options.capture_dir);
                surface_init_captured = surface_init_captured && CaptureSurfaceAllocation(player, options.capture_dir);
                if (surface_init_captured) {
                    surface_init_captured = WriteStats(options, *player, player->allocation_stats(),
                        player->using_aliased_plan(), player->width(), player->height(), true, 0u, CaptureTimings(*player));
                }""", "allocation host receipt")
    host = first.replace(host,
        """        const bool stats_ok =
            WriteStats(options, *player, player->allocation_stats(),
                       player->using_aliased_plan(), player->width(),
                       player->height(), true, session_renders, timing);""",
        """        const bool allocation_ok = !options.observe_retained_surfaces ||
            (captured && pose_captured && CaptureSurfaceAllocation(player, options.capture_dir));
        const bool stats_ok =
            WriteStats(options, *player, player->allocation_stats(),
                       player->using_aliased_plan(), player->width(),
                       player->height(), true, session_renders, timing) && allocation_ok;""",
        "per-frame allocation receipt")
    for name, value in (("package_player.h",header), ("package_player.cpp",cpp), ("nw_studio_preview_host.cpp",host)):
        (directory / name).write_text(value, encoding="utf-8", newline="\n")


def stage_cmake(repo: Path, directory: Path):
    first.stage_cmake(repo, directory)
    path = directory / "CMakeLists.txt"
    value = path.read_text(encoding="utf-8")
    value = first.replace(value, "ordered_surfaces_source_overlay.py", "ordered_surfaces_links_overlay.py", "allocation generator")
    path.write_text(value, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    generate(args.repo_root, args.output_dir)
