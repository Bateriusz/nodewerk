#include "audio/wasapi_output.h"
#include "platform/win32_window.h"
#include "player/package_loader.h"
#include "player/package_player.h"

#ifdef NW_GENERIC_FILM
#include "film_assets.h"
#else
#include "cube_assets.h"
#endif
#include "whole_playback.h"
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
#include "nw23_dxr_assets.h"
#include <memory>
#endif
#ifdef NW21_DIAGNOSTIC_VARIANTS
#include "nw21_probe_variants.h"
#include "post_split_words.h"
#include "post_tap_runtime.h"
#endif

#include <algorithm>
#include <array>
#include <bit>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <iterator>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

using Player = nw::player::PackagePlayer;
using Status = nw::player::ExitCode;
using Operand = nw::package::OperandType;

namespace {
constexpr int kAudioStartFailed = 80;
constexpr int kAudioFailed = 81;
constexpr std::uint32_t kAtlasTag = 0x31414643; // CFA1, little endian
constexpr std::uint32_t kFilmOutput = 2;
constexpr std::uint32_t kAtlasRootParameter = 2;
#if defined(NW21_RENDER_WIDTH) && defined(NW21_RENDER_HEIGHT)
constexpr std::uint32_t kWidth = NW21_RENDER_WIDTH, kHeight = NW21_RENDER_HEIGHT;
#elif !defined(NW21_RENDER_WIDTH) && !defined(NW21_RENDER_HEIGHT)
constexpr std::uint32_t kWidth = 1920, kHeight = 1080; // original Full HD export
#else
#error Incomplete generated native dimensions
#endif
constexpr cube::Extent kProfile{kWidth,kHeight};
static_assert(cube::SupportedNativeProfile(kProfile));

constexpr std::size_t kSceneCount = std::size(cues);
constexpr bool kHasCoda = presentationEnd > scoreEnd;
constexpr std::size_t kSegmentCount = kSceneCount + (kHasCoda ? 1u : 0u);
#ifdef NW20_END_CAPTION_ROW
constexpr std::size_t kEndCaptionRow = NW20_END_CAPTION_ROW;
static_assert(!kHasCoda && kEndCaptionRow != 0 && kEndCaptionRow + 1u == titleCount);
#else
constexpr std::size_t kEndCaptionRow = 0; // No linked closing overlay in this graph.
#endif
constexpr auto kSchedule = std::span<const Cue>(cues);
constexpr const char* kCodaName = "coda";
#ifdef NW_GENERIC_FILM
constexpr auto& kWindowTitle = filmWindowTitle;
constexpr bool kGraphCoda = true;
#else
constexpr wchar_t kWindowTitle[] = L"fr-062: the cube - Nodewerk";
constexpr bool kGraphCoda = false;
#endif

struct EmbeddedResourceInventory {
    unsigned count = 0;
    bool expected = true;
};

BOOL CALLBACK visitRCDATA(HMODULE, LPCWSTR, LPWSTR name, LONG_PTR context) {
    auto& inventory = *reinterpret_cast<EmbeddedResourceInventory*>(context);
    ++inventory.count;
    inventory.expected = inventory.expected && IS_INTRESOURCE(name) &&
        reinterpret_cast<ULONG_PTR>(name) == cube::kWholeFilmResource;
    return TRUE;
}

std::span<const std::uint8_t> embeddedFilm() {
    EmbeddedResourceInventory inventory;
    const auto module = GetModuleHandleW(nullptr);
    const auto type = MAKEINTRESOURCEW(10); // RT_RCDATA
    if (!module || !EnumResourceNamesW(module, type, &visitRCDATA,
                            reinterpret_cast<LONG_PTR>(&inventory)) ||
        !inventory.expected || inventory.count != 1) return {};
    const auto item = FindResourceW(module, MAKEINTRESOURCEW(cube::kWholeFilmResource), type);
    if (!item) return {};
    const auto handle = LoadResource(module, item);
    const auto* bytes = handle ? static_cast<const std::uint8_t*>(LockResource(handle)) : nullptr;
    return bytes ? std::span(bytes, SizeofResource(module, item)) :
                   std::span<const std::uint8_t>{};
}

bool verifyFrameProgram(const nw::package::Package& package) {
    // The full decoder checks instruction syntax and resource/shader references.
    // Bind its actual marker clocks and atlas use to this executable's metadata.
    if (!cube::ValidTimeline(kSchedule, scoreEnd, presentationEnd, kGraphCoda)) return false;
    std::size_t count = 0;
    bool global = false, bound = false, presented = false;
    std::uint32_t sharedOverlay = 0, overlay = 0;
    for (const auto& instruction : package.frame) {
        const auto& args = instruction.operands;
        if (instruction.opcode == "frame.select_cue") {
            if ((count != 0 && !presented) || count >= kSegmentCount || args.size() != 3 ||
                args[0].type != Operand::U32 || args[1].type != Operand::U32 ||
                args[2].type != Operand::U32) return false;
            const std::uint32_t begin = count == kSceneCount ? scoreEnd : cues[count].begin;
            const std::uint32_t end = count == kSceneCount ? presentationEnd : cues[count].end;
            const std::uint32_t local = count == kSceneCount ? 0u : cues[count].local_begin;
            if (args[0].u32 != begin || args[1].u32 != end || args[2].u32 != local) return false;
            ++count;
            global = bound = presented = false;
            overlay = 0;
        } else if (count == 0 || presented) {
            return false;
        } else if (instruction.opcode == "frame.global_clock") {
            if (global || !args.empty()) return false;
            global = true;
        } else if (global && instruction.opcode == "frame.set_descriptor_table") {
            if (args.size() == 3 && args[0].type == Operand::U32 &&
                args[0].u32 == kAtlasRootParameter) {
                bound = args[2].type == Operand::ResourceRef &&
                        args[2].u32 == titleAtlasResource;
            }
        } else if (global && instruction.opcode == "frame.dispatch") {
            if (!bound || overlay || args.size() != 4 ||
                args[3].type != Operand::ShaderRef || args[3].u32 == 0) return false;
            overlay = args[3].u32;
            if (sharedOverlay != 0 && sharedOverlay != overlay) return false;
            sharedOverlay = overlay;
        } else if (instruction.opcode == "frame.present") {
            if (!global || !overlay || args.size() != 1 ||
                args[0].type != Operand::ResourceRef || args[0].u32 != kFilmOutput)
                return false;
            presented = true;
        }
    }
    return count == kSegmentCount && presented &&
        std::any_of(package.shaders.begin(), package.shaders.end(),
            [sharedOverlay](const auto& shader) {
                return shader.shader_id == sharedOverlay &&
                       shader.entry_point == "FilmCompose" && shader.target == "cs_6_0";
            });
}

std::uint32_t word(const std::vector<std::uint8_t>& bytes, std::size_t index) {
    const auto i = index * 4u;
    return std::uint32_t(bytes[i]) | (std::uint32_t(bytes[i + 1]) << 8u) |
           (std::uint32_t(bytes[i + 2]) << 16u) | (std::uint32_t(bytes[i + 3]) << 24u);
}

struct GlyphRow {
    cube::GlyphArea area;
    std::vector<std::uint8_t> mask;
};
using OutroGlyphs = std::array<GlyphRow,2>;

bool verifyAtlasHeader(const nw::package::Package& package,
                       std::optional<cube::CaptionExposure>* closing = nullptr,
                       OutroGlyphs* glyphs = nullptr) {
    if (closing) closing->reset();
    if (glyphs) *glyphs = {};
    const auto descriptor = std::find_if(package.resources.begin(), package.resources.end(),
        [](const auto& x) { return x.resource_id == titleAtlasResource; });
    const auto source = std::find_if(package.parameters.begin(), package.parameters.end(),
        [](const auto& x) { return x.name == "nw.buffer.init." + std::to_string(titleAtlasResource); });
    const bool headerMatches = descriptor != package.resources.end() && descriptor->kind == "buffer" &&
           descriptor->usage == "srv" && descriptor->binding_slot == 0u &&
           descriptor->format == "DXGI_FORMAT_R32_UINT" && descriptor->binding_space == 0u &&
           source != package.parameters.end() && source->phase == "initialization" &&
           source->value.size() >= 7u * 4u && source->value.size() == descriptor->size_bytes &&
           word(source->value, 0) == kAtlasTag && word(source->value, 1) == titleCount &&
           word(source->value, 2) == scoreEnd && word(source->value, 3) == presentationEnd &&
           word(source->value, 4) == titleCount && word(source->value, 5) == kWidth &&
           word(source->value, 6) == kHeight;
    if (!headerMatches) return false;
    if constexpr (kEndCaptionRow != 0) {
        // The native decoder has already checked CFA1 row ranges, dimensions,
        // fades, offsets and payload bounds. Link the final authored mirror to
        // the actual exposure of the preceding (left-hand) source caption.
        const auto& atlas = source->value;
        const std::size_t right = 7u + 10u * kEndCaptionRow, left = right - 10u;
        if (atlas.size() / 4u < right + 10u) return false;
        for (auto field : {0u, 1u, 7u, 8u})
            if (word(atlas, right + field) != word(atlas, left + field)) return false;
        std::size_t ordinal = 0;
        for (auto row : {left, right}) {
            const auto start = std::uint64_t(word(atlas, row + 6u)) * 4u;
            const auto pixels = std::uint64_t(word(atlas, row + 4u)) * word(atlas, row + 5u);
            if (start > atlas.size() || pixels > atlas.size() - start) return false;
            const auto mask = std::span(atlas).subspan(static_cast<std::size_t>(start),
                                                       static_cast<std::size_t>(pixels));
            if (std::none_of(mask.begin(), mask.end(), [](auto value) { return value != 0; }))
                return false;
            if (glyphs) {
                auto& g = (*glyphs)[ordinal++];
                g.area = {word(atlas,row+2u),word(atlas,row+3u),
                          word(atlas,row+4u),word(atlas,row+5u)};
                g.mask.assign(mask.begin(),mask.end());
            }
        }
        if (glyphs) {
            const auto a = (*glyphs)[0].area, b = (*glyphs)[1].area;
            // Each side must be a distinct stencil, not two aliases for the
            // same group of pixels that would let one caption count twice.
            if (std::uint64_t(a.x) + a.width > b.x || a.y != b.y || a.height != b.height)
                return false;
        }
        const cube::CaptionExposure window{word(atlas, right), word(atlas, right + 1u),
            std::bit_cast<float>(word(atlas, right + 7u)),
            std::bit_cast<float>(word(atlas, right + 8u))};
        if (!window.valid(scoreEnd)) return false;
        if (closing) *closing = window;
    }
    return true;
}

// The same generated EXE/graph pair must pass this check without a GPU. Do
// not infer a 16:9 orientation from the output pixel count or the CFA alone.
bool verifyRenderProfile(const nw::package::Package& package) {
    auto hasDimension = [&](const char* name, unsigned expected) {
        const auto p = std::find_if(package.parameters.begin(),package.parameters.end(),
            [name](const auto& rec){return rec.name == name;});
        return p != package.parameters.end() && p->type == "uint" &&
            p->phase == "initialization" && p->component_count == 1u &&
            p->value.size() == 4u && word(p->value,0) == expected;
    };
    const auto output = std::find_if(package.resources.begin(),package.resources.end(),
        [](const auto& rec){return rec.resource_id == kFilmOutput;});
    return hasDimension("nw05.present.width",kWidth) && hasDimension("nw05.present.height",kHeight) &&
        output != package.resources.end() && output->kind == "buffer" && output->usage == "uav" &&
        output->format == "DXGI_FORMAT_R32_UINT" /* four packed float words per pixel */ &&
        output->binding_slot == 0u && output->binding_space == 0u &&
        output->size_bytes == kProfile.w * kProfile.h * 16u;
}

struct Media {
    nw::player::PackageLoadResult loaded;
    nw::audio::Song song;
    std::optional<cube::CaptionExposure> closingCaption;
    OutroGlyphs outroGlyphs;
};

bool loadMedia(Media& media, bool retainGlyphs = false) {
    const auto bytes = embeddedFilm();
    media.loaded = nw::player::LoadPackageFromBytes(bytes.data(), bytes.size());
    if (media.loaded.exit_code != Status::Success) {
        for (const auto& failure : media.loaded.failures)
            std::fprintf(stderr, "%s: %s\n", failure.code.c_str(), failure.detail.c_str());
        return false;
    }
    const auto& package = media.loaded.package;
    const auto& score = package.audio_song;
#ifdef NW_GENERIC_FILM
    if (media.loaded.package_sha256 != filmPackageSha256) {
        std::fputs("NW_FILM_ASSET_FAILURE=package_identity\n",stderr);
        return false;
    }
#endif
    if (!verifyRenderProfile(package) || !verifyFrameProgram(package) || !verifyAtlasHeader(package, &media.closingCaption,
                           retainGlyphs ? &media.outroGlyphs : nullptr) ||
        !score || nw::package::Sha256Hex(*score) != scoreSha256 ||
        !nw::audio::DecodeSong(score->data(), score->size(), media.song) ||
        media.song.duration_ticks != scoreEnd) {
        std::fputs("NW20_ASSET_FAILURE=inconsistent_embedded_whole_film\n", stderr);
        return false;
    }
    return true;
}

#ifndef NW_GENERIC_FILM
bool verifyAudioAtCut(const nw::audio::Song& song, std::uint32_t tick) {
    constexpr std::size_t kSide = 1024;
    auto format = nw::audio::SongPcmFormat(song);
    if (tick < kSide || tick + kSide > song.duration_ticks ||
        format.sample_rate != 48'000 || format.channels != 2u) return false;
    std::array<std::int16_t, 4 * kSide> whole{}, split{};
    nw::audio::PcmStream a, b;
    if (!a.Start(song, format, 0) || !b.Start(song, format, tick - kSide)) return false;
    // Replay the continuous production stream from the first WASAPI sample.
    // The independently prepared split stream must match at the exact visual cut.
    for (std::uint64_t at=0; at<tick-kSide;) {
        const auto frames=(std::min)(std::uint64_t(kSide),tick-kSide-at);
        if (!a.Render(whole.data(),static_cast<std::size_t>(frames))) return false;
        at+=frames;
    }
    return a.Render(whole.data(), 2 * kSide) &&
           b.Render(split.data(), kSide) &&
           b.Render(split.data() + kSide * format.channels, kSide) && whole == split &&
           std::any_of(whole.begin(),whole.end(),[](auto n){return n!=0;});
}

#endif

bool verifyAudioEnd(const nw::audio::Song& song) {
    if (song.duration_ticks != scoreEnd) return false;
    if constexpr (!kHasCoda) {
        // There is no post-score block to synthesize or present.
        return presentationEnd == scoreEnd;
    } else {
        nw::audio::PcmStream stream;
        if (!stream.Start(song, {48'000, 2}, scoreEnd)) return false;
        std::array<std::int16_t, 2048> pcm{};
        for (std::uint32_t at = scoreEnd; at < presentationEnd;) {
            const auto frames = (std::min)(1024u, presentationEnd - at);
            if (!stream.Render(pcm.data(), frames) ||
                !std::all_of(pcm.begin(), pcm.begin() + 2 * frames, [](auto v) { return v == 0; }))
                return false;
            at += frames;
        }
        return true;
    }
}

int verifyAssets(const Media& media) {
#ifdef NW_GENERIC_FILM
    if (!verifyAudioEnd(media.song)) return static_cast<int>(Status::PackageValidationFailed);
    std::printf("NW_FILM_ASSETS=verified cues:%zu titles:%u score_end:%u presentation_end:%u\n",
                kSceneCount,titleCount,scoreEnd,presentationEnd);
    std::printf("NW_FILM_PACKAGE_SHA256=%s NW_FILM_SCORE_SHA256=%s\n",
                media.loaded.package_sha256.c_str(),scoreSha256);
#else
    constexpr std::size_t kPrimaryCues = 15, kOriginalTitleOverlays = 8;
    const bool titlesMatch = kHasCoda ? titleCount == kOriginalTitleOverlays :
        titleCount == kOriginalTitleOverlays + 1u && kEndCaptionRow == kOriginalTitleOverlays;
    if (kSceneCount != kPrimaryCues || !titlesMatch ||
        !verifyAudioAtCut(media.song, cues[4].begin) ||
        !verifyAudioAtCut(media.song, cues[5].begin) || !verifyAudioEnd(media.song)) {
        std::fputs("NW20_ASSET_FAILURE=whole_film_counts_or_pcm\n", stderr);
        return static_cast<int>(Status::PackageValidationFailed);
    }
    std::printf("NW21_PROFILE=%ux%u\n",kWidth,kHeight);
    std::printf("NW20_VERIFIED_CUES=%zu NW20_VERIFIED_TITLES=%u NW20_SILENT_FRAMES=%u\n",
                kSceneCount, titleCount, presentationEnd - scoreEnd);
    std::printf("NW20_AUDIO_FORMAT=NWAS%u NW20_SCORE_SHA256=%s\n",media.song.version,scoreSha256);
    std::printf("NW20_VERIFIED_PACKAGES=1 NW20_OFFLINE_AUDIO_CUTS=4,5 NW20_PACKAGE_SHA256=%s\n",
                media.loaded.package_sha256.c_str());
#endif
    return 0;
}

#ifdef NW_GENERIC_FILM
// Device-independent boundary exercise. Does not claim Present, WARP, or WASAPI.
int verifyTransport(const Media& media) {
    if (verifyAssets(media) != 0) return static_cast<int>(Status::PackageValidationFailed);
    cube::PlaybackCursor<Cue> cursor(kSchedule,scoreEnd,presentationEnd,{},kGraphCoda);
    const auto format = nw::audio::SongPcmFormat(media.song);
    if (format.sample_rate != 48000 || format.channels != 2u)
        return static_cast<int>(Status::PackageValidationFailed);
    nw::audio::PcmStream stream;
    if (!stream.Start(media.song,format,0u)) return static_cast<int>(Status::PackageValidationFailed);
    for (std::size_t i = 0; i < kSegmentCount; ++i) {
        const auto begin = i < kSceneCount ? cues[i].begin : scoreEnd;
        const auto end = i < kSceneCount ? cues[i].end : presentationEnd;
        const auto local = i < kSceneCount ? cues[i].local_begin : 0u;
        for (const auto tick : {begin, end-1u}) {
            const auto planned = cursor.plan(tick);
            if (planned.step != cube::Step::Frame || planned.segment != i ||
                planned.localTick != local + (tick - begin) || !cursor.accept(tick,i))
                return static_cast<int>(Status::PackageValidationFailed);
        }
        std::array<std::int16_t,2> pair{};
        if (!stream.Seek(end-1u) || !stream.Render(pair.data(),1u) ||
            (i == kSceneCount && (pair[0] != 0 || pair[1] != 0)))
            return static_cast<int>(Status::PackageValidationFailed);
    }
    if (cursor.plan(presentationEnd).step != cube::Step::Natural)
        return static_cast<int>(Status::PackageValidationFailed);
    std::printf("NW_FILM_TRANSPORT=natural segments:%zu score_end:%u presentation_end:%u\n",
                cursor.presented_segments(),scoreEnd,presentationEnd);
    return 0;
}
#endif

const char* segmentName(std::size_t segment) {
    return segment < kSceneCount ? cues[segment].name : kCodaName;
}

std::uint32_t segmentBegin(std::size_t segment) {
    return segment < kSceneCount ? cues[segment].begin : scoreEnd;
}

std::uint32_t segmentEnd(std::size_t segment) {
    return segment < kSceneCount ? cues[segment].end : presentationEnd;
}

std::uint32_t localTick(std::size_t segment, std::uint64_t sample) {
    return static_cast<std::uint32_t>(sample - segmentBegin(segment)) +
           (segment < kSceneCount ? cues[segment].local_begin : 0u);
}

int graphicsFailure(const Player& player, const char* phase, Status status,
                    std::uint64_t sample, std::size_t segment) {
    if (segment >= kSegmentCount) {
        std::fprintf(stderr, "NW20_GRAPHICS_FAILURE=cue:whole_film resource:%d phase:%s "
                            "tick:%llu exit:%d(%s)\n", cube::kWholeFilmResource, phase,
                     static_cast<unsigned long long>(sample), static_cast<int>(status),
                     nw::player::ExitCodeName(status));
    } else {
        std::fprintf(stderr, "NW20_GRAPHICS_FAILURE=cue:%zu name:\"%s\" resource:%d phase:%s "
                            "tick:%llu cue_start:%u exit:%d(%s)\n",
                     segment, segmentName(segment), cube::kWholeFilmResource, phase,
                     static_cast<unsigned long long>(sample), segmentBegin(segment),
                     static_cast<int>(status), nw::player::ExitCodeName(status));
    }
    const auto& adapter = player.queried_capabilities();
    std::fprintf(stderr, "NW20_GRAPHICS_ADAPTER=vendor:%04X device:%04X driver:%s build:%u\n",
                 static_cast<unsigned>(adapter.vendor_id), static_cast<unsigned>(adapter.device_id),
                 adapter.driver_version.empty() ? "unknown" : adapter.driver_version.c_str(),
                 static_cast<unsigned>(adapter.windows_build_number));
    std::fprintf(stderr, "NW_PLAYER_DIAGNOSTICS=%s\n", player.diagnostics_json().c_str());
    std::fflush(stderr);
    return static_cast<int>(status);
}

cube::Bounds bounds(const RECT& r) noexcept { return {r.left,r.top,r.right,r.bottom}; }

struct SelectedMonitor {
    HMONITOR handle = nullptr;
    MONITORINFOEXW info{};
    cube::MonitorViewport viewport{};
    cube::Bounds client{};
};

bool attachedDesktopDisplay(const wchar_t* name) {
    // EnumDisplayMonitors also reports invisible mirroring pseudo-monitors.
    // Count only an attached display desktop device, not a mirror driver.
    for (DWORD i = 0;; ++i) {
        DISPLAY_DEVICEW device{};
        device.cb = static_cast<DWORD>(sizeof(device));
        if (!EnumDisplayDevicesW(nullptr,i,&device,0u)) return false;
        if (std::wcscmp(device.DeviceName,name) == 0)
            return (device.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP) != 0 &&
                   (device.StateFlags & DISPLAY_DEVICE_MIRRORING_DRIVER) == 0;
    }
}

BOOL CALLBACK chooseMonitor(HMONITOR handle, HDC, LPRECT, LPARAM context) {
    auto& chosen = *reinterpret_cast<SelectedMonitor*>(context);
    MONITORINFOEXW info{};
    info.cbSize = static_cast<DWORD>(sizeof(info));
    if (!GetMonitorInfoW(handle,reinterpret_cast<MONITORINFO*>(&info))) return TRUE;
    const cube::MonitorViewport view{bounds(info.rcMonitor), (info.dwFlags & MONITORINFOF_PRIMARY) != 0,
                                    attachedDesktopDisplay(info.szDevice)};
    const auto centered = cube::CenteredNativeClient(view,kProfile);
    if (!centered) return TRUE;
    const bool tie = chosen.handle && !cube::PreferMonitor(chosen.viewport,view) &&
                                     !cube::PreferMonitor(view,chosen.viewport);
    if (!chosen.handle || cube::PreferMonitor(view,chosen.viewport) ||
        (tie && std::wcscmp(info.szDevice,chosen.info.szDevice) < 0))
        chosen = {handle,info,view,*centered};
    return TRUE;
}

bool windowFitsMonitor(HWND hwnd) {
    RECT rect{};
    MONITORINFO info{};
    info.cbSize = static_cast<DWORD>(sizeof(info));
    return GetWindowRect(hwnd,&rect) &&
           GetMonitorInfoW(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONULL),&info) &&
           cube::FitsMonitor(bounds(rect),bounds(info.rcMonitor));
}

Status present(Player& player, HWND window, std::uint64_t sample) {
    if (IsIconic(window) || !IsWindowVisible(window)) return Status::PresentationOccluded;
    if (!windowFitsMonitor(window)) {
        std::fputs("NW21_NATIVE_FAILURE=viewport_no_longer_fits_a_monitor\n",stderr);
        return Status::PresentationFailed;
    }
    const auto frames = player.frames_presented();
    auto status = player.renderAtTick(sample);
    if (status != Status::Success) return status;
    if (player.width() != kWidth || player.height() != kHeight) return Status::PresentationFailed;
    if (player.frames_presented() != frames + 1u) {
        status = IsIconic(window) != FALSE || IsWindowVisible(window) == FALSE ?
            Status::PresentationOccluded : Status::PresentationFailed;
    }
    return status;
}

// Observe the package output, the D3D display texture, every flip buffer and
// the HWND independently. Visible playback requires the native client to
// fit its monitor; this validates desktop geometry, not physical scanout.
bool reportNative(const Player& player, HWND hwnd, std::uint64_t sample,
                  const std::string& digest) {
    nw::player::NativePresentationSnapshot actual;
    RECT rect{};
    MONITORINFO monitor{};
    monitor.cbSize = static_cast<DWORD>(sizeof(monitor));
    const auto windowDpi = GetDpiForWindow(hwnd);
    if (!windowDpi || GetAwarenessFromDpiAwarenessContext(GetWindowDpiAwarenessContext(hwnd)) !=
        DPI_AWARENESS_PER_MONITOR_AWARE || !player.queryNativePresentation(actual) ||
        !GetClientRect(hwnd,&rect) ||
        rect.right <= rect.left || rect.bottom <= rect.top ||
        !GetMonitorInfoW(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST),&monitor)) {
        std::fputs("NW21_NATIVE_FAILURE=unavailable_per_monitor_native_geometry\n",stderr);
        return false;
    }
    POINT topLeft{rect.left,rect.top}, bottomRight{rect.right,rect.bottom};
    if (!ClientToScreen(hwnd,&topLeft) || !ClientToScreen(hwnd,&bottomRight)) return false;
    const auto& screen = monitor.rcMonitor;
    const bool contained = cube::FitsMonitor({topLeft.x,topLeft.y,bottomRight.x,bottomRight.y},
                                             {screen.left,screen.top,screen.right,screen.bottom});
    const cube::Extent client{static_cast<std::uint64_t>(rect.right-rect.left),
                              static_cast<std::uint64_t>(rect.bottom-rect.top)};
    const bool native = player.present_source_geometry_explicit() &&
        cube::NativeExtentMatches(kProfile,{player.present_source_width(),player.present_source_height()},
            actual.output_buffer_bytes,{actual.display_width,actual.display_height},
            {actual.backbuffer_width,actual.backbuffer_height},
            {actual.source_width,actual.source_height},client);
    using U64 = unsigned long long;
    const auto& adapter = player.queried_capabilities();
    const auto& allocations = player.allocation_stats();
    std::printf("NW21_NATIVE=tick:%llu render:%ux%u output_rgba32f_bytes:%llu display:%llux%u "
                "backbuffer:%llux%u buffer_count:%u dxgi_source:%ux%u client:%llux%llu per_monitor_dpi:%u "
                "monitor:%ld,%ld,%ld,%ld monitor_contains_client:%u native_extent:%u "
                "presented:%llu package_sha256:%s\n",
        U64(sample),player.present_source_width(),player.present_source_height(),U64(actual.output_buffer_bytes),
        U64(actual.display_width),actual.display_height,U64(actual.backbuffer_width),actual.backbuffer_height,
        actual.buffer_count,actual.source_width,actual.source_height,U64(client.w),U64(client.h),windowDpi,
        screen.left,screen.top,screen.right,screen.bottom,contained?1u:0u,native?1u:0u,
        U64(player.frames_presented()),digest.c_str());
    std::printf("NW21_ADAPTER=vendor:%04X device:%04X name:\"%s\" driver:%s software:%u "
                "dedicated_capacity_bytes:%llu package_plan_bytes:%llu engine_live_resource_bytes:%llu\n",
        static_cast<unsigned>(adapter.vendor_id),static_cast<unsigned>(adapter.device_id),
        adapter.adapter_description.c_str(),adapter.driver_version.c_str(),actual.software_adapter?1u:0u,
        U64(adapter.dedicated_video_memory_bytes),U64(allocations.package_plan_bytes),
        U64(allocations.engine_resource_bytes));
    if (actual.local_memory_queried)
        std::printf("NW21_DXGI_LOCAL=process_usage_bytes:%llu process_budget_bytes:%llu\n",
                    U64(actual.local_usage),U64(actual.local_budget));
    else std::puts("NW21_DXGI_LOCAL=unavailable");
    return native && contained;
}

bool escape(HWND window) {
    return GetForegroundWindow() == window && (GetAsyncKeyState(VK_ESCAPE) & 0x8000) != 0;
}

// CREATE_NEW prevents silently replacing a prior evidence frame. P6 is an
// unscaled lossless RGB view of the copied RGBA8 display texture (not a
// desktop screenshot). The logged digest covers the original RGBA bytes.
bool captureNative(Player& player, const char* directory, std::uint32_t sample,
                   const OutroGlyphs* glyphs) {
    std::vector<std::uint8_t> pixels;
    if (player.readbackDisplayOutput(&pixels) != Status::Success ||
        pixels.size() != kProfile.w * kProfile.h * 4u) return false;
    if (glyphs) {
        bool verified = true;
        for (std::size_t i = 0; i < glyphs->size(); ++i) {
            const auto& row = (*glyphs)[i];
            const auto e = cube::VerifyOpaqueGlyphs(kProfile,row.area,row.mask,pixels);
            std::printf("NW21_CAPTION=tick:%u row:%s area:%u,%u,%u,%u "
                        "opaque_white:%u opaque_total:%u clear_contrast:%u clear_total:%u passed:%u\n",
                        sample,i == 0 ? "left" : "right",row.area.x,row.area.y,row.area.width,row.area.height,
                        e.opaqueWhite,e.opaque,e.clearContrast,e.clear,e.passed()?1u:0u);
            verified = verified && e.passed();
        }
        if (!verified) return false;
    }
    const auto rgbaDigest = nw::package::Sha256Hex(pixels);
    bool different = false;
    std::array<std::uint8_t,3> first{pixels[0],pixels[1],pixels[2]};
    for (std::size_t n = 0; n < pixels.size()/4; ++n) {
        for (std::size_t k = 0; k < 3u; ++k) {
            const auto v = pixels[4*n+k]; // compact forwards, so unread RGBA is untouched
            different = different || v != first[k];
            pixels[3*n+k] = v;
        }
    }
#ifdef NW_GENERIC_FILM
    (void)different; // A uniform frame can be an intentional part of an authored film.
#else
    if (!different) return false; // Neither historical witness is a uniform image.
#endif
    const std::string path = std::string(directory) + "/" + std::to_string(sample) + ".ppm";
    const auto file = CreateFileA(path.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,
                                  FILE_ATTRIBUTE_NORMAL,nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        std::fprintf(stderr,"NW21_CAPTURE_FAILURE=create_new file:%s error:%lu\n",
                     path.c_str(),static_cast<unsigned long>(GetLastError()));
        return false;
    }
    char header[64]{};
    const int length = std::snprintf(header,sizeof(header),"P6\n%u %u\n255\n",kWidth,kHeight);
    const auto imageBytes = static_cast<DWORD>(kProfile.w * kProfile.h * 3u);
    DWORD written = 0;
    const bool saved = length > 0 && static_cast<std::size_t>(length) < sizeof(header) &&
        WriteFile(file,header,static_cast<DWORD>(length),&written,nullptr) &&
        written == static_cast<DWORD>(length) && WriteFile(file,pixels.data(),imageBytes,&written,nullptr) &&
        written == imageBytes;
    const bool closed = CloseHandle(file) != FALSE;
    if (!saved || !closed) return false;
    std::printf("NW21_READBACK=tick:%u width:%u height:%u rgba8_sha256:%s file:%s.ppm\n",
                sample,kWidth,kHeight,rgbaDigest.c_str(),std::to_string(sample).c_str());
    return true;
}

int verifyNative(Player& player, nw::platform::Win32Window& window,
                 const Media& media, const char* directory) {
    const auto hwnd = static_cast<HWND>(window.NativeHandle());
#ifdef NW_GENERIC_FILM
    // Capture one authored midpoint per segment, not a reference demo's fixed ticks.
    for (std::size_t segment=0; segment<kSegmentCount; ++segment) {
        const auto start=segmentBegin(segment);
        const auto sample=start+(segmentEnd(segment)-start)/2u;
        if (!window.PumpMessages() || escape(hwnd)) return static_cast<int>(Status::PresentationFailed);
        const auto code=present(player,hwnd,sample);
        if (code!=Status::Success) return graphicsFailure(player,"native_frame",code,sample,segment);
        if (!reportNative(player,hwnd,sample,media.loaded.package_sha256) ||
            !captureNative(player,directory,sample,nullptr)) return static_cast<int>(Status::ComputeVerificationFailed);
    }
    const auto retired=player.shutdown();
    if (retired != Status::Success) return static_cast<int>(retired);
    std::printf("NW_FILM_VERIFY_NATIVE=success frames:%zu audio_endpoint:not_opened\n",kSegmentCount);
#else
    constexpr std::array<std::uint32_t,2> samples{2'962'292u,10'121'165u};
    constexpr std::array<std::size_t,2> segments{5u,14u};
    for (std::size_t i = 0; i < samples.size(); ++i) {
        const auto sample = samples[i];
        const auto segment = segments[i];
        if (sample < segmentBegin(segment) || sample >= segmentEnd(segment) ||
            (i == 1u && (!media.closingCaption || !media.closingCaption->fully_visible(sample))))
            return static_cast<int>(Status::PackageValidationFailed);
        if (!window.PumpMessages() || escape(hwnd)) return static_cast<int>(Status::PresentationFailed);
        const auto code = present(player,hwnd,sample);
        if (code != Status::Success) return graphicsFailure(player,"native_frame",code,sample,segment);
        if (!reportNative(player,hwnd,sample,media.loaded.package_sha256) ||
            !captureNative(player,directory,sample,i == 1u ? &media.outroGlyphs : nullptr))
            return graphicsFailure(player,"native_readback_or_output",Status::ComputeVerificationFailed,
                                   sample,segment);
    }
    const auto retired = player.shutdown();
    if (retired != Status::Success)
        return graphicsFailure(player,"native_shutdown",retired,samples.back(),segments.back());
    std::puts("NW21_VERIFY_NATIVE=success frames:2 audio_endpoint:not_opened");
#endif
    return 0;
}

#ifdef NW21_DIAGNOSTIC_VARIANTS
bool parseTick(const char* txt, std::uint32_t& result) {
    const auto* end = txt+std::strlen(txt);
    const auto parsed = std::from_chars(txt,end,result);
    return parsed.ec == std::errc{} && parsed.ptr == end && result < presentationEnd;
}

int captureTick(Player& player, nw::platform::Win32Window& window, const Media& media,
                std::uint32_t sample, const char* directory) {
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    if (!window.PumpMessages() || escape(hwnd)) return static_cast<int>(Status::PresentationFailed);
    const auto code=present(player,hwnd,sample);
    if (code!=Status::Success) return graphicsFailure(player,"capture_tick",code,sample,kSegmentCount);
    if (!reportNative(player,hwnd,sample,media.loaded.package_sha256) ||
        !captureNative(player,directory,sample,nullptr)) return static_cast<int>(Status::ComputeVerificationFailed);
    return static_cast<int>(player.shutdown());
}

bool applyProbe(Media& media, const char* mode) {
    if (media.loaded.package_sha256 != nw21probe::packageSha ||
        std::none_of(std::begin(nw21probe::modes),std::end(nw21probe::modes),
                     [mode](const char* entry){return std::strcmp(entry,mode)==0;})) return false;
    auto& shaders=media.loaded.package.shaders;
    unsigned count=0;
    for (const auto& change : nw21probe::changes) {
        if (std::strcmp(change.mode,mode)!=0) continue;
        auto found=std::find_if(shaders.begin(),shaders.end(),[&](const auto& s){return s.shader_id==change.id;});
        if (found==shaders.end() || nw::package::Sha256Hex(found->blob)!=change.original ||
            nw::package::Sha256Hex(change.bytes,change.count)!=change.replaced) return false;
        found->blob.assign(change.bytes,change.bytes+change.count);
        std::printf("NW21_SHADER_DELTA=id:%u from:%s to:%s\n",change.id,change.original,change.replaced);
        ++count;
    }
    std::printf("NW21_DIAGNOSTIC_VARIANT=%s baseline_package_sha256:%s modified_shaders:%u\n",
                mode,nw21probe::packageSha,count);
    return true;
}

constexpr std::array<std::uint32_t,7> probeTicks{2'798'143u,2'962'292u,3'126'438u,
        3'620'240u,6'747'444u,7'405'731u,10'121'165u};
constexpr std::array<std::uint32_t,2> breakTicks{4'917'546u,5'513'701u};
int profileWarm(Player& player, nw::platform::Win32Window& window, const Media& media,
                std::span<const std::uint32_t> samples) {
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    for (const auto tick:samples) {
        for (unsigned repeat=0;repeat<9u;++repeat) {
            if (!window.PumpMessages() || escape(hwnd) || GetForegroundWindow()!=hwnd)
                return static_cast<int>(Status::PresentationOccluded);
            const auto code=present(player,hwnd,tick);
            if (code!=Status::Success) return graphicsFailure(player,"warm_probe",code,tick,kSegmentCount);
            if (repeat==0u && !reportNative(player,hwnd,tick,media.loaded.package_sha256))
                return static_cast<int>(Status::PresentationFailed);
            std::printf("NW21_WARM_SAMPLE=tick:%u index:%u measured:%u\n",tick,repeat,repeat>=2u?1u:0u);
        }
    }
    return static_cast<int>(player.shutdown());
}

struct HeightCue {
    const char* key;
    std::size_t segment;
    std::uint32_t begin,end,cutoff;
    std::array<std::uint32_t,2> ticks;
    constexpr std::array<std::uint32_t,7> sequence() const {
        return {begin-1,begin,ticks[0],ticks[1],end-1,end,ticks[0]};
    }
};
constexpr std::array<HeightCue,2> preHeightCues{{
    {"pre-c",4u,1'974'862u,2'633'149u,228u,{2'400'906u,2'304'005u}},
    {"pre-f",7u,3'949'723u,4'608'011u,432u,{4'090'983u,4'278'867u}},
}};

struct PostSplitCue {
    const char* key;
    const char* name;
    std::size_t segment;
    std::uint32_t begin,end,tick,instruction,shader,present_instruction;
    constexpr std::array<std::uint32_t,6> sequence() const {
        return {begin-1,begin,tick,end-1,end,tick};
    }
};
constexpr std::array<PostSplitCue,2> postSplitCues{{
    {"post-aa","c_post_aa",9u,6'418'300u,7'076'587u,6'888'904u,561u,148u,623u},
    {"post-ab","c_post_ab",10u,7'076'587u,7'734'875u,7'273'384u,636u,169u,677u},
}};

constexpr std::array<PostSplitCue,6> sixCueBatch{{
    {"pre-d","c_pre_d",5u,2'633'149u,3'291'436u,2'808'896u,282u,71u,344u},
    {"pre-e","c_pre_e",6u,3'291'436u,3'949'723u,3'410'332u,357u,92u,419u},
    {"break","c_break",8u,4'608'011u,6'418'300u,5'563'132u,486u,127u,548u},
    postSplitCues[0],postSplitCues[1],
    {"post-c","c_post_c",11u,7'734'875u,8'393'162u,7'988'581u,690u,183u,731u},
}};
constexpr const char* kSixCueBaseline="six-cue-baseline";

const PostSplitCue* batchCueFrom(const char* key) {
    for (const auto& cue:sixCueBatch)
        if (std::strcmp(cue.key,key)==0) return &cue;
    return nullptr;
}
bool batchCandidate(const PostSplitCue& cue) {
    return cue.segment==5u || cue.segment==6u || cue.segment==9u || cue.segment==10u;
}
std::string batchMode(const PostSplitCue& cue) {
    return std::string("six-")+cue.key+"-stack";
}
bool applySixCueMode(Media& media,const PostSplitCue& cue,const char* mode) {
    const bool ordinary=std::strcmp(mode,kSixCueBaseline)==0;
    if ((!ordinary && (!batchCandidate(cue) || batchMode(cue)!=mode)) ||
        cue.segment>=kSceneCount || segmentBegin(cue.segment)!=cue.begin ||
        segmentEnd(cue.segment)!=cue.end || std::strcmp(cues[cue.segment].name,cue.name)!=0)
        return false;
    unsigned count=0;
    for (const auto& change:nw21probe::changes) {
        if (std::strcmp(change.mode,mode)!=0) continue;
        if (ordinary || change.id!=cue.shader) return false;
        ++count;
    }
    return count==(ordinary?0u:1u) && applyProbe(media,mode);
}

bool applyPostSplit(Media& media, const PostSplitCue& cue, const char* mode, bool split) {
    if (cue.segment >= kSceneCount || segmentBegin(cue.segment)!=cue.begin ||
        segmentEnd(cue.segment)!=cue.end || std::strcmp(cues[cue.segment].name,cue.name)!=0)
        return false;
    unsigned primary=0, shade=0;
    for (const auto& change:nw21probe::changes) {
        if (std::strcmp(change.mode,mode)!=0) continue;
        if (!split) return false;
        if (change.id==cue.shader) ++primary;
        else if (change.id==1u) ++shade;
        else return false;
    }
    if (split && (primary!=1u || shade!=1u)) return false;
    return applyProbe(media,mode);
}

struct PostAdapter {
    unsigned vendor=0,device=0;
    std::string driver;
    bool operator==(const PostAdapter&) const = default;
};
PostAdapter postAdapter(const Player& player) {
    const auto& cap=player.queried_capabilities();
    return {cap.vendor_id,cap.device_id,cap.driver_version};
}

constexpr auto& postABRowCue=postSplitCues[1];
constexpr const char* kPostABRowMode="post-ab-row";
constexpr const char* kPostBaselineMode="post-baseline";

bool postABRowMode(const char* mode) {
    return std::strcmp(mode,kPostBaselineMode)==0 || std::strcmp(mode,kPostABRowMode)==0;
}
bool applyPostABRow(Media& media,const char* mode) {
    const auto& cue=postABRowCue;
    constexpr const char* packageSha="cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af";
    constexpr const char* primarySha="91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264";
    if (!postABRowMode(mode) || media.loaded.package_sha256!=packageSha ||
        cue.segment>=kSceneCount || segmentBegin(cue.segment)!=cue.begin ||
        segmentEnd(cue.segment)!=cue.end || std::strcmp(cues[cue.segment].name,cue.name)!=0)
        return false;
    unsigned replacements=0;
    for (const auto& change:nw21probe::changes) {
        if (std::strcmp(change.mode,kPostBaselineMode)==0) return false;
        if (std::strcmp(change.mode,kPostABRowMode)!=0) continue;
        if (change.id!=cue.shader || std::strcmp(change.original,primarySha)!=0 ||
            std::strcmp(change.replaced,primarySha)==0) return false;
        ++replacements;
    }
    // Require the row arm even when selecting the ordinary control: older
    // post-split-only probe executables are not evidence for this comparison.
    return replacements==1u && applyProbe(media,mode);
}

int capturePostPrimary(const Media& media,const PostSplitCue& cue,const char* mode,bool split,
                       std::vector<std::uint8_t>& image,std::vector<std::uint8_t>& normals,
                       PostAdapter* reported=nullptr) {
    std::printf("NW21_POST_PRIMARY_BEGIN=mode:%s tick:%u\n",mode,cue.tick);
    std::fflush(stdout);
    nw::player::PlayerConfig config;
    config.width=kWidth;
    config.height=kHeight;
    config.create_window=false;
    config.headless=true;
    config.allow_audio_package=true;
    config.allow_software_adapter=true;
    config.diagnostic_software_adapter_only=true;
    config.wait_for_gpu_each_frame=true;
    config.diagnostic_dispatch_cutoff=cue.instruction;
    config.diagnostic_post_split_witness=nw::player::PostSplitWitness::WarpPrimaryStrip;
    if (split) config.diagnostic_post_split_instruction=cue.instruction;
    Player player(config);
    constexpr auto pixels=std::size_t{kWidth}*8u*nw::player::PlayerConfig::post_primary_witness_group_rows;
    if (const auto status=player.initialize(media.loaded.package);status!=Status::Success)
        return graphicsFailure(player,"post_primary_initialize",status,cue.tick,cue.segment);
    if (const auto status=player.renderAtTick(cue.tick);status!=Status::Success)
        return graphicsFailure(player,"post_primary_render",status,cue.tick,cue.segment);
    if (const auto status=player.readbackDiagnosticBuffer(2u,0u,pixels*16u,&image);
        status!=Status::Success || image.size()!=pixels*16u)
        return graphicsFailure(player,"post_primary_image",Status::ComputeVerificationFailed,cue.tick,cue.segment);
    if (const auto status=player.readbackDiagnosticBuffer(7u,368u,pixels*12u,&normals);
        status!=Status::Success || normals.size()!=pixels*12u)
        return graphicsFailure(player,"post_primary_normals",Status::ComputeVerificationFailed,cue.tick,cue.segment);
    const auto adapter=postAdapter(player);
    std::printf("NW21_POST_PRIMARY_ARM=mode:%s tick:%u vendor:%04x device:%04x driver:%s "
        "fp32_image_sha256:%s fp32_normals_sha256:%s\n",mode,cue.tick,
        adapter.vendor,adapter.device,adapter.driver.c_str(),nw::package::Sha256Hex(image).c_str(),
        nw::package::Sha256Hex(normals).c_str());
    if (reported) *reported=adapter;
    return static_cast<int>(player.shutdown());
}

int readPostPrimary(Media& media,const PostSplitCue& cue,bool split,
                    std::vector<std::uint8_t>& image,std::vector<std::uint8_t>& normals) {
    const auto mode=split ? std::string(cue.key)+"-split" : kPostBaselineMode;
    if (!applyPostSplit(media,cue,mode.c_str(),split))
        return static_cast<int>(Status::PackageValidationFailed);
    return capturePostPrimary(media,cue,mode.c_str(),split,image,normals);
}

int verifyPostPrimary(Media& media,const PostSplitCue& cue) {
    std::vector<std::uint8_t> ordinary_image,ordinary_normal,split_image,split_normal;
    if (const auto rc=readPostPrimary(media,cue,false,ordinary_image,ordinary_normal);rc!=0) return rc;
    if (const auto rc=readPostPrimary(media,cue,true,split_image,split_normal);rc!=0) return rc;
    namespace witness=cube::post_witness;
    const auto compared=witness::Compare({ordinary_image,ordinary_normal},{split_image,split_normal});
    if (!compared || compared->ordinary_hits==0u)
        return static_cast<int>(Status::ComputeVerificationFailed);
    constexpr auto rows=8u*nw::player::PlayerConfig::post_primary_witness_group_rows;
    for (std::size_t i=0;i<witness::names.size();++i) {
        const auto& c=compared->channels[i];
        const auto x=c.first==witness::no_pixel ? -1 : static_cast<int>(c.first%kWidth);
        const auto y=c.first==witness::no_pixel ? -1 : static_cast<int>(c.first/kWidth);
        std::printf("NW21_POST_PRIMARY_COMPONENT=name:%s differences:%zu nonfinite:%zu "
            "first_x:%d first_y:%d ordinary:%08x split:%08x max_finite_ulp:%u\n",
            witness::names[i],c.differences,c.nonfinite,x,y,
            static_cast<unsigned>(c.original),static_cast<unsigned>(c.split),
            static_cast<unsigned>(c.max_finite_ulp));
    }
    // This witnesses the first stage on software only; neither outcome
    // accepts the split as identical on RTX or permits its timing.
    std::printf("NW21_POST_PRIMARY_WITNESS=software:1 cue:%s tick:%u canvas:%ux%u "
        "strip:%ux%u ordinary_hits:%zu split_hits:%zu exact:%u\n",
        cue.name,cue.tick,kWidth,kHeight,kWidth,rows,
        compared->ordinary_hits,compared->split_hits,compared->exact()?1u:0u);
    return 0;
}

int verifyPostABRowWarp(Media& media) {
    const auto& cue=postABRowCue;
    const auto invalid=static_cast<int>(Status::PackageValidationFailed);
    if (!applyPostABRow(media,kPostBaselineMode)) return invalid;
    PostAdapter ordinary_adapter,row_adapter;
    std::vector<std::uint8_t> ordinary_image,ordinary_normal,row_image,row_normal;
    if (const auto rc=capturePostPrimary(media,cue,kPostBaselineMode,false,
            ordinary_image,ordinary_normal,&ordinary_adapter);rc!=0) return rc;
    if (!applyPostABRow(media,kPostABRowMode)) return invalid;
    if (const auto rc=capturePostPrimary(media,cue,kPostABRowMode,false,
            row_image,row_normal,&row_adapter);rc!=0) return rc;
    if (ordinary_adapter!=row_adapter || ordinary_adapter.vendor!=0x1414u ||
        ordinary_adapter.device!=0x008cu || ordinary_adapter.driver.empty()) {
        std::puts("NW21_POST_AB_ROW_WARP_FAILURE=adapter_mismatch");
        return static_cast<int>(Status::ComputeVerificationFailed);
    }
    namespace words=cube::post_witness;
    const auto compared=words::Compare({ordinary_image,ordinary_normal},{row_image,row_normal});
    if (!compared) return static_cast<int>(Status::ComputeVerificationFailed);
    for (std::size_t i=0;i<words::names.size();++i) {
        const auto& c=compared->channels[i];
        if (c.differences==0u) continue;
        const auto x=static_cast<unsigned>(c.first%kWidth),y=static_cast<unsigned>(c.first/kWidth);
        std::printf("NW21_POST_AB_ROW_WARP_DIFF=name:%s differences:%zu first_x:%u first_y:%u "
                    "ordinary:%08x row:%08x\n",
                    words::names[i],c.differences,x,y,
                    static_cast<unsigned>(c.original),static_cast<unsigned>(c.split));
    }
    const auto exact=compared->exact() && compared->ordinary_hits!=0u &&
        compared->ordinary_hits==compared->split_hits;
    constexpr auto rows=8u*nw::player::PlayerConfig::post_primary_witness_group_rows;
    std::printf("NW21_POST_AB_ROW_WARP=cue:%s tick:%u canvas:%ux%u strip:%ux%u "
                "ordinary_hits:%zu row_hits:%zu exact:%u\n",
                cue.name,cue.tick,kWidth,kHeight,kWidth,rows,
                compared->ordinary_hits,compared->split_hits,exact?1u:0u);
    return exact ? 0 : static_cast<int>(Status::ComputeVerificationFailed);
}

int verifySixCueWarp(Media& media,const PostSplitCue& cue) {
    if (!batchCandidate(cue) || !applySixCueMode(media,cue,kSixCueBaseline))
        return static_cast<int>(Status::PackageValidationFailed);
    const auto mode=batchMode(cue);
    PostAdapter ordinary_adapter,candidate_adapter;
    std::vector<std::uint8_t> ordinary_image,ordinary_normal,candidate_image,candidate_normal;
    if (const auto rc=capturePostPrimary(media,cue,kSixCueBaseline,false,
            ordinary_image,ordinary_normal,&ordinary_adapter);rc!=0) return rc;
    if (!applySixCueMode(media,cue,mode.c_str())) return static_cast<int>(Status::PackageValidationFailed);
    if (const auto rc=capturePostPrimary(media,cue,mode.c_str(),false,
            candidate_image,candidate_normal,&candidate_adapter);rc!=0) return rc;
    const auto result=cube::post_witness::Compare({ordinary_image,ordinary_normal},
                                                   {candidate_image,candidate_normal});
    if (!result || ordinary_adapter!=candidate_adapter || ordinary_adapter.vendor!=0x1414u ||
        ordinary_adapter.device!=0x008cu || ordinary_adapter.driver.empty())
        return static_cast<int>(Status::ComputeVerificationFailed);
    const bool exact=result->exact() && result->ordinary_hits>0u &&
        result->ordinary_hits==result->split_hits;
    for (std::size_t i=0;i<result->channels.size();++i) {
        const auto& diff=result->channels[i];
        if (diff.differences==0u) continue;
        std::printf("NW21_SIX_WARP_DIFF=cue:%s channel:%s differences:%zu first_x:%zu first_y:%zu\n",
                    cue.key,cube::post_witness::names[i],diff.differences,diff.first%kWidth,diff.first/kWidth);
    }
    constexpr auto rows=8u*nw::player::PlayerConfig::post_primary_witness_group_rows;
    std::printf("NW21_SIX_WARP=cue:%s tick:%u strip:%ux%u ordinary_hits:%zu candidate_hits:%zu exact:%u\n",
                cue.key,cue.tick,kWidth,rows,result->ordinary_hits,result->split_hits,exact?1u:0u);
    return exact?0:static_cast<int>(Status::ComputeVerificationFailed);
}

namespace witness=cube::post_witness;
using PostSamples=std::array<std::vector<std::uint8_t>,2>;
void logPostAdapter(const char* mode,const PostAdapter& adapter) {
    std::printf("NW21_POST_STAGE_ADAPTER=mode:%s vendor:%04X device:%04X driver:%s software:0\n",
        mode,adapter.vendor,adapter.device,adapter.driver.c_str());
}

namespace tap=cube::post_tap;
struct PostTapCapture {
    std::array<tap::FinalWords,2> final_words{};
    std::array<tap::Packet,2> packets{};
    std::array<std::array<tap::Record,tap::kRoles.size()>,2> records{};
    PostAdapter adapter;
};
constexpr std::array kTapFusedRole{tap::Role::Fused};
constexpr std::array kTapProducerRole{tap::Role::Producer};
constexpr std::array kTapSplitRoles{tap::Role::Producer,tap::Role::Consumer};
constexpr std::array kTapConsumerRole{tap::Role::Consumer};
constexpr std::array<const char*,tap::kRoles.size()> kTapRoleNames{"fused","producer","consumer"};
static_assert(8u*nw::player::PlayerConfig::post_primary_tap_group_rows==tap::kRequiredWarpRows);

template<std::size_t N>
bool readPostTapWords(Player& player,std::uint32_t resource,std::uint64_t offset,
                      std::span<std::uint32_t,N> words) {
    std::vector<std::uint8_t> bytes;
    if (player.readbackDiagnosticBuffer(resource,offset,4u*words.size(),&bytes)!=Status::Success ||
        bytes.size()!=4u*words.size()) return false;
    for (std::size_t i=0;i<words.size();++i) words[i]=witness::word(bytes,4u*i);
    return true;
}

int readPostTapArm(const nw::package::Package& package,const PostSplitCue& cue,
                   std::span<const tap::Site> sites,bool warp,bool split,bool producer_only,
                   std::span<const tap::Role> roles,PostTapCapture& result) {
    using Mode=nw::player::PostSplitWitness;
    nw::player::PlayerConfig config;
    config.width=kWidth;
    config.height=kHeight;
    config.create_window=false;
    config.headless=true;
    config.allow_audio_package=true;
    config.allow_software_adapter=warp;
    config.diagnostic_software_adapter_only=warp;
    config.wait_for_gpu_each_frame=true;
    config.diagnostic_dispatch_cutoff=cue.instruction;
    config.diagnostic_post_split_witness=warp ? (producer_only?Mode::WarpTapProducer:Mode::WarpTapPrimary)
                                              : (producer_only?Mode::HardwareTapProducer:Mode::HardwareTapPrimary);
    if (split) config.diagnostic_post_split_instruction=cue.instruction;
    Player player(config);
    if (const auto rc=player.initialize(package);rc!=Status::Success)
        return graphicsFailure(player,"post_tap_initialize",rc,cue.tick,cue.segment);
    if (const auto rc=player.renderAtTick(cue.tick);rc!=Status::Success)
        return graphicsFailure(player,"post_tap_render",rc,cue.tick,cue.segment);
    for (std::size_t i=0;i<sites.size();++i) {
        const auto pixel=sites[i].pixel();
        auto& final=result.final_words[i];
        if (!readPostTapWords(player,2u,16u*pixel,std::span(final).first<4>()) ||
            !readPostTapWords(player,7u,tap::kNormalBase+12u*pixel,std::span(final).last<3>()))
            return graphicsFailure(player,"post_tap_image_readback",Status::ComputeVerificationFailed,cue.tick,cue.segment);
        if (producer_only) {
            auto& packet=result.packets[i];
            std::copy(final.begin(),final.end(),packet.begin());
            if (!readPostTapWords(player,7u,tap::kTagBase+4u*pixel,std::span(packet).last<1>()))
                return graphicsFailure(player,"post_tap_packet_readback",Status::ComputeVerificationFailed,cue.tick,cue.segment);
        }
        for (const auto role:roles) {
            auto& record=result.records[i][tap::RecordIndex(role)];
            if (!readPostTapWords(player,7u,tap::RecordOffset(i,role),std::span(record)))
                return graphicsFailure(player,"post_tap_record_readback",Status::ComputeVerificationFailed,cue.tick,cue.segment);
        }
    }
    result.adapter=postAdapter(player);
    return static_cast<int>(player.shutdown());
}

bool applyPostTap(Media& media,const PostSplitCue& cue,const char* mode,
                  unsigned expected_primary,unsigned expected_shade) {
    unsigned primary=0,shade=0;
    for (const auto& change:nw21probe::changes) {
        if (std::strcmp(change.mode,mode)!=0) continue;
        if (change.id==cue.shader) ++primary;
        else if (change.id==1u) ++shade;
        else return false;
    }
    return primary==expected_primary && shade==expected_shade && applyProbe(media,mode);
}

template<std::size_t N>
void logPostTapWords(const std::array<std::uint32_t,N>& words) {
    for (std::size_t i=0;i<N;++i)
        std::printf("%s%08x",i==0u?"":",",static_cast<unsigned>(words[i]));
}
void logPostTapPair(const tap::Site& site,const tap::FinalWords& fused,const tap::FinalWords& split) {
    std::printf("x:%u y:%u fused:",site.x,site.y);
    logPostTapWords(fused);
    std::fputs(" split:",stdout);
    logPostTapWords(split);
    std::putchar('\n');
}
void logPostTapRecord(const char* tier,const tap::Site& site,tap::Role role,const tap::Record& record) {
    std::printf("NW21_POST_TAP_RECORD=tier:%s x:%u y:%u role:%s words:",
                tier,site.x,site.y,kTapRoleNames[tap::RecordIndex(role)]);
    logPostTapWords(record);
    std::putchar('\n');
}
void logPostTapGate(const char* tier,const char* status,const char* reason) {
    std::printf("NW21_POST_TAP_GATE=tier:%s status:%s reason:%s\n",tier,status,reason);
}

int verifyPostTaps(Media& media,const PostSplitCue& cue,bool warp) {
    constexpr auto refused="refused",accepted="accepted",not_applicable="not_applicable";
    const bool aa=cue.segment==9u;
    const auto sites=aa ? std::span<const tap::Site>(tap::kAA) : std::span<const tap::Site>(tap::kAB);
    const auto scope=warp?"warp":"hardware";
    const auto stem=std::string(cue.key);
    const auto originals=media.loaded.package.shaders;
    auto load=[&](const std::string& mode,unsigned primary,unsigned shade) {
        media.loaded.package.shaders=originals;
        return applyPostTap(media,cue,mode.c_str(),primary,shade);
    };
    const auto invalid=static_cast<int>(Status::PackageValidationFailed);
    const auto capture=[&](bool split,bool producer,std::span<const tap::Role> roles,
                           PostTapCapture& result) {
        return readPostTapArm(media.loaded.package,cue,sites,warp,split,producer,roles,result);
    };

    PostTapCapture plain_fused,plain_split,plain_packet;
    if (!load("post-baseline",0u,0u)) return invalid;
    if (const int rc=capture(false,false,{},plain_fused)) return rc;
    if (!load(stem+"-split",1u,1u)) return invalid;
    if (const int rc=capture(true,false,{},plain_split)) return rc;
    const auto& adapter=plain_fused.adapter;
    if (plain_split.adapter!=adapter) return static_cast<int>(Status::ComputeVerificationFailed);
    std::printf("NW21_POST_TAP_ADAPTER=scope:%s vendor:%04X device:%04X driver:%s\n",
                scope,adapter.vendor,adapter.device,adapter.driver.empty()?"unknown":adapter.driver.c_str());
    bool historical=adapter.vendor==0x10deu && adapter.device==0x2c05u && adapter.driver=="32.0.16.1088";
    for (std::size_t i=0;i<sites.size();++i) {
        std::printf("NW21_POST_TAP_WITNESS=cue:%s tick:%u ",cue.key,cue.tick);
        logPostTapPair(sites[i],plain_fused.final_words[i],plain_split.final_words[i]);
        historical=historical && tap::Reproduced(sites[i],plain_fused.final_words[i],plain_split.final_words[i]);
    }
    const auto log_result=[&](const char* input,const char* arith) {
        const auto historical_state=warp?"software_control":historical?"matched":"not_reproduced";
        std::printf("NW21_POST_TAP_RESULT=cue:%s tick:%u scope:%s original_witness:%s inputs:%s arithmetic:%s\n",
                    cue.key,cue.tick,scope,historical_state,input,arith);
    };
    if (!warp && !historical) {
        logPostTapGate("inputs",refused,"original_witness_mismatch");
        logPostTapGate("arithmetic",not_applicable,"inputs_refused");
        log_result(refused,not_applicable);
        return 0;
    }

    // The actual producer stores are sampled with the original split shader,
    // after its UAV barrier and before the consumer is dispatched. Preserve
    // that original producer separately for the arithmetic-only consumer.
    const auto primary=std::find_if(media.loaded.package.shaders.begin(),media.loaded.package.shaders.end(),
        [&cue](const auto& shader){return shader.shader_id==cue.shader;});
    if (primary==media.loaded.package.shaders.end()) return invalid;
    const auto pinned_producer=*primary;
    if (const int rc=capture(true,true,{},plain_packet)) return rc;
    PostTapCapture tapped_fused,tapped_split,tapped_packet;
    if (!load(stem+"-fused-tap",1u,0u)) return invalid;
    if (const int rc=capture(false,false,kTapFusedRole,tapped_fused)) return rc;
    if (!load(stem+"-split-tap",1u,1u)) return invalid;
    if (const int rc=capture(true,false,kTapSplitRoles,tapped_split)) return rc;
    if (const int rc=capture(true,true,kTapProducerRole,tapped_packet)) return rc;
    if (plain_packet.adapter!=adapter || tapped_fused.adapter!=adapter ||
        tapped_split.adapter!=adapter || tapped_packet.adapter!=adapter)
        return static_cast<int>(Status::ComputeVerificationFailed);
    for (std::size_t i=0;i<sites.size();++i) {
        std::fputs("NW21_POST_TAP_REPLAY=tier:inputs ",stdout);
        logPostTapPair(sites[i],tapped_fused.final_words[i],tapped_split.final_words[i]);
    }

    const auto input_reason=[&]() -> const char* {
        if (plain_fused.final_words!=tapped_fused.final_words || plain_split.final_words!=tapped_split.final_words)
            return "output_observer_effect";
        if (plain_packet.packets!=tapped_packet.packets) return "packet_observer_effect";
        for (std::size_t i=0;i<sites.size();++i) {
            const auto& site=sites[i];
            const auto& f=tapped_fused.records[i][tap::RecordIndex(tap::Role::Fused)];
            const auto& p=tapped_split.records[i][tap::RecordIndex(tap::Role::Producer)];
            const auto& c=tapped_split.records[i][tap::RecordIndex(tap::Role::Consumer)];
            const auto& q=tapped_packet.records[i][tap::RecordIndex(tap::Role::Producer)];
            if (!tap::ValidRecord(f,i,site,tap::Role::Fused,tap::Tier::Inputs) ||
                !tap::ValidRecord(p,i,site,tap::Role::Producer,tap::Tier::Inputs) ||
                !tap::ValidRecord(c,i,site,tap::Role::Consumer,tap::Tier::Inputs) ||
                !tap::ValidRecord(q,i,site,tap::Role::Producer,tap::Tier::Inputs) ||
                f[11]!=tapped_fused.final_words[i][3] || c[11]!=tapped_split.final_words[i][3])
                return "invalid_record";
            if (p!=q) return "producer_record_changed";
        }
        return nullptr;
    }();
    if (input_reason) {
        logPostTapGate("inputs",refused,input_reason);
        logPostTapGate("arithmetic",not_applicable,"inputs_refused");
        log_result(refused,not_applicable);
        return 0;
    }
    logPostTapGate("inputs",accepted,"qualified");
    for (std::size_t i=0;i<sites.size();++i) {
        std::printf("NW21_POST_TAP_PACKET=x:%u y:%u words:",sites[i].x,sites[i].y);
        logPostTapWords(plain_packet.packets[i]);
        std::putchar('\n');
        for (const auto role:tap::kRoles) {
            const auto j=tap::RecordIndex(role);
            logPostTapRecord("inputs",sites[i],role,role==tap::Role::Fused?tapped_fused.records[i][j]:tapped_split.records[i][j]);
        }
    }
    if (!aa || !tap::SameDirectInputs(tapped_fused.records[0][0],tapped_split.records[0][2])) {
        logPostTapGate("arithmetic",not_applicable,aa?"input_disagreement":"not_aa");
        log_result(accepted,not_applicable);
        return 0;
    }

    PostTapCapture arith_fused,arith_split;
    if (!load(stem+"-fused-arith",1u,0u)) return invalid;
    if (const int rc=capture(false,false,kTapFusedRole,arith_fused)) return rc;
    if (!load(stem+"-split-arith",0u,1u)) return invalid;
    const auto arith_primary=std::find_if(media.loaded.package.shaders.begin(),media.loaded.package.shaders.end(),
        [&cue](const auto& shader){return shader.shader_id==cue.shader;});
    if (arith_primary==media.loaded.package.shaders.end()) return invalid;
    *arith_primary=pinned_producer;
    if (const int rc=capture(true,false,kTapConsumerRole,arith_split)) return rc;
    if (arith_fused.adapter!=adapter || arith_split.adapter!=adapter)
        return static_cast<int>(Status::ComputeVerificationFailed);
    std::fputs("NW21_POST_TAP_REPLAY=tier:arithmetic ",stdout);
    logPostTapPair(sites[0],arith_fused.final_words[0],arith_split.final_words[0]);
    const auto& f=arith_fused.records[0][0];
    const auto& c=arith_split.records[0][2];
    const char* arith_reason=nullptr;
    if (plain_fused.final_words!=arith_fused.final_words || plain_split.final_words!=arith_split.final_words)
        arith_reason="output_observer_effect";
    else if (!tap::ValidRecord(f,0u,sites[0],tap::Role::Fused,tap::Tier::Arithmetic) ||
             !tap::ValidRecord(c,0u,sites[0],tap::Role::Consumer,tap::Tier::Arithmetic) ||
             !tap::ValidArithmetic(f,arith_fused.final_words[0]) ||
             !tap::ValidArithmetic(c,arith_split.final_words[0]) ||
             !tap::SameDirectInputs(f,tapped_fused.records[0][0]) ||
             !tap::SameDirectInputs(c,tapped_split.records[0][2]))
        arith_reason="invalid_record";
    if (arith_reason) {
        logPostTapGate("arithmetic",refused,arith_reason);
        log_result(accepted,refused);
    } else {
        logPostTapGate("arithmetic",accepted,"qualified");
        logPostTapRecord("arithmetic",sites[0],tap::Role::Fused,f);
        logPostTapRecord("arithmetic",sites[0],tap::Role::Consumer,c);
        log_result(accepted,accepted);
    }
    return 0;
}

int verifyPostABPacket(Media& media,bool warp) {
    const auto& cue=postSplitCues[1];
    constexpr auto sites=std::span<const tap::Site>(tap::kAB);
    constexpr auto depth_index=1u;
    constexpr auto abi_depth_word=3u; // fourth word of the producer's image UAV
    constexpr auto boundary_site=sites.subspan(depth_index,1u);
    static_assert(boundary_site.front().x==8u && boundary_site.front().y==2u &&
                  boundary_site.front().channel==abi_depth_word);

    // Reject alternative builds before any capture. applyPostSplit compares
    // the embedded source and replacement bytes to this pinned descriptor.
    constexpr const char* package_sha="cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af";
    constexpr const char* producer_sha="d68a36dca6d7f0b079d5836cfa3ea3a4c00e6bdf658208b19b79091f4a3d5f54";
    constexpr const char* consumer_sha="de29680e0d637f0e332ae56c79ec1572a2a0d0982f6e62905f3e71f63b0edfeb";
    const auto invalid=static_cast<int>(Status::PackageValidationFailed);
    if (media.loaded.package_sha256!=package_sha ||
        !applyPostSplit(media,cue,"post-baseline",false)) return invalid;
    for (const auto& change:nw21probe::changes) {
        if (std::strcmp(change.mode,"post-ab-split")!=0) continue;
        const char* expected=change.id==cue.shader ? producer_sha : change.id==1u ? consumer_sha : nullptr;
        if (!expected || std::strcmp(change.replaced,expected)!=0) return invalid;
    }

    const auto& package=media.loaded.package;
    PostTapCapture fused,split_before,boundary_first,boundary_second,split_after;
    if (const auto rc=readPostTapArm(package,cue,sites,warp,false,false,{},fused);rc!=0) return rc;
    if (!applyPostSplit(media,cue,"post-ab-split",true)) return invalid;
    if (const auto rc=readPostTapArm(package,cue,sites,warp,true,false,{},split_before);rc!=0) return rc;
    // Each call starts a new player. Producer-only keeps the original
    // dispatch and its barriers but stops before the consumer can overwrite
    // the packet. No shader taps or copies inserted into the full split arm.
    if (const auto rc=readPostTapArm(package,cue,boundary_site,warp,true,true,{},boundary_first);rc!=0)
        return rc;
    if (const auto rc=readPostTapArm(package,cue,boundary_site,warp,true,true,{},boundary_second);rc!=0)
        return rc;
    if (const auto rc=readPostTapArm(package,cue,sites,warp,true,false,{},split_after);rc!=0) return rc;

    const auto& adapter=fused.adapter;
    const auto scope=warp?"warp":"hardware";
    const bool same_adapters=split_before.adapter==adapter && boundary_first.adapter==adapter &&
        boundary_second.adapter==adapter && split_after.adapter==adapter;
    const bool expected_adapter=warp ? adapter.vendor==0x1414u && adapter.device==0x008cu
        : adapter.vendor==0x10deu && adapter.device==0x2c05u && adapter.driver=="32.0.16.1088";
    bool historical=same_adapters && expected_adapter;
    std::printf("NW21_POST_PACKET_ADAPTER=scope:%s vendor:%04X device:%04X driver:%s\n",
                scope,adapter.vendor,adapter.device,adapter.driver.empty()?"unknown":adapter.driver.c_str());
    for (std::size_t i=0;i<sites.size();++i) {
        const auto& first=split_before.final_words[i];
        const auto& last=split_after.final_words[i];
        const auto& original=fused.final_words[i];
        historical=historical && tap::Reproduced(sites[i],original,first) &&
            tap::Reproduced(sites[i],original,last);
        std::printf("NW21_POST_PACKET_WITNESS=x:%u y:%u fused:",sites[i].x,sites[i].y);
        logPostTapWords(original);
        std::fputs(" split_before:",stdout);
        logPostTapWords(first);
        std::fputs(" split_after:",stdout);
        logPostTapWords(last);
        std::putchar('\n');
    }
    const auto& first=boundary_first.packets.front();
    const auto& second=boundary_second.packets.front();
    const char* refusal=nullptr;
    if (!same_adapters || !expected_adapter) refusal="adapter_mismatch";
    else if (split_before.final_words!=split_after.final_words) refusal="split_control_changed";
    else if (!warp && !historical) refusal="original_witness_mismatch";
    else if (first!=second) refusal="producer_packet_changed";
    if (!refusal) {
        std::printf("NW21_POST_PACKET_BOUNDARY=x:%u y:%u first:",boundary_site.front().x,boundary_site.front().y);
        logPostTapWords(first);
        std::fputs(" second:",stdout);
        logPostTapWords(second);
        std::putchar('\n');
        std::printf("NW21_POST_PACKET_DEPTH=x:%u y:%u before:%08x repeat:%08x\n",
                    boundary_site.front().x,boundary_site.front().y,
                    static_cast<unsigned>(first[abi_depth_word]),static_cast<unsigned>(second[abi_depth_word]));
    }
    std::printf("NW21_POST_PACKET_RESULT=cue:%s tick:%u scope:%s original_witness:%s status:%s reason:%s\n",
                cue.key,cue.tick,scope,warp?"software_control":historical?"matched":"not_reproduced",
                refusal?"refused":"accepted",refusal?refusal:"qualified");
    return 0;
}

int readPostStage(const nw::package::Package& package,const PostSplitCue& cue,
                  const witness::Stage& stage,bool split,PostSamples& samples,PostAdapter& adapter) {
    nw::player::PlayerConfig config;
    config.width=kWidth;
    config.height=kHeight;
    config.create_window=false;
    config.headless=true;
    config.allow_audio_package=true;
    config.wait_for_gpu_each_frame=true;
    config.diagnostic_dispatch_cutoff=stage.instruction;
    config.diagnostic_post_split_witness=nw::player::PostSplitWitness::HardwareStagePrefix;
    if (split) config.diagnostic_post_split_instruction=cue.instruction;
    Player player(config);
    if (const auto rc=player.initialize(package);rc!=Status::Success)
        return graphicsFailure(player,"post_stage_initialize",rc,cue.tick,cue.segment);
    if (const auto rc=player.renderAtTick(cue.tick);rc!=Status::Success)
        return graphicsFailure(player,"post_stage_render",rc,cue.tick,cue.segment);
    for (std::size_t i=0;i<samples.size();++i) {
        const auto& range=stage.ranges[i];
        if (!range.id) continue;
        const auto rc=player.readbackDiagnosticBuffer(range.id,range.offset,range.size(),&samples[i]);
        if (rc!=Status::Success || samples[i].size()!=range.size())
            return graphicsFailure(player,"post_stage_readback",rc==Status::Success
                ? Status::ComputeVerificationFailed : rc,cue.tick,cue.segment);
    }
    adapter=postAdapter(player);
    return static_cast<int>(player.shutdown());
}

std::optional<bool> comparePostStage(const witness::Stage& stage,const PostSamples& ordinary,
                                     const PostSamples& split) {
    std::array<std::array<witness::Channel,4>,2> rows{};
    bool exact=true;
    for (std::size_t i=0;i<stage.ranges.size();++i) {
        const auto& range=stage.ranges[i];
        if (range.channels==0u) continue;
        if (ordinary[i].size()!=range.size()||split[i].size()!=range.size()) return {};
        if (ordinary[i]==split[i]) continue;
        const auto diff=witness::CompareRange(range,ordinary[i],split[i]);
        if (!diff) return {};
        rows[i]=*diff;
        exact=false;
    }
    std::printf("NW21_POST_STAGE_CHECK=stage:%s instruction:%u exact:%u\n",
                stage.key,stage.instruction,exact?1u:0u);
    if (!exact) for (std::size_t i=0;i<stage.ranges.size();++i) {
        const auto& range=stage.ranges[i];
        // Include accurate nonfinite counts in otherwise equal banks too.
        if (range.channels!=0u && ordinary[i]==split[i]) {
            const auto equal=witness::CompareRange(range,ordinary[i],split[i]);
            if (!equal) return {};
            rows[i]=*equal;
        }
        for (std::uint32_t c=0;c<range.channels;++c) {
            const auto& row=rows[i][c];
            const auto x=row.first==witness::no_pixel ? -1 : static_cast<int>(row.first%range.width);
            const auto y=row.first==witness::no_pixel ? -1 : static_cast<int>(row.first/range.width);
            std::printf("NW21_POST_STAGE_COMPONENT=bank:%s component:%s count:%zu nonfinite:%zu "
                "x:%d y:%d ordinary:%08x split:%08x max_ulp:%u\n",
                range.key,range.names[c],row.differences,row.nonfinite,x,y,
                static_cast<unsigned>(row.original),static_cast<unsigned>(row.split),
                static_cast<unsigned>(row.max_finite_ulp));
        }
    }
    return exact;
}

void logPostResult(const PostSplitCue& cue,const char* scope,const char* stage,
                   std::uint32_t instruction,std::size_t passed,bool exact) {
    std::printf("NW21_POST_STAGE_RESULT=cue:%s tick:%u scope:%s stage:%s instruction:%u "
                "passed:%zu exact:%u\n",cue.key,cue.tick,scope,stage,instruction,passed,exact?1u:0u);
}

void logPostPlan(const PostSplitCue& cue,std::span<const witness::Stage> stages) {
    for (const auto& stage:stages) for (const auto& range:stage.ranges) {
        if (range.channels==0u) continue;
        std::printf("NW21_POST_STAGE_PLAN=cue:%s stage:%s instruction:%u bank:%s resource:%u "
                    "offset:%llu width:%u height:%u components:",cue.key,stage.key,stage.instruction,
                    range.key,range.id,static_cast<unsigned long long>(range.offset),range.width,range.height);
        for (std::uint32_t c=0;c<range.channels;++c)
            std::printf("%s%s",c==0u?"":",",range.names[c]);
        std::putchar('\n');
    }
}

int verifyPostStages(Media& media,const PostSplitCue& cue) {
    const auto mode=std::string(cue.key)+"-split";
    if (!applyPostSplit(media,cue,"post-baseline",false))
        return static_cast<int>(Status::PackageValidationFailed);
    const auto ordinary=media.loaded.package;
    if (!applyPostSplit(media,cue,mode.c_str(),true))
        return static_cast<int>(Status::PackageValidationFailed);
    const auto& split=media.loaded.package;
    const auto stages=cue.segment==9u ? std::span<const witness::Stage>(witness::aa)
                                     : std::span<const witness::Stage>(witness::ab);
    PostAdapter expected;
    std::size_t passed=0;
    for (const auto& stage:stages) {
        std::printf("NW21_POST_STAGE_BEGIN=stage:%s instruction:%u tick:%u\n",
                    stage.key,stage.instruction,cue.tick);
        std::fflush(stdout);
        PostSamples a,b;
        PostAdapter first,second;
        if (const auto rc=readPostStage(ordinary,cue,stage,false,a,first);rc!=0) return rc;
        if (const auto rc=readPostStage(split,cue,stage,true,b,second);rc!=0) return rc;
        if (first!=second || (passed!=0u && first!=expected))
            return static_cast<int>(Status::ComputeVerificationFailed);
        if (passed==0u) {
            expected=first;
            logPostAdapter("post-baseline",first);
            logPostAdapter(mode.c_str(),second);
        }
        const auto exact=comparePostStage(stage,a,b);
        if (!exact) return static_cast<int>(Status::ComputeVerificationFailed);
        if (!*exact) {
            logPostResult(cue,"raw",stage.key,stage.instruction,passed,false);
            return 0;
        }
        ++passed;
    }
    logPostResult(cue,"raw","raw_ladder_exact",stages.back().instruction,passed,true);
    return 0;
}

int verifyPostDisplay(Media& media,const PostSplitCue& cue,nw::platform::Win32Window& window) {
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    ShowWindow(hwnd,SW_SHOW);
    SetForegroundWindow(hwnd);
    const auto mode=std::string(cue.key)+"-split";
    PostSamples a,b;
    PostAdapter expected;
    for (const bool split:{false,true}) {
        const auto* arm=split?mode.c_str():"post-baseline";
        if (!applyPostSplit(media,cue,arm,split))
            return static_cast<int>(Status::PackageValidationFailed);
        nw::player::PlayerConfig config;
        config.width=kWidth;
        config.height=kHeight;
        config.presentation_window=hwnd;
        config.allow_audio_package=true;
        config.wait_for_gpu_each_frame=true;
        if (split) config.diagnostic_post_split_instruction=cue.instruction;
        Player player(config);
        if (const auto rc=player.initialize(media.loaded.package);rc!=Status::Success)
            return graphicsFailure(player,"post_display_initialize",rc,cue.tick,cue.segment);
        if (!window.PumpMessages() || escape(hwnd) || GetForegroundWindow()!=hwnd)
            return static_cast<int>(Status::PresentationOccluded);
        if (const auto rc=present(player,hwnd,cue.tick);rc!=Status::Success)
            return graphicsFailure(player,"post_display_present",rc,cue.tick,cue.segment);
        auto& pixels=split?b[0]:a[0];
        if (!reportNative(player,hwnd,cue.tick,media.loaded.package_sha256) ||
            player.readbackDisplayOutput(&pixels)!=Status::Success || pixels.size()!=witness::display.size())
            return static_cast<int>(Status::ComputeVerificationFailed);
        const auto adapter=postAdapter(player);
        if (split && adapter!=expected) return static_cast<int>(Status::ComputeVerificationFailed);
        expected=adapter;
        logPostAdapter(arm,adapter);
        if (const auto rc=player.shutdown();rc!=Status::Success)
            return graphicsFailure(player,"post_display_shutdown",rc,cue.tick,cue.segment);
    }
    const auto stage=witness::capture("display_rgba8",cue.present_instruction,witness::display);
    const auto exact=comparePostStage(stage,a,b);
    if (!exact) return static_cast<int>(Status::ComputeVerificationFailed);
    logPostResult(cue,"display",stage.key,stage.instruction,0u,*exact);
    return 0;
}

int verifyHeightFrames(Player& player, nw::platform::Win32Window& window, const Media& media,
                       std::span<const std::uint32_t> sequence,const char* label) {
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    std::vector<std::uint8_t> pixels;
    for (std::size_t i=0;i<sequence.size();++i) {
        const auto tick=sequence[i];
        if (!window.PumpMessages() || escape(hwnd) || GetForegroundWindow()!=hwnd)
            return static_cast<int>(Status::PresentationOccluded);
        const auto code=present(player,hwnd,tick);
        if (code!=Status::Success) return graphicsFailure(player,"break_parity",code,tick,kSegmentCount);
        if ((i==0 && !reportNative(player,hwnd,tick,media.loaded.package_sha256)) ||
            player.readbackDisplayOutput(&pixels)!=Status::Success ||
            pixels.size()!=kProfile.w*kProfile.h*4u)
            return static_cast<int>(Status::ComputeVerificationFailed);
        std::printf("%s=index:%zu tick:%u rgba8_sha256:%s\n",
                    label,i,tick,nw::package::Sha256Hex(pixels).c_str());
    }
    return static_cast<int>(player.shutdown());
}

int verifyBreakFrames(Player& player, nw::platform::Win32Window& window, const Media& media) {
    constexpr std::array<std::uint32_t,7> sequence{
        4'608'010u,4'608'011u,breakTicks[0],breakTicks[1],6'418'299u,6'418'300u,breakTicks[0]};
    return verifyHeightFrames(player,window,media,sequence,"NW21_BREAK_HASH");
}

int heightStageWitness(Media& media, std::uint32_t tick, bool vertices, bool warp,
                       std::uint32_t cutoff=486u,std::size_t cue=8u) {
    nw::player::PlayerConfig config;
    config.width=kWidth;
    config.height=kHeight;
    config.create_window=false;
    config.headless=true;
    config.allow_audio_package=true;
    config.allow_software_adapter=warp;
    config.diagnostic_software_adapter_only=warp;
    config.diagnostic_dispatch_cutoff=cutoff; // selected CSMain; later passes are inactive
    config.wait_for_gpu_each_frame=true;
    Player player(config);
    if (const auto status=player.initialize(media.loaded.package);status!=Status::Success)
        return graphicsFailure(player,"height_witness_initialize",status,tick,cue);
    if (const auto status=player.renderAtTick(tick);status!=Status::Success)
        return graphicsFailure(player,"height_witness_render",status,tick,cue);

    std::vector<std::uint8_t> pixels;
    const auto& adapter=player.queried_capabilities();
    if (vertices) {
        constexpr std::size_t count=65u*65u;
        if (player.readbackDiagnosticBuffer(2u,0u,count*16u,&pixels)!=Status::Success || pixels.size()!=count*16u)
            return static_cast<int>(Status::ComputeVerificationFailed);
        std::size_t mismatched=0, first=count, nonzero=0;
        std::array<std::uint32_t,4> sample{};
        for (std::size_t i=0;i<count;++i) {
            const auto offset=i*4u;
            const std::array v{word(pixels,offset),word(pixels,offset+1u),
                               word(pixels,offset+2u),word(pixels,offset+3u)};
            if (((v[0]|v[1])&0x7fffffffu)!=0u) ++nonzero;
            if (v[0]!=v[2] || v[1]!=v[3]) {
                ++mismatched;
                if (first==count) {first=i;sample=v;}
            }
        }
        if (nonzero<count/2u) return static_cast<int>(Status::ComputeVerificationFailed);
        std::printf("NW21_HEIGHT_WITNESS=tick:%u vertices:%zu mismatched:%zu first:%zu nonzero_reference:%zu "
                    "expected_pos:%08x expected_neg:%08x cached_pos:%08x cached_neg:%08x vendor:%04x device:%04x software_only:%u\n",
            tick,count,mismatched,first,nonzero,sample[0],sample[1],sample[2],sample[3],
            static_cast<unsigned>(adapter.vendor_id),static_cast<unsigned>(adapter.device_id),warp?1u:0u);
    } else {
        const auto count=kProfile.w*kProfile.h;
        if (player.readbackPresentedOutput(&pixels)!=Status::Success || pixels.size()!=count*16u)
            return static_cast<int>(Status::ComputeVerificationFailed);
        const auto all=nw::package::Sha256Hex(pixels);
        std::vector<std::uint8_t> depths(count*4u), normals;
        for (std::size_t i=0;i<count;++i)
            std::memcpy(depths.data()+4u*i,pixels.data()+16u*i+12u,4u);
        // The cue/scratch lifetime proof binds the 688-byte c_break
        // geometry prefix before anything is compiled into this artifact.
        if (player.readbackDiagnosticBuffer(7u,688u,count*12u,&normals)!=Status::Success ||
            normals.size()!=count*12u) return static_cast<int>(Status::ComputeVerificationFailed);
        std::printf("NW21_PRIMARY_WITNESS=tick:%u fp32_rgba_sha256:%s depth_sha256:%s normal_sha256:%s vendor:%04x device:%04x\n",
            tick,all.c_str(),nw::package::Sha256Hex(depths).c_str(),nw::package::Sha256Hex(normals).c_str(),
            static_cast<unsigned>(adapter.vendor_id),static_cast<unsigned>(adapter.device_id));
    }
    return static_cast<int>(player.shutdown());
}

#endif

struct PresentStep { std::uint64_t tick; std::size_t cue; LONGLONG qpc; };

int verifyGraphics(Player& player, nw::platform::Win32Window& window,
                   std::size_t selection) {
    const auto hwnd = static_cast<HWND>(window.NativeHandle());
    std::uint64_t lastSample = 0;
    std::size_t lastSegment = kSegmentCount;
    // The whole-film check executes both sides of each authored cut in the
    // same presenter, including the last actual picture and any historical
    // coda if declared. A numeric selection remains
    // a focused first-frame probe at that exact global clock.
    const std::size_t first = selection < kSegmentCount ? selection : 0u;
    const std::size_t end = selection < kSegmentCount ? selection + 1u : kSegmentCount;
    for (std::size_t i = first; i < end; ++i) {
        const auto begin = segmentBegin(i);
        const auto last = segmentEnd(i) - 1u;
        const std::array<std::uint32_t, 2> samples{begin, last};
        const auto sampleCount = selection >= kSegmentCount && last > begin ? 2u : 1u;
        for (std::size_t j = 0; j < sampleCount; ++j) {
            lastSample = samples[j];
            lastSegment = i;
            if (!window.PumpMessages() || escape(hwnd)) {
                std::fputs("NW20_VERIFY_GRAPHICS=cancelled\n", stderr);
                return static_cast<int>(Status::PresentationFailed);
            }
            const auto code = present(player, hwnd, lastSample);
            if (code != Status::Success)
                return graphicsFailure(player, "verify_frame", code, lastSample, i);
            std::printf("NW20_VERIFIED_GRAPHICS=cue:%zu name:\"%s\" local_tick:%u presented:1 global_tick:%llu\n",
                        i, segmentName(i), localTick(i, lastSample),
                        static_cast<unsigned long long>(lastSample));
            std::fflush(stdout);
        }
    }
    const auto retired = player.shutdown();
    if (retired != Status::Success)
        return graphicsFailure(player, "verify_shutdown", retired, lastSample, lastSegment);
    std::printf("NW20_VERIFY_GRAPHICS=success audio_endpoint=not_opened presentations=%llu\n",
                static_cast<unsigned long long>(player.frames_presented()));
    return 0;
}

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
#include "nw23_dxr_cli.inl"
#endif
int play(Player& player, nw::platform::Win32Window& window, const Media& media, bool sampleCadence=false
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
         , const DxrMedia* comparison=nullptr, bool ray=false
#endif
) {
    const auto hwnd = static_cast<HWND>(window.NativeHandle());
    // Capture only after successful app Presents. No printing or blocking
    // GPU timestamp queries in the render loop. Not display scanout timing.
    std::vector<PresentStep> history;
    LARGE_INTEGER qpcFrequency{}, qpc{};
    if (sampleCadence) {
        if (!QueryPerformanceFrequency(&qpcFrequency) || qpcFrequency.QuadPart<=0) return static_cast<int>(Status::ComputeVerificationFailed);
        history.reserve(262144u);
    }
    cube::PlaybackCursor<Cue> cursor(kSchedule, scoreEnd, presentationEnd, media.closingCaption, kGraphCoda);
    const auto first = cursor.plan(0);
    if (first.step != cube::Step::Frame)
        return static_cast<int>(Status::PackageValidationFailed);
    const auto code = present(player, hwnd, 0);
    if (code != Status::Success) return graphicsFailure(player, "initial_frame", code, 0, 0);
    if (!reportNative(player,hwnd,0,media.loaded.package_sha256))
        return static_cast<int>(Status::PresentationFailed);
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (comparison && !reportDxrFrame(player,*comparison,first.segment,0u,ray,true))
        return static_cast<int>(Status::ComputeVerificationFailed);
#endif
    if (!cursor.accept(0, first.segment)) return static_cast<int>(Status::ComputeVerificationFailed);
    std::printf("NW20_PRESENTED_CUE=cue:0 name:\"%s\" tick:0\n", segmentName(0));
    std::fflush(stdout);

    nw::audio::WasapiOutput audio;
    std::printf("NW20_AUDIO_FORMAT=NWAS%u NW20_SCORE_SHA256=%s\n",media.song.version,scoreSha256);
    if (!audio.start(media.song)) {
        std::fputs("NW20_PLAYBACK=audio_start_failed\n", stderr);
        return kAudioStartFailed;
    }
    std::uint64_t observed = 0, drawn = 0;
    std::size_t segment = 0;
    int result = 0;
    const char* outcome = "window_closed";
    for (;;) {
        if (!window.PumpMessages()) break;
        if (escape(hwnd)) {
            outcome = "escape";
            break;
        }
        observed = audio.now_ticks();
        if (audio.failed()) {
            outcome = "audio_failed";
            result = kAudioFailed;
            break;
        }
        const auto next = cursor.plan(observed);
        if (next.step == cube::Step::Natural) {
            outcome = "natural";
            break;
        }
        if (next.step != cube::Step::Frame) {
            outcome = next.step == cube::Step::Skipped ? "skipped" :
                      next.step == cube::Step::MissedCaption ? "missed_closing_caption" :
                      next.step == cube::Step::ClockReversed ? "clock_reversed" :
                      "invalid_timeline";
            std::fprintf(stderr, "NW20_TIMELINE_FAILURE=%s next_cue:%zu tick:%llu\n",
                         outcome, next.segment, static_cast<unsigned long long>(observed));
            result = static_cast<int>(Status::ComputeVerificationFailed);
            break;
        }
        if (observed == drawn) { Sleep(1); continue; }
        const auto frame = present(player, hwnd, observed);
        if (player.window_closed() || IsWindow(hwnd) == FALSE) break;
        if (frame != Status::Success) {
            outcome = frame == Status::PresentationOccluded ? "occluded" : "graphics_failed";
            result = graphicsFailure(player, "active_frame", frame, observed, next.segment);
            break;
        }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
        if (comparison && !reportDxrFrame(player,*comparison,next.segment,observed,ray,segment!=next.segment)) {
            outcome="incorrect_dispatched_backend";
            result=static_cast<int>(Status::ComputeVerificationFailed);
            break;
        }
#endif
        if (!cursor.accept(observed, next.segment)) {
            outcome = "presentation_receipt_mismatch";
            result = static_cast<int>(Status::ComputeVerificationFailed);
            break;
        }
        if (sampleCadence) {
            if (GetForegroundWindow()!=hwnd || !QueryPerformanceCounter(&qpc) ||
                history.size()>=history.capacity()) {
                result=static_cast<int>(Status::ComputeVerificationFailed);
                outcome="cadence_capture_incomplete";
                break;
            }
            history.push_back({observed,next.segment,qpc.QuadPart});
        }
        drawn = observed;
        if (segment != next.segment) {
            segment = next.segment;
            std::printf("NW20_PRESENTED_CUE=cue:%zu name:\"%s\" tick:%llu\n",
                        segment, segmentName(segment), static_cast<unsigned long long>(drawn));
            std::fflush(stdout);
        }
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (comparison && !result && std::strcmp(outcome,"natural")!=0)
        result=static_cast<int>(Status::ComputeVerificationFailed);
#endif
    audio.stop();
    const auto retired = player.shutdown();
    if (retired != Status::Success && result == 0) {
        outcome = "graphics_shutdown_failed";
        result = graphicsFailure(player, "playback_shutdown", retired, observed, segment);
    }
    if (sampleCadence) {
        std::printf("NW21_CADENCE=app_present_return qpc_frequency:%lld count:%zu\n",
                    static_cast<long long>(qpcFrequency.QuadPart),history.size());
        for (const auto& step:history)
            std::printf("NW21_APP_PRESENT=%llu,%zu,%lld\n",static_cast<unsigned long long>(step.tick),step.cue,
                        static_cast<long long>(step.qpc));
    }
    const auto underruns = audio.observed_underruns();
    const auto discontinuities = audio.clock_discontinuities();
    if (std::strcmp(outcome, "natural") == 0 && (underruns || discontinuities || audio.failed())) {
        outcome = "audio_discontinuous";
        result = kAudioFailed;
    }
    std::printf("NW20_PLAYBACK=%s tick:%llu visible_cues:%zu coda:%u "
                "presentation_end_tick:%u closing_caption_presented:%u\n", outcome,
                static_cast<unsigned long long>(observed),
                (std::min)(cursor.presented_segments(), kSceneCount),
                cursor.presented_segments() > kSceneCount ? 1u : 0u, presentationEnd,
                cursor.caption_presented() ? 1u : 0u);
    std::printf("NW20_LAST_CUE=%zu AUDIO_UNDERRUNS=%llu AUDIO_CLOCK_DISCONTINUITIES=%llu\n",
                (std::min)(segment, kSceneCount - 1u), static_cast<unsigned long long>(underruns),
                static_cast<unsigned long long>(discontinuities));
    return result;
}
#ifdef NW21_WHOLE_UHD_BATCH
#include "whole_uhd_batch.inl"
#endif
} // namespace

int main(int argc, char** argv) {
    const bool shippingCadence=kHeight==2160u && argc==2 && std::strcmp(argv[1],"--playback-cadence")==0;
#ifdef NW_GENERIC_FILM
    if (argc == 2 && std::strcmp(argv[1],"--verify-transport") == 0) {
        Media media;
        return loadMedia(media) ? verifyTransport(media) : static_cast<int>(Status::PackageValidationFailed);
    }
#endif
    const bool assetsOnly = argc == 2 && std::strcmp(argv[1], "--verify-assets") == 0;
    const bool graphics = (argc == 2 || argc == 3) && std::strcmp(argv[1], "--verify-graphics") == 0;
    const bool software = argc == 4 && std::strcmp(argv[3],"--allow-software-adapter") == 0;
    const bool native = (argc == 3 || software) && std::strcmp(argv[1],"--verify-native") == 0 &&
                        argv[2][0] != '\0';
#ifdef NW21_DIAGNOSTIC_VARIANTS
    const bool assetsProbe=argc==2 && std::strcmp(argv[1],"--verify-probe-assets")==0;
    std::uint32_t fixedTick=0;
    const bool single=argc==4 && std::strcmp(argv[1],"--capture-native-tick")==0 &&
                      parseTick(argv[2],fixedTick) && argv[3][0]!='\0';
    const bool variantCapture=argc==5 && std::strcmp(argv[1],"--capture-native-variant")==0 &&
                              std::strncmp(argv[2],"post-",5u)!=0 &&
                              parseTick(argv[3],fixedTick) && argv[4][0]!='\0';
    const bool breakMode=argc==3 && kHeight==2160u &&
                         (std::strcmp(argv[2],"break-baseline")==0 || std::strcmp(argv[2],"break-height-cache")==0);
    const bool breakProbe=breakMode && std::strcmp(argv[1],"--profile-c-break")==0;
    const bool breakParity=breakMode && std::strcmp(argv[1],"--verify-c-break-parity")==0;
    std::uint32_t stageTick=0;
    const bool stageArgs=(argc==4 || argc==5) && kHeight==2160u && parseTick(argv[3],stageTick) &&
                         (stageTick==breakTicks[0] || stageTick==breakTicks[1]);
    const bool stageSoftware=stageArgs && argc==5 && std::strcmp(argv[4],"--warp")==0;
    const bool stageVertices=stageArgs && (argc==4 || stageSoftware) &&
        std::strcmp(argv[1],"--probe-break-heights")==0 &&
        (std::strcmp(argv[2],"break-vertices-fast")==0 || std::strcmp(argv[2],"break-vertices-precise")==0);
    const bool stagePrimary=stageArgs && argc==4 && std::strcmp(argv[1],"--probe-break-primary")==0 &&
        (std::strcmp(argv[2],"break-baseline")==0 || std::strcmp(argv[2],"break-height-cache")==0);

    const bool warmProbe=argc==3 && std::strcmp(argv[1],"--profile-native-variant")==0 &&
                         (std::strcmp(argv[2],"baseline")==0 || std::strcmp(argv[2],"trace-witness")==0 ||
                          std::strcmp(argv[2],"near-first")==0) && kHeight==2160u;
    const HeightCue* preCue=nullptr;
    if ((argc==4 || argc==5) && kHeight==2160u)
        for (const auto& h:preHeightCues)
            if (std::strcmp(argv[2],h.key)==0) preCue=&h;
    const std::string preMode=preCue?std::string(preCue->key)+"-cache":std::string{};
    const bool preRun=preCue && argc==4 &&
        (std::strcmp(argv[3],"pre-height-baseline")==0 || preMode==argv[3]);
    const bool preWarm=preRun && std::strcmp(argv[1],"--profile-pre-height")==0;
    const bool preParity=preRun && std::strcmp(argv[1],"--verify-pre-height-parity")==0;
    std::uint32_t preTick=0;
    const bool preWitness=preCue && argc==5 && std::strcmp(argv[1],"--verify-pre-height-vertices")==0 &&
        std::strcmp(argv[4],"--warp")==0 && parseTick(argv[3],preTick) &&
        (preTick==preCue->ticks[0] || preTick==preCue->ticks[1]);
    const bool cadence=argc==3 && std::strcmp(argv[1],"--play-cadence-variant")==0 &&
                       (std::strcmp(argv[2],"baseline")==0 || std::strcmp(argv[2],"near-first")==0) && kHeight==2160u;
    const PostSplitCue* postCue=nullptr;
    if ((argc==3 || argc==4) && kHeight==2160u && kWidth==3840u) {
        for (const auto& cue:postSplitCues)
            if (std::strcmp(argv[2],cue.key)==0) postCue=&cue;
    }
    const bool postSplit=postCue && argc==4 && std::string(postCue->key)+"-split"==argv[3];
    const bool postRun=postCue && argc==4 && (postSplit || std::strcmp(argv[3],"post-baseline")==0);
    const bool postWarm=postRun && std::strcmp(argv[1],"--profile-post-split")==0;
    const bool postParity=postRun && std::strcmp(argv[1],"--verify-post-split")==0;
    const bool postWitness=postCue && argc==4 &&
        std::strcmp(argv[1],"--probe-post-split-primary")==0 && std::strcmp(argv[3],"--warp")==0;
    const bool postStage=postCue && argc==4 &&
        std::strcmp(argv[1],"--probe-post-split-stages")==0 && std::strcmp(argv[3],"--hardware")==0;
    const bool postTap=postCue && argc==4 && std::strcmp(argv[1],"--probe-post-primary-taps")==0 &&
        (std::strcmp(argv[3],"--warp")==0 || std::strcmp(argv[3],"--hardware")==0);
    const bool postPacket=argc==3 && kHeight==2160u && kWidth==3840u &&
        std::strcmp(argv[1],"--probe-post-ab-packet")==0 &&
        (std::strcmp(argv[2],"--warp")==0 || std::strcmp(argv[2],"--hardware")==0);
    const bool postDisplay=postCue && argc==3 && std::strcmp(argv[1],"--compare-post-split-display")==0;
    const bool rowRun=argc==3 && kWidth==3840u && kHeight==2160u && postABRowMode(argv[2]);
    const bool rowWarm=rowRun && std::strcmp(argv[1],"--profile-post-ab-row")==0;
    const bool rowParity=rowRun && std::strcmp(argv[1],"--verify-post-ab-row")==0;
    const bool rowWarp=argc==2 && kWidth==3840u && kHeight==2160u &&
        std::strcmp(argv[1],"--probe-post-ab-row-warp")==0;
    const auto* batchCue=(argc>=3 && kWidth==3840u && kHeight==2160u)?batchCueFrom(argv[2]):nullptr;
    const bool batchParity=batchCue && argc==4 && std::strcmp(argv[1],"--verify-six-cue")==0;
    const bool batchWarm=batchCue && argc==4 && std::strcmp(argv[1],"--profile-six-cue")==0;
    const bool batchWarp=batchCue && argc==3 && std::strcmp(argv[1],"--probe-six-cue-warp")==0;
#else
    constexpr bool preWarm=false,preParity=false,preWitness=false,warmProbe=false,breakProbe=false,breakParity=false,stageVertices=false,stagePrimary=false,variantCapture=false,cadence=false,single=false,assetsProbe=false,postWarm=false,postParity=false;
    constexpr bool postWitness=false,postStage=false,postTap=false,postPacket=false,postDisplay=false;
    constexpr bool rowWarm=false,rowParity=false,rowWarp=false;
    constexpr bool batchWarm=false,batchParity=false,batchWarp=false;
#endif
#ifdef NW21_WHOLE_UHD_BATCH
    const auto wholeRequest=parseWholeRequest(argc,argv);
    const bool wholeHash=wholeRequest.action==WholeAction::Hash;
    const bool wholeProfile=wholeRequest.action==WholeAction::Profile;
    const bool wholeCadence=wholeRequest.action==WholeAction::Cadence;
#else
    constexpr bool wholeHash=false,wholeProfile=false,wholeCadence=false;
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    const auto request=dxr::parse(argc,argv,presentationEnd);
    if(request.action==dxr::Action::Invalid) return static_cast<int>(Status::InvalidArguments);
    const bool compare=request.action!=dxr::Action::None;
    if (!compare)
#endif
    if (argc != 1 && !wholeHash && !wholeProfile && !wholeCadence && !assetsOnly && !graphics && !native && !single && !assetsProbe && !variantCapture && !warmProbe && !breakProbe && !breakParity && !stageVertices && !stagePrimary && !cadence && !shippingCadence && !preWarm && !preParity && !preWitness && !postWarm && !postParity && !postWitness && !postStage && !postTap && !postPacket && !postDisplay && !rowWarm && !rowParity && !rowWarp && !batchWarm && !batchParity && !batchWarp)
        return static_cast<int>(Status::InvalidArguments);
    std::size_t selection = kSegmentCount;
    if (graphics && argc == 3) {
        const auto* end = argv[2] + std::strlen(argv[2]);
        const auto parsed = std::from_chars(argv[2], end, selection);
        if (parsed.ec != std::errc{} || parsed.ptr != end || selection >= kSegmentCount)
            return static_cast<int>(Status::InvalidArguments);
    }
    Media media;
    if (!loadMedia(media,native)) return static_cast<int>(Status::PackageValidationFailed);
    if (assetsOnly) return verifyAssets(media);
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    DxrMedia optional;
    if (compare) {
        if (!loadDxr(media,optional)) return static_cast<int>(Status::PackageValidationFailed);
        if (request.action==dxr::Action::Assets) {
            Nw23WarpFallbackFixture fixture;
            if(!loadNw23WarpFallbackFixture(fixture)) return static_cast<int>(Status::PackageValidationFailed);
            reportNw23WarpFixture(fixture);
            const auto rootResult=Player::VerifyWholeFilmDxrRoot(media.loaded.package);
            if(rootResult!=Status::Success) return static_cast<int>(rootResult);
            std::printf("NW23_DXR_ASSETS=verified hardware:not_run package_sha256:%s sidecar_sha256:%s cues:%zu shaders:%zu\n",
                        media.loaded.package_sha256.c_str(),optional.sidecarHash.c_str(),
                        optional.sequence.size(),optional.assets.shaders.size());
            return 0;
        }
        if (request.action==dxr::Action::Fallback || request.action==dxr::Action::FallbackSmoke)
            return verifyDxrFallback(media,optional,request.action==dxr::Action::FallbackSmoke);
    }
#endif
#ifdef NW21_WHOLE_UHD_BATCH
    if ((wholeHash || wholeProfile || wholeCadence) && !applyWholeRequest(media,wholeRequest))
        return static_cast<int>(Status::PackageValidationFailed);
#endif
#ifdef NW21_DIAGNOSTIC_VARIANTS
    if (assetsProbe) {
#ifdef NW21_WHOLE_UHD_BATCH
        if (!wholeScheduleValid()) return static_cast<int>(Status::PackageValidationFailed);
#endif
        const auto originals=media.loaded.package.shaders;
        const auto has_mode=[](const char* key) {
            return std::any_of(std::begin(nw21probe::modes),std::end(nw21probe::modes),
                [key](const char* mode){return std::strcmp(mode,key)==0;});
        };
        const bool row_probe=has_mode(kPostABRowMode);
        for (auto mode:nw21probe::modes) {
            media.loaded.package.shaders=originals;
            const bool verified=row_probe && postABRowMode(mode) ?
                applyPostABRow(media,mode) : applyProbe(media,mode);
            if (!verified) return static_cast<int>(Status::PackageValidationFailed);
        }
        if (!row_probe && has_mode(kPostBaselineMode)) {
            logPostPlan(postSplitCues[0],witness::aa);
            logPostPlan(postSplitCues[1],witness::ab);
        }
        std::puts("NW21_PROBE_ASSETS=verified hardware:not_run");
        return 0;
    }
    if (stageVertices || stagePrimary) {
        if (!applyProbe(media,argv[2])) return static_cast<int>(Status::PackageValidationFailed);
        return heightStageWitness(media,stageTick,stageVertices,stageSoftware);
    }
    if (preWitness) {
        const std::string mode=std::string(preCue->key)+"-vertices";
        if (!applyProbe(media,mode.c_str())) return static_cast<int>(Status::PackageValidationFailed);
        return heightStageWitness(media,preTick,true,true,preCue->cutoff,preCue->segment);
    }
    if (postWitness) return verifyPostPrimary(media,*postCue);
    if (postStage) return verifyPostStages(media,*postCue);
    if (postTap) return verifyPostTaps(media,*postCue,std::strcmp(argv[3],"--warp")==0);
    if (postPacket) return verifyPostABPacket(media,std::strcmp(argv[2],"--warp")==0);
    if (rowWarp) return verifyPostABRowWarp(media);
    if (batchWarp) return verifySixCueWarp(media,*batchCue);
    if ((batchWarm || batchParity) && !applySixCueMode(media,*batchCue,argv[3]))
        return static_cast<int>(Status::PackageValidationFailed);
    if ((rowWarm || rowParity) && !applyPostABRow(media,argv[2]))
        return static_cast<int>(Status::PackageValidationFailed);
    if ((postWarm || postParity) && !applyPostSplit(media,*postCue,argv[3],postSplit))
        return static_cast<int>(Status::PackageValidationFailed);
    if ((preWarm || preParity) && !applyProbe(media,argv[3]))
        return static_cast<int>(Status::PackageValidationFailed);
    if ((breakProbe || breakParity) && !applyProbe(media,argv[2]))
        return static_cast<int>(Status::PackageValidationFailed);
    if ((variantCapture || warmProbe || cadence) && !applyProbe(media,argv[2]))
        return static_cast<int>(Status::PackageValidationFailed);
#endif

    // Win32 geometry must be physical pixels even at non-100% UI scale. The
    // GUI thread and the window it creates share per-monitor awareness;
    // verify the actual HWND context again when observing presentation.
    if (!SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) {
        std::fprintf(stderr,"NW21_NATIVE_FAILURE=per_monitor_dpi_context error:%lu\n",
                     static_cast<unsigned long>(GetLastError()));
        return static_cast<int>(Status::WindowCreationFailed);
    }
    SelectedMonitor monitor;
    if (!EnumDisplayMonitors(nullptr,nullptr,&chooseMonitor,reinterpret_cast<LPARAM>(&monitor)) ||
        !monitor.handle) {
        std::fprintf(stderr,"NW21_NATIVE_FAILURE=no_single_monitor_fits requested:%ux%u\n",kWidth,kHeight);
        return static_cast<int>(Status::WindowCreationFailed);
    }
    nw::platform::Win32Window window;
    nw::platform::WindowConfig windowConfig;
    windowConfig.width = kWidth;
    windowConfig.height = kHeight;
    windowConfig.visible = false;
    windowConfig.borderless = true;
    if (!window.Create(windowConfig)) return static_cast<int>(Status::WindowCreationFailed);
    const auto hwnd = static_cast<HWND>(window.NativeHandle());
    if (!SetWindowPos(hwnd,nullptr,static_cast<int>(monitor.client.left),static_cast<int>(monitor.client.top),
                      0,0,SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOSIZE) || !windowFitsMonitor(hwnd)) {
        std::fputs("NW21_NATIVE_FAILURE=monitor_placement_no_longer_fits\n",stderr);
        return static_cast<int>(Status::WindowCreationFailed);
    }
    const auto& screen = monitor.info.rcMonitor;
    std::printf("NW21_MONITOR=device:%ls primary:%u bounds:%ld,%ld,%ld,%ld\n",
        monitor.info.szDevice,monitor.viewport.primary?1u:0u,screen.left,screen.top,screen.right,screen.bottom);
    SetWindowTextW(hwnd, kWindowTitle);
#ifdef NW21_DIAGNOSTIC_VARIANTS
    if (postDisplay) return verifyPostDisplay(media,*postCue,window);
#endif

    nw::player::PlayerConfig config;
    config.width = windowConfig.width;
    config.height = windowConfig.height;
    config.presentation_window = hwnd;
    config.allow_audio_package = true;
    config.allow_software_adapter = native && software;
    // Real command-queue timestamp spans, not enabled for ordinary playback.
    config.profile_gpu_stages = native || warmProbe || breakProbe || preWarm || postWarm || rowWarm || batchWarm || wholeProfile;
    config.wait_for_gpu_each_frame = graphics || native || warmProbe || breakProbe || breakParity ||
        preWarm || preParity || postWarm || postParity || rowWarm || rowParity || batchWarm || batchParity || wholeHash || wholeProfile;
#ifdef NW21_DIAGNOSTIC_VARIANTS
    if ((postWarm || postParity) && postSplit)
        config.diagnostic_post_split_instruction=postCue->instruction;
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (compare) {
        config.profile_gpu_stages=request.action==dxr::Action::Profile;
        config.wait_for_gpu_each_frame=request.action!=dxr::Action::Play;
        std::unique_ptr<Player> selected;
        bool fellBack=false;
        const auto started=startDxr(selected,config,media,optional,request.arm,fellBack);
        if (started!=Status::Success) return graphicsFailure(*selected,"nw23_initialize",started,0,kSegmentCount);
        media.loaded.package={};
        ShowWindow(hwnd,SW_SHOW);
        SetForegroundWindow(hwnd);
        return request.action==dxr::Action::Play ?
            play(*selected,window,media,true,&optional,selected->whole_film_dxr_active()) :
            runDxrSamples(*selected,window,media,optional,request);
    }
#endif
    Player player(config);
    const auto status = player.initialize(media.loaded.package);
    if (status != Status::Success) return graphicsFailure(player, "whole_film_initialize", status, 0, kSegmentCount);
    media.loaded.package = {}; // PackagePlayer now owns the single decoded program.
    ShowWindow(hwnd, SW_SHOW);
    SetForegroundWindow(hwnd);
#ifdef NW21_DIAGNOSTIC_VARIANTS
    if (single) return captureTick(player,window,media,fixedTick,argv[3]);
    if (variantCapture) return captureTick(player,window,media,fixedTick,argv[4]);
    if (warmProbe) return profileWarm(player,window,media,probeTicks);
    if (breakProbe) return profileWarm(player,window,media,breakTicks);
    if (breakParity) return verifyBreakFrames(player,window,media);
    if (preWarm) return profileWarm(player,window,media,preCue->ticks);
    if (preParity) return verifyHeightFrames(player,window,media,preCue->sequence(),"NW21_PRE_HEIGHT_HASH");
    if (postWarm) {
        const std::array sample{postCue->tick};
        return profileWarm(player,window,media,sample);
    }
    if (postParity) return verifyHeightFrames(player,window,media,postCue->sequence(),"NW21_POST_SPLIT_HASH");
    if (rowWarm) {
        const std::array sample{postABRowCue.tick};
        return profileWarm(player,window,media,sample);
    }
    if (rowParity) return verifyHeightFrames(player,window,media,postABRowCue.sequence(),"NW21_POST_AB_ROW_HASH");
    if (batchWarm) {
        const std::array sample{batchCue->tick};
        return profileWarm(player,window,media,sample);
    }
    if (batchParity) return verifyHeightFrames(player,window,media,batchCue->sequence(),"NW21_SIX_CUE_HASH");
    if (cadence) return play(player,window,media,true);
#endif
#ifdef NW21_WHOLE_UHD_BATCH
    if (wholeHash || wholeProfile) return runWholeSample(player,window,media,wholeRequest);
    if (wholeCadence) return play(player,window,media,true);
#endif
    if (native) return verifyNative(player,window,media,argv[2]);
    return graphics ? verifyGraphics(player, window, selection) : play(player, window, media, shippingCadence);
}
