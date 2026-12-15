// Independent source-word oracle. Builds without Nodewerk or Windows headers.
#include "capture_contract.h"
#include <algorithm>
#include <array>
#include <bit>
#include <cfenv>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {
constexpr int kWidth = 1024, kHeight = 512, kOutWidth = 1920, kOutHeight = 1080;
constexpr int kActiveY = 60, kActiveHeight = 960;
using Bytes = std::vector<std::uint8_t>;
using U64 = std::uint64_t;
struct Axis { int extent; std::uint32_t first, last, offset; };
struct Stage { unsigned bits, weight; std::array<Axis, 4> axis; };
constexpr Stage kStages[]{
    {34, 64, {{{512, 0xba0e6666, 0x3f7fdc66, 0xbe8e6666}, {1024, 0xba0e6666, 0x3f7fdc66, 0xbf0e6666},
               {1024, 0x3a0e6666, 0x3f8011cd, 0x3f0e6666}, {512, 0x3a0e6666, 0x3f8011cd, 0x3e8e6666}}}},
    {33, 64, {{{512, 0xba8e6666, 0x3f7fb8cd, 0xbf0e6666}, {1024, 0xba8e6666, 0x3f7fb8cd, 0xbf8e6666},
               {1024, 0x3a8e6666, 0x3f80239a, 0x3f8e6666}, {512, 0x3a8e6666, 0x3f80239a, 0x3f0e6666}}}},
    {32, 64, {{{512, 0xbb0e6666, 0x3f7f719a, 0xbf8e6666}, {1024, 0xbb0e6666, 0x3f7f719a, 0xc00e6666},
               {1024, 0x3b0e6666, 0x3f804733, 0x400e6666}, {512, 0x3b0e6666, 0x3f804733, 0x3f8e6666}}}},
    {31, 255, {{{512, 0xbb8e6666, 0x3f7ee333, 0xc00e6666}, {1024, 0xbb8e6666, 0x3f7ee333, 0xc08e6666},
                {1024, 0x3b8e6666, 0x3f808e66, 0x408e6666}, {512, 0x3b8e6666, 0x3f808e66, 0x400e6666}}}},
};

void require(bool accepted, const char* message) {
    if (!accepted) throw std::runtime_error(message);
}

int clamp_tap(int x, int size) { return std::clamp(x, 0, size - 1); }
struct Tap { int lo, hi; U64 w; };

std::int64_t scaled_endpoint(std::uint32_t word, unsigned bits) {
    const auto exponent = (word >> 23) & 255u;
    const auto shift = static_cast<int>(bits) - (150 - static_cast<int>(exponent));
    require(exponent > 0 && exponent < 255 && shift >= 0 && shift < 20, "selected endpoint scale");
    const auto value = static_cast<std::int64_t>((word & 0x7fffffu) | 0x800000u) << shift;
    return word & 0x80000000u ? -value : value;
}

std::vector<Tap> axis_table(Axis axis, unsigned bits, bool quarter = false) {
    const unsigned endpoint_bits = 150u - std::min((axis.first >> 23) & 255u, (axis.last >> 23) & 255u);
    const auto d = std::int64_t{1} << (endpoint_bits + 1);
    const auto bank_unit = std::int64_t{1} << bits;
    require(d % bank_unit == 0, "source endpoint denominator");
    const auto a = scaled_endpoint(axis.first, endpoint_bits);
    const auto b = scaled_endpoint(axis.last, endpoint_bits);
    std::vector<Tap> rows;
    for (int site = 0; site < axis.extent; ++site) {
        const auto position = quarter
            ? 4 * site + std::llround(4 * std::bit_cast<float>(axis.offset))
            : 2 * axis.extent * a + (2 * site + 1) * (b - a) - d / 2;
        const auto unit = quarter ? 4 : d;
        const auto floor = (position - (position < 0 ? unit - 1 : 0)) / unit;
        const auto remainder = position - floor * unit;
        const auto divisor = quarter ? 1 : d / bank_unit;
        require(remainder % divisor == 0, "reduced source axis denominator");
        rows.push_back({clamp_tap(static_cast<int>(floor), axis.extent),
                        clamp_tap(static_cast<int>(floor + 1), axis.extent),
                        static_cast<U64>(remainder / divisor)});
    }
    return rows;
}

