"""Disposable, explicit RDL7 order and isolated D32 observation build.

Generate the ordinary Studio overlay first, then add a diagnostic-only control
to that private build tree. No package bytes, shader bytes, shipping source or
ordinary reader build are patched. The accompanying source proof retains all
generated inputs and their hashes. Remove this file before final integration.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import nw08_authoring_runtime_overlay as overlay


def replace(text, old, new, label):
    return overlay.replace_once(text, old, new, "focused surface " + label)


HEADER = r"""
    // This API exists only in this disposable generated diagnostic reader.
    bool selectSurfaceDiagnostic(std::uint32_t order, std::uint32_t row,
        std::uint32_t instance, std::uint32_t triangle, std::uint32_t left,
        std::uint32_t top, std::uint32_t width, std::uint32_t height);
    std::string surfaceDiagnosticJson() const;
    ExitCode readbackSurfaceDiagnosticDepth(std::vector<std::uint8_t>* bytes);
"""

PRIVATE = r"""
    struct SurfaceDiagnosticRow {
        std::uint32_t row, role, source_pass, shader, pixel, arguments;
        std::uint32_t first_index, index_count, first_instance, instance_count;
        std::uint32_t depth, state;
    };
    bool PrepareSurfaceDiagnostic();
    std::vector<SurfaceDiagnosticRow> surface_diagnostic_rows_;
    std::size_t surface_order_begin_ = 0u, surface_order_middle_ = 0u, surface_order_end_ = 0u;
    bool surface_order_reversed_ = false, surface_depth_selected_ = false;
    std::uint32_t surface_depth_resource_ = 0u;
    std::uint32_t surface_depth_row_ = 0u, surface_depth_instance_ = 0u, surface_depth_triangle_ = 0u;
    std::array<std::uint32_t, 4> surface_depth_crop_{};
    std::string surface_depth_copy_json_ = "null";
"""

METHODS = r"""
bool PackagePlayer::PrepareSurfaceDiagnostic() {
    if (config_.surface_diagnostic_mode == 0u) return true;
    if ((config_.surface_diagnostic_mode != 1u && config_.surface_diagnostic_mode != 2u) ||
        !config_.observe_retained_surfaces || !config_.headless || !config_.enable_validation ||
        !config_.allow_software_adapter || !config_.diagnostic_software_adapter_only ||
        config_.diagnostic_dispatch_cutoff != UINT32_MAX || config_.observe_retained_geometry)
        return false;
    surface_diagnostic_rows_.clear();
    surface_order_reversed_ = false;
    surface_depth_selected_ = false;
    unsigned banks = 0u;
    for (const auto& parameter : package_.parameters) {
        if (parameter.type != package::kRetainedDrawsTypeV7) continue;
        if (++banks != 1u) return false; // Source witness is a single direct bank.
        const auto& data = parameter.value;
        auto word = [&](std::size_t index) {
            const auto* p = data.data() + 4u * index;
            return std::uint32_t(p[0]) | (std::uint32_t(p[1]) << 8u) |
                   (std::uint32_t(p[2]) << 16u) | (std::uint32_t(p[3]) << 24u);
        };
        if (data.size() < 128u || data.size() != 128ull + 128ull * word(2u)) return false;
        for (std::uint32_t i = 0u; i < word(2u); ++i) {
            const std::size_t row = 32u + 32u * i;
            if (word(row + 1u) != 1u || word(row + 10u) != 0u) return false;
            surface_diagnostic_rows_.push_back({i, word(row+2u), word(row+28u),
                word(row+15u), word(row+16u), word(row+5u), word(row+8u), word(row+9u),
                word(row+13u), word(row+14u), word(row+19u), word(row+20u)});
        }
    }
    if (banks != 1u) return false;
    // The normal validator and planner have already bound every draw. Locate
    // complete root/binding/pipeline/draw blocks in that authenticated plan.
    std::size_t root = 0u, opaque_first = SIZE_MAX, opaque_past = 0u;
    std::size_t add_first = SIZE_MAX, add_past = 0u;
    unsigned opaque_count = 0u, add_count = 0u, timelines = 0u;
    for (std::size_t i = 0u; i < frame_ops_.size(); ++i) {
        const auto& op = frame_ops_[i];
        if (op.type == FrameOp::Type::SetTimeline) {
            if (++timelines != 1u || op.tick_value != 0u) return false;
        }
        if (op.type == FrameOp::Type::SetGraphicsRootSignature) root = i;
        if (op.type != FrameOp::Type::ExecuteIndirect) continue;
        const auto found = std::find_if(surface_diagnostic_rows_.begin(), surface_diagnostic_rows_.end(),
            [&](const auto& row) { return row.shader == op.shader_id && row.arguments == op.resource_a; });
        if (found == surface_diagnostic_rows_.end()) return false;
        if (found->role != 5u && !(found->role == 6u && found->source_pass == 0u)) continue;
        std::size_t start = root;
        // Move the image transition together with the first sampled block.
        if (start > 0u && frame_ops_[start-1u].type == FrameOp::Type::Barrier) --start;
        if (found->role == 5u) {
            if (add_count != 0u || (opaque_count != 0u && start != opaque_past)) return false;
            if (opaque_count++ == 0u) opaque_first = start;
            opaque_past = i + 1u;
        } else {
            if (opaque_count == 0u || (add_count != 0u && start != add_past)) return false;
            if (add_count++ == 0u) add_first = start;
            add_past = i + 1u;
        }
    }
    if (timelines != 1u || opaque_count == 0u || add_count == 0u || opaque_past != add_first)
        return false;
    surface_order_begin_ = opaque_first;
    surface_order_middle_ = add_first;
    surface_order_end_ = add_past;
    const auto body = std::find_if(surface_diagnostic_rows_.begin(), surface_diagnostic_rows_.end(),
        [](const auto& row) { return row.role == 5u; });
    if (body == surface_diagnostic_rows_.end()) return false;
    surface_depth_resource_ = body->depth;
    return true;
}

