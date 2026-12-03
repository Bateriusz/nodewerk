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

int main(int argc, char** argv) {
    if (argc != 2 && argc != 3) return 1;
    nw::package::Package pkg;
    if (argc == 3 && std::string_view(argv[2]) == "--development-plan") {
        std::ifstream input(argv[1], std::ios::binary);
        std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
        std::vector<nw::package::Diagnostic> diagnostics;
        if (!nw::package::DecodePackage(bytes.data(), bytes.size(), pkg, diagnostics, true)) {
            for (const auto& d : diagnostics) std::fprintf(stderr,"%s: %s\n",d.code.c_str(),d.message.c_str());
            return 10;
        }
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
}