unsigned q8(U64 n, U64 d) { return static_cast<unsigned>(std::min<U64>(255, (2*n + d) / (2*d))); }
unsigned color(unsigned a) { return q8(a * 96u * (4u * 64u), 65025u); }

unsigned filter(const std::array<U64, 4>& c, unsigned w, U64 d, bool collapsed) {
    if (collapsed) return q8((c[0]+c[1]+c[2]+c[3]) * w, d * 255);
    return std::min(255u, q8((c[0]+c[1]) * w, d * 255) + q8((c[2]+c[3]) * w, d * 255));
}

unsigned smooth(unsigned a, U64 b, U64 d = 1, unsigned gain = 256) {
    return q8(gain * (255 * a * d + (255 - a) * b), 65025 * d);
}

std::size_t pixel(int x, int y, int width = kWidth) { return static_cast<std::size_t>(4) * (y*width + x); }

U64 along(const Bytes& src, int fixed, int c, const Tap& tap, U64 d, bool horizontal) {
    const auto lo = horizontal ? pixel(tap.lo, fixed) : pixel(fixed, tap.lo);
    const auto hi = horizontal ? pixel(tap.hi, fixed) : pixel(fixed, tap.hi);
    return src[lo+c]*(d-tap.w) + src[hi+c]*tap.w;
}

Bytes blur_stage(const Bytes& src, const Stage& stage, bool quarter, bool collapsed) {
    const auto d = U64{1} << (quarter ? 2 : stage.bits);
    const auto top = axis_table(stage.axis[0], stage.bits, quarter);
    const auto left = axis_table(stage.axis[1], stage.bits, quarter);
    const auto right = axis_table(stage.axis[2], stage.bits, quarter);
    const auto bottom = axis_table(stage.axis[3], stage.bits, quarter);
    Bytes dst(src.size());
    for (int y = 0; y < kHeight; ++y)
        for (int x = 0; x < kWidth; ++x)
            for (int c = 0; c < 4; ++c) {
                const std::array<U64, 4> samples{along(src, x, c, top[y], d, false),
                    along(src, y, c, left[x], d, true), along(src, y, c, right[x], d, true),
                    along(src, x, c, bottom[y], d, false)};
                dst[pixel(x,y)+c] = static_cast<std::uint8_t>(filter(samples, stage.weight, d, collapsed));
            }
    return dst;
}

Bytes blur(const Bytes& scene, bool quarter = false, bool collapsed = false) {
    Bytes codes(scene.size());
    for (std::size_t i = 0; i < scene.size(); ++i)
        codes[i] = static_cast<std::uint8_t>(i % 4 == 3 ? 255u : color(scene[i]));
    for (const auto& stage : kStages) codes = blur_stage(codes, stage, quarter, collapsed);
    return codes;
}

enum class Merge { Smooth, Add, OmitGain };

Bytes merge(const Bytes& a, const Bytes& b, Merge form = Merge::Smooth) {
    Bytes dst(a.size(), 255u);
    for (std::size_t i = 0; i < a.size(); ++i) {
        if (i % 4 == 3) continue;
        dst[i] = static_cast<std::uint8_t>(form == Merge::Add ? q8(256u * (a[i]+b[i]), 255u)
                                          : smooth(a[i], b[i], 1, form == Merge::OmitGain ? 255u : 256u));
    }
    return dst;
}

// Force the frozen independent binary32 rounding points, including around
// the marked-fast DXIL multiply/add. No FMA or native package emitter here.
float rn(float value) { volatile float rounded = value; return rounded; }
struct FloatTap { int lo, hi; float fraction; };