bool PackagePlayer::selectSurfaceDiagnostic(std::uint32_t order, std::uint32_t row,
        std::uint32_t instance, std::uint32_t triangle, std::uint32_t left,
        std::uint32_t top, std::uint32_t width, std::uint32_t height) {
    if (!initialized_ || surface_diagnostic_rows_.empty()) return false;
    if (width == 0u || height == 0u || width > 16u || height > 16u ||
        left > width_ || top > height_ || width > width_-left || height > height_-top) return false;
    if (config_.surface_diagnostic_mode == 1u) {
        if (order > 1u || row != 0u || instance != 0u || triangle != 0u) return false;
        const bool reversed = order != 0u;
        if (reversed != surface_order_reversed_) {
            const auto middle = reversed ? surface_order_middle_ :
                surface_order_begin_ + surface_order_end_ - surface_order_middle_;
            std::rotate(frame_ops_.begin() + surface_order_begin_, frame_ops_.begin() + middle,
                        frame_ops_.begin() + surface_order_end_);
            surface_order_reversed_ = reversed;
        }
        surface_depth_crop_ = {left, top, width, height};
        surface_depth_copy_json_ = "null";
        return true;
    }
    if (config_.surface_diagnostic_mode != 2u || order != 0u || row >= surface_diagnostic_rows_.size()) return false;
    const auto& selected = surface_diagnostic_rows_[row];
    if ((selected.role != 2u && selected.role != 5u && !(selected.role == 6u && selected.source_pass == 0u)) ||
        selected.first_instance != 0u ||
        instance >= selected.instance_count || triangle >= selected.index_count / 3u) return false;
    surface_depth_selected_ = true;
    surface_depth_row_ = row;
    surface_depth_instance_ = instance;
    surface_depth_triangle_ = triangle;
    surface_depth_resource_ = selected.depth;
    surface_depth_crop_ = {left, top, width, height};
    surface_depth_copy_json_ = "null";
    return true;
}

