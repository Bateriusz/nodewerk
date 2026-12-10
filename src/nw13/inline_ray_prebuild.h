#pragma once

#include <cstdint>

namespace nw::film {

// DXR sizing may inspect whether a GPUVA is null, without dereferencing it.
// Use the very same TLAS inputs for sizing and for the recorded build.
template <class Device, class Inputs, class PrebuildInfo>
bool QueryTopLevelPrebuildInfo(Device* device, Inputs& build_inputs,
                               std::uint64_t instance_address, PrebuildInfo* sizes) {
    if (instance_address == 0u) return false;
    build_inputs.InstanceDescs = instance_address;
    device->GetRaytracingAccelerationStructurePrebuildInfo(&build_inputs, sizes);
    return true;
}

} // namespace nw::film
