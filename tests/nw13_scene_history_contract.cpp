#include "nw13/ray_search_status.h"
#include "package_loader.h"
#include "package_player.h"
#include "nw13/inline_ray_prebuild.h"
#include "nw13/inline_ray_root.h"

#include <algorithm>
#include <cstdint>
#include <cstdio>

struct RootRecorder {
    unsigned writes = 0;
    std::uint32_t slot = 0;
    std::uint64_t address = 0;
    void SetComputeRootShaderResourceView(std::uint32_t root_slot, std::uint64_t gpu_address) {
        ++writes;
        slot = root_slot;
        address = gpu_address;
    }
};

struct TopInputs {
    std::uint64_t InstanceDescs = 0u;
    unsigned NumDescs = 1u;
};

struct PrebuildInfo {
    std::uint64_t ResultDataMaxSizeInBytes = 0u;
};

struct PrebuildRecorder {
    const TopInputs* queried = nullptr;
    void GetRaytracingAccelerationStructurePrebuildInfo(const TopInputs* inputs, PrebuildInfo* out) {
        queried = inputs;
        // Model the permitted distinction without dereferencing a GPU address.
        out->ResultDataMaxSizeInBytes = inputs->InstanceDescs == 0u ? 1024u : 2048u;
    }
};

int main(int argc, char** argv) {
    // Only the reserved alpha in a complete pixel is a diagnostic.
    std::uint32_t alpha_samples[12]{0xbf800000u,0u,0u,0x3f800000u,
                              0u,0u,0u,0xbf800000u,
                              0u,0u,0u,0x80000000u};
    const auto* rgba=reinterpret_cast<const std::uint8_t*>(alpha_samples);
    if(nw::film::CountUnresolvedPixels(rgba,sizeof(alpha_samples))!=1u ||
       nw::film::CountUnresolvedPixels(rgba,31u)!=0u)return 91;

    if (argc != 2) return 1;
    TopInputs build_inputs;
    PrebuildInfo sizes;
    PrebuildRecorder recorder;
    if (nw::film::QueryTopLevelPrebuildInfo(&recorder, build_inputs, 0u, &sizes) ||
        recorder.queried != nullptr || sizes.ResultDataMaxSizeInBytes != 0u) return 14;
    constexpr std::uint64_t instance_address = 0x1234500000ULL;
    if (!nw::film::QueryTopLevelPrebuildInfo(&recorder, build_inputs, instance_address, &sizes) ||
        recorder.queried != &build_inputs || build_inputs.InstanceDescs != instance_address ||
        build_inputs.NumDescs != 1u || sizes.ResultDataMaxSizeInBytes != 2048u) return 15;
    using Cache = nw::player::SampledHistoryCache;
    using Reuse = Cache::Reuse;
    Cache cache;
    if (cache.Select(0u) != Reuse::Rebuild ||
        cache.Select(Cache::invalid) != Reuse::Rebuild) return 7;
    // Simulate the tag publication rule for raw samples on seek, same
    // predecessor, aligned and non-aligned render ticks, and tick zero.
    constexpr std::uint64_t samples[] = {0,399,400,800,1200,1201,2000,2400,800,1200};
    constexpr Reuse expected[] = {Reuse::Rebuild,Reuse::Previous,Reuse::Previous,
        Reuse::Current,Reuse::Current,Reuse::Previous,Reuse::Rebuild,
        Reuse::Current,Reuse::Rebuild,Reuse::Current};
    for (std::size_t i=0;i<sizeof(samples)/sizeof(samples[0]);++i) {
        const auto step=samples[i]/400u;
        const auto past=(step ? step-1u : 0u)*400u;
        if (cache.Select(past)!=expected[i]) return 8;
        cache.Commit(past,samples[i]);
    }
    // Previous is preferred when both buffers contain tick zero; failure
    // or reinitialization invalidates both tags rather than publishing.
    cache.Commit(0,0);
    if (cache.Select(0)!=Reuse::Previous) return 9;
    cache={};
    if (cache.Select(0)!=Reuse::Rebuild || cache.Select(1200)!=Reuse::Rebuild) return 10;
    // Independently model both persistent surfaces over arbitrary jumps,
    // quantized ticks, repeated zero and invalidation events.
    std::uint64_t seed=0x9e3779b97f4a7c15ULL, current=Cache::invalid,previous=Cache::invalid;
    for (unsigned i=0;i<100000;++i) {
        seed=seed*6364136223846793005ULL+1;
        auto t=(seed>>32)%100000;
        if(i%9==0)t=(t/400)*400;
        if(i%5==0)t=0;
        if(i%13==0){cache={};current=previous=Cache::invalid;}
        const auto step=t/400, past=(step?step-1:0)*400;
        switch(cache.Select(past)){
            case Reuse::Previous: if(previous!=past)return 11;break;
            case Reuse::Current: if(current!=past)return 12;previous=current;break;
            case Reuse::Rebuild: previous=past;break;
        }
        current=t;
        if(previous!=past)return 13;
        cache.Commit(past,t);
    }
    RootRecorder restore;
    nw::film::BindSampleRootTlas(&restore, 1u, 100u);
    // The player switches from sample root 1 to feedback root 2, temporarily
    // uses its own display root to present, then restores feedback root 2.
    nw::film::BindSampleRootTlas(&restore, 2u, 200u);
    if (restore.writes != 1 || restore.slot != 2u || restore.address != 100u) return 4;
    const auto loaded = nw::player::LoadPackageFromFile(argv[1]);
    if (loaded.exit_code != nw::player::ExitCode::Success) {
        return static_cast<int>(loaded.exit_code);
    }
    auto rejected = [](const nw::package::Package& invalid) {
        std::vector<nw::package::Diagnostic> notes;
        if (nw::package::ValidatePackage(invalid, notes)) return false;
        return std::any_of(notes.begin(), notes.end(), [](const auto& note) {
            return note.code == "package_history_sampled_schedule";
        });
    };
    for (const std::size_t destination : {1u, 7u}) {
        auto malformed = loaded.package;
        auto step = malformed.frame[4];
        malformed.frame.erase(malformed.frame.begin() + 4);
        malformed.frame.insert(malformed.frame.begin() + destination, step);
        if (!rejected(malformed)) return 5;
    }
    auto malformed = loaded.package;
    malformed.frame[12].operands[2] = malformed.frame[13].operands[2];
    if (!rejected(malformed)) return 6;
    nw::player::PackagePlayer player;
    if (!player.BuildFramePlanForTesting(loaded.package)) {
        std::fprintf(stderr, "%s\n", player.diagnostics_json().c_str());
        return 2;
    }
    constexpr std::uint64_t largest_uint = UINT32_MAX;
    constexpr std::uint64_t ticks[] = {0, 399, 400, 288000, 192000, 1200, 148800,
                                       largest_uint, largest_uint + 1u};
    for (auto tick : ticks) {
        const auto previous_work = player.history_steps_executed();
        if (!player.ApplyFramePlanForTesting(tick) ||
            player.history_steps_executed() != previous_work + 1 ||
            player.history_pending_ticks() != 0 ||
            player.last_root_constants()[0] != std::min(tick, largest_uint)) {
            std::fprintf(stderr, "planner failed at tick %llu: %s\n",
                         static_cast<unsigned long long>(tick), player.diagnostics_json().c_str());
            return 3;
        }
    }
    std::printf("Scene History verified %llu bounded predecessor steps\n",
                static_cast<unsigned long long>(player.history_steps_executed()));
}
