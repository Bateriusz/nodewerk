#include "fixed_attributes.hpp"
#include <utility>

namespace nw160 {
namespace {
constexpr Status pass{Kind::Ok, "ok", 0};
constexpr DWORD attributes = 2; // J at birth, plus exactly the two worker endpoints
Status api(const char* stage) noexcept { return {Kind::ApiFailure, stage, GetLastError()}; }
Status mismatch(const char* stage, DWORD observed = 0) noexcept {
    return {Kind::Mismatch, stage, observed};
}
}

Status FixedWorkerAttributes::acquire() noexcept {
    inner_.emplace(PrivateJob::create());
    if (!inner_->first.ok()) return inner_->first;
    HANDLE& job = inner_->job.handle_; // final nonmoving owner after create()
    DWORD flags = 0;
    if (!GetHandleInformation(job, &flags)) return api("attributes.job_flags");
    if (flags != 0) return mismatch("attributes.job_flags", flags);
    const Status endpoints = events_.prepare_separate_from(job);
    if (!endpoints.ok()) return endpoints;

    SIZE_T capacity = 0;
    if (InitializeProcThreadAttributeList(nullptr, attributes, 0, &capacity))
        return mismatch("attributes.size_query_succeeded");
    const DWORD probe = GetLastError();
    if (probe != ERROR_INSUFFICIENT_BUFFER) return {Kind::ApiFailure, "attributes.size_query", probe};
    if (!capacity) return mismatch("attributes.empty_size");

    storage_ = LocalAlloc(LMEM_FIXED, capacity);
    if (!storage_) return api("attributes.allocate");
    auto list = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage_);
    SIZE_T used = capacity;
    if (!InitializeProcThreadAttributeList(list, attributes, 0, &used))
        return api("attributes.initialize");
    initialized_ = true; // even if the successful call's size fails the check below
    if (!used || used > capacity) return mismatch("attributes.initialized_size");

    // Both values are existing owner slots, not stack temporaries or new
    // kernel handles. They and the list remain live until explicit deletion.
    if (!UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST,
                                   &job, sizeof(HANDLE), nullptr, nullptr))
        return api("attributes.job_list");
    if (!UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                   events_.worker_.data(), events_.worker_.size()*sizeof(HANDLE),
                                   nullptr, nullptr))
        return api("attributes.handle_list");
    return pass;
}

Status FixedWorkerAttributes::prepare() noexcept {
    if (attempted_ || closed_) return mismatch("attributes.not_fresh");
    attempted_ = true;
    const Status first = acquire();
    if (!first.ok()) (void)close();
    return first;
}

FixedAttributeClose FixedWorkerAttributes::close() noexcept {
    if (!closed_) {
        closed_ = true;
        if (initialized_) {
            DeleteProcThreadAttributeList(reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage_));
            initialized_ = false;
            receipt_.list_deleted = true;
        }
        if (const auto block = std::exchange(storage_, nullptr)) {
            if (LocalFree(block)) receipt_.storage = {CloseState::Unverified, GetLastError()};
            else receipt_.storage = {CloseState::Closed, 0};
        }
        receipt_.events = events_.close();
        if (inner_) receipt_.job = inner_->first.ok() ? inner_->job.close() : inner_->cleanup;
    }
    return receipt_;
}
FixedWorkerAttributes::~FixedWorkerAttributes() { (void)close(); }
} // namespace nw160
