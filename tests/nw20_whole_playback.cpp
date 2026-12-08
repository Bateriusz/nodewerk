#include "cube/whole_playback.h"

#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <span>
#include <vector>

namespace {
struct Cue {
    int resource;
    std::uint32_t begin, end, local_begin;
    const char* name;
};
constexpr Cue cues[] = {{100, 0, 20, 7, "opening"},
                        {100, 20, 30, 0, "cue4"},
                        {100, 30, 40, 100, "cue5"}};
constexpr auto view = std::span<const Cue>(cues);
constexpr std::uint32_t end = 40 + cube::kSilentCodaTicks;
static_assert(cube::ValidTimeline(view, 40, end));

int run() {
    constexpr cube::Extent fhd{1920,1080}, qhd{2560,1440}, uhd{3840,2160};
    for (auto e : {fhd,qhd,uhd}) {
        const auto bytes = e.w * e.h * 16u;
        assert(cube::NativeExtentMatches(e,e,bytes,e,e,e,e));
        assert(!cube::NativeExtentMatches(e,e,bytes-4,e,e,e,e));
        const cube::Extent wrong{e.w / 2,e.h / 2};
        assert(!cube::NativeExtentMatches(e,wrong,bytes,e,e,e,e));
        assert(!cube::NativeExtentMatches(e,e,bytes,wrong,e,e,e));
        assert(!cube::NativeExtentMatches(e,e,bytes,e,wrong,e,e));
        assert(!cube::NativeExtentMatches(e,e,bytes,e,e,wrong,e));
        assert(!cube::NativeExtentMatches(e,e,bytes,e,e,e,wrong));
    }
    static_assert(!cube::SupportedNativeProfile({UINT64_MAX,0}));
    // Monitor origins can be negative, and a large centered popup clipped on
    // both sides still has a perfectly valid UHD DXGI resource/client.
    static_assert(cube::FitsMonitor({-3840,-50,0,2110},{-3840,-50,0,2110}));
    static_assert(!cube::FitsMonitor({-960,-540,2880,1620},{0,0,1920,1080}));
    static_assert(!cube::FitsMonitor({0,0,0,0},{0,0,1920,1080}));
    constexpr cube::MonitorViewport primary{{0,0,1920,1080}, true,true};
    constexpr cube::MonitorViewport secondary{{-3840,-50,0,2110},false,true};
    constexpr cube::MonitorViewport mirror{{0,0,7680,4320},false,false};
    constexpr cube::MonitorViewport tertiary{{1920,0,5760,2160},false,true};
    static_assert(cube::PreferMonitor(primary,secondary) && !cube::PreferMonitor(secondary,primary));
    static_assert(cube::PreferMonitor(secondary,tertiary) && !cube::PreferMonitor(tertiary,secondary));
    static_assert(cube::CenteredNativeClient(primary,fhd) && !cube::CenteredNativeClient(primary,qhd));
    static_assert(!cube::CenteredNativeClient(primary,uhd) && !cube::CenteredNativeClient(mirror,uhd));
    constexpr auto center = cube::CenteredNativeClient(secondary,uhd);
    constexpr auto small = cube::CenteredNativeClient(secondary,qhd);
    static_assert(center && center->left == -3840 && center->top == -50 &&
                  cube::FitsMonitor(*center,secondary.bounds));
    static_assert(small && small->left == -3200 && small->top == 310);
    constexpr cube::CaptionExposure exposure{9'956'594u,10'285'737u,0.1f,0.9f};
    static_assert(exposure.fully_visible(10'121'165u) && !exposure.fully_visible(exposure.begin) &&
                  !exposure.fully_visible(exposure.end));

    constexpr cube::GlyphArea left{20,900,8,8}, right{1700,900,8,8};
    std::array<std::uint8_t,64> lhs{}, rhs{};
    for (std::size_t n=0; n<lhs.size(); ++n) {
        lhs[n] = (n%2u) ? 255u : 0u;
        rhs[n] = (n/8u%2u) ? 255u : 0u;
    }
    std::vector<std::uint8_t> picture(fhd.w*fhd.h*4u,40u);
    auto paint = [&picture,fhd](cube::GlyphArea area, auto mask, std::uint8_t ink) {
        for (std::size_t n=0; n<mask.size(); ++n) {
            const auto at = 4u*((area.y+n/area.width)*fhd.w+area.x+n%area.width);
            std::fill_n(picture.begin()+at,3u,mask[n]?ink:40u);
        }
    };
    auto passed = [&](cube::GlyphArea area, auto mask) {
        return cube::VerifyOpaqueGlyphs(fhd,area,mask,picture).passed();
    };
    assert(!passed(left,lhs) && !passed(right,rhs)); // scene without titles
    paint(left,lhs,255u);
    assert(passed(left,lhs) && !passed(right,rhs)); // only left drawn
    paint(right,rhs,255u);
    assert(passed(left,lhs) && passed(right,rhs));
    paint(left,lhs,40u);
    assert(!passed(left,lhs) && passed(right,rhs)); // only right drawn
    paint(left,rhs,255u); // wrong/stale stencil despite a nonuniform image
    assert(!passed(left,lhs) && passed(right,rhs));
    auto rectangle = lhs;
    rectangle.fill(255u);
    paint(left,rectangle,255u); // white placeholder rectangle
    assert(!passed(left,lhs) && passed(right,rhs));
    assert(!passed(right,rectangle)); // an all-opaque atlas blob is not glyph evidence
    assert(!passed({1919,900,8,8},rhs));
    assert(!cube::VerifyOpaqueGlyphs(fhd,right,std::span(rhs).first(63),picture).passed());

    using cube::Step;
    cube::PlaybackCursor<Cue> normal(view, 40, end);
    const auto first = normal.plan(0);
    assert(first.step == Step::Frame && first.segment == 0 && first.localTick == 7);
    assert(!normal.accept(0, 1));
    assert(!normal.accept(1, 0));
    assert(normal.accept(0, 0));
    assert(!normal.accept(0, 0));
    assert(normal.plan(19).localTick == 26);
    assert(normal.accept(19, 0));
    assert(normal.plan(20).segment == 1);
    assert(normal.accept(20, 1));
    const auto cut = normal.plan(30);
    assert(cut.segment == 2 && cut.localTick == 100);
    assert(normal.accept(30, 2));
    assert(normal.plan(39).localTick == 109);
    assert(normal.accept(39, 2));
    const auto credit = normal.plan(40);
    assert(credit.segment == 3 && credit.localTick == 0);
    assert(normal.accept(40, 3));
    assert(normal.plan(end - 1).localTick == cube::kSilentCodaTicks - 1);
    assert(normal.accept(end - 1, 3));
    assert(normal.plan(end).step == Step::Natural);
    assert(normal.presented_segments() == 4);

    cube::PlaybackCursor<Cue> skip(view, 40, end);
    assert(skip.plan(0).step == Step::Frame && skip.accept(0, 0));
    assert(skip.plan(30).step == Step::Skipped && skip.plan(30).segment == 1);

    cube::PlaybackCursor<Cue> occluded(view, 40, end);
    assert(occluded.plan(0).step == Step::Frame);
    assert(occluded.plan(20).step == Step::Skipped); // planned is not presented

    cube::PlaybackCursor<Cue> missingCredit(view, 40, end);
    assert(missingCredit.plan(0).step == Step::Frame && missingCredit.accept(0, 0));
    assert(missingCredit.plan(20).step == Step::Frame && missingCredit.accept(20, 1));
    assert(missingCredit.plan(30).step == Step::Frame && missingCredit.accept(30, 2));
    assert(missingCredit.plan(end).step == Step::Skipped &&
           missingCredit.plan(end).segment == 3);
    assert(missingCredit.plan(39).step == Step::ClockReversed);

    // Current production: its score end is exclusive and is not a blank
    // presentation. Clock observations can skip the exact physical endpoint.
    constexpr cube::CaptionExposure paired{31, 39, 0.5f, 0.75f};
    static_assert(cube::ValidTimeline(view, 40, 40));
    static_assert(!cube::ValidTimeline(view, 40, 39));
    static_assert(!cube::ValidTimeline(view, 40, 41));
    static_assert(cube::ValidTimeline(view, 40, 41, true));
    static_assert(paired.valid(40) && !paired.valid(38));
    static_assert(!paired.clearly_visible(31) && paired.clearly_visible(33) &&
                  paired.clearly_visible(38) && !paired.clearly_visible(39));
    auto throughLastCut = [](auto& playback) {
        assert(playback.plan(0).step == Step::Frame && playback.accept(0, 0));
        assert(playback.plan(20).step == Step::Frame && playback.accept(20, 1));
        assert(playback.plan(30).step == Step::Frame && playback.accept(30, 2));
    };
    for (auto clockAtEnd : {40u, 70u}) {
        cube::PlaybackCursor<Cue> current(view, 40, 40, paired);
        throughLastCut(current);
        assert(current.plan(34).step == Step::Frame && current.accept(34, 2));
        assert(current.caption_presented());
        assert(current.plan(39).localTick == 109 && current.accept(39, 2));
        const auto terminal = current.plan(clockAtEnd);
        assert(terminal.step == Step::Natural && terminal.segment == 2);
        assert(!current.accept(clockAtEnd, 2) && current.presented_segments() == 3);
    }
    cube::PlaybackCursor<Cue> stalled(view, 40, 40, paired);
    throughLastCut(stalled);
    assert(stalled.plan(31).step == Step::Frame && stalled.accept(31, 2));
    assert(stalled.plan(34).step == Step::Frame); // queued, never presented
    assert(!stalled.accept(33, 2) && !stalled.accept(34, 1));
    assert(stalled.plan(39).step == Step::Frame && stalled.accept(39, 2));
    assert(!stalled.caption_presented() && stalled.plan(55).step == Step::MissedCaption);
    cube::PlaybackCursor<Cue> missedCut(view, 40, 40, paired);
    assert(missedCut.plan(0).step == Step::Frame && missedCut.accept(0, 0));
    assert(missedCut.plan(34).step == Step::Skipped && !missedCut.accept(34, 2));
    assert(missedCut.plan(40).step == Step::Skipped);
    cube::PlaybackCursor<Cue> noReceipt(view, 40, 40, paired);
    assert(noReceipt.plan(40).step == Step::Skipped && !noReceipt.caption_presented());
    cube::PlaybackCursor<Cue> edited(view, 40, 40); // no mirrored title authored
    throughLastCut(edited);
    assert(edited.plan(40).step == Step::Natural);
    cube::PlaybackCursor<Cue> invalid(view, 40, 40, cube::CaptionExposure{39, 41, 0, 1});
    assert(invalid.plan(0).step == Step::InvalidTimeline);

    constexpr Cue gap[] = {{100, 0, 20, 0, "a"}, {100, 21, 40, 0, "b"}};
    constexpr Cue wrap[] = {{100, 0, 40, UINT32_MAX, "overflow"}};
    constexpr Cue separate[] = {{101, 0, 40, 0, "legacy resource"}};
    static_assert(!cube::ValidTimeline(std::span<const Cue>(gap), 40, end));
    static_assert(!cube::ValidTimeline(std::span<const Cue>(wrap), 40, end));
    static_assert(!cube::ValidTimeline(std::span<const Cue>(separate), 40, end));
    static_assert(!cube::ValidTimeline(view, 40, end - 1u));
    return 0;
}
} // namespace

int main() { return run(); }
