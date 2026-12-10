// Included in the private Cube implementation, solely in the optional comparison EXE.
#ifdef NW_GENERIC_FILM
#include "film_dxr_identity.h"
#endif
namespace dxr=cube::dxr;
struct DxrMedia {
    dxr::Assets assets;
    std::vector<dxr::ExpectedCue> sequence;
    std::string sidecarHash;
};

BOOL CALLBACK visitDxrResource(HMODULE,LPCWSTR,LPWSTR name,LONG_PTR context){
    auto& inventory=*reinterpret_cast<EmbeddedResourceInventory*>(context);
    ++inventory.count;
    inventory.expected=inventory.expected && IS_INTRESOURCE(name) && reinterpret_cast<ULONG_PTR>(name)==101u;
    return TRUE;
}

bool loadDxr(const Media& media,DxrMedia& optional){
    const auto module=GetModuleHandleW(nullptr);
    const auto type=MAKEINTRESOURCEW(257);
    EmbeddedResourceInventory inventory;
    if(!module || !EnumResourceNamesW(module,type,&visitDxrResource,reinterpret_cast<LONG_PTR>(&inventory)) ||
       !inventory.expected || inventory.count!=1u) return false;
    const auto item=FindResourceW(module,MAKEINTRESOURCEW(101),type);
    const auto handle=item?LoadResource(module,item):nullptr;
    const auto* data=handle?static_cast<const std::uint8_t*>(LockResource(handle)):nullptr;
    if(!data || kHasCoda || !dxr::schedule(media.loaded.package,optional.sequence) ||
       optional.sequence.size()!=kSceneCount) return false;
    const dxr::Bytes raw(data,SizeofResource(module,item));
    if(!dxr::decode(raw,media.loaded.package_sha256,optional.sequence,optional.assets)) return false;
    optional.sidecarHash=nw::package::Sha256Hex(raw.data(),raw.size());
#ifdef NW_GENERIC_FILM
    if(optional.sidecarHash!=kFilmDxrSideSha256) return false;
#endif
    std::printf("NW23_IDENTITY=package:%s sidecar:%s cues:%zu shaders:%zu boxes:%zu\n",
                media.loaded.package_sha256.c_str(),optional.sidecarHash.c_str(),optional.sequence.size(),
                optional.assets.shaders.size(),optional.assets.boxes.size());
    for(std::size_t i=0;i<optional.sequence.size();++i)
        std::printf("NW23_CUE_ROUTE=cue:%zu route:%s\n",i,dxr::routeName(optional.sequence[i].route));
    return true;
}

bool reportDxrFrame(const Player& player,const DxrMedia& data,std::size_t cue,std::uint64_t tick,
                    bool ray,bool report){
    const auto ids=player.whole_film_dxr_last_shader_ids();
    if(cue>=data.sequence.size() || tick<data.sequence[cue].begin || tick>=data.sequence[cue].end ||
       !dxr::submitted(player.whole_film_dxr_active(),ray,ids,data.sequence[cue].slots) ||
       ids.size()!=player.whole_film_dxr_last_dispatch_count()){
        std::fputs("NW23_BACKEND_FAILURE=unexpected_submitted_shader_sequence\n",stderr);
        return false;
    }
    if(report) std::printf("NW23_PLAY_CUE=cue:%zu tick:%llu backend:%s dxr_dispatches:%zu route:%s\n",
                           cue,static_cast<unsigned long long>(tick),ray?"dxr":"common",ids.size(),
                           ray?dxr::routeName(data.sequence[cue].route):"common");
    return true;
}

