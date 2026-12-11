    const auto retained_draws = package::ReadRetainedDrawBindings(package_);
    if (!retained_draws) return ExitCode::PackageValidationFailed;
    ID3D12GraphicsCommandList* retained_list = nullptr;
    std::uint32_t retained_color = 0u, retained_depth = 0u, retained_vertex = 0u, retained_index = 0u;
    std::uint32_t retained_root = 0u, retained_shader = 0u;
    auto submit_retained_draws = [&]() -> ExitCode {
        if (retained_list == nullptr) return ExitCode::Success;
        if (FAILED(NW191_CALL("CloseRetainedCommandList",retained_list->Close())))
            return Fail(ExitCode::CommandListRecordingFailed, "command_list", "retained_init_close_failed",
                        "record", "closed", "failed", "init.execute_indirect", "retained initialization list could not close");
        ID3D12CommandList* commands[]{retained_list};
        NW191_CALL("ExecuteRetainedCommandLists",state->queue->ExecuteCommandLists(1u, commands));
        retained_list = nullptr;
        const auto fence = next_fence_value_++;
        if (FAILED(NW191_CALL("SignalRetained",state->queue->Signal(state->fence, fence))))
            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution", "retained_init_signal_failed",
                        "submit", "signaled", "failed", "init.execute_indirect", "retained initialization submission did not signal");
        return NW191_RETIRE(WaitForFenceValue(state->fence, fence, state->fence_event, kFenceTimeoutMs));
    };
    auto record_retained_draw = [&](const package::Instruction& instruction) -> bool {
        const auto& op = instruction.opcode;
        const auto& args = instruction.operands;
        // Both readers close this phase against the exact table and bindings.
        auto value = [&](std::size_t i) { return args[i].u32; };
        auto resource = [&](std::uint32_t id) -> PlatformState::ResourceSlot* {
            for (auto& slot : state->resources) if (slot.resource_id == id && slot.resource) return &slot;
            return nullptr;
        };
        auto transition = [&](PlatformState::ResourceSlot& slot, D3D12_RESOURCE_STATES after) {
            if (slot.state == after) return;
            D3D12_RESOURCE_BARRIER barrier{};
            barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            barrier.Transition.pResource = slot.resource;
            barrier.Transition.StateBefore = slot.state;
            barrier.Transition.StateAfter = after;
            barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            retained_list->ResourceBarrier(1u, &barrier);
            slot.state = after;
        };
        if (op == "init.set_render_targets") {
            if (!require_operands(instruction, 2u) || state->frames.empty() || retained_list) return false;
            auto& frame = state->frames[0];
            if (frame.fence_value != 0u) {
                const auto wait = NW191_RETIRE(WaitForFenceValue(state->fence, frame.fence_value, state->fence_event, kFenceTimeoutMs));
                if (wait != ExitCode::Success) return false;
                frame.fence_value = 0u;
            }
            auto* color = resource(value(0));
            auto* depth = resource(value(1));
            if (!color || !depth || !color->has_rtv_descriptor || !depth->has_dsv_descriptor ||
                !frame.allocator || !frame.command_list || FAILED(NW191_CALL("ResetRetainedAllocator",frame.allocator->Reset())) ||
                FAILED(NW191_CALL("ResetRetainedCommandList",frame.command_list->Reset(frame.allocator, nullptr)))) return false;
            retained_list = frame.command_list;
            ID3D12DescriptorHeap* heaps[]{state->cbv_srv_uav_heap};
            retained_list->SetDescriptorHeaps(1u, heaps);
            transition(*color, D3D12_RESOURCE_STATE_RENDER_TARGET);
            transition(*depth, D3D12_RESOURCE_STATE_DEPTH_WRITE);
            retained_list->OMSetRenderTargets(1u, &color->rtv_cpu_handle, FALSE, &depth->dsv_cpu_handle);
            constexpr float black[4]{0.0f, 0.0f, 0.0f, 1.0f};
            retained_list->ClearRenderTargetView(color->rtv_cpu_handle, black, 0u, nullptr);
            retained_list->ClearDepthStencilView(depth->dsv_cpu_handle, D3D12_CLEAR_FLAG_DEPTH, 1.0f, 0u, 0u, nullptr);
            retained_color = value(0); retained_depth = value(1);
            retained_vertex = retained_index = retained_root = retained_shader = 0u;
            return true;
        }
        if (!retained_list) return false;
        if (op == "init.set_viewport_scissor") {
            if (!require_operands(instruction, 4u)) return false;
            const D3D12_VIEWPORT viewport{float(value(0)), float(value(1)), float(value(2)), float(value(3)), 0.0f, 1.0f};
            const D3D12_RECT scissor{LONG(value(0)), LONG(value(1)), LONG(value(0) + value(2)), LONG(value(1) + value(3))};
            retained_list->RSSetViewports(1u, &viewport);
            retained_list->RSSetScissorRects(1u, &scissor);
        } else if (op == "init.set_indexed_mesh") {
            if (!require_operands(instruction, 2u)) return false;
            auto* vr = resource(value(0));
            auto* ir = resource(value(1));
            const auto* vb = FindPackageResource(package_, value(0));
            const auto* ib = FindPackageResource(package_, value(1));
            if (!vr || !ir || !vb || !ib) return false;
            transition(*vr, D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER);
            transition(*ir, D3D12_RESOURCE_STATE_INDEX_BUFFER);
            const D3D12_VERTEX_BUFFER_VIEW vertices{vr->resource->GetGPUVirtualAddress(), UINT(vb->size_bytes), 32u};
            const D3D12_INDEX_BUFFER_VIEW indices{ir->resource->GetGPUVirtualAddress(), UINT(ib->size_bytes), DXGI_FORMAT_R32_UINT};
            retained_list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            retained_list->IASetVertexBuffers(0u, 1u, &vertices);
            retained_list->IASetIndexBuffer(&indices);
            retained_vertex = value(0); retained_index = value(1);
        } else if (op == "init.set_graphics_root_signature") {
            if (!require_operands(instruction, 1u)) return false;
            const auto found = std::find_if(state->root_signatures.begin(), state->root_signatures.end(),
                [&](const auto& r) { return r.root_signature_id == value(0); });
            if (found == state->root_signatures.end() || !found->root_signature) return false;
            retained_list->SetGraphicsRootSignature(found->root_signature);
            retained_root = value(0);
        } else if (op == "init.set_graphics_descriptor_table") {
            if (!require_operands(instruction, 3u)) return false;
            const auto* root = FindRootSignatureRecord(package_, retained_root);
            const auto* binding = root ? FindRootBinding(*root, value(0)) : nullptr;
            auto* slot = resource(value(2));
            if (!slot || !binding || binding->usage != "srv" || !slot->has_descriptor) return false;
            transition(*slot, D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE);
            retained_list->SetGraphicsRootDescriptorTable(value(0), slot->has_srv_descriptor ? slot->srv_gpu_handle : slot->gpu_handle);
        } else if (op == "init.set_graphics_pipeline") {
            if (!require_operands(instruction, 1u)) return false;
            const auto pipeline = std::find_if(state->pipelines.begin(), state->pipelines.end(),
                [&](const auto& p) { return p.shader_id == value(0); });
            if (pipeline == state->pipelines.end() || !pipeline->pipeline_state || !pipeline->explicit_indexed_mesh) return false;
            retained_list->SetPipelineState(pipeline->pipeline_state);
            retained_shader = value(0);
        } else if (op == "init.execute_indirect") {
            if (!require_operands(instruction, 2u) || !state->indirect_signature) return false;
            const auto row = std::find_if(retained_draws->begin(), retained_draws->end(),
                [&](const auto& r) { return r.shader == retained_shader; });
            if (row == retained_draws->end() || row->phase != 0u || row->root != retained_root ||
                row->color != retained_color || row->depth != retained_depth || row->vertex != retained_vertex ||
                row->index != retained_index || row->arguments != value(0) || value(1) != 1u) return false;
            auto* arguments = resource(row->arguments);
            if (!arguments) return false;
            transition(*arguments, D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT);
            retained_list->ExecuteIndirect(state->indirect_signature, 1u, arguments->resource, 0u, nullptr, 0u);
        }
        return true;
    };