std::string PackagePlayer::surfaceDiagnosticJson() const {
    std::string out = "{\"mode\":" + std::to_string(config_.surface_diagnostic_mode) +
        ",\"reversed\":" + (surface_order_reversed_ ? "true" : "false") + ",\"draw_shaders\":[";
    bool comma = false;
    for (const auto& op : frame_ops_) {
        if (op.type != FrameOp::Type::ExecuteIndirect) continue;
        if (comma) out += ",";
        comma = true;
        out += std::to_string(op.shader_id);
    }
    out += "],\"crop\":[" + std::to_string(surface_depth_crop_[0]) + "," + std::to_string(surface_depth_crop_[1]) +
        "," + std::to_string(surface_depth_crop_[2]) + "," + std::to_string(surface_depth_crop_[3]) + "],\"selection\":";
    if (surface_depth_selected_) {
        const auto& row = surface_diagnostic_rows_[surface_depth_row_];
        out += "{\"row\":" + std::to_string(row.row) + ",\"vertex_shader\":" + std::to_string(row.shader) +
            ",\"pixel_shader\":" + std::to_string(row.pixel) + ",\"arguments_resource\":" + std::to_string(row.arguments) +
            ",\"depth_resource\":" + std::to_string(row.depth) + ",\"original_state\":" + std::to_string(row.state) +
            ",\"instance\":" + std::to_string(surface_depth_instance_) + ",\"triangle\":" + std::to_string(surface_depth_triangle_) +
            ",\"draw_indexed_instanced\":[3," + std::to_string(surface_depth_instance_+1u) + "," +
            std::to_string(row.first_index+3u*surface_depth_triangle_) + ",0,0],\"crop\":[" +
            std::to_string(surface_depth_crop_[0]) + "," + std::to_string(surface_depth_crop_[1]) + "," +
            std::to_string(surface_depth_crop_[2]) + "," + std::to_string(surface_depth_crop_[3]) +
            "],\"depth_write_mask\":\"ALL\",\"peer_draws_suppressed\":true,\"earlier_same_row_instances\":" +
            std::to_string(surface_depth_instance_) + "}";
    } else out += "null";
    return out + ",\"depth_copy\":" + surface_depth_copy_json_ + "}";
}

ExitCode PackagePlayer::readbackSurfaceDiagnosticDepth(std::vector<std::uint8_t>* bytes) {
    if (config_.surface_diagnostic_mode == 0u ||
        (config_.surface_diagnostic_mode == 2u && !surface_depth_selected_) ||
        surface_depth_crop_[2] == 0u || frames_rendered_ == 0u)
        return ExitCode::InvalidArguments;
    return ReadbackOutputBuffer(surface_depth_resource_, 0u, UINT64_MAX, bytes);
}

"""


def generate(repo: Path, directory: Path):
    overlay.generate(repo, directory)
    header = (directory / "package_player.h").read_text(encoding="utf-8")
    cpp = (directory / "package_player.cpp").read_text(encoding="utf-8")
    host = (repo / "src/studio/nw_studio_preview_host.cpp").read_text(encoding="utf-8")
    header = replace(header, "    bool observe_retained_surfaces = false;\n",
        "    bool observe_retained_surfaces = false;\n    std::uint32_t surface_diagnostic_mode = 0u;\n", "config")
    header = replace(header, "    ExitCode readbackSurfaceObservation(std::size_t index, std::vector<std::uint8_t>* bytes);\n",
        "    ExitCode readbackSurfaceObservation(std::size_t index, std::vector<std::uint8_t>* bytes);\n" + HEADER, "API")
    header = replace(header, "    bool PrepareSurfaceObservation();\n",
        "    bool PrepareSurfaceObservation();\n" + PRIVATE, "private fields")
    cpp = replace(cpp, "bool PackagePlayer::PrepareSurfaceObservation() {", METHODS +
        "bool PackagePlayer::PrepareSurfaceObservation() {", "methods")
    cpp = replace(cpp, """    if (!BuildFrameInstructionPlan()) {
        code = last_exit_;
        ReleasePlatform();
        return code;
    }
