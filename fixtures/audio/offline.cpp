#include "audio/procedural_audio.h"
#include "audio/trajectory_bank.h"
#include <optional>
#include <array>
#include <cstdio>
#include <fstream>
#include <cstdint>
#include <cstring>

namespace {
void Put32(std::ostream& stream, std::uint32_t n) {
    const char bytes[4] = {static_cast<char>(n), static_cast<char>(n >> 8),
        static_cast<char>(n >> 16), static_cast<char>(n >> 24)};
    stream.write(bytes, 4);
}
void Put16(std::ostream& stream, std::uint16_t n) {
    const char bytes[2] = {static_cast<char>(n), static_cast<char>(n >> 8)};
    stream.write(bytes, 2);
}
}
int main(int argc, char** argv) {
    using namespace nw::audio;
    const bool experimental=argc==5 && std::strcmp(argv[1],"--trajectory")==0;
    if (experimental) ++argv;
    if (!experimental && argc != 4) {
        std::fprintf(stderr, "Usage: nw_audio_offline [--trajectory] score output.wav frame-plan.csv\n");
        return 10;
    }
    std::ifstream input(argv[1], std::ios::binary | std::ios::ate);
    if (!input) return 70;
    const auto length = input.tellg();
    if (length <= 0 || static_cast<std::uint64_t>(length) > (experimental ? 32u*1024u*1024u : AudioResources{}.payload_bytes))
        return 70;
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(length));
    input.seekg(0);
    if (!input.read(reinterpret_cast<char*>(bytes.data()), length)) return 70;
    Song song{};
    trajectory::Score bank{};
    std::optional<trajectory::Stream> experiment;
    if (experimental) {
        if (!trajectory::Decode(bytes,bank)) return 70;
        experiment.emplace(bank);
    } else if (!DecodeSong(bytes.data(), bytes.size(), song)) return 70;
    const PcmFormat format = experimental ? PcmFormat{48000,2} : SongPcmFormat(song);
    const auto duration = experimental ? bank.frames : song.duration_ticks;
    const auto rate = format.sample_rate;
    const auto frame_bytes = format.channels * 2u;
    PcmStream stream;
    if (!experimental && !stream.Start(song, format, 0)) return 70;
    constexpr std::uint32_t frame_ticks = 800; // exact 60 fps
    std::uint64_t samples = 0;
    if (!TickToSample(duration, rate, samples) || samples > (UINT32_MAX - 36u) / frame_bytes)
        return 70;
    const auto pcm_bytes = static_cast<std::uint32_t>(samples * frame_bytes);
    std::ofstream wav(argv[2], std::ios::binary | std::ios::trunc);
    std::ofstream plan(argv[3], std::ios::binary | std::ios::trunc);
    if (!wav || !plan) return 10;
    wav.write("RIFF", 4); Put32(wav, 36u + pcm_bytes); wav.write("WAVEfmt ", 8);
    Put32(wav, 16); Put16(wav, 1); Put16(wav, static_cast<std::uint16_t>(format.channels)); Put32(wav, rate);
    Put32(wav, rate * frame_bytes); Put16(wav, static_cast<std::uint16_t>(frame_bytes)); Put16(wav, 16);
    wav.write("data", 4); Put32(wav, pcm_bytes);
    std::array<std::int16_t, 4096> pcm{};
    for (std::uint64_t cursor = 0; cursor < samples;) {
        const auto capacity = pcm.size() / format.channels;
        const auto count = static_cast<std::size_t>(samples - cursor < capacity ?
            samples - cursor : capacity);
        if (!(experimental ? experiment->render(pcm.data(), count) : stream.Render(pcm.data(), count))) return 70;
        for (std::size_t i = 0; i < count * format.channels; ++i)
            Put16(wav, static_cast<std::uint16_t>(pcm[i]));
        if (!wav) return 10;
        cursor += count;
    }
    plan << "frame,tick,sample\n";
    for (std::uint64_t tick = 0, frame = 0; tick < duration;
         tick += frame_ticks, ++frame) {
        std::uint64_t sample = 0;
        if (!TickToSample(tick, rate, sample)) return 70;
        plan << frame << ',' << tick << ',' << sample << '\n';
    }
    if (experimental) std::printf("NWAB_FRAMES=%llu PEAK_TONES=%zu MEAN_TONES=%.3f STEREO_NOISE_BANDS=%zu CLIPPED_SAMPLES=%llu\n",
        static_cast<unsigned long long>(samples),experiment->peak_tones,
        double(experiment->tone_samples)/double(samples),bank.bands,
        static_cast<unsigned long long>(experiment->clipped));
    if (!experimental && song.version==4u)
        std::printf("NWAS_V4_CLIPPED_SAMPLES=%llu\n",static_cast<unsigned long long>(stream.trajectory_clips()));
    wav.close();
    plan.close();
    return wav && plan ? 0 : 10;
}
