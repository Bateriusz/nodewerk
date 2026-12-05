// Included in the private Cube implementation, solely in the optional comparison EXE.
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

// Auto retries only a definite optional capability rejection. PSO, AS,
// allocation or execution failures are actionable, not a Common success.
Status startDxr(std::unique_ptr<Player>& selected,const nw::player::PlayerConfig& config,
                const Media& media,const DxrMedia& opt,dxr::Arm arm,bool& fellBack){
    const bool requested=arm!=dxr::Arm::Common;
    const auto status=dxr::initialize(arm,[&](bool useRay){
        if(fellBack)
            std::printf("NW23_FALLBACK=requested:auto reason:optional_capability_unsupported exit:%d\n",
                        static_cast<int>(Status::OptionalFeatureUnsupported));
        // Release all objects from a rejected attempt before constructing a
        // fresh Common player. Never reuse ray descriptors, devices or PSOs.
        selected.reset();
        selected=std::make_unique<Player>(config);
        if(useRay && !selected->SetWholeFilmDxr(opt.assets.plan())) return Status::PackageValidationFailed;
        return selected->initialize(media.loaded.package);
    },fellBack);
    if(status!=Status::Success) return status;
    const bool actual=selected->whole_film_dxr_active();
    if(actual!=(requested && !fellBack)) return Status::ComputeVerificationFailed;
    std::printf("NW23_BACKEND=requested:%s actual:%s\n",arm==dxr::Arm::Auto?"auto":requested?"dxr":"common",
                actual?"dxr":"common");
    return Status::Success;
}

int reportFailedNw23WarpFrame(Player& player,const DxrMedia& opt,Status original) {
    const int failed = graphicsFailure(player,"nw23_warp_common_frame",original,0,0);
    if (original != Status::ExecutionFenceTimeout || !player.ObserveNw23TimedOutWarpFrame())
        return failed;

    // The failed frame is already submitted; run only readback and cleanup,
    // never a retry. Preserve its original exit even if these succeed.
    std::vector<std::uint8_t> pixels;
    auto readback = reportDxrFrame(player,opt,0u,0u,false,false)
        ? player.readbackPresentedOutput(&pixels) : Status::ComputeVerificationFailed;
    constexpr auto expected_bytes = kProfile.w*kProfile.h*16u;
    if (readback == Status::Success && pixels.size() != expected_bytes)
        readback = Status::ComputeVerificationFailed;
    const auto hash = readback == Status::Success ? nw::package::Sha256Hex(pixels) : "na";
    std::fprintf(stderr,"NW23_WARP_LATE_IO=stage:readback exit:%d bytes:%zu rgba32f_sha256:%s\n",
                 static_cast<int>(readback),pixels.size(),hash.c_str());
    std::fflush(stderr);
    const auto retired = player.shutdown();
    std::fprintf(stderr,"NW23_WARP_LATE_IO=stage:retire exit:%d\n",static_cast<int>(retired));
    std::fflush(stderr);
    return failed;
}

int verifyDxrFallback(const Media& media,const DxrMedia& opt){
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
    const auto code=startDxr(selected,config,media,opt,dxr::Arm::Auto,fellBack);
    if(code!=Status::Success) return graphicsFailure(*selected,"nw23_warp_control",code,0,0);
    if(!fellBack || selected->whole_film_dxr_active()) return static_cast<int>(Status::ComputeVerificationFailed);
    trace("frame");
    const auto frame=selected->renderAtTick(0);
    if(frame!=Status::Success) return reportFailedNw23WarpFrame(*selected,opt,frame);
    if(!reportDxrFrame(*selected,opt,0u,0u,false,false)) return static_cast<int>(Status::ComputeVerificationFailed);
    trace("readback");
    std::vector<std::uint8_t> pixel;
    const auto readback=selected->readbackPresentedOutput(&pixel);
    if(readback!=Status::Success) return graphicsFailure(*selected,"nw23_warp_common_readback",readback,0,0);
    if(pixel.size()!=kProfile.w*kProfile.h*16u) return static_cast<int>(Status::ComputeVerificationFailed);
    trace("retire");
    const auto retired=selected->shutdown();
    if(retired!=Status::Success) return graphicsFailure(*selected,"nw23_warp_common_retire",retired,0,0);
    std::puts("NW23_FALLBACK_CONTROL=software gate:forced_unsupported actual:common frames:1");
    std::puts("NW23_DXR_FALLBACK=verified hardware:not_run");
    return 0;
}
