#pragma once
#include "fixed_events.hpp"
#include <optional>

namespace nw160 {
struct FixedAttributeClose {
    bool list_deleted; // DeleteProcThreadAttributeList returned; it has no status
    CloseResult storage;
    FixedEventClose events;
    CloseResult job;
};

// One dedicated, single-threaded monitor operation. This owner creates its
// own fresh inputs; no caller-supplied handles, attributes or launch surface.
class FixedWorkerAttributes {
public:
    FixedWorkerAttributes() noexcept = default;
    FixedWorkerAttributes(const FixedWorkerAttributes&) = delete;
    FixedWorkerAttributes& operator=(const FixedWorkerAttributes&) = delete;
    FixedWorkerAttributes(FixedWorkerAttributes&&) = delete;
    FixedWorkerAttributes& operator=(FixedWorkerAttributes&&) = delete;
    ~FixedWorkerAttributes();
    [[nodiscard]] Status prepare() noexcept;
    [[nodiscard]] FixedAttributeClose close() noexcept;

private:
    Status acquire() noexcept;
    std::optional<Creation> inner_;
    FixedWorkerEvents events_;
    HLOCAL storage_{};
    bool initialized_ = false, attempted_ = false, closed_ = false;
    FixedAttributeClose receipt_{};
};
} // namespace nw160