FloatTap output_axis(int local, int extent, int source) {
    const auto cell = rn(static_cast<float>(local) + 0.5f);
    const auto normalized = rn(cell / static_cast<float>(extent));
    const auto scaled = rn(normalized * static_cast<float>(source));
    const auto position = rn(scaled - 0.5f);
    const auto lo = static_cast<int>(std::floor(position));
    return {clamp_tap(lo, source), clamp_tap(lo+1, source), rn(position - static_cast<float>(lo))};
}

float lerp(float a, float b, float weight) {
    const auto delta = rn(b-a);
    const auto offset = rn(weight*delta);
    return rn(a+offset);
}

float sample(const Bytes& bytes, const FloatTap& x, const FloatTap& y, int c) {
    auto load = [&](int px, int py) { return rn(bytes[pixel(px,py)+c] / 255.0f); };
    const auto top = lerp(load(x.lo,y.lo), load(x.hi,y.lo), x.fraction);
    const auto bottom = lerp(load(x.lo,y.hi), load(x.hi,y.hi), x.fraction);
    return lerp(top,bottom,y.fraction);
}

unsigned present_code(float value) {
    return static_cast<unsigned>(std::floor(rn(rn(std::clamp(value,0.0f,1.0f)*255.0f)+0.5f)));
}

std::size_t changed(const Bytes& a, const Bytes& b) {
    std::size_t count = 0;
    for (std::size_t i = 0; i < a.size(); ++i) count += a[i] != b[i];
    return count;
}

void exact_scene(const Bytes& a, const Bytes& b, const char* label) {
    const auto mismatch = std::mismatch(a.begin(), a.end(), b.begin());
    if (mismatch.first == a.end()) return;
    const auto pos = static_cast<std::size_t>(mismatch.first - a.begin());
    std::fprintf(stderr, "THETA_ORACLE_FIRST %s x=%zu y=%zu c=%zu expected=%u actual=%u\n",
                 label, (pos/4)%kWidth, (pos/4)/kWidth, pos%4, *mismatch.first, *mismatch.second);
    throw std::runtime_error(label);
}

std::uint32_t word(const Bytes& bytes, std::size_t p) {
    std::uint32_t value = 0;
    for (unsigned i = 0; i < 4; ++i) value |= static_cast<std::uint32_t>(bytes[p+i]) << (8*i);
    return value;
}

struct Counts { std::size_t word_variation = 0, post_after_aperture = 0, changed_source = 0; };

Counts check_presented(const Bytes& raw, const Bytes& source, const char* label,
                       const Bytes* scene = nullptr, const Bytes* filtered = nullptr) {
    Counts counts;
    std::array<FloatTap, kOutWidth> horizontal{};
    for (int x = 0; x < kOutWidth; ++x) horizontal[x] = output_axis(x,kOutWidth,kWidth);
    for (int y = 0; y < kOutHeight; ++y) {
        const bool active = y >= kActiveY && y < kActiveY+kActiveHeight;
        const auto vertical = output_axis(y-kActiveY,kActiveHeight,kHeight);
        for (int x = 0; x < kOutWidth; ++x) {
            for (int c = 0; c < 4; ++c) {
                const auto actual = word(raw,(pixel(x,y,kOutWidth)+c)*4);
                const auto code = c == 3 ? 255u : active ? present_code(sample(source,horizontal[x],vertical,c)) : 0u;
                const auto canonical = std::bit_cast<std::uint32_t>(
                    rn(static_cast<float>(code)*std::bit_cast<float>(0x3b808081u)));
                const auto divided = std::bit_cast<std::uint32_t>(rn(static_cast<float>(code)/255.0f));
                if (actual != canonical && (!active || c == 3 || actual != divided)) {
                    std::fprintf(stderr, "THETA_ORACLE_FIRST %s x=%d y=%d c=%d expected_code=%u expected=%08x actual=%08x\n",
                                 label, x, y, c, code, canonical, actual);
                    throw std::runtime_error(label);
                }
                counts.word_variation += actual != canonical;
                if (active && c != 3 && scene && filtered) {
                    const auto a = sample(*scene,horizontal[x],vertical,c);
                    const auto b = sample(*filtered,horizontal[x],vertical,c);
                    const auto post = rn(rn(rn(a+b) - rn(a*b)) * rn(256.0f/255.0f));
                    counts.post_after_aperture += code != present_code(post);
                    counts.changed_source += code != present_code(a);
                }
            }
        }
    }
    return counts;
}

