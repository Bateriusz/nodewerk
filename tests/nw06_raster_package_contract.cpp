// Portable reader/planner checks. This executable never creates a GPU device.
#include "package/nwp_format.h"
#include "player/resource_plan.h"
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string_view>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
    nw::package::Package package;
    std::vector<nw::package::Diagnostic> diagnostics;
    const bool valid = nw::package::DecodePackage(bytes.data(), bytes.size(), package, diagnostics);
    const bool planner_fixture = std::string_view(argv[3]) == "ownership-only";
    if (!valid) {
        // The ownership/planner unit intentionally omits the independently
        // tested CFA1/audio suffix. A raster diagnostic is never exempted.
        bool isolated = planner_fixture && diagnostics.size() == 1u &&
                        diagnostics.front().code == "package_film_cue_schedule";
        if (!isolated) {
            for (const auto& d : diagnostics)
                std::fprintf(stderr, "%s: %s\n", d.code.c_str(), d.message.c_str());
            return 3;
        }
    }
    if (!planner_fixture) {
        diagnostics.clear();
        const auto encoded = nw::package::EncodePackage(package, diagnostics);
        if (encoded != bytes) return 4;
        std::ofstream output(argv[2], std::ios::binary);
        output.write(reinterpret_cast<const char*>(encoded.data()), static_cast<std::streamsize>(encoded.size()));
        if (!output.good()) return 5;
    }
    const auto plan = nw::player::BuildAliasedResourcePlan(package, nw::player::SimulateResourceAllocation, nullptr, 2u);
    if (plan.exit_code != nw::player::ExitCode::Success || !plan.failures.empty()) return 6;
    for (const auto& placement : plan.plan.placements) {
        if (placement.frame_slot_instance != 0u) continue;
        std::printf("%u %llu %llu %u\n", placement.descriptor.resource_id,
            static_cast<unsigned long long>(placement.lifetime.first_use_frame),
            static_cast<unsigned long long>(placement.lifetime.last_use_frame), placement.aliased ? 1u : 0u);
    }
    return 0;
}