""", """    if (!BuildFrameInstructionPlan()) {
        code = last_exit_;
        ReleasePlatform();
        return code;
    }
    if (!PrepareSurfaceDiagnostic()) {
        ReleasePlatform();
        return Fail(ExitCode::PackageValidationFailed, "authoring", "surface_diagnostic_plan",
            "diagnostic", "single validated direct RDL7 plan", "different", "initialize",
            "focused surface diagnostic requires complete ordered blocks");
    }
""", "plan admission")
    cpp = replace(cpp, "            desc.DSVFormat = DXGI_FORMAT_D32_FLOAT;\n",
        """            desc.DSVFormat = DXGI_FORMAT_D32_FLOAT;
            if (config_.surface_diagnostic_mode == 2u &&
                std::any_of(surface_diagnostic_rows_.begin(), surface_diagnostic_rows_.end(),
                    [&](const auto& row) { return row.shader == vertex_id &&
                        (row.role == 2u || row.role == 5u || (row.role == 6u && row.source_pass == 0u)); })) {
                // Original VS/PS, raster, viewport and depth comparison. Only
                // the isolated probe enables writes for a read-only surface.
                desc.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
            }
""", "diagnostic depth PSO")
    cpp = replace(cpp, """                list->ExecuteIndirect(
                    state->indirect_signature, op.max_draw_count,
                    arguments->resource, 0u, nullptr, 0u);
""", """                if (config_.surface_diagnostic_mode == 2u) {
                    if (!surface_depth_selected_) return ExitCode::InvalidArguments;
                    const auto& selected = surface_diagnostic_rows_[surface_depth_row_];
                    if (op.shader_id == selected.shader) {
                        // Preserve the original shaders and generate IDs
                        // 0..target. The independently bound interval proof
                        // excludes every earlier instance from the fixed crop.
                        list->DrawIndexedInstanced(3u, surface_depth_instance_+1u,
                            selected.first_index+3u*surface_depth_triangle_, 0, 0u);
                    }
                } else {
                    list->ExecuteIndirect(
                        state->indirect_signature, op.max_draw_count,
                        arguments->resource, 0u, nullptr, 0u);
                }