int runDxrSamples(Player& player,nw::platform::Win32Window& window,const Media& media,
                  const DxrMedia& data,const dxr::Request& req){
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    std::vector<std::uint8_t> pixels;
    const bool hash=req.action==dxr::Action::Hash,ray=req.arm==dxr::Arm::Dxr;
    for(std::size_t i=0;i<req.ticks.size();++i){
        const auto tick=req.ticks[i];
        const auto found=std::find_if(data.sequence.begin(),data.sequence.end(),
                                [tick](const auto& c){return tick>=c.begin && tick<c.end;});
        if(found==data.sequence.end()) return static_cast<int>(Status::PackageValidationFailed);
        const auto cue=static_cast<std::size_t>(found-data.sequence.begin());
        for(unsigned pass=0;pass<(hash?1u:9u);++pass){
            if(!window.PumpMessages() || escape(hwnd) || GetForegroundWindow()!=hwnd)
                return static_cast<int>(Status::PresentationOccluded);
            const auto status=present(player,hwnd,tick);
            if(status!=Status::Success) return graphicsFailure(player,"nw23_sample",status,tick,cue);
            if(i==0 && pass==0 && !reportNative(player,hwnd,tick,media.loaded.package_sha256))
                return static_cast<int>(Status::PresentationFailed);
            if(!reportDxrFrame(player,data,cue,tick,ray,false)) return static_cast<int>(Status::ComputeVerificationFailed);
            const char* backend=ray?"dxr":"common";
            const char* route=ray?dxr::routeName(data.sequence[cue].route):"common";
            if(hash){
                if(player.readbackDisplayOutput(&pixels)!=Status::Success || pixels.size()!=kProfile.w*kProfile.h*4u)
                    return static_cast<int>(Status::ComputeVerificationFailed);
                std::printf("NW23_HASH=cue:%zu index:%zu tick:%u rgba8:%s backend:%s dxr_dispatches:%u route:%s\n",
                            cue,i,tick,nw::package::Sha256Hex(pixels).c_str(),backend,
                            player.whole_film_dxr_last_dispatch_count(),route);
            }else{
                std::printf("NW23_WARM=cue:%zu tick:%u index:%u measured:%u backend:%s dxr_dispatches:%u route:%s\n",
                            cue,tick,pass,pass>=2u?1u:0u,backend,player.whole_film_dxr_last_dispatch_count(),route);
            }
        }
    }
    return static_cast<int>(player.shutdown());
}

#include "nw23_warp_fixture_info.h"

struct Nw23WarpFallbackFixture {
    nw::player::PackageLoadResult loaded;
};
BOOL CALLBACK visitNw23WarpSmokeResource(HMODULE,LPCWSTR,LPWSTR name,LONG_PTR context){
    auto& inventory=*reinterpret_cast<EmbeddedResourceInventory*>(context);
    ++inventory.count;
    inventory.expected=inventory.expected && IS_INTRESOURCE(name) &&
                       reinterpret_cast<ULONG_PTR>(name)==dxr::kWarpSmokeResourceId;
    return TRUE;
}

bool loadNw23WarpFallbackFixture(Nw23WarpFallbackFixture& fixture) {
    const auto module=GetModuleHandleW(nullptr);
    const auto type=MAKEINTRESOURCEW(dxr::kWarpSmokeResourceType);
    EmbeddedResourceInventory inventory;
    if(!module || !EnumResourceNamesW(module,type,&visitNw23WarpSmokeResource,
                                       reinterpret_cast<LONG_PTR>(&inventory)) ||
       !inventory.expected || inventory.count!=1u) return false;
    const auto item=FindResourceW(module,MAKEINTRESOURCEW(dxr::kWarpSmokeResourceId),type);
    const auto size=item?SizeofResource(module,item):0u;
    if(size==0u || size!=kNw23WarpSmokePackageBytes || size>dxr::kWarpSmokePackageLimit) return false;
    const auto handle=LoadResource(module,item);
    const auto* data=handle?static_cast<const std::uint8_t*>(LockResource(handle)):nullptr;
    if(!data || nw::package::Sha256Hex(data,size)!=kNw23WarpSmokePackageSha256) return false;
    fixture.loaded=nw::player::LoadPackageFromBytes(data,size);
    return fixture.loaded.exit_code==Status::Success &&
           fixture.loaded.package_sha256==kNw23WarpSmokePackageSha256;
}

void reportNw23WarpFixture(const Nw23WarpFallbackFixture& fixture){
    std::printf("NW23_WARP_FIXTURE=role:native-smoke width:%u height:%u package_sha256:%s bytes:%zu\n",
                dxr::kWarpSmokeWidth,dxr::kWarpSmokeHeight,fixture.loaded.package_sha256.c_str(),kNw23WarpSmokePackageBytes);
}

