// Test double for the portable producer. No Windows SDK or actual adapter.
#include "contract.hpp"
#include <iostream>
#include <utility>
using namespace nw160;
struct Fake {
    std::string mode;
    unsigned creates{}, queries{};
    Adapter warp() {return {0x80000000u,1,0x1414,0x8c,true};}
    std::optional<Adapter> next(U32 i) {
        if (mode=="enum_failure" && i==2) throw Error("enumeration.failure");
        if (mode=="over_limit" && i<17) return i ? Adapter{0,i,1,2,false}:warp();
        if (i==0) return Adapter{0,4,0x10de,2,false};
        if (i==1 && mode!="missing") {
            auto a=warp();
            if(mode=="hardware_substitution") a.software=false;
            return a;
        }
        if(i==2 && mode=="duplicate") return warp();
        return std::nullopt;
    }
    U32 create_fl12() { ++creates; return mode=="create_failed" ? 0x80004005u : 0u; }
    std::pair<U32,U32> device_luid() {
        if(mode=="create_failed") throw Error("device.read_after_failure");
        return {warp().hi,mode=="wrong_device"?11u:warp().lo};
    }
    Query feature(Feature f) {
        ++queries;
        if(mode=="create_failed") throw Error("query.after_failure");
        if(f==Feature::sm && (mode=="bad_sm" || mode=="multiple")) return {0,0x66};
        if(f==Feature::sm) return {0, mode=="low_sm"?0x64u:0x65u};
        if(f==Feature::mesh && (mode=="mesh_s_false" || mode=="multiple")) return {1,10};
        if(f==Feature::mesh) return mode=="query_failed"?Query{0x80070057u,999}:Query{0,10};
        return {0,mode=="bad_tier"?13u:mode=="mixed"?10u:12u};
    }
};
int main(int argc,char** argv) {
    try {
        need(argc>=2,"test.arguments");
        Fake source{argv[1]};
        auto s=collect(source,origin(argc-1,argv+1));
        need(source.creates==1 && source.queries==(source.mode=="create_failed"?0u:3u),"test.call_order");
        std::cout << s;
        return 0;
    } catch (const std::exception& e) {std::cerr << e.what() << '\n';return 1;}
}
