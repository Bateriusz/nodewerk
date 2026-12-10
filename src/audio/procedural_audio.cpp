#include "audio/procedural_audio.h"
#include "nwas_wire.h"
#include <cmath>
#include <algorithm>
#include <functional>
#include <queue>
#include <map>
#include <limits>
#include <memory>
#include <new>

namespace nw::audio {
namespace {
constexpr double kPi = 3.14159265358979323846;
constexpr std::uint64_t kAuthoritativeTicksPerSecond = 48'000;

bool Scale(std::uint64_t n, std::uint32_t denominator, std::uint32_t numerator,
           bool ceil, std::uint64_t& result) noexcept {
    if (!denominator || !numerator) return false;
    constexpr auto max = (std::numeric_limits<std::uint64_t>::max)();
    const auto q = n / denominator;
    const auto r = n % denominator;
    if (q > max / numerator) return false;
    const auto whole = q * numerator;
    const auto product = r * numerator;
    const auto fraction = product / denominator +
        static_cast<std::uint64_t>(ceil && product % denominator != 0);
    if (whole > max - fraction) return false;
    result = whole + fraction;
    return true;
}
std::uint16_t Read16(const std::uint8_t* p) noexcept {
    return static_cast<std::uint16_t>(
        std::uint16_t(p[0]) | (std::uint16_t(p[1]) << 8));
}
std::uint32_t Read32(const std::uint8_t* p) noexcept {
    return std::uint32_t(p[0]) | (std::uint32_t(p[1]) << 8) |
        (std::uint32_t(p[2]) << 16) | (std::uint32_t(p[3]) << 24);
}
std::uint64_t Read64(const std::uint8_t* p) noexcept {
    return Read32(p) | (std::uint64_t(Read32(p + 4)) << 32);
}

double Waveform(std::uint32_t waveform, double phase, std::uint32_t seed,
                std::uint64_t sample_index) noexcept {
    switch (waveform) {
    case 0:
        return std::sin(2.0 * kPi * phase);
    case 1:
        return phase < 0.5 ? 1.0 : -1.0;
    case 2:
        return phase * 2.0 - 1.0;
    case 3:
        return 1.0 - 4.0 * std::fabs(phase - 0.5);
    case 4: {
        // Matches tools/nw13_audio.py's deterministic 32-bit noise stream.
        std::uint32_t value = static_cast<std::uint32_t>(sample_index) +
            seed * 0x9E3779B9u;
        value = (value ^ (value >> 16)) * 0x7FEB352Du;
        value = (value ^ (value >> 15)) * 0x846CA68Bu;
        value ^= value >> 16;
        return (double(value) / 4294967295.0) * 2.0 - 1.0;
    }
    default:
        return 0.0;
    }
}

std::uint64_t ScaleTicks(std::uint32_t ticks, std::uint32_t rate) noexcept {
    const std::uint64_t scaled =
        std::uint64_t(ticks) * std::uint64_t(rate) / kAuthoritativeTicksPerSecond;
    return scaled < 1u ? 1u : scaled;
}

double EnvelopeLevel(const Instrument& instrument, std::uint64_t age,
                     std::uint64_t total, std::uint32_t rate) noexcept {
    const auto attack = ScaleTicks(instrument.attack_ticks, rate);
    const auto decay = ScaleTicks(instrument.decay_ticks, rate);
    const auto release = ScaleTicks(instrument.release_ticks, rate);
    const double sustain = double(instrument.sustain_milli) / 1000.0;
    if (age < attack) return double(age) / double(attack);
    if (age < attack + decay) {
        const double ratio = double(age - attack) / double(decay);
        return 1.0 + (sustain - 1.0) * ratio;
    }
    const std::uint64_t remaining = total > age ? total - age : 0u;
    if (remaining < release) {
        return sustain * (double(remaining) / double(release));
    }
    return sustain;
}

double BusGain(const Automation* track, std::uint64_t sample, std::uint32_t rate) noexcept {
    if (track == nullptr || track->count == 0u) return 1.0;
    const double tick = double(sample) *
        double(kAuthoritativeTicksPerSecond) / double(rate);
    if (tick <= double(track->keys[0].tick)) {
        return double(track->keys[0].value_milli) / 1000.0;
    }
    const auto last = track->count - 1u;
    if (tick >= double(track->keys[last].tick)) {
        return double(track->keys[last].value_milli) / 1000.0;
    }
    const auto* current = std::lower_bound(track->keys.data() + 1,
        track->keys.data() + track->count, tick,
        [](const auto& key, double position) { return double(key.tick) < position; });
    const auto& previous = current[-1];
    const double alpha = (tick - double(previous.tick)) /
        double(current->tick - previous.tick);
    const double a = double(previous.value_milli) / 1000.0;
    return a + (double(current->value_milli) / 1000.0 - a) * alpha;
}

std::int16_t ClampPcm(double value) noexcept {
    if (value > 32767.0) return 32767;
    if (value < -32768.0) return -32768;
    return static_cast<std::int16_t>(std::llround(value));
}

bool RenderV1(const Song& song, PcmFormat format, std::uint64_t first_sample,
              std::int16_t* output, std::size_t count) noexcept {
    const auto period = std::uint64_t(format.sample_rate) * 1000u;
    struct Voice {
        std::uint64_t start, end;
        std::uint32_t freq;
        std::uint16_t gain;
    };
    std::array<Voice, kMaxEvents> voices{};
    for (std::uint32_t j = 0; j < song.count; ++j) {
        const auto& event = song.events[j];
        auto& voice = voices[j];
        if (!TickToSample(event.tick, format.sample_rate, voice.start) ||
            !TickToSample(event.tick + event.duration, format.sample_rate, voice.end))
            return false;
        voice.freq = event.frequency_millihz;
        voice.gain = event.gain;
    }
    for (std::size_t i = 0; i < count; ++i) {
        const auto sample = first_sample + i;
        std::int64_t mix = 0;
        for (std::uint32_t j = 0; j < song.count; ++j) {
            const auto& v = voices[j];
            if (sample < v.start || sample >= v.end) continue;
            const auto age = sample - v.start;
            const auto phase = ((age % period) * v.freq) % period;
            const auto ramp = phase * 65536u / period;
            const auto triangle = ramp < 32768u ?
                static_cast<std::int64_t>(2u * ramp) - 32768 :
                98303 - static_cast<std::int64_t>(2u * ramp);
            const auto edge = format.sample_rate / 200u + 1u;
            auto envelope = age + 1u;
            if (envelope > v.end - sample) envelope = v.end - sample;
            if (envelope > edge) envelope = edge;
            mix += triangle * v.gain * static_cast<std::int64_t>(envelope) /
                   (32768ll * edge);
        }
        if (mix > 32767) mix = 32767;
        if (mix < -32768) mix = -32768;
        const auto value = static_cast<std::int16_t>(mix);
        if (format.channels == 2u) {
            output[2u * i] = value;
            output[2u * i + 1u] = value;
        } else {
            output[i] = value;
        }
    }
    return true;
}

}

double PcmStream::Advance(Voice& voice, const Event& event,
                          std::uint64_t sample) const noexcept {
    const auto age = sample - voice.start;
    const auto& instrument = song_->instruments[event.instrument];
    const double phase = double(age) * double(event.frequency_millihz) /
        1000.0 / double(format_.sample_rate);
    const double raw = Waveform(
        instrument.waveform, phase - std::floor(phase), instrument.seed, sample);
    if (age % window_ == 0u) {
        voice.filter = voice.warming_filter;
        voice.warming_filter = 0.0;
    }
    voice.filter += voice.alpha * (raw - voice.filter);
    voice.warming_filter += voice.alpha * (raw - voice.warming_filter);
    return voice.filter;
}

bool PcmStream::Start(const Song& song, PcmFormat format,
                      std::uint64_t first_sample) noexcept {
    song_ = nullptr;
    trajectory_.reset();
    if (!ValidateSong(song) || !format.sample_rate || format.sample_rate > kMaxSampleRate ||
        (format.channels != 1u && format.channels != 2u)) return false;
    song_ = &song;
    format_ = format;
    cursor_ = first_sample;
    if (song.version == 4u) {
        if (format.sample_rate != trajectory::kRate || format.channels != 2u) {
            song_=nullptr;
            return false;
        }
        trajectory_.reset(new (std::nothrow) trajectory::Stream(*song.trajectory_score));
        if(!trajectory_) {
            song_=nullptr;
            return false;
        }
        return Seek(first_sample);
    }
    // A one-second warm-up attenuates even the minimum 20 Hz cutoff by
    // far more than the precision of PCM16. Window boundaries are anchored
    // to the note start, so changing callback sizes leaves samples identical.
    window_ = format.sample_rate;
    if (song.version == 1u) return true;
    std::map<std::uint32_t,const Automation*> by_bus;
    for (const auto& curve : song.automation) by_bus.emplace(curve.bus, &curve);
    curves_.resize(song.count);
    schedule_.clear();
    schedule_.reserve(song.count);
    std::priority_queue<std::uint64_t, std::vector<std::uint64_t>, std::greater<>> ends;
    std::size_t peak = 0;
    for (std::uint32_t j = 0; j < song.count; ++j) {
        const auto& event = song.events[j];
        const auto curve = by_bus.find(event.bus);
        curves_[j] = curve == by_bus.end() ? nullptr : curve->second;
        Interval interval{0, 0, j};
        if (!TickToSample(event.tick, format.sample_rate, interval.start) ||
            !TickToSample(event.tick + event.duration, format.sample_rate, interval.end)) {
            song_ = nullptr;
            return false;
        }
        // Low output rates can collapse a positive tick interval to zero frames.
        if (interval.start == interval.end) continue;
        while (!ends.empty() && ends.top() <= interval.start) ends.pop();
        ends.push(interval.end);
        peak = (std::max)(peak, ends.size());
        if (peak > song.active_voice_budget) { song_ = nullptr; return false; }
        schedule_.push_back(interval);
    }
    // Segment maxima prune finished material on a random seek; in-order walk
    // preserves canonical score order, including overlapping equal-tick notes.
    leaf_ = 1;
    while (leaf_ < schedule_.size()) {
        if (leaf_ > SIZE_MAX / 4) { song_ = nullptr; return false; }
        leaf_ *= 2;
    }
    max_end_.assign(leaf_ * 2, 0);
    for (std::size_t i = 0; i < schedule_.size(); ++i)
        max_end_[leaf_ + i] = schedule_[i].end;
    for (auto i = leaf_ - 1; i > 0; --i)
        max_end_[i] = (std::max)(max_end_[i * 2], max_end_[i * 2 + 1]);
    voices_.resize(peak);
    return Seek(first_sample);
}

bool PcmStream::Activate(const Interval& interval, std::uint64_t sample) noexcept {
    if (active_ >= voices_.size()) return false;
    auto& v = voices_[active_++];
    v = {};
    v.event = interval.event; v.start = interval.start; v.end = interval.end;
    const auto& e = song_->events[v.event];
    const auto& instrument = song_->instruments[e.instrument];
    const double angle = (double(instrument.pan_milli) / 1000.0 + 1.0) * kPi * 0.25;
    v.left_gain = std::cos(angle); v.right_gain = std::sin(angle);
    const double dt = 1.0 / double(format_.sample_rate);
    const double rc = 1.0 / (2.0 * kPi * double(instrument.cutoff_hz));
    v.alpha = dt / (rc + dt);
    if (sample > v.start) {
        const auto block = (sample - v.start) / window_;
        const auto begin = v.start + (block ? block - 1 : 0) * window_;
        for (auto t = begin; t < sample; ++t) Advance(v, e, t);
    }
    next_boundary_ = (std::min)(next_boundary_, v.end);
    return true;
}

bool PcmStream::Restore(std::size_t node, std::size_t first, std::size_t last,
                        std::uint64_t sample) noexcept {
    if (first >= next_ || max_end_[node] <= sample) return true;
    if (last - first == 1) return Activate(schedule_[first], sample);
    const auto middle = first + (last - first) / 2;
    return Restore(node * 2, first, middle, sample) &&
           Restore(node * 2 + 1, middle, last, sample);
}

bool PcmStream::Seek(std::uint64_t sample) noexcept {
    if (!song_) return false;
    if (trajectory_) {
        const auto target=(std::min)(sample,song_->duration_ticks);
        if(target<trajectory_->cursor()) trajectory_->reset();
        if(!trajectory_->render(nullptr,static_cast<std::size_t>(target-trajectory_->cursor()))) return false;
    }
    cursor_ = sample;
    if (trajectory_ || song_->version == 1u) return true;
    next_ = static_cast<std::size_t>(std::upper_bound(schedule_.begin(), schedule_.end(), sample,
        [](std::uint64_t t, const Interval& interval){ return t < interval.start; }) - schedule_.begin());
    active_ = 0;
    next_boundary_ = next_ < schedule_.size() ? schedule_[next_].start : UINT64_MAX;
    return Restore(1, 0, leaf_, sample);
}

bool PcmStream::RecoverAt(std::uint64_t sample) noexcept {
    constexpr std::uint64_t kMaxTrajectoryCatchup=trajectory::kRate/10u;
    if (trajectory_ && (sample<cursor_ || sample-cursor_>kMaxTrajectoryCatchup)) return false;
    return Seek(sample);
}

bool PcmStream::Render(std::int16_t* output, std::size_t count) noexcept {
    if (!song_ || (!output && count) ||
        count > (std::numeric_limits<std::uint64_t>::max)() - cursor_ ||
        count > (std::numeric_limits<std::size_t>::max)() / format_.channels) return false;
    if (!count) return true;
    const auto& song = *song_;
    if (trajectory_) {
        const auto remaining=song.duration_ticks-(std::min)(song.duration_ticks,cursor_);
        const auto active=static_cast<std::size_t>((std::min)(std::uint64_t(count),remaining));
        if(!trajectory_->render(output,active)) return false;
        // An endpoint callback can straddle EOF; pad the device buffer without
        // extending the authored score or exposing a silent cue in the film.
        std::fill_n(output+2u*active,2u*(count-active),std::int16_t{0});
        cursor_+=count;
        return true;
    }
    if (song.version == 1u) {
        if (!RenderV1(song, format_, cursor_, output, count)) return false;
        cursor_ += count;
        return true;
    }
    for (std::size_t i = 0; i < count; ++i) {
        const std::uint64_t sample = cursor_ + i;
        double left = 0.0;
        double right = 0.0;
        if (sample == next_boundary_) {
            next_boundary_ = UINT64_MAX;
            std::size_t live = 0;
            for (std::size_t j = 0; j < active_; ++j) {
                if (voices_[j].end <= sample) continue;
                if (live != j) voices_[live] = voices_[j];
                next_boundary_ = (std::min)(next_boundary_, voices_[live++].end);
            }
            active_ = live;
            while (next_ < schedule_.size() && schedule_[next_].start == sample)
                if (!Activate(schedule_[next_++], sample)) return false;
            if (next_ < schedule_.size())
                next_boundary_ = (std::min)(next_boundary_, schedule_[next_].start);
        }
        for (std::size_t j = 0; j < active_; ++j) {
            auto& voice = voices_[j];
            const auto& event = song.events[voice.event];
            const auto& instrument = song.instruments[event.instrument];
            const double state = Advance(voice, event, sample);
            const double envelope = EnvelopeLevel(
                instrument, sample - voice.start, voice.end - voice.start, format_.sample_rate);
            const double bus = BusGain(curves_[voice.event], sample, format_.sample_rate);
            const double amplitude = state * envelope *
                (double(event.gain) / 1000.0) *
                (double(instrument.gain_milli) / 1000.0) * bus;
            left += amplitude * voice.left_gain;
            right += amplitude * voice.right_gain;
        }
        if (format_.channels == 2u) {
            output[2u * i] = ClampPcm(left * 32767.0);
            output[2u * i + 1u] = ClampPcm(right * 32767.0);
        } else {
            output[i] = ClampPcm((left + right) * 0.5 * 32767.0);
        }
    }
    cursor_ += count;
    return true;
}

bool SampleToTick(std::uint64_t sample, std::uint32_t rate,
                  std::uint64_t& tick) noexcept {
    return Scale(sample, rate, player::kTicksPerSecond, false, tick);
}
bool TickToSample(std::uint64_t tick, std::uint32_t rate,
                  std::uint64_t& sample) noexcept {
    return Scale(tick, player::kTicksPerSecond, rate, true, sample);
}
bool ValidateSong(const Song& song) noexcept {
    if(song.version==4u) {
        const auto& s=song.trajectory_score;
        return s && s->frames && s->frames<=600u*trajectory::kRate &&
            s->frames==song.duration_ticks && !song.count && !song.instrument_count &&
            !song.automation_count && song.events.empty() && song.instruments.empty() &&
            song.automation.empty() && s->bands && s->bands<=trajectory::kBands &&
            s->tone.size()==(s->frames+trajectory::kToneHop-1u)/trajectory::kToneHop+1u &&
            s->noise.size()==(s->frames+trajectory::kNoiseHop-1u)/trajectory::kNoiseHop+1u &&
            s->peak_tones<=trajectory::kSlots && s->peak_tones+2u*s->bands<=song.active_voice_budget;
    }
    if(song.trajectory_score) return false;
    const bool scalable = song.version == 3u;
    if (!song.duration_ticks || song.duration_ticks > (scalable ? wire::kExactTimeline : kMaxSongTicks) ||
        !song.count || song.count != song.events.size() || (!scalable && song.count > kMaxEvents))
        return false;
    if (song.version == 1u) {
        std::uint64_t previous = 0;
        for (std::uint32_t i = 0; i < song.count; ++i) {
            const auto& e = song.events[i];
            if (e.tick < previous || e.tick >= song.duration_ticks ||
                !e.duration || e.duration > song.duration_ticks - e.tick ||
                !e.frequency_millihz || e.frequency_millihz > 20'000'000 ||
                !e.gain || e.gain > 32767) return false;
            previous = e.tick;
        }
        return true;
    }
    if ((!scalable && song.version != 2u) || !song.instrument_count || !song.bus_count ||
        song.instrument_count != song.instruments.size() || song.automation_count != song.automation.size() ||
        (!scalable && (song.instrument_count > kMaxInstruments || song.automation_count > kMaxAutomationBuses))) return false;
    for (std::uint32_t i = 0; i < song.instrument_count; ++i) {
        const auto& instrument = song.instruments[i];
        if (instrument.waveform > 4u || instrument.filter_type != 0u ||
            instrument.gain_milli > 1000u || instrument.pan_milli < -1000 ||
            instrument.pan_milli > 1000 || instrument.sustain_milli > 1000u ||
            (!scalable && (instrument.attack_ticks > kMaxSongTicks ||
            instrument.decay_ticks > kMaxSongTicks || instrument.release_ticks > kMaxSongTicks)) ||
            instrument.cutoff_hz < 20u || instrument.cutoff_hz > 96'000u)
            return false;
    }
    std::uint64_t previous = 0;
    for (std::uint32_t i = 0; i < song.count; ++i) {
        const auto& e = song.events[i];
        if (e.tick < previous || e.tick >= song.duration_ticks ||
            !e.duration || e.duration > song.duration_ticks - e.tick ||
            !e.frequency_millihz || e.frequency_millihz > 20'000'000 ||
            e.gain > 8000 ||
            static_cast<std::uint32_t>(e.instrument) >= song.instrument_count ||
            e.bus >= (scalable ? song.bus_count : 2u)) return false;
        previous = e.tick;
    }
    for (std::uint32_t i = 0; i < song.automation_count; ++i) {
        const auto& track = song.automation[i];
        if (track.bus >= (scalable ? song.bus_count : 2u) || track.count != track.keys.size() ||
            (!scalable && track.count > kMaxAutomationKeys) ||
            (scalable && i && song.automation[i-1].bus >= track.bus)) return false;
        std::uint64_t key_tick = 0;
        for (std::uint32_t k = 0; k < track.count; ++k) {
            if (track.keys[k].tick < key_tick ||
                track.keys[k].tick > song.duration_ticks ||
                track.keys[k].value_milli > 8000u) return false;
            key_tick = track.keys[k].tick;
        }
        for (std::uint32_t other = 0; !scalable && other < i; ++other) {
            if (song.automation[other].bus == track.bus) return false;
        }
    }
    return true;
}
bool RequiredActiveVoices(const Song& song, std::size_t& peak) noexcept {
    peak = 0;
    if (!ValidateSong(song)) return false;
    if (song.version==4u) {
        peak=song.trajectory_score->peak_tones+2u*song.trajectory_score->bands;
        return true;
    }
    // Grow only with simultaneous notes, not with the total number of events.
    // The player builds with exceptions disabled; allocation failure is an
    // ordinary admission failure and must not publish a partial peak.
    std::unique_ptr<std::uint64_t[]> ends;
    std::size_t active = 0, capacity = 0, maximum = 0;
    for (const auto& event : song.events) {
        while (active && ends[0] <= event.tick) {
            std::pop_heap(ends.get(), ends.get() + active, std::greater<>{});
            --active;
        }
        if (active == capacity) {
            // At least the current event remains; cap growth at existing
            // validated event storage, without an overflowing multiplication.
            capacity += (std::min)(song.events.size() - capacity,
                                    (std::max)(std::size_t{1}, capacity));
            std::unique_ptr<std::uint64_t[]> next(new (std::nothrow) std::uint64_t[capacity]);
            if (!next) return false;
            if (active) std::copy_n(ends.get(), active, next.get());
            ends = std::move(next);
        }
        ends[active++] = event.tick + event.duration;
        std::push_heap(ends.get(), ends.get() + active, std::greater<>{});
        maximum = (std::max)(maximum, active);
    }
    peak = maximum;
    return true;
}

bool DecodeSong(const std::uint8_t* bytes, std::size_t size, Song& song, AudioResources resources) noexcept {
    if (!bytes || size > resources.payload_bytes || size < 20 || Read32(bytes) != 0x5341574eu) return false;
    const std::uint32_t version = Read32(bytes + 4);
    Song candidate{};
    candidate.active_voice_budget=resources.max_active_voices;
    if (version==4u) {
        if(!trajectory::ReadNwasV4(bytes,size,resources.max_active_voices)) return false;
        auto score=std::shared_ptr<trajectory::Score>(new (std::nothrow) trajectory::Score());
        if(!score || !trajectory::ReadNwasV4(bytes,size,resources.max_active_voices,score.get())) return false;
        candidate.version=4u;
        candidate.duration_ticks=score->frames;
        candidate.trajectory_score=std::move(score);
        if(!ValidateSong(candidate)) return false;
        song=std::move(candidate);
        return true;
    }
    if (version == 1u) {
        candidate.version = 1;
        candidate.duration_ticks = Read64(bytes + 8);
        candidate.count = Read32(bytes + 16);
        if (candidate.count > kMaxEvents || size != 20u + 20u * candidate.count)
            return false;
        candidate.events.resize(candidate.count);
        for (std::uint32_t i = 0; i < candidate.count; ++i) {
            const auto* p = bytes + 20u + 20u * i;
            const auto gain = Read32(p + 16);
            if (gain > 32767u) return false;
            candidate.events[i] = {Read64(p), Read32(p + 8), Read32(p + 12),
                                   static_cast<std::uint16_t>(gain), 0, 0};
        }
        if (!ValidateSong(candidate)) return false;
        song = std::move(candidate);
        return true;
    }
    const bool scalable = version == 3u;
    if (scalable ? !wire::ValidV3(bytes, size) : (version != 2u || size < 28u)) return false;
    candidate.version = version;
    if (scalable) candidate.bus_count = Read32(bytes + 28);
    candidate.duration_ticks = Read64(bytes + 8);
    candidate.count = Read32(bytes + 16);
    candidate.instrument_count = Read32(bytes + 20);
    candidate.automation_count = Read32(bytes + 24);
    if (!candidate.instrument_count || (!scalable && (candidate.count > kMaxEvents ||
        candidate.instrument_count > kMaxInstruments || candidate.automation_count > kMaxAutomationBuses)))
        return false;
    candidate.events.resize(candidate.count);
    candidate.instruments.resize(candidate.instrument_count);
    candidate.automation.resize(candidate.automation_count);
    std::size_t offset = scalable ? 32u : 28u;
    for (std::uint32_t i = 0; i < candidate.instrument_count; ++i) {
        if (offset + 40u > size) return false;
        const auto* p = bytes + offset;
        auto& instrument = candidate.instruments[i];
        instrument.waveform = Read32(p);
        instrument.seed = Read32(p + 4);
        instrument.gain_milli = Read32(p + 8);
        instrument.pan_milli = static_cast<std::int32_t>(Read32(p + 12));
        instrument.attack_ticks = Read32(p + 16);
        instrument.decay_ticks = Read32(p + 20);
        instrument.sustain_milli = Read32(p + 24);
        instrument.release_ticks = Read32(p + 28);
        instrument.cutoff_hz = Read32(p + 32);
        instrument.filter_type = Read32(p + 36);
        offset += 40u;
    }
    for (std::uint32_t i = 0; i < candidate.count; ++i) {
        const std::size_t length = scalable ? 28u : 24u;
        if (length > size-offset) return false;
        const auto* p = bytes + offset;
        if ((!scalable && p[23] != 0) || Read32(p + 16) > 8000u) return false;
        candidate.events[i] = {Read64(p), Read32(p + 8), Read32(p + 12),
                               static_cast<std::uint16_t>(Read32(p + 16)),
                               scalable ? Read32(p+20) : Read16(p+20), scalable ? Read32(p+24) : p[22]};
        offset += length;
    }
    for (std::uint32_t i = 0; i < candidate.automation_count; ++i) {
        if (offset + 8u > size) return false;
        auto& track = candidate.automation[i];
        track.bus = scalable ? Read32(bytes+offset) : bytes[offset];
        track.count = Read32(bytes + offset + 4);
        if (!scalable && (bytes[offset + 1u] != 0 || bytes[offset + 2u] != 0 ||
            bytes[offset + 3u] != 0 || track.count > kMaxAutomationKeys))
            return false;
        offset += 8u;
        const std::size_t stride = scalable ? 12u : 16u;
        if (track.count > (size-offset)/stride) return false;
        track.keys.resize(track.count);
        for (std::uint32_t k = 0; k < track.count; ++k) {
            const auto* p = bytes + offset + stride * k;
            if (!scalable && Read32(p + 12) != 0u) return false;
            track.keys[k] = {Read64(p), Read32(p + 8)};
        }
        offset += stride * track.count;
    }
    if (offset != size) return false;
    if (!ValidateSong(candidate)) return false;
    song = std::move(candidate);
    return true;
}
bool RenderPcm(const Song& song, PcmFormat format, std::uint64_t first_sample,
               std::int16_t* output, std::size_t count) noexcept {
    PcmStream stream;
    return stream.Start(song, format, first_sample) && stream.Render(output, count);
}
}