""", "isolated triangle draw")
    # Reuse the ordinary bounded allocation, drain, transition/restore, submit,
    # fence, timeout/deferred-release and accounting path. UINT64_MAX is only
    # reachable through the explicit generated D32 API above.
    cpp = replace(cpp, """    const ResourcePlacement* placement = plan_.Find(id);
    if (source == nullptr || source->resource == nullptr ||
        placement == nullptr || placement->descriptor.kind != "buffer" ||
        placement->descriptor.size_bytes == 0u) {""", """    const ResourcePlacement* placement = plan_.Find(id);
    const bool surface_depth = length == UINT64_MAX && config_.surface_diagnostic_mode != 0u &&
        surface_depth_crop_[2] != 0u && id == surface_depth_resource_;
    if (source == nullptr || source->resource == nullptr || placement == nullptr ||
        (surface_depth ? (placement->descriptor.kind != "texture2d" ||
                          placement->descriptor.format != "DXGI_FORMAT_D32_FLOAT") :
                         (placement->descriptor.kind != "buffer" || placement->descriptor.size_bytes == 0u))) {""",
        "D32 readback resource")
    cpp = replace(cpp, """    std::uint64_t readback_bytes = placement->descriptor.size_bytes;
    if (length != 0u) {""", """    D3D12_PLACED_SUBRESOURCE_FOOTPRINT surface_footprint{};
    UINT surface_rows = 0u;
    UINT64 surface_row_bytes = 0u;
    std::uint64_t readback_bytes = placement->descriptor.size_bytes;
    if (surface_depth) {
        const auto texture = source->resource->GetDesc();
        if (texture.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D || texture.Format != DXGI_FORMAT_D32_FLOAT ||
            texture.Width != width_ || texture.Height != height_ || texture.DepthOrArraySize != 1u ||
            texture.MipLevels != 1u || texture.SampleDesc.Count != 1u) return ExitCode::InvalidArguments;
        state->device->GetCopyableFootprints(&texture, 0u, 1u, 0u, &surface_footprint,
            &surface_rows, &surface_row_bytes, &readback_bytes);
        if (surface_footprint.Footprint.Format != DXGI_FORMAT_R32_TYPELESS &&
            surface_footprint.Footprint.Format != DXGI_FORMAT_R32_FLOAT &&
            surface_footprint.Footprint.Format != DXGI_FORMAT_D32_FLOAT) return ExitCode::InvalidArguments;
        if (surface_rows != height_ || surface_row_bytes != 4ull*width_ ||
            surface_footprint.Footprint.RowPitch < surface_row_bytes || readback_bytes == 0u ||
            readback_bytes > package::kMaxBufferBytes) return ExitCode::InvalidArguments;
    } else if (length != 0u) {""", "D32 copy footprint")
    cpp = replace(cpp, """    frame.command_list->CopyBufferRegion(
        readback, 0u, image, offset, readback_bytes);""", """    if (surface_depth) {
        D3D12_TEXTURE_COPY_LOCATION destination{}, source_location{};
        destination.pResource = readback;
        destination.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        destination.PlacedFootprint = surface_footprint;
        source_location.pResource = image;
        source_location.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        source_location.SubresourceIndex = 0u;
        frame.command_list->CopyTextureRegion(&destination, 0u, 0u, 0u, &source_location, nullptr);
    } else {
        frame.command_list->CopyBufferRegion(readback, 0u, image, offset, readback_bytes);
    }""", "D32 native copy")
    cpp = replace(cpp, """    bytes->assign(
        static_cast<const std::uint8_t*>(mapped),
        static_cast<const std::uint8_t*>(mapped) +
            readback_bytes);""", """    if (surface_depth) {
        const auto& crop = surface_depth_crop_;
        bytes->resize(4ull*crop[2]*crop[3]);
        for (std::uint32_t y = 0u; y < crop[3]; ++y) {
            const auto* row = static_cast<const std::uint8_t*>(mapped) + surface_footprint.Offset +
                std::uint64_t(crop[1]+y)*surface_footprint.Footprint.RowPitch + 4ull*crop[0];
            std::memcpy(bytes->data()+4ull*y*crop[2], row, 4ull*crop[2]);
        }
        surface_depth_copy_json_ = "{\\\"resource\\\":" + std::to_string(id) +
            ",\\\"texture_format\\\":40,\\\"footprint_format\\\":" + std::to_string(surface_footprint.Footprint.Format) +
            ",\\\"offset\\\":" + std::to_string(surface_footprint.Offset) + ",\\\"row_pitch\\\":" +
            std::to_string(surface_footprint.Footprint.RowPitch) + ",\\\"row_bytes\\\":" + std::to_string(surface_row_bytes) +
            ",\\\"rows\\\":" + std::to_string(surface_rows) + ",\\\"copy_bytes\\\":" + std::to_string(readback_bytes) +
            ",\\\"fence_value\\\":" + std::to_string(fence_value) + ",\\\"fence_completed\\\":" +
            std::to_string(state->fence->GetCompletedValue()) + ",\\\"restored_state\\\":" + std::to_string(previous_state) + "}";
    } else {
        bytes->assign(static_cast<const std::uint8_t*>(mapped),
                      static_cast<const std::uint8_t*>(mapped) + readback_bytes);
    }""", "D32 packed crop and fence")
    # The generated host is deliberately excluded from the shipping target.
    host = replace(host, "    bool observe_retained_surfaces = false;\n",
        "    bool observe_retained_surfaces = false;\n    std::uint32_t surface_diagnostic_mode = 0u;\n", "host options")
    host = replace(host, '        } else if (arg == "--observe-retained-surfaces") {',
        '''        } else if (arg == "--surface-order-observation" || arg == "--surface-depth-observation") {
            if (options->surface_diagnostic_mode != 0u) return false;
            options->surface_diagnostic_mode = arg == "--surface-order-observation" ? 1u : 2u;
            options->observe_retained_surfaces = true;
        } else if (arg == "--observe-retained-surfaces") {''', "host mode")
    host = replace(host, '        if (options.observe_retained_surfaces) {', '''        if (options.surface_diagnostic_mode != 0u && command.rfind("surface-select ", 0u) == 0u) {
            std::uint32_t args[8]{};
            const char* cursor = command.c_str() + 15u;
            bool valid = surface_init_captured;
            for (std::size_t i = 0u; i < 8u; ++i) {
                const char* end = std::strchr(cursor, ' ');
                if ((i != 7u) != (end != nullptr)) { valid = false; break; }
                const std::string word(cursor, end == nullptr ? std::strlen(cursor) : std::size_t(end-cursor));
                std::uint64_t value = 0u;
                if (!ParseU64(word.c_str(), &value) || value > UINT32_MAX) { valid = false; break; }
                args[i] = static_cast<std::uint32_t>(value);
                if (end != nullptr) cursor = end + 1;
            }
            valid = valid && player->selectSurfaceDiagnostic(args[0], args[1], args[2], args[3],
                                                               args[4], args[5], args[6], args[7]);
            std::printf("{\\"event\\":\\"surface-select\\",\\"ok\\":%s,\\"diagnostic\\":%s}\\n",
                        valid ? "true" : "false", player->surfaceDiagnosticJson().c_str());
            std::fflush(stdout);
            if (!valid) break;
            continue;
        }
        if (options.observe_retained_surfaces) {''', "host selection command")
    host = replace(host, '        const bool captured = CaptureFrame(player, options.capture_dir, tick);', '''        bool captured = options.surface_diagnostic_mode == 2u || CaptureFrame(player, options.capture_dir, tick);
        if (options.surface_diagnostic_mode != 0u) {
            std::vector<std::uint8_t> depth;
            captured = captured && player->readbackSurfaceDiagnosticDepth(&depth) == nw::player::ExitCode::Success &&
                WriteReadback(options.capture_dir + "/tick_" + std::to_string(tick) + ".d32", depth);
            const std::string report = "{\\"package_sha256\\":\\"" + player->package_sha256() +
                "\\",\\"tick\\":" + std::to_string(tick) + ",\\"diagnostic\\":" + player->surfaceDiagnosticJson() + "}\\n";
            const std::vector<std::uint8_t> report_bytes(report.begin(), report.end());
            captured = captured && WriteReadback(options.capture_dir + "/tick_" + std::to_string(tick) + ".depth.json", report_bytes);
        }''', "host D32 crop")
    host = replace(host, '    config.observe_retained_surfaces = options.observe_retained_surfaces;\n',
        '    config.observe_retained_surfaces = options.observe_retained_surfaces;\n'
        '    config.surface_diagnostic_mode = options.surface_diagnostic_mode;\n', "host config")
    for filename, text in (("package_player.h", header), ("package_player.cpp", cpp),
                           ("nw_studio_preview_host.cpp", host)):
        (directory / filename).write_text(text, encoding="utf-8", newline="\n")


def stage_cmake(repo: Path, directory: Path):
    """One inspectable private CMake source; all ordinary targets/flags remain."""
    source = (repo / "src/studio/CMakeLists.txt").read_text(encoding="utf-8")
    source = replace(source, '"${NW_STUDIO_ROOT}/tools/nw08_authoring_runtime_overlay.py"',
        '"${NW_STUDIO_ROOT}/tools/ci/pr_focused/ordered_surfaces_source_overlay.py"', "CMake generator")
    source = replace(source, "add_executable(nodewerk-studio-preview nw_studio_preview_host.cpp",
        'add_executable(nodewerk-studio-preview "${_nw08_generated_runtime_dir}/nw_studio_preview_host.cpp"', "CMake host")
    directory.mkdir()
    (directory / "CMakeLists.txt").write_text(source, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    generate(args.repo_root, args.output_dir)