// Auto retries only a definite optional capability rejection. PSO, AS,
// allocation or execution failures are actionable, not a Common success.
Status startDxr(std::unique_ptr<Player>& selected,const nw::player::PlayerConfig& config,
                const Media& media,const DxrMedia& opt,dxr::Arm arm,bool& fellBack,
                const Nw23WarpFallbackFixture* fixture=nullptr){
    const bool requested=arm!=dxr::Arm::Common;
    const auto status=dxr::initialize(arm,[&](bool useRay){
        if(fellBack)
            std::printf("NW23_FALLBACK=requested:auto reason:optional_capability_unsupported exit:%d\n",
                        static_cast<int>(Status::OptionalFeatureUnsupported));
        // Release all objects from a rejected attempt before constructing a
        // fresh Common player. Never reuse ray descriptors, devices or PSOs.
        selected.reset();
        auto chosen_config=config;
        const auto* chosen_package=&media.loaded.package;
        if(!useRay && fixture){
            chosen_config.width=dxr::kWarpSmokeWidth;
            chosen_config.height=dxr::kWarpSmokeHeight;
            chosen_package=&fixture->loaded.package;
        }
        selected=std::make_unique<Player>(chosen_config);
        if(useRay && !selected->SetWholeFilmDxr(opt.assets.plan())) return Status::PackageValidationFailed;
        return selected->initialize(*chosen_package);
    },fellBack);
    if(status!=Status::Success) return status;
    const bool actual=selected->whole_film_dxr_active();
    if(actual!=(requested && !fellBack)) return Status::ComputeVerificationFailed;
    std::printf("NW23_BACKEND=requested:%s actual:%s\n",arm==dxr::Arm::Auto?"auto":requested?"dxr":"common",
                actual?"dxr":"common");
    return Status::Success;
}

enum class Nw23WarpTerminalReason { UnresolvedFrame, UnverifiedReadback, UnverifiedProbeReadback, UnverifiedProbeFrame };

[[noreturn]] void stopNw23WarpProbe(Nw23WarpTerminalReason reason,Status failure) noexcept {
    const auto status=static_cast<UINT>(failure);
    const char* cause=reason==Nw23WarpTerminalReason::UnresolvedFrame?"unresolved_frame":
                      reason==Nw23WarpTerminalReason::UnverifiedReadback?"unverified_readback":
                      reason==Nw23WarpTerminalReason::UnverifiedProbeReadback?"unverified_probe_readback":
                                                                        "unverified_probe_frame";
    std::fprintf(stderr,"NW23_WARP_TERMINAL=policy:process_exit reason:%s exit:%u\n",cause,status);
    std::fflush(stdout);
    std::fflush(stderr);
    // This is the standalone hosted probe child, not a playback/runtime
    // shutdown. Keep the queue, resources, and event owned until process
    // teardown. Stack unwinding would re-arm the same pending fence.
    ::TerminateProcess(::GetCurrentProcess(),status);
    // Fail closed without C++ destructors even if self-termination fails.
    // The existing parent watchdog also covers native process teardown.
    ::ExitProcess(status);
}

int reportFailedNw23WarpFrame(Player& player,const DxrMedia& opt,Status original,std::size_t expected_bytes) {
    const int failed = graphicsFailure(player,"nw23_warp_common_frame",original,0,0);
    if(original==Status::DeviceRemoved || original==Status::GpuSubmissionFailed)
        stopNw23WarpProbe(Nw23WarpTerminalReason::UnverifiedProbeFrame,original);
    if(original!=Status::ExecutionFenceTimeout) return failed;
    if (!player.ObserveNw23TimedOutWarpFrame())
        stopNw23WarpProbe(Nw23WarpTerminalReason::UnresolvedFrame,original);

    // The failed frame is already submitted; run only readback and cleanup,
    // never a retry. Preserve its original exit even if these succeed.
    std::vector<std::uint8_t> pixels;
    auto readback = reportDxrFrame(player,opt,0u,0u,false,false)
        ? player.readbackPresentedOutput(&pixels) : Status::ComputeVerificationFailed;
    const bool copy_retired = readback == Status::Success;
    if (copy_retired && pixels.size() != expected_bytes)
        readback = Status::ComputeVerificationFailed;
    const auto hash = readback == Status::Success ? nw::package::Sha256Hex(pixels) : "na";
    std::fprintf(stderr,"NW23_WARP_LATE_IO=stage:readback exit:%d bytes:%zu rgba32f_sha256:%s\n",
                 static_cast<int>(readback),pixels.size(),hash.c_str());
    std::fflush(stderr);
    if (!copy_retired)
        stopNw23WarpProbe(Nw23WarpTerminalReason::UnverifiedReadback,original);
    const auto retired = player.shutdown();
    std::fprintf(stderr,"NW23_WARP_LATE_IO=stage:retire exit:%d\n",static_cast<int>(retired));
    std::fflush(stderr);
    return failed;
}

