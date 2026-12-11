// Diagnostic-only sibling using the ordinary package reader and player.
#include "trace.h"
#include "player/package_player.h"
#include "player/package_loader.h"
#include <fstream>
#include <vector>
#include <cstring>
int main(int argc,char** argv) {
    using namespace nw::player;
    if(argc!=3)return 2;
    const bool verify=std::strcmp(argv[1],"verify")==0;
    if(!verify && std::strcmp(argv[1],"context")!=0)return 2;
    std::ifstream f(argv[2],std::ios::binary|std::ios::ate);
    if(!f)return 2;
    const auto n=f.tellg();if(n<=0||n>64*1024*1024)return 2;
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(n));f.seekg(0);
    if(!f.read(reinterpret_cast<char*>(bytes.data()),static_cast<std::streamsize>(bytes.size())))return 2;
    auto loaded=LoadPackageFromBytes(bytes.data(),bytes.size());
    if(loaded.exit_code!=ExitCode::Success)return static_cast<int>(loaded.exit_code);
    PlayerConfig config{};config.width=1920;config.height=1080;
    config.create_window=true;config.visible_window=false;config.borderless_window=true;config.present_sync_interval=1;
    config.wait_for_gpu_each_frame=true;config.allow_audio_package=true;
    const auto package_hash=nw191::hash(bytes.data(),bytes.size());
    std::printf("NW191 {\"event\":\"context_config\",\"package_sha256\":\"%s\",\"width\":%u,\"height\":%u,"
        "\"create_window\":%u,\"visible_window\":%u,\"borrowed_window\":%u,\"borderless_window\":%u,"
        "\"present_sync_interval\":%u,\"frames_in_flight\":%u,\"wait_for_gpu_each_frame\":%u,"
        "\"allow_audio_package\":%u,\"allow_software_adapter\":%u,\"enable_validation\":%u,\"headless\":%u,"
        "\"profile_gpu_stages\":%u,\"force_non_aliased_plan\":%u}\n",
        package_hash.c_str(),config.width,config.height,config.create_window?1u:0u,config.visible_window?1u:0u,
        config.presentation_window?1u:0u,config.borderless_window?1u:0u,config.present_sync_interval,config.frames_in_flight,
        config.wait_for_gpu_each_frame?1u:0u,config.allow_audio_package?1u:0u,config.allow_software_adapter?1u:0u,
        config.enable_validation?1u:0u,config.headless?1u:0u,config.profile_gpu_stages?1u:0u,
        config.force_non_aliased_plan?1u:0u);std::fflush(stdout);
    if(verify) {
        const auto& pkg=loaded.package;
        for(std::size_t i=0;i<pkg.initialization.size();++i) {
            nw191::ordinal=static_cast<unsigned int>(i);
            const auto& op=pkg.initialization[i];
            const auto operand_hash=nw191::instruction_hash(op);
            if(operand_hash.empty())return 2;
            std::printf("NW191 {\"event\":\"init_operand\",\"ordinal\":%u,\"operation\":\"%s\",\"sha256\":\"%s\"}\n",
                        nw191::ordinal,op.opcode.c_str(),operand_hash.c_str());
            if(op.opcode=="init.create_root_signature") {
                if(op.operands.size()!=1)return 2;
                const auto rid=op.operands[0].u32;
                bool found=false;
                for(const auto& r:pkg.root_signatures)if(r.root_signature_id==rid) {
                    nw191::payload("root",rid,rid,r.blob.data(),r.blob.size());found=true;break;
                }
                if(!found)return 2;
            } else if(op.opcode=="init.create_pipeline") {
                if(op.operands.size()!=2)return 2;
                const auto sid=op.operands[0].u32,rid=op.operands[1].u32;
                bool found=false;
                for(const auto& s:pkg.shaders)if(s.shader_id==sid && s.root_signature_id==rid) {
                    nw191::payload("compute",sid,rid,s.blob.data(),s.blob.size());found=true;break;
                }
                if(!found)return 2;
            }
        }
        std::puts("NW191 {\"event\":\"completed\"}");return 0;
    }
    if(!SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))return 2;
    PackagePlayer player(config);
    const auto init=player.initialize(loaded.package);
    std::printf("NW191 {\"event\":\"context_init\",\"exit\":%d}\n",static_cast<int>(init));std::fflush(stdout);
    if(init!=ExitCode::Success){player.Report(true);return static_cast<int>(init);}
    // The sibling uses its own window, shown after INIT, and a fixed checked tick. The
    // original borrowed-window/clock/audio route remains a distinct H case.
    const auto hwnd=static_cast<HWND>(player.playback_window_handle());
    if(!hwnd)return 2;
    ShowWindow(hwnd,SW_SHOW);
    nw191::ordinal=0xffffffffu;
    nw191::boundary("frame_tick0","begin");
    const auto frame=player.renderAtTick(0);
    nw191::boundary("frame_tick0","end");
    if(frame!=ExitCode::Success)player.Report(true);
    NativePresentationSnapshot actual{};
    const bool native=player.queryNativePresentation(actual);
    std::printf("NW191 {\"event\":\"context_frame\",\"exit\":%d,\"presented\":%llu,\"native\":%u,"
        "\"width\":%llu,\"height\":%u,\"software\":%u}\n",static_cast<int>(frame),
        static_cast<unsigned long long>(player.frames_presented()),native?1u:0u,
        static_cast<unsigned long long>(actual.display_width),actual.display_height,actual.software_adapter?1u:0u);
    std::fflush(stdout);
    const auto shutdown=player.shutdown();
    if(frame!=ExitCode::Success)return static_cast<int>(frame);
    if(shutdown!=ExitCode::Success)return static_cast<int>(shutdown);
    if(!native||actual.software_adapter||actual.display_width!=1920||actual.display_height!=1080)return 43;
    std::puts("NW191 {\"event\":\"completed\"}");return 0;
}
