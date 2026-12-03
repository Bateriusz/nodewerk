#include "cube/whole_playback.h"

#include <array>
#include <cassert>
#include <cstdint>
#include <span>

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