int verifyDxrFallback(const Media& media,const DxrMedia& opt,bool smoke){
    Nw23WarpFallbackFixture fixture;
    if(smoke){
        if(!loadNw23WarpFallbackFixture(fixture)) return static_cast<int>(Status::PackageValidationFailed);
        reportNw23WarpFixture(fixture);
    }
    const auto profile=smoke?cube::Extent{dxr::kWarpSmokeWidth,dxr::kWarpSmokeHeight}:kProfile;
    const auto image_bytes=static_cast<std::size_t>(profile.w)*profile.h*16u;
    nw::player::PlayerConfig config;
    config.width=kWidth; config.height=kHeight; config.create_window=false; config.visible_window=false;
    config.headless=true; config.allow_audio_package=true;
    config.allow_software_adapter=true; config.diagnostic_software_adapter_only=true;
    config.wait_for_gpu_each_frame=true;
    config.disable_whole_film_dxr_for_testing=true; // scoped, labelled capability-unavailable seam
    const auto trace=[](const char* phase){
        std::printf("NW23_WARP_PHASE=%s\n",phase);
        std::fflush(stdout); // retain the last entered phase even on a process timeout
    };
    std::unique_ptr<Player> selected;
    bool fellBack=false;
    trace("initialize");
    const auto code=startDxr(selected,config,media,opt,dxr::Arm::Auto,fellBack,smoke?&fixture:nullptr);
    if(code!=Status::Success) return graphicsFailure(*selected,"nw23_warp_control",code,0,0);
    if(!fellBack || selected->whole_film_dxr_active()) return static_cast<int>(Status::ComputeVerificationFailed);
    trace("frame");
    const auto frame=selected->renderAtTick(0);
    if(frame!=Status::Success){
        if(!smoke) return reportFailedNw23WarpFrame(*selected,opt,frame,image_bytes);
        const int failed=graphicsFailure(*selected,"nw23_warp_common_frame",frame,0,0);
        // Required software smoke never observes a timed-out frame again.
        if(frame==Status::ExecutionFenceTimeout || frame==Status::DeviceRemoved ||
           frame==Status::GpuSubmissionFailed)
            stopNw23WarpProbe(Nw23WarpTerminalReason::UnverifiedProbeFrame,frame);
        return failed;
    }
    if(!reportDxrFrame(*selected,opt,0u,0u,false,false)) return static_cast<int>(Status::ComputeVerificationFailed);
    if(smoke){
        if(!selected->present_source_geometry_explicit() || selected->present_resource_id()!=kFilmOutput ||
           selected->present_source_width()!=profile.w || selected->present_source_height()!=profile.h ||
           selected->width()!=profile.w || selected->height()!=profile.h ||
           selected->frames_rendered()!=1u || selected->last_tick()!=0u)
            return static_cast<int>(Status::ComputeVerificationFailed);
        std::printf("NW23_WARP_FRAME=role:native-smoke width:%u height:%u tick:0 frames:1 dxr_dispatches:0\n",
                    selected->present_source_width(),selected->present_source_height());
    }
    trace("readback");
    std::vector<std::uint8_t> pixel;
    const auto readback=selected->readbackPresentedOutput(&pixel);
    if(readback!=Status::Success){
        const int failed=graphicsFailure(*selected,"nw23_warp_common_readback",readback,0,0);
        // These are the non-retirement results from the native copy
        // signal/wait. The probe must not unwind while an armed event or
        // deferred readback can still belong to that submission.
        if(readback==Status::ExecutionFenceTimeout || readback==Status::DeviceRemoved ||
           readback==Status::GpuSubmissionFailed)
            stopNw23WarpProbe(Nw23WarpTerminalReason::UnverifiedProbeReadback,readback);
        return failed;
    }
    if(pixel.size()!=image_bytes) return static_cast<int>(Status::ComputeVerificationFailed);
    if(smoke){
        const auto actual=nw::package::Sha256Hex(pixel);
        if(actual!=dxr::kWarpSmokeOracle){
            std::fprintf(stderr,"NW23_WARP_ORACLE_MISMATCH=bytes:%zu sha256:%s\n",pixel.size(),actual.c_str());
            return static_cast<int>(Status::ComputeVerificationFailed);
        }
        std::printf("NW23_WARP_READBACK=role:native-smoke bytes:%zu sha256:%s\n",pixel.size(),actual.c_str());
    }
    trace("retire");
    const auto retired=selected->shutdown();
    if(retired!=Status::Success) return graphicsFailure(*selected,"nw23_warp_common_retire",retired,0,0);
    if(smoke) std::puts("NW23_WARP_RETIRED=role:native-smoke exit:0");
    std::puts("NW23_FALLBACK_CONTROL=software gate:forced_unsupported actual:common frames:1");
    std::puts(smoke?"NW23_DXR_FALLBACK=verified hardware:not_run":
                        "NW23_WARP_UHD_DIAGNOSTIC=completed non_qualifying:1");
    return 0;
}
