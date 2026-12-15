#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>

#include "package/film_glare_wire.h"
#include "package/nwp_format.h"
#include "whole_playback.h"

namespace cube {

// DecodePackage already proves the typed command schedule, workspaces and
// shader contracts. Bind its cue clocks and compositor to the linked metadata.
template<bool GenericFilm, class Cue>
bool VerifyFrameProgram(const nw::package::Package& package, std::span<const Cue> expectedCues,
                        std::uint32_t expectedScoreEnd, std::uint32_t expectedPresentationEnd,
                        std::uint32_t expectedTitleAtlasResource, std::uint32_t expectedFilmOutput) {
    using Operand = nw::package::OperandType;
    namespace glarewire = nw::package::glarewire;
    if (!ValidTimeline(expectedCues, expectedScoreEnd, expectedPresentationEnd, GenericFilm)) return false;

    std::optional<glarewire::Clock> glare;
    std::array<std::uint32_t, glarewire::kStages.size()> glareRoles{};
    if constexpr (GenericFilm) {
        const auto controls = std::find_if(package.parameters.begin(), package.parameters.end(),
            [](const auto& parameter) { return parameter.name == glarewire::kParameter; });
        if (controls != package.parameters.end()) {
            if (controls->type != glarewire::kType) return false;
            glare = glarewire::Read(controls->value);
            if (!glare) return false;
            for (const auto& shader : package.shaders) {
                const auto stage = std::find(glarewire::kStages.begin(), glarewire::kStages.end(), shader.entry_point);
                if (stage == glarewire::kStages.end()) continue;
                auto& role = glareRoles[stage - glarewire::kStages.begin()];
                if (role || !shader.shader_id || shader.target != "cs_6_0") return false;
                role = shader.shader_id;
            }
            if (std::any_of(glareRoles.begin(), glareRoles.end(), [](auto role) { return role == 0u; })) return false;
        }
    }

    const auto sceneCount = expectedCues.size();
    const auto segmentCount = sceneCount + (expectedPresentationEnd > expectedScoreEnd ? 1u : 0u);
    std::size_t count = 0, glareStage = 0;
    bool global = false, bound = false, presented = false;
    bool glareActive = false, glareBound = false;
    std::uint32_t sharedOverlay = 0, overlay = 0;
    for (const auto& instruction : package.frame) {
        const auto& args = instruction.operands;
        if (instruction.opcode == "frame.select_cue") {
            if ((count != 0 && !presented) || count >= segmentCount || args.size() != 3 ||
                args[0].type != Operand::U32 || args[1].type != Operand::U32 ||
                args[2].type != Operand::U32) return false;
            const std::uint32_t begin = count == sceneCount ? expectedScoreEnd : expectedCues[count].begin;
            const std::uint32_t end = count == sceneCount ? expectedPresentationEnd : expectedCues[count].end;
            const std::uint32_t local = count == sceneCount ? 0u : expectedCues[count].local_begin;
            if (args[0].u32 != begin || args[1].u32 != end || args[2].u32 != local) return false;
            if constexpr (GenericFilm) {
                glareActive = glare && count < sceneCount && glare->Intersects(begin, end);
                glareBound = false;
                glareStage = 0;
            }
            ++count;
            global = bound = presented = false;
            overlay = 0;
        } else if (count == 0 || presented) {
            return false;
        } else if (instruction.opcode == "frame.global_clock") {
            if (global || !args.empty()) return false;
            global = true;
        } else if (global && instruction.opcode == "frame.set_descriptor_table") {
            if (args.size() == 3 && args[0].type == Operand::U32 && args[0].u32 == 2u) {
                bound = args[2].type == Operand::ResourceRef && args[2].u32 == expectedTitleAtlasResource;
                if constexpr (GenericFilm) {
                    glareBound = args[1].type == Operand::String && args[1].string_value == "cbv_srv_uav" &&
                                 args[2].type == Operand::ResourceRef && args[2].u32 == glarewire::kResource;
                }
            }
        } else if (global && instruction.opcode == "frame.dispatch") {
            if (overlay || args.size() != 4 ||
                args[3].type != Operand::ShaderRef || args[3].u32 == 0) return false;
            if constexpr (GenericFilm) {
                // In the active interval the admitted Glare pass owns t0
                // first. The same global clock then drives the CFA1 overlay.
                if (glareActive && glareStage < glareRoles.size()) {
                    if (bound || !glareBound || args[3].u32 != glareRoles[glareStage]) return false;
                    ++glareStage;
                    continue;
                }
            }
            if (!bound) return false;
            overlay = args[3].u32;
            if (sharedOverlay != 0 && sharedOverlay != overlay) return false;
            sharedOverlay = overlay;
        } else if (instruction.opcode == "frame.present") {
            if (!global || !overlay || args.size() != 1 ||
                args[0].type != Operand::ResourceRef || args[0].u32 != expectedFilmOutput)
                return false;
            presented = true;
        }
    }
    return count == segmentCount && presented &&
        std::any_of(package.shaders.begin(), package.shaders.end(),
            [sharedOverlay](const auto& shader) {
                return shader.shader_id == sharedOverlay &&
                       shader.entry_point == "FilmCompose" && shader.target == "cs_6_0";
            });
}

} // namespace cube
