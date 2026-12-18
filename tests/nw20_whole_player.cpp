// Native host planner (no adapter). Exercise the same op selection and scalar
// clock writes as PackagePlayer, not a second model of the playback loop.
#include "player/package_loader.h"
#include "player/package_player.h"

#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string_view>

using nw::package::Instruction;
using nw::package::InstructionOperand;
using nw::package::OperandType;
using nw::package::Package;

namespace {

bool ReadDevelopmentPackage(const char* path, Package& pkg) {
    std::ifstream input(path, std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
    std::vector<nw::package::Diagnostic> diagnostics;
    if (nw::package::DecodePackage(bytes.data(), bytes.size(), pkg, diagnostics, true)) {
        return true;
    }
    for (const auto& diagnostic : diagnostics) {
        std::fprintf(stderr, "%s: %s\n", diagnostic.code.c_str(), diagnostic.message.c_str());
    }
    return false;
}

bool CheckV12PoseBinding(const char* path) {
    Package pkg;
    if (!ReadDevelopmentPackage(path, pkg)) return false;
    nw::player::PackagePlayer player;
    if (!player.BuildFramePlanForTesting(pkg)) {
        std::fprintf(stderr, "V12 pose plan: %s\n", player.diagnostics_json().c_str());
        return false;
    }

    const auto pose = std::find_if(pkg.shaders.begin(), pkg.shaders.end(), [](const auto& shader) {
        return shader.entry_point == "RetainedV12FramePoseCS";
    });
    assert(pose != pkg.shaders.end());
    const auto root = std::find_if(pkg.root_signatures.begin(), pkg.root_signatures.end(),
        [&](const auto& signature) { return signature.root_signature_id == pose->root_signature_id; });
    assert(root != pkg.root_signatures.end());
    const auto binding = std::find_if(root->bindings.begin(), root->bindings.end(),
        [](const auto& item) { return item.name == "frame_pose_recipe"; });
    assert(binding != root->bindings.end());
    const auto root_command = std::find_if(pkg.frame.begin(), pkg.frame.end(), [&](const auto& op) {
        return op.opcode == "frame.set_root_signature" && op.operands[0].u32 == root->root_signature_id;
    });
    assert(root_command != pkg.frame.end());
    const auto dispatch = std::find_if(root_command + 1, pkg.frame.end(), [&](const auto& op) {
        return op.opcode == "frame.dispatch" && op.operands[3].u32 == pose->shader_id;
    });
    assert(dispatch != pkg.frame.end());
    const auto table = std::find_if(root_command + 1, dispatch, [&](const auto& op) {
        return op.opcode == "frame.set_descriptor_table" && op.operands[0].u32 == binding->root_parameter;
    });
    assert(table != dispatch);
    const auto resource = std::find_if(pkg.resources.begin(), pkg.resources.end(), [&](const auto& item) {
        return item.resource_id == table->operands[2].u32;
    });
    assert(resource != pkg.resources.end());
    const auto other_recipe = std::find_if(pkg.resources.begin(), pkg.resources.end(), [](const auto& item) {
        return item.name == "procedural_geometry_recipe";
    });
    assert(other_recipe != pkg.resources.end());

    const auto root_index = root - pkg.root_signatures.begin();
    const auto binding_index = binding - root->bindings.begin();
    const auto table_index = table - pkg.frame.begin();
    const auto resource_index = resource - pkg.resources.begin();
    const auto reject = [&](const char* label, auto mutate,
                            std::string_view code = "package_descriptor_table_binding") {
        Package invalid = pkg;
        auto& changed_root = invalid.root_signatures[root_index];
        mutate(changed_root, changed_root.bindings[binding_index],
               invalid.frame[table_index], invalid.resources[resource_index]);

        std::vector<nw::package::Diagnostic> diagnostics;
        if (nw::package::ValidatePackage(invalid, diagnostics, true) ||
            std::none_of(diagnostics.begin(), diagnostics.end(), [](const auto& diagnostic) {
                return diagnostic.code == "package_retained_schedule";
            })) {
            std::fprintf(stderr, "V12 pose %s: expected native retained-schedule rejection\n", label);
            return false;
        }

        // Call the live planner directly to distinguish its check from admission.
        if (player.BuildFramePlanForTesting(invalid) || player.diagnostics().size() != 1u ||
            player.diagnostics().front().stage != "frame_plan" ||
            player.diagnostics().front().code != code) {
            std::fprintf(stderr, "V12 pose %s: unexpected frame-plan result %s\n", label,
                         player.diagnostics_json().c_str());
            return false;
        }
        return true;
    };

    return reject("V8 root", [](auto& root, auto&, auto&, auto&) {
               root.family = nw::package::kRetainedOutputV8;
           }) &&
           reject("V9 root", [](auto& root, auto&, auto&, auto&) {
               root.family = nw::package::kRetainedOutputV9;
           }) &&
           reject("binding name", [](auto&, auto& binding, auto&, auto&) {
               binding.name = "other_recipe";
           }) &&
           reject("binding usage", [](auto&, auto& binding, auto&, auto&) {
               binding.usage = "uav";
           }) &&
           reject("binding register", [](auto&, auto& binding, auto&, auto&) {
               binding.slot = 1u;
           }) &&
           reject("binding space", [](auto&, auto& binding, auto&, auto&) {
               binding.space = 1u;
           }) &&
           reject("root parameter", [](auto&, auto& binding, auto& table, auto&) {
               binding.root_parameter = 3u;
               table.operands[0].u32 = binding.root_parameter;
           }) &&
           reject("graphics table", [](auto&, auto&, auto& table, auto&) {
               table.opcode = "frame.set_graphics_descriptor_table";
           }) &&
           reject("other typed recipe", [&](auto&, auto&, auto& table, auto&) {
               table.operands[2].u32 = other_recipe->resource_id;
           }) &&
           reject("storage name", [](auto&, auto&, auto&, auto& resource) {
               resource.name = "unowned_recipe";
           }) &&
           reject("storage format", [](auto&, auto&, auto&, auto& resource) {
               resource.format = "DXGI_FORMAT_R32_FLOAT";
           }) &&
           reject("storage slot", [](auto&, auto&, auto&, auto& resource) {
               resource.binding_slot = 19u;
           }) &&
           reject("storage space", [](auto&, auto&, auto&, auto& resource) {
               resource.binding_space = 1u;
           }) &&
           reject("sampler heap", [](auto&, auto&, auto& table, auto&) {
               table.operands[1].string_value = "sampler";
           }, "package_instruction_descriptor_target");
}

} // namespace

int main(int argc, char** argv) {
    const bool check_v12 = argc == 4 && std::string_view(argv[2]) == "--v12-package";
    if (argc != 2 && argc != 3 && !check_v12) return 1;
    Package pkg;
    if (argc == 3 && std::string_view(argv[2]) == "--development-plan") {
        if (!ReadDevelopmentPackage(argv[1], pkg)) return 10;
    } else {
        auto loaded = nw::player::LoadPackageFromFile(argv[1]);
        if (loaded.exit_code != nw::player::ExitCode::Success) {
            for (const auto& f : loaded.failures) std::fprintf(stderr,"%s: %s\n",f.code.c_str(),f.detail.c_str());
            return static_cast<int>(loaded.exit_code);
        }
        pkg = std::move(loaded.package);
    }
    const auto select = [](std::uint32_t a, std::uint32_t b, std::uint32_t local) {
        return Instruction{"frame.select_cue", {
            {OperandType::U32, a}, {OperandType::U32, b}, {OperandType::U32, local}}};
    };
    const bool whole = !pkg.frame.empty() && pkg.frame.front().opcode == "frame.select_cue";
    if (!whole) {
        const auto source = pkg.frame;
        auto emitted = [&](std::string_view name) {
            const auto op = std::find_if(source.begin(), source.end(),
                                         [&](const auto& i) {return i.opcode == name;});
            assert(op != source.end());
            return *op;
        };
        auto& clock = pkg.parameters.front();
        clock.type = "uint"; clock.name = "time"; clock.value.assign(4, 0);
        auto duration = clock;
        duration.name = "nw13.film.duration_ticks"; duration.parameter_id = 99u;
        duration.value[0] = 24u; pkg.parameters.push_back(duration);
        pkg.frame.clear();
        // Nonzero independent offsets; one coda-like global suffix in each cue.
        for (const auto& marker : {select(0,8,90),select(8,20,7),select(20,24,0)}) {
            pkg.frame.push_back(marker);
            pkg.frame.push_back(emitted("frame.set_timeline"));
            if (marker.operands[0].u32 != 20u) {
                for (auto name : {"frame.set_root_signature","frame.set_root_constants",
                                  "frame.set_descriptor_table","frame.dispatch"})
                    pkg.frame.push_back(emitted(name));
            }
            pkg.frame.push_back({"frame.global_clock",{}});
            for (auto name : {"frame.set_root_signature","frame.set_root_constants",
                              "frame.set_descriptor_table","frame.dispatch","frame.present"})
                pkg.frame.push_back(emitted(name));
        }
    }
    nw::player::PackagePlayer player;
    if (!player.BuildFramePlanForTesting(pkg)) {
        std::fprintf(stderr,"%s\n",player.diagnostics_json().c_str());return 2;
    }
    std::vector<std::array<std::uint32_t,3>> cues;
    for (const auto& op : pkg.frame)
        if (op.opcode == "frame.select_cue") cues.push_back(
            {op.operands[0].u32,op.operands[1].u32,op.operands[2].u32});
    if (whole) {
        // Check real delivered packages, current or historical: the score
        // belongs to the last of 15 scenes, never a spurious 16th scene.
        constexpr std::uint32_t audioEndTick = 10'368'023;
        if ((cues.size() != 15u && cues.size() != 16u) ||
            cues[14][1] != audioEndTick ||
            (cues.size() == 16u && (cues[15][0] != audioEndTick ||
                                    cues[15][1] != audioEndTick + 96'000u ||
                                    cues[15][2] != 0u))) return 3;
    } else if (cues.size() != 3u) return 3;
    // Forward, backward cuts, first and last sample, multiple points within
    // each scene. The explicit local set_timeline is not the final title b0.
    for (int pass=0; pass<2; ++pass) {
        std::reverse(cues.begin(), cues.end());
        for (const auto& c : cues) {
            for (auto t : {c[0],c[0]+(c[1]-c[0])/2u,c[1]-1u}) {
                if (!player.ApplyFramePlanForTesting(t) ||
                    player.last_timeline_value() != c[2]+(t-c[0]) ||
                    player.last_root_constant_count() == 0u ||
                    player.last_root_constants()[0] != t) {
                    std::fprintf(stderr,"clock mismatch at %u: local %llu global %u\n",t,
                        static_cast<unsigned long long>(player.last_timeline_value()),
                        player.last_root_constants()[0]); return 4;
                }
            }
        }
    }
    if (player.ApplyFramePlanForTesting(cues.back()[1]) ||
        player.ApplyFramePlanForTesting(UINT64_MAX)) return 5;
    auto bad = pkg;
    bad.frame.front().operands[2].u32 = UINT32_MAX;
    if (player.BuildFramePlanForTesting(bad)) return 6;
    bad=pkg;
    bad.frame.pop_back();
    if (player.BuildFramePlanForTesting(bad)) return 7;
    bad=pkg;
    const auto second = std::find_if(bad.frame.begin()+1,bad.frame.end(),
        [](const auto& op){return op.opcode == "frame.select_cue";});
    ++second->operands[0].u32;
    if (player.BuildFramePlanForTesting(bad)) return 8;
    bad=pkg;
    bad.frame.insert(bad.frame.begin(),{"frame.global_clock",{}});
    if (player.BuildFramePlanForTesting(bad)) return 9;
    std::printf("native cue clocks: %zu half-open blocks, shared global compositor, bounded seeks\n",cues.size());
    if (check_v12) {
        if (!CheckV12PoseBinding(argv[3])) return 11;
        std::puts("native V12 frame pose: admitted plan and rejected binding mutations");
    }
}
