#include "audio/procedural_audio.h"
#include "audio/trajectory_bank.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (false)

namespace {
nw::audio::Song MakeSong(std::uint32_t waveform) {
    nw::audio::Song song{};
    song.version = 2;
    song.duration_ticks = 48000;
    song.count = 1;
    song.instrument_count = 1;
    song.instruments.resize(1);
    song.instruments[0] = {waveform, 1234, 1000, 0, 0, 0, 1000, 0, 96000, 0};
    song.events.resize(1);
    song.events[0] = {0, 4800, 440000, 8000, 0, 0};
    return song;
}

double Rms(const std::vector<std::int16_t>& pcm, std::size_t stride,
           std::size_t offset) {
    double total = 0.0;
    std::size_t count = 0;
    for (std::size_t i = offset; i < pcm.size(); i += stride) {
        const double value = pcm[i];
        total += value * value;
        ++count;
    }
    return count ? total / double(count) : 0.0;
}
int CheckTrajectory() {
    namespace t = nw::audio::trajectory;
    t::Score score;
    score.frames = 106000;
    score.bands = 2;
    score.edges[0] = {65, 200};
    score.edges[1] = {6200, 10500};
    score.tone.resize((score.frames + t::kToneHop - 1) / t::kToneHop + 1);
    score.noise.resize((score.frames + t::kNoiseHop - 1) / t::kNoiseHop + 1);
    for (std::size_t i = 0; i < score.tone.size(); ++i) {
        const double change = double(i) / double(score.tone.size() - 1);
        // Sustain for >2 s; do not restart at a non-flat pitch/gain/pan knot.
        score.tone[i][0] = {440.0 + 80.0 * change, .24 + .12 * change,
                            .18 - .04 * change, .1 * change};
    }
    for (std::size_t i = 0; i < score.noise.size(); ++i) {
        const double change = double(i) / double(score.noise.size() - 1);
        score.noise[i][0] = {.01 + .01 * change, .02, -.3};
        score.noise[i][1] = {.019, .025 * change, .5 * change};
    }
    t::Stream full(score), split(score);
    std::vector<std::int16_t> pcm(score.frames * 2u), changed(pcm.size());
    CHECK(full.render(pcm.data(), score.frames));
    CHECK(full.clipped == 0 && full.peak_tones == 1 && full.tone_samples == score.frames);
    constexpr std::array<std::size_t, 9> blocks{1, 239, 7, 1267, 16, 503, 800, 997, 41};
    for (std::size_t pos = 0, i = 0; pos < score.frames; ++i) {
        const auto n = (std::min)(blocks[i % blocks.size()], score.frames - pos);
        CHECK(split.render(changed.data() + pos * 2, n));
        pos += n;
    }
    CHECK(changed == pcm);
    CHECK(split.clipped == full.clipped && split.tone_samples == full.tone_samples);
    CHECK(!split.render(changed.data(), 1));

    // The audition does not seek. Pre-render from sample zero around a non-flat
    // knot well past one second, and pass the retained state to the excerpt.
    const std::size_t before_knot = 80u * t::kToneHop - 13u;
    std::array<std::int16_t, 1000> excerpt{};
    t::Stream pre_roll(score);
    CHECK(pre_roll.render(changed.data(), before_knot));
    CHECK(pre_roll.render(excerpt.data(), excerpt.size() / 2));
    CHECK(std::equal(excerpt.begin(), excerpt.end(), pcm.begin() + before_knot * 2));
    // Playback reaches precisely the same data through the production stream.
    auto immutable = std::make_shared<t::Score>(score);
    immutable->peak_tones = 1;
    nw::audio::Song production{};
    production.version = 4;
    production.duration_ticks = score.frames;
    production.trajectory_score = immutable;
    std::size_t peak = 0;
    CHECK(nw::audio::RequiredActiveVoices(production, peak) && peak == 5);
    nw::audio::PcmStream device;
    CHECK(!device.Start(production, {44100,2}, 0));
    CHECK(!device.Start(production, {48000,1}, 0));
    CHECK(device.Start(production, {48000,2}, 0));
    for (std::size_t pos = 0, i = 0; pos < score.frames; ++i) {
        const auto n = (std::min)(blocks[i % blocks.size()], score.frames - pos);
        CHECK(device.Render(changed.data() + pos * 2, n));
        pos += n;
    }
    CHECK(changed == pcm);
    CHECK(device.trajectory_clips() == 0);
    CHECK(device.Render(excerpt.data(), excerpt.size() / 2));
    CHECK(std::all_of(excerpt.begin(), excerpt.end(), [](auto x) { return x == 0; }));
    // A restart is not a permanent state mutation. A stopped stream recovering
    // near the endpoint advances exact state without full-track work or rewind.
    CHECK(device.Seek(0) && device.Render(excerpt.data(), excerpt.size()/2));
    CHECK(std::equal(excerpt.begin(), excerpt.end(), pcm.begin()));
    CHECK(device.Start(production, {48000,2}, before_knot - 1));
    CHECK(!device.RecoverAt(before_knot - 2));
    CHECK(!device.RecoverAt(before_knot + 4800));
    CHECK(device.RecoverAt(before_knot));
    CHECK(device.Render(excerpt.data(), excerpt.size() / 2));
    CHECK(std::equal(excerpt.begin(), excerpt.end(), pcm.begin() + before_knot*2));


    t::BandState low, high;
    low.init(65, 200, 0);
    high.init(6200, 10500, 1);
    std::array<std::uint32_t, 4> seeds{low.side[0].rng, low.side[1].rng,
                                        high.side[0].rng, high.side[1].rng};
    std::sort(seeds.begin(), seeds.end());
    CHECK(seeds.front() && std::adjacent_find(seeds.begin(), seeds.end()) == seeds.end());
    const auto response = [](t::BandState::Channel c, double f) {
        double energy = 0.0;
        for (std::size_t i = 0; i < 8192; ++i) {
            const auto y = c.lo.process(c.hi.process(std::sin(2.0 * t::Pi * f * double(i) / t::kRate)));
            if (i >= 4096) energy += y * y; // let the filters settle
        }
        return energy;
    };
    CHECK(response(low.side[0], 120) > 100.0 * response(low.side[0], 8000));
    CHECK(response(high.side[0], 8000) > 100.0 * response(high.side[0], 120));
    double ll = 0.0, rr = 0.0, lr = 0.0;
    for (std::size_t i = 0; i < 65536; ++i) {
        const auto l = high.side[0].step(), r = high.side[1].step();
        ll += l*l; rr += r*r; lr += l*r;
    }
    CHECK(ll > 0.0 && rr > 0.0 && std::abs(lr) / std::sqrt(ll*rr) < .15);
    return 0;
}

}