void repair_neutral() {
    using namespace nw::player::theta_stagec_proof;
    using namespace std::chrono_literals;
    struct Parked { std::uint32_t hresult; };
    unsigned queries = 0, signals = 0, maps = 0, releases = 0;
    constexpr std::uint32_t removed = 0x887a0005u;
    auto first_removal = [&] { ++queries; return removed; };
    auto submitted_frame = [&] {
        const auto first = first_removal();
        QuarantineIfRemoved(first == removed, [=] { throw Parked{first}; });
        ++queries;
        ++signals;
        ++maps;
        ++releases;
    };
    bool parked = false;
    try {
        submitted_frame();
    } catch (const Parked& fault) {
        parked = true;
        require(fault.hresult == removed, "first device removal HRESULT");
    }
    require(parked && queries == 1 && signals == 0 && maps == 0 && releases == 0,
            "observed removal resumed native work");
    QuarantineIfRemoved(false, [] { throw std::runtime_error("healthy frame quarantined"); });

    const Clock::time_point start{};
    const auto deadline = start + 6500ms;
    require(FenceMilliseconds(5000, deadline, start) == 5000, "normal fence limit");
    require(FenceMilliseconds(5000, deadline, start + 4400ms) == 2100, "late fence setup cap");
    require(FenceMilliseconds(5000, deadline, deadline - 500us) == 0, "submillisecond fence budget");
    require(FenceMilliseconds(5000, deadline, deadline + 1ms) == 0, "expired fence budget");
    std::puts("THETA_REPAIR_NEUTRAL PASS first HRESULT retained; zero post-removal operations; fence caps 5000/2100/0/0");
}

void neutral() {
    repair_neutral();
    using namespace nw::player::theta_stagec_proof;
    using enum FenceDisposition;
    require(std::fegetround() == FE_TONEAREST, "binary32 rounding mode");
    unsigned accesses = 0;
    auto access = [&]{ ++accesses; };
    require(OnRetired(15,14,false,access) == Incomplete && accesses == 0, "wake without exact completion");
    require(OnRetired(15,UINT64_MAX,false,access) == Removed && accesses == 0, "removed sentinel");
    require(OnRetired(15,15,true,access) == Removed && accesses == 0, "observed device removal");
    require(OnRetired(0,15,false,access) == Incomplete && accesses == 0, "failed signal has no retirement");
    require(OnRetired(15,15,false,access) == Retired && accesses == 1, "exact completion");
    CleanupGate gate;
    require(!gate.consume(), "init failure cleanup gate");
    gate.final_marker(Incomplete, true);
    gate.authorize(true,true,true);
    require(!gate.consume(), "failed marker cleanup gate");
    gate.final_marker(Retired, true);
    gate.authorize(false,true,true);
    require(!gate.consume(), "late drain failure cleanup gate");
    gate.authorize(true,false,true);
    require(!gate.consume(), "late validation failure cleanup gate");
    gate.authorize(true,true,false);
    require(!gate.consume(), "unresolved copy cleanup gate");
    gate.authorize(true,true,true);
    require(gate.consume() && !gate.consume(), "one-shot cleanup gate");
    gate.authorize(true,true,true);
    require(!gate.consume(), "cleanup permit cannot rearm");
    require(Fits(256,64,32,1,96) && !Fits(256,64,32,1,97) &&
            !Fits(256,0,0,UINT64_MAX,0), "capture allocation budget");
    require(filter({0,1,0,1},64,1,false) == 0 && filter({0,1,0,1},64,1,true) == 1, "pair store witness");
    auto v = color(64);
    require(v == 24, "Color tint and gain witness");
    for (const auto& stage : kStages) v = filter({v,v,v,v},stage.weight,1,false);
    require(v == 96 && smooth(64,v) == 136 && q8(256*(64+v),255) == 161, "Merge smooth witness");
    require(smooth(150,0) == 151 && smooth(150,0,1,255) == 150, "Merge gain witness");
    require(smooth(0,12749,100) == 128 && smooth(0,127) == 127, "partial B store witness");
    require(present_code(lerp(0,1,0.5f)) == 128 &&
            present_code(rn(rn(1.0f-0.25f)*rn(256.0f/255.0f))) == 192, "post order witness");
    Bytes step(kWidth*kHeight*4);
    for (int y=0;y<kHeight;++y)
        for (int x=kWidth/2;x<kWidth;++x) step[pixel(x,y)] = 255;
    const auto exact = blur_stage(step,kStages[0],false,false);
    const auto quarter = blur_stage(step,kStages[0],true,false);
    const auto site = pixel(kWidth/2-1,kHeight/2);
    require(exact[site] == 36 && quarter[site] == 32, "source radius step witness");
    std::puts("THETA_NEUTRAL PASS exact completion and quarantine gates; seven source arithmetic controls");
}

