#pragma once

#include "private_job.hpp"

namespace nw160 {
struct PairClose {
    CloseResult thread;
    CloseResult process;
};

// The fixed creator is the sole caller of take_created(), immediately following
// one successful native creation. No adoption from reopened PIDs or observers.
class ReturnedPair {
public:
    ReturnedPair() noexcept = default;
    ReturnedPair(const ReturnedPair&) = delete;
    ReturnedPair& operator=(const ReturnedPair&) = delete;
    ReturnedPair(ReturnedPair&& other) noexcept;
    ReturnedPair& operator=(ReturnedPair&&) = delete;
    ~ReturnedPair();

    // On success consume AND clear the caller's original PROCESS_INFORMATION.
    // On refusal leave both owners unchanged: any source handles remain the
    // creator's responsibility. A failed/interrupted creation is not input.
    [[nodiscard]] Status take_created(PROCESS_INFORMATION& original) noexcept;
    [[nodiscard]] Status inspect_live(const PrivateJob& job,
                                      const MemberIdentity& independently_expected) const noexcept;
    // Fixed inner job J only: bracket its quiescent one-worker inventory with
    // observations of this original pair. No guard, ready signal, suspension,
    // future liveness or authority to release follows from a successful read.
    [[nodiscard]] Status inspect_sole_live_worker(const PrivateJob& inner_job,
                                                  const MemberIdentity& independently_expected) const noexcept;
    [[nodiscard]] PairClose close() noexcept;
private:
    PROCESS_INFORMATION held_{};
    bool fresh_ = true;
};
} // namespace nw160
