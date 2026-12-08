// Included inside main.cpp's private namespace, only for the opt-in artifact.
constexpr std::uint32_t kWholeCueMask=(1u<<15u)-1u;
static_assert(nw21whole::cases.size()==15u && nw21whole::affected.size()==8u);

enum class WholeAction { None, Hash, Profile, Cadence };
struct WholeRequest {
    WholeAction action=WholeAction::None;
    std::uint32_t mode=0,mask=0;
    const char* label=nullptr;
};

WholeRequest parseWholeRequest(int argc,char** argv) {
    if (argc<3 || kWidth!=3840u || kHeight!=2160u) return {};
    const auto wholeMode=std::string_view(argv[2]);
    if (wholeMode.size()!=7u || !wholeMode.starts_with("whole-") ||
        wholeMode[6]<'0' || wholeMode[6]>'7') return {};
    const auto index=static_cast<std::uint32_t>(wholeMode[6]-'0');
    const auto action=std::string_view(argv[1]);
    if (argc==3 && action=="--whole-uhd-cadence")
        return {WholeAction::Cadence,index,kWholeCueMask,argv[2]};
    if (argc!=4 || (action!="--whole-uhd-hash" && action!="--whole-uhd-profile")) return {};
    const std::string_view maskText(argv[3]);
    std::uint32_t mask=0;
    const auto parsed=std::from_chars(maskText.data(),maskText.data()+maskText.size(),mask);
    if (parsed.ec!=std::errc{} || parsed.ptr!=maskText.data()+maskText.size() || !mask ||
        (mask&~kWholeCueMask)!=0u) return {};
    return {action=="--whole-uhd-hash"?WholeAction::Hash:WholeAction::Profile,index,mask,argv[2]};
}

bool wholeScheduleValid() {
    if (kSceneCount!=nw21whole::cases.size() || kHasCoda ||
        std::any_of(nw21whole::affected.begin(),nw21whole::affected.end(),
                    [](std::uint32_t v){return v>kWholeCueMask;})) return false;
    for (std::size_t i=0;i<nw21whole::cases.size();++i) {
        const auto& c=nw21whole::cases[i];
        if (c.begin!=segmentBegin(i) || c.end!=segmentEnd(i) || c.count==0u || c.count>c.points.size())
            return false;
        for (unsigned p=0;p<c.count;++p)
            if (c.points[p].tick<c.begin || c.points[p].tick>=c.end ||
                (c.points[p].repeats!=5u && c.points[p].repeats!=9u)) return false;
    }
    return true;
}

bool applyWholeRequest(Media& media,const WholeRequest& request) {
    return request.action!=WholeAction::None && wholeScheduleValid() && applyProbe(media,request.label);
}

int runWholeSample(Player& player,nw::platform::Win32Window& window,const Media& media,
                   const WholeRequest& request) {
    const auto hwnd=static_cast<HWND>(window.NativeHandle());
    std::vector<std::uint8_t> pixels;
    bool reported=false;
    for (std::size_t i=0;i<nw21whole::cases.size();++i) {
        if ((request.mask&(1u<<i))==0u) continue;
        const auto& cue=nw21whole::cases[i];
        std::size_t cursor=0;
        const auto frame=[&](std::uint32_t tick,unsigned repeats) -> int {
            for (unsigned repeat=0;repeat<repeats;++repeat) {
                if (!window.PumpMessages() || escape(hwnd) || GetForegroundWindow()!=hwnd)
                    return static_cast<int>(Status::PresentationOccluded);
                const auto code=present(player,hwnd,tick);
                if (code!=Status::Success) return graphicsFailure(player,"whole_uhd_batch",code,tick,i);
                if (!reported && !reportNative(player,hwnd,tick,media.loaded.package_sha256))
                    return static_cast<int>(Status::PresentationFailed);
                reported=true;
                if (request.action==WholeAction::Hash) {
                    if (player.readbackDisplayOutput(&pixels)!=Status::Success ||
                        pixels.size()!=kWidth*kHeight*4u)
                        return static_cast<int>(Status::ComputeVerificationFailed);
                    std::printf("NW21_WHOLE_HASH=cue:%zu index:%zu tick:%u rgba8:%s\n",
                                i,cursor++,tick,nw::package::Sha256Hex(pixels).c_str());
                } else {
                    std::printf("NW21_WHOLE_WARM=cue:%zu tick:%u index:%u measured:%u\n",
                                i,tick,repeat,repeat>=2u?1u:0u);
                }
            }
            return 0;
        };
        if (request.action==WholeAction::Hash) {
            std::array<std::uint32_t,11> ticks{};
            std::size_t used=0;
            if (cue.begin>0u) ticks[used++]=cue.begin-1u;
            ticks[used++]=cue.begin;
            for (unsigned p=0;p<cue.count;++p) ticks[used++]=cue.points[p].tick;
            ticks[used++]=cue.end-1u;
            if (cue.end<presentationEnd) ticks[used++]=cue.end;
            ticks[used++]=cue.points[0].tick;
            for (std::size_t j=0;j<used;++j)
                if (const auto rc=frame(ticks[j],1u);rc!=0) return rc;
        } else {
            for (unsigned p=0;p<cue.count;++p)
                if (const auto rc=frame(cue.points[p].tick,cue.points[p].repeats);rc!=0) return rc;
        }
    }
    return static_cast<int>(player.shutdown());
}
