#include "audio/wasapi_output.h"
#include "platform/win32_window.h"
#include "player/package_player.h"
#include "player/package_loader.h"
#include <cstring>
#include "cube_assets.h"
#include "titles.h"
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <iterator>
#include <memory>
#include <thread>

using Player=nw::player::PackagePlayer;
using Status=nw::player::ExitCode;

namespace {
struct Slot {
    nw::platform::Win32Window window;
    std::unique_ptr<Player> player;
    Status status=Status::Success;
    HWND hwnd() const { return static_cast<HWND>(window.NativeHandle()); }
    void prepare(const Cue& cue) {
        player.reset();
        nw::player::PlayerConfig config;
        config.width=1920; config.height=1080; config.presentation_window=hwnd();
        config.allow_audio_package=true; // Only the shared WASAPI stream plays.
        player=std::make_unique<Player>(config);
        auto package=cube::resource(cue.resource);
        status=package.data ? player->initialize(package.data,package.size) : Status::PackageValidationFailed;
    }
};
int titleAlpha(const Title& title,std::uint64_t t) {
    if (t<title.begin || t>=title.end) return 0;
    double u=double(t-title.begin)/double(title.end-title.begin);
    double v=(std::min)(1.,10.*(std::min)(u,1.-u));
    return static_cast<int>(std::lround(255.*v*v*(3.-2.*v)));
}
int play() {
    Slot slots[2];
    nw::platform::WindowConfig window;
    window.width=1920; window.height=1080; window.visible=false; window.borderless=true;
    for (auto& slot:slots) {
        if (!slot.window.Create(window)) return 12;
        SetWindowTextW(slot.hwnd(),L"fr-062: the cube - Nodewerk");
    }
    std::array<cube::TitleWindow,std::size(titles)> captions;
    for (std::size_t i=0;i<captions.size();++i) {
        const auto& t=titles[i];
        if (!captions[i].create(t.x,t.y,t.width,t.height,cube::resource(t.resource))) return 12;
    }
    cube::TitleWindow coda;
    if (!coda.create(0,0,1920,1080,{},credit)) return 12;
    auto bytes=cube::resource(10);
    nw::audio::Song song{};
    if (!bytes.data || !nw::audio::DecodeSong(bytes.data,bytes.size,song) || song.duration_ticks!=scoreEnd) return 70;
    slots[0].prepare(cues[0]);
    if (slots[0].status!=Status::Success) return static_cast<int>(slots[0].status);
    ShowWindow(slots[0].hwnd(),SW_SHOW); SetForegroundWindow(slots[0].hwnd());
    auto first=slots[0].player->renderAtTick(0);
    if (first!=Status::Success) return static_cast<int>(first);
    nw::audio::WasapiOutput audio;
    if (!audio.start(song)) return 80;
    std::size_t index=0;
    std::thread loader;
    std::atomic<bool> ready{false};
    auto preload=[&]() {
        auto next=index+1;
        if (next<std::size(cues)) {
            ready.store(false);
            loader=std::thread([&,next] { slots[next%2].prepare(cues[next]); ready.store(true); });
        }
    };
    preload();
    int result=0;
    while (slots[index%2].window.PumpMessages() && !(GetAsyncKeyState(VK_ESCAPE)&0x8000)) {
        auto tick=audio.now_ticks();
        if (audio.failed()) { result=81; break; }
        if (tick>=presentationEnd) break;
        if (tick>=cues[index].end && index+1<std::size(cues)) {
            if (!ready.load()) { Sleep(1); continue; }
            loader.join();
            auto& next=slots[(index+1)%2];
            if (next.status!=Status::Success) { result=static_cast<int>(next.status); break; }
            ShowWindow(next.hwnd(),SW_SHOW); SetForegroundWindow(next.hwnd());
            ShowWindow(slots[index%2].hwnd(),SW_HIDE);
            ++index; preload();
            continue;
        }
        auto& current=slots[index%2];
        for (std::size_t i=0;i<captions.size();++i) {
            if (!captions[i].show(current.hwnd(),titleAlpha(titles[i],tick))) result=35;
        }
        if (result) break;
        if (tick>=scoreEnd) {
            if (!coda.show(current.hwnd(),255)) { result=35; break; }
            Sleep(1);
        } else {
            auto status=current.player->renderAtTick(tick-cues[index].begin);
            if (status!=Status::Success && status!=Status::PresentationOccluded) {
                result=static_cast<int>(status); break;
            }
        }
    }
    audio.stop();
    // DXGI may send a synchronous message to the HWND owner during startup.
    if (loader.joinable()) {
        while (!ready.load()) {
            MSG message{};
            while (PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) {
                TranslateMessage(&message); DispatchMessageW(&message);
            }
            Sleep(1);
        }
        loader.join();
    }
    std::printf("NW20_LAST_CUE=%zu AUDIO_UNDERRUNS=%llu AUDIO_CLOCK_DISCONTINUITIES=%llu\n",
                index,static_cast<unsigned long long>(audio.observed_underruns()),
                static_cast<unsigned long long>(audio.clock_discontinuities()));
    return result;
}
}
int main(int argc,char** argv) {
    if (argc==1) return play();
    if (argc!=2 || std::strcmp(argv[1],"--verify-assets")!=0) return 10;
    auto score=cube::resource(10);
    nw::audio::Song song{};
    if (!score.data || !nw::audio::DecodeSong(score.data,score.size,song) || song.duration_ticks!=scoreEnd) return 70;
    unsigned cursor=0;
    for (const auto& cue:cues) {
        auto bytes=cube::resource(cue.resource);
        auto loaded=nw::player::LoadPackageFromBytes(bytes.data,bytes.size);
        if (loaded.exit_code!=Status::Success || cue.begin!=cursor || cue.end<=cursor) {
            for (const auto& failure:loaded.failures) std::fprintf(stderr,"%s: %s\n",failure.code.c_str(),failure.detail.c_str());
            return 70;
        }
        cursor=cue.end;
    }
    for (const auto& title:titles) {
        auto mask=cube::resource(title.resource);
        if (!mask.data || mask.size!=static_cast<std::size_t>(title.width)*title.height ||
            title.begin>=title.end || title.end>cursor) return 70;
    }
    nw::audio::PcmStream stream;
    if (cursor!=scoreEnd || presentationEnd<=scoreEnd || !stream.Start(song,{48000,2},scoreEnd)) return 70;
    std::array<std::int16_t,2048> pcm{};
    for (unsigned tick=scoreEnd;tick<presentationEnd;) {
        unsigned frames=(std::min)(1024u,presentationEnd-tick);
        if (!stream.Render(pcm.data(),frames) ||
            !std::all_of(pcm.begin(),pcm.begin()+2*frames,[](auto x){return x==0;})) return 70;
        tick+=frames;
    }
    std::printf("NW20_VERIFIED_CUES=%zu NW20_VERIFIED_TITLES=%zu NW20_SILENT_FRAMES=%u\n",
                std::size(cues),std::size(titles),presentationEnd-scoreEnd);
    return 0;
}