Bytes read(const std::filesystem::path& path, std::size_t size) {
    std::ifstream file(path,std::ios::binary|std::ios::ate);
    require(file.good() && file.tellg() == static_cast<std::streamoff>(size), "raw input length");
    Bytes data(size);
    file.seekg(0);
    file.read(reinterpret_cast<char*>(data.data()), static_cast<std::streamsize>(size));
    require(file.good(), "raw input read");
    return data;
}

void receive(const std::filesystem::path& root) {
    constexpr std::size_t rs = kWidth*kHeight*4, os = kOutWidth*kOutHeight*16;
    const auto v14 = read(root/"v14/scene.rgba8",rs);
    const auto v15 = read(root/"v15/scene.rgba8",rs);
    exact_scene(v14,v15,"ordinary_scene");
    const auto filtered = blur(v15);
    const auto merged = merge(v15,filtered);
    exact_scene(merged,read(root/"v15/merged.rgba8",rs),"ordinary_merge");
    const auto baseline = check_presented(read(root/"v14/output.rgba32f",os),v14,"ordinary_v14");
    const auto post = check_presented(read(root/"v15/output.rgba32f",os),merged,"ordinary_v15",&v15,&filtered);
    std::printf("THETA_ORACLE PASS scene_bytes=%zu merge_bytes=%zu v14_bits=%zu v15_bits=%zu changed_rgb=%zu "
                "quarter=%zu collapsed=%zu add=%zu omitted_gain=%zu post_after_aperture=%zu\n",
                rs, rs, baseline.word_variation, post.word_variation, post.changed_source,
                changed(merged,merge(v15,blur(v15,true))), changed(merged,merge(v15,blur(v15,false,true))),
                changed(merged,merge(v15,filtered,Merge::Add)), changed(merged,merge(v15,filtered,Merge::OmitGain)),
                post.post_after_aperture);
}

void axis_bank(const std::filesystem::path& path) {
    std::ofstream out(path,std::ios::binary);
    auto append = [&](std::uint32_t value) {
        for (unsigned i=0;i<4;++i) out.put(static_cast<char>(value >> (8*i)));
    };
    for (const auto& stage : kStages)
        for (const auto axis : stage.axis)
            for (const auto tap : axis_table(axis,stage.bits)) {
                append(tap.lo); append(tap.hi); append(static_cast<std::uint32_t>(tap.w));
                append(static_cast<std::uint32_t>(tap.w >> 32));
            }
    out.close();
    require(out.good(), "axis bank write");
}
} // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string_view(argv[1]) == "--neutral") neutral();
        else if (argc == 2 && std::string_view(argv[1]) == "--repair-neutral") repair_neutral();
        else if (argc == 3 && std::string_view(argv[1]) == "--axis-bank") axis_bank(argv[2]);
        else if (argc == 3 && std::string_view(argv[1]) == "--receive") receive(argv[2]);
        else throw std::runtime_error("expected --neutral, --repair-neutral, --axis-bank PATH or --receive ROOT");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr,"THETA_ORACLE_FAILURE %s\n", e.what());
        return 1;
    }
}