int main() {
    using namespace nw::audio;
    constexpr std::size_t frames = 4800;
    std::vector<std::int16_t> sine(frames * 2u);
    std::vector<std::int16_t> noise(frames * 2u);
    auto sine_song = MakeSong(0);
    auto noise_song = MakeSong(4);
    PcmFormat stereo{};
    stereo.channels = 2;
    CHECK(RenderPcm(sine_song, stereo, 0, sine.data(), frames));
    CHECK(RenderPcm(noise_song, stereo, 0, noise.data(), frames));
    CHECK(sine != noise);
    CHECK(Rms(sine, 2, 0) > 0.0);

    // Equal-power pan: full left puts no energy in the right channel.
    auto left_song = MakeSong(0);
    left_song.instruments[0].pan_milli = -1000;
    std::vector<std::int16_t> left(frames * 2u);
    CHECK(RenderPcm(left_song, stereo, 0, left.data(), frames));
    CHECK(Rms(left, 2, 0) > 0.0);
    CHECK(Rms(left, 2, 1) == 0.0);

    // One-pole filter and envelope alter the waveform response.
    auto filtered = MakeSong(0);
    filtered.instruments[0].cutoff_hz = 20;
    filtered.instruments[0].attack_ticks = 2400;
    std::vector<std::int16_t> filtered_pcm(frames * 2u);
    CHECK(RenderPcm(filtered, stereo, 0, filtered_pcm.data(), frames));
    CHECK(filtered_pcm != sine);

    // Bus automation is read from the shared song payload.
    auto automated = MakeSong(0);
    automated.automation_count = 1;
    automated.automation.resize(1);
    automated.automation[0].keys.resize(2);
    automated.automation[0].bus = 0;
    automated.automation[0].count = 2;
    automated.automation[0].keys[0] = {0, 250};
    automated.automation[0].keys[1] = {48000, 250};
    std::vector<std::int16_t> quiet(frames * 2u);
    CHECK(RenderPcm(automated, stereo, 0, quiet.data(), frames));
    CHECK(Rms(quiet, 2, 0) < Rms(sine, 2, 0));

    automated.automation[0].count = kMaxAutomationKeys + 1;
    CHECK(!ValidateSong(automated));
    CHECK(!RenderPcm(automated, stereo, 0, quiet.data(), frames));

    // Cross two filter windows with odd callback sizes, then seek into the
    // tail. The reconstructed samples equal the uninterrupted stream.
    auto long_note = MakeSong(4);
    long_note.duration_ticks = long_note.events[0].duration = 103101;
    long_note.instruments[0].cutoff_hz = 20;
    const auto channels = SongPcmFormat(long_note);
    CHECK(channels.channels == 2);
    std::vector<std::int16_t> full(long_note.duration_ticks * 2);
    PcmStream stream;
    CHECK(stream.Start(long_note, channels, 0));
    std::size_t offset = 0;
    while (offset < long_note.duration_ticks) {
        const auto count = (std::min<std::size_t>)(503, long_note.duration_ticks - offset);
        CHECK(stream.Render(full.data() + offset * 2, count));
        offset += count;
    }
    std::array<std::int16_t, 1024> sought{};
    const std::size_t late = 100123;
    CHECK(RenderPcm(long_note, channels, late, sought.data(), sought.size() / 2));
    CHECK(std::equal(sought.begin(), sought.end(), full.begin() + late * 2));

    // Dense, non-silent 1024-note polyphony; changing block sizes and
    // seeking across coincident starts/ends must never alter one sample.
    Song dense = MakeSong(0);
    dense.version = 3; dense.count = 1024;
    dense.duration_ticks = 2048; dense.active_voice_budget = 64;
    dense.events.resize(dense.count);
    for (unsigned i = 0; i < dense.count; ++i)
        dense.events[i] = {(i / 64u) * 128u, 128u, 220000u + 1000u*(i%64u), 15u, 0u, 0u};
    std::vector<std::int16_t> reference(4096), chunked(4096);
    CHECK(RenderPcm(dense, channels, 0, reference.data(), 2048));
    CHECK(Rms(reference, 2, 0) > 0.0);
    CHECK(stream.Start(dense, channels, 0));
    for (std::size_t i = 0; i < 2048;) {
        const auto n = (std::min<std::size_t>)(37, 2048-i);
        CHECK(stream.Render(chunked.data()+2*i, n)); i += n;
    }
    CHECK(reference == chunked);
    CHECK(stream.Seek(119) && stream.Render(sought.data(), sought.size()/2));
    CHECK(std::equal(sought.begin(), sought.end(), reference.begin()+238));
    dense.active_voice_budget = 63;
    CHECK(!stream.Start(dense, channels, 0));

    // The Studio package-bound authorization must admit the actual 65
    // simultaneous voices, not apply the historical default of 64.
    Song preview = MakeSong(0);
    preview.version = 3; preview.count = 65;
    preview.events.resize(65, {0, 4800, 440000, 15, 0, 0});
    std::size_t required = 0;
    CHECK(RequiredActiveVoices(preview, required) && required == 65);
    CHECK(!stream.Start(preview, channels, 0));
    preview.active_voice_budget = required;
    CHECK(stream.Start(preview, channels, 0));
    CHECK(stream.Render(sought.data(), sought.size()/2));
    CHECK(Rms(std::vector<std::int16_t>(sought.begin(), sought.end()), 2, 0) > 0.0);
    preview.events.back().tick = 4800;
    CHECK(RequiredActiveVoices(preview, required) && required == 64);

    // Ends can expire out of onset order, including exactly at the next onset.
    preview.events.resize(5);
    preview.count = 5;
    const std::uint64_t starts[] = {0, 1, 2, 4, 7};
    const std::uint32_t lengths[] = {9, 3, 5, 1, 2};
    for (std::size_t i = 0; i < preview.events.size(); ++i) {
        preview.events[i].tick = starts[i];
        preview.events[i].duration = lengths[i];
    }
    CHECK(RequiredActiveVoices(preview, required) && required == 3);
    preview.events[4].duration = 0;
    CHECK(!RequiredActiveVoices(preview, required) && required == 0);

    // Preserve NWAS v1 decode and mono rendering.
    Song v1{};
    v1.duration_ticks = 2000;
    v1.count = 1;
    v1.events.resize(1);
    v1.events[0] = {100, 300, 440000, 12000, 0, 0};
    std::array<std::int16_t, 1000> mono{};
    CHECK(RenderPcm(v1, {}, 0, mono.data(), mono.size()));
    CHECK(mono[99] == 0 && mono[100] != 0 && mono[400] == 0);
    CHECK(CheckTrajectory() == 0);
    return 0;
}
