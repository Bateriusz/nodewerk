#pragma once

// Private, unlinked Common/headless object. Native ownership guards are source
// integration, not an executable acquisition or retirement receipt. The
// mandatory external custody/containment boundary is deliberately undefined.
#if !defined(_WIN32) || !defined(_WIN64) || !defined(NW08_AUTHORING_RUNTIME) || !NW08_AUTHORING_RUNTIME
#error "The D4 tap requires the Windows x64 authoring translation unit"
#endif

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <new>
#include <d3d12.h>

namespace nw::d4tap {
// The ledger remains a policy component. NativeSession below supplies real
// retained references, actual fence reads and source-bound generation seams.
// Policy tests with API doubles are not native GPU or containment evidence.
namespace lifetime {
using Value = std::uint64_t;
inline constexpr Value sentinel = UINT64_MAX;

struct Owner {
    const void* session = nullptr;
    Value session_generation = 0;
    ID3D12CommandQueue* queue = nullptr;
    ID3D12Fence* fence = nullptr;
    Value fence_generation = 0;

    constexpr bool valid() const noexcept {
        return session && session_generation && queue && fence && fence_generation;
    }
    constexpr bool same(const Owner& o) const noexcept {
        return session == o.session && session_generation == o.session_generation &&
               queue == o.queue && fence == o.fence && fence_generation == o.fence_generation;
    }
};

enum class Site { init_dispatch, init_history, init_upload, render, output_copy };
enum class Phase { empty, reserved, unfenced, failed_signal, pending, retired };

struct Ticket {
    Owner owner{};
    std::size_t slot = 0;
    ID3D12GraphicsCommandList* list = nullptr;
    ID3D12CommandAllocator* allocator = nullptr;
    Value recording = 0;
    Value submission = 0;
    Value closure = 0; // identity of the externally retained immutable closure
    Value target = 0;
    Site site = Site::init_dispatch;

    constexpr bool same(const Ticket& t) const noexcept {
        return owner.same(t.owner) && slot == t.slot && list == t.list &&
               allocator == t.allocator && recording == t.recording &&
               submission == t.submission && closure == t.closure &&
               target == t.target && site == t.site;
    }
};

// Only the registered, serialized owner may supply these facts. Fence values
// are actual fresh reads on its exclusive fence, never peer claims or cached
// event results. The owner must enforce this premise outside this policy core.
template <std::size_t Capacity>
class Ledger final {
    static_assert(Capacity > 0, "submission ledger needs a fixed capacity");
    struct Entry { Ticket ticket{}; Phase phase = Phase::empty; };
    std::array<Entry, Capacity> entries_{};
    Owner owner_{};
    Value completed_ = 0;
    Value reserved_ = 0;
    Value signaled_ = 0;
    Value submission_ = 0;
    bool bound_ = false;
    bool failed_ = false;
    bool proof_lost_ = false;

    constexpr bool fail() noexcept { failed_ = true; return false; }
    constexpr bool bound_to(const Owner& o) const noexcept {
        return bound_ && owner_.same(o);
    }
    static constexpr bool admitted(Site site) noexcept {
        switch (site) {
        case Site::init_dispatch: case Site::init_history: case Site::init_upload:
        case Site::render: case Site::output_copy: return true;
        }
        return false;
    }
    static constexpr bool occupied(Phase p) noexcept {
        return p != Phase::empty && p != Phase::retired;
    }
    constexpr Entry* find(const Ticket& t) noexcept {
        if (!bound_to(t.owner) || t.slot >= Capacity) return nullptr;
        Entry& e = entries_[t.slot];
        return e.phase != Phase::empty && e.ticket.same(t) ? &e : nullptr;
    }
    constexpr const Entry* find(const Ticket& t) const noexcept {
        if (!bound_to(t.owner) || t.slot >= Capacity) return nullptr;
        const Entry& e = entries_[t.slot];
        return e.phase != Phase::empty && e.ticket.same(t) ? &e : nullptr;
    }
    constexpr bool observe(const Owner& o, Value completed) noexcept {
        if (!bound_to(o) || proof_lost_) return fail();
        // On an exclusive fence completion cannot rewind, be a removal
        // sentinel, or exceed the highest *successful* queue Signal. If it
        // does, subsequent numerical values cannot restore cleanup authority.
        if (completed == sentinel || completed < completed_ || completed > signaled_) {
            proof_lost_ = true;
            return fail();
        }
        completed_ = completed;
        return true;
    }

public:
    constexpr Ledger() noexcept = default;
    Ledger(const Ledger&) = delete;
    Ledger& operator=(const Ledger&) = delete;

    // One session/fence generation only. No reset or rebinding after failure.
    constexpr bool bind(const Owner& o, Value initial_completed) noexcept {
        if (bound_ || failed_ || !o.valid() || initial_completed == sentinel) return fail();
        owner_ = o;
        completed_ = reserved_ = signaled_ = initial_completed;
        bound_ = true;
        return true;
    }
    constexpr bool failed() const noexcept { return failed_; }
    constexpr bool proof_lost() const noexcept { return proof_lost_; }
    constexpr void invalidate() noexcept { failed_ = true; }
    constexpr void lose_proof() noexcept { failed_ = proof_lost_ = true; }
    constexpr Phase phase(const Ticket& t) const noexcept {
        const Entry* e = find(t);
        return e ? e->phase : Phase::empty;
    }

    // Reserve fixed capacity and a fresh target before the void Execute call.
    // The slot's list/allocator identities are stable for this session; the
    // recording generation advances on reuse. Refuse aliasing live slots.
    constexpr bool reserve(const Ticket& t, Value fresh_completed) noexcept {
        if (failed_ || !bound_to(t.owner) || t.slot >= Capacity || !admitted(t.site) ||
            !t.list || !t.allocator || !t.recording || !t.submission || !t.closure ||
            t.submission <= submission_ || !t.target || t.target == sentinel) return fail();
        if (!observe(t.owner, fresh_completed)) return false;
        if (t.target <= reserved_ || t.target <= completed_) return fail();
        Entry& e = entries_[t.slot];
        if (occupied(e.phase)) return fail();
        if (e.phase == Phase::retired && (e.ticket.list != t.list ||
            e.ticket.allocator != t.allocator || t.recording <= e.ticket.recording)) return fail();
        // Serialized reservation/Execute/Signal, with multiple *signaled*
        // operations allowed pending at once. No later submit while an earlier
        // Execute lacks its Signal decision, or while a reservation is unused.
        for (const Entry& other : entries_) {
            if (other.phase == Phase::reserved || other.phase == Phase::unfenced ||
                other.phase == Phase::failed_signal) return fail();
            if (occupied(other.phase) && (other.ticket.list == t.list ||
                other.ticket.allocator == t.allocator || other.ticket.closure == t.closure)) return fail();
        }
        e.ticket = t;
        e.phase = Phase::reserved;
        reserved_ = t.target;
        submission_ = t.submission;
        return true;
    }

    // Call before ExecuteCommandLists. Once armed, never infer that no work
    // was submitted from an exception, failed HRESULT elsewhere, or zero slot.
    constexpr bool arm(const Ticket& t) noexcept {
        Entry* e = find(t);
        if (failed_ || !e || e->phase != Phase::reserved) return fail();
        e->phase = Phase::unfenced;
        return true;
    }
    // Only usable while still reserved, i.e. definitely before Execute.
    // Keep generation/target high-water marks even for a canceled reservation.
    constexpr bool cancel_before_execute(const Ticket& t) noexcept {
        Entry* e = find(t);
        if (!e || e->phase != Phase::reserved) return fail();
        e->phase = Phase::retired;
        invalidate();
        return true;
    }
    // These are called at the actual queue->Signal result site, not on intent.
    constexpr bool signal_succeeded(const Ticket& t) noexcept {
        Entry* e = find(t);
        if (failed_ || !e || e->phase != Phase::unfenced || t.target <= signaled_) return fail();
        e->phase = Phase::pending;
        signaled_ = t.target;
        return true;
    }
    constexpr bool signal_failed(const Ticket& t) noexcept {
        Entry* e = find(t);
        if (!e || e->phase != Phase::unfenced) return fail();
        e->phase = Phase::failed_signal;
        return fail();
    }
    // Observe the actual stock wait's first read before it branches. A later
    // plausible read cannot erase an already observed impossible value.
    constexpr bool observe_before_wait(const Ticket& t, const Owner& observer,
                                       Value fresh_completed) noexcept {
        Entry* e = find(t);
        if (failed_ || !e || (e->phase != Phase::pending && e->phase != Phase::retired)) return fail();
        return observe(observer, fresh_completed);
    }
    // Normal wait success is insufficient without a checked completed value.
    // A failed wait cannot be turned into a successful operation by cleanup.
    constexpr bool finish_wait(const Ticket& t, const Owner& observer,
                               bool wait_ok, Value fresh_completed) noexcept {
        Entry* e = find(t);
        if (failed_ || !e || (e->phase != Phase::pending && e->phase != Phase::retired)) return fail();
        // Even a failed wait may be accompanied by a fresh observation.
        // Never discard a removal sentinel or impossible value because the
        // wait also failed; that would wrongly permit later numeric cleanup.
        if (!observe(observer, fresh_completed) || !wait_ok ||
            fresh_completed < t.target) return fail();
        e->phase = Phase::retired;
        return true;
    }
    // Separate cleanup-only path after failure. A successful Signal is still
    // mandatory; a failed Signal can never be cleared by a numerical value.
    constexpr bool retire_after_failure(const Ticket& t, const Owner& observer,
                                        Value fresh_completed) noexcept {
        Entry* e = find(t);
        if (!failed_ || !e || e->phase != Phase::pending ||
            !observe(observer, fresh_completed) || fresh_completed < t.target) return fail();
        e->phase = Phase::retired;
        return true;
    }
    // These are policy predicates, not permission to Map/release native objects
    // without the external owner's complete closure and teardown proof.
    constexpr bool usable(const Ticket& t) const noexcept {
        return bound_ && !failed_ && !proof_lost_ && phase(t) == Phase::retired;
    }
    constexpr bool all_accounted() const noexcept {
        if (!bound_ || proof_lost_) return false;
        for (const Entry& e : entries_) if (occupied(e.phase)) return false;
        return true;
    }
};
} // namespace lifetime

class NativeSession;
struct Custody {
    const void* player = nullptr;
    std::uint64_t generation = 0;
    DWORD thread = 0;
    const void* durable_lease = nullptr;
};
// These are mandatory, deliberately unresolved link dependencies. This slice
// provides neither a supervisor/lease implementation nor a runnable fallback.
// A future reviewed binding must own the actual Player and its platform until
// every obligation is discharged. Missing binding is a pre-initialize refusal.
const Custody* required_custody(NativeSession&, const void* player) noexcept;
[[noreturn]] void contain_unresolved(NativeSession&, const char* reason) noexcept;

class NativeSession final {
    using Value = lifetime::Value;
    using Phase = lifetime::Phase;
    using Ticket = lifetime::Ticket;
    // Frozen against the stock kMaxFramesInFlight; checked in the generated TU.
    static constexpr std::size_t slots = 3;
    struct Closure {
        std::unique_ptr<IUnknown*[]> objects;
        std::unique_ptr<SIZE_T[]> descriptors;
        std::size_t capacity = 0, count = 0, descriptor_count = 0;
        bool allocate(std::size_t n) noexcept {
            objects.reset(new (std::nothrow) IUnknown*[n]{});
            descriptors.reset(new (std::nothrow) SIZE_T[n]{});
            capacity = n;
            return objects && descriptors;
        }
        bool hold(IUnknown* object) noexcept {
            if (!object) return true;
            for (std::size_t i = 0; i < count; ++i)
                if (objects[i] == object) return true;
            if (count == capacity) return false;
            object->AddRef();
            objects[count++] = object;
            return true;
        }
        bool descriptor(SIZE_T handle) noexcept {
            if (!handle) return true;
            if (descriptor_count == capacity) return false;
            descriptors[descriptor_count++] = handle;
            return true;
        }
        bool contains(SIZE_T handle) const noexcept {
            for (std::size_t i = 0; i < descriptor_count; ++i)
                if (descriptors[i] == handle) return true;
            return false;
        }
        void clear() noexcept {
            while (count) {
                IUnknown* object = objects[--count];
                objects[count] = nullptr;
                object->Release();
            }
            descriptor_count = 0;
        }
    };
    struct Recording {
        const void* frame = nullptr;
        ID3D12GraphicsCommandList* list = nullptr;
        ID3D12CommandAllocator* allocator = nullptr;
        ID3D12Resource* upload = nullptr;
        Value upload_size = 0, generation = 0;
    };
    lifetime::Ledger<slots> ledger_;
    std::array<Closure, slots> closure_;
    std::array<Recording, slots> recording_{};
    std::array<Ticket, slots> ticket_{};
    lifetime::Owner owner_{};
    const Custody* custody_ = nullptr;
    const void* platform_ = nullptr;
    ID3D12Device* device_ = nullptr;
    HANDLE event_ = nullptr;
    ID3D12Resource* stage_ = nullptr;
    std::size_t frame_count_ = 0;
    Value submission_ = 0;
    bool started_ = false, bound_ = false, closed_ = false;

    bool thread() const noexcept {
        return custody_ && custody_->player == owner_.session &&
               custody_->generation == owner_.session_generation &&
               custody_->durable_lease && custody_->thread == GetCurrentThreadId();
    }
    bool fail() noexcept { ledger_.invalidate(); return false; }
    bool live(std::size_t i) const noexcept {
        const Phase p = ledger_.phase(ticket_[i]);
        return p != Phase::empty && p != Phase::retired;
    }
    template <class Frame>
    std::size_t slot_of(const Frame& frame) const noexcept {
        for (std::size_t i = 0; i < frame_count_; ++i) {
            const auto& r = recording_[i];
            if (r.frame == &frame && r.list == frame.command_list &&
                r.allocator == frame.allocator && r.upload == frame.upload &&
                r.upload_size == frame.upload_size) return i;
        }
        return slots;
    }
    template <class State>
    bool same(const State& state) const noexcept {
        if (!bound_ || closed_ || !thread() || platform_ != &state ||
            device_ != state.device || owner_.queue != state.queue ||
            owner_.fence != state.fence || event_ != state.fence_event ||
            state.frames.size() != frame_count_ || state.swapchain ||
            state.stage_profile.enabled()) return false;
        for (std::size_t i = 0; i < frame_count_; ++i)
            if (slot_of(state.frames[i]) != i) return false;
        return true;
    }
    template <class State>
    bool capture(Closure& c, const State& s, ID3D12Resource* transient) noexcept {
        // All actual Common PlatformState owners, not a caller's closure flag.
        // Stage profiling and optional native backends are refused elsewhere.
        if (!c.hold(s.factory) || !c.hold(s.adapter) || !c.hold(s.device) ||
            !c.hold(s.queue) || !c.hold(s.fence) || !c.hold(s.rtv_heap) ||
            !c.hold(s.cbv_srv_uav_heap) || !c.hold(s.sampler_heap) ||
            !c.hold(static_cast<ID3D12Heap*>(s.package_heap)) ||
            !c.hold(s.display_root_signature) || !c.hold(s.display_pipeline) ||
            !c.hold(s.display_texture) || !c.hold(s.timestamp_heap) ||
            !c.hold(s.timestamp_readback) || !c.hold(stage_) || !c.hold(transient)) return false;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        if (!c.hold(s.package_rtv_heap) || !c.hold(s.package_dsv_heap) ||
            !c.hold(s.indirect_signature)) return false;
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
        if (!c.hold(s.info_queue) || !c.hold(s.info_queue1)) return false;
#endif
        for (auto* object : s.backbuffers) if (!c.hold(object)) return false;
        for (const auto& frame : s.frames)
            if (!c.hold(frame.allocator) || !c.hold(frame.command_list) || !c.hold(frame.upload)) return false;
        for (const auto& resource : s.resources) {
            if (!c.hold(resource.resource) || !c.hold(resource.upload) ||
                !c.descriptor(resource.cpu_handle.ptr)) return false;
#if NW06_COMPILE_COMBINED_BINDINGS
            if (!c.descriptor(resource.srv_cpu_handle.ptr)) return false;
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (!c.descriptor(resource.rtv_cpu_handle.ptr) || !c.descriptor(resource.dsv_cpu_handle.ptr)) return false;
#endif
        }
        for (const auto& root : s.root_signatures) if (!c.hold(root.root_signature)) return false;
        for (const auto& pso : s.pipelines) if (!c.hold(pso.pipeline_state)) return false;
        return true;
    }
public:
    NativeSession() noexcept = default;
    NativeSession(const NativeSession&) = delete;
    NativeSession& operator=(const NativeSession&) = delete;
    ~NativeSession() noexcept { release(); }

    bool begin(const void* player, std::size_t resources,
               std::size_t roots, std::size_t pipelines) noexcept {
        if (started_ || ledger_.failed() || !player) return fail();
        started_ = true;
        custody_ = required_custody(*this, player);
        if (!custody_ || custody_->player != player || !custody_->generation ||
            !custody_->durable_lease || custody_->thread != GetCurrentThreadId()) return fail();
        owner_.session = player;
        owner_.session_generation = custody_->generation;
        // Bound by the actual package inventories plus all fixed Common
        // platform/frame owners (<=32); four descriptor handles per resource.
        // Reserve before initialization, never in a failure/retirement path.
        const std::size_t maximum = static_cast<std::size_t>(-1) / sizeof(IUnknown*);
        if (resources > (maximum - 32u) / 4u) return fail();
        std::size_t capacity = 32u + resources * 4u;
        if (roots > maximum - capacity) return fail();
        capacity += roots;
        if (pipelines > maximum - capacity) return fail();
        capacity += pipelines;
        for (auto& closure : closure_) if (!closure.allocate(capacity)) return fail();
        return true;
    }

    template <class State>
    bool bind(State& state) noexcept {
        if (!started_ || bound_ || ledger_.failed() || !thread() ||
            !state.device || !state.queue || !state.fence || !state.fence_event ||
            state.frames.empty() || state.frames.size() > slots || state.swapchain ||
            state.stage_profile.enabled() || state.fence->GetCompletedValue() != 0u) return fail();
        platform_ = &state;
        device_ = state.device;
        owner_.queue = state.queue;
        owner_.fence = state.fence;
        owner_.fence_generation = 1u; // exactly one newly-created fence; no rebind
        event_ = state.fence_event;
        frame_count_ = state.frames.size();
        for (std::size_t i = 0; i < frame_count_; ++i) {
            const auto& f = state.frames[i];
            if (!f.allocator || !f.command_list || f.fence_value != 0u) return fail();
            for (std::size_t j = 0; j < i; ++j)
                if (recording_[j].list == f.command_list || recording_[j].allocator == f.allocator ||
                    (f.upload && recording_[j].upload == f.upload)) return fail();
            recording_[i] = {&f, f.command_list, f.allocator, f.upload, f.upload_size, 0u};
        }
        if (!ledger_.bind(owner_, 0u)) return false;
        bound_ = true;
        // This destination is created/owned here, not supplied by an ACK or a
        // nullable logging callback. Its creation precedes every Execute.
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = D3D12_HEAP_TYPE_READBACK;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width = 32u; desc.Height = 1u; desc.DepthOrArraySize = 1u;
        desc.MipLevels = 1u; desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (FAILED(device_->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc,
                D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&stage_))) || !stage_) return fail();
        return true;
    }

    bool failed() const noexcept { return ledger_.failed(); }
    bool active() const noexcept { return bound_ && !closed_; }
    bool allow_work() noexcept {
        return active() && thread() && !ledger_.failed() ? true : fail();
    }
    bool refused_operation() noexcept { return fail(); }
    void real_removal() noexcept { ledger_.lose_proof(); }

    template <class State, class Frame>
    bool writable(State& state, Frame& frame) noexcept {
        const std::size_t i = slot_of(frame);
        if (!same(state) || ledger_.failed() || i == slots || live(i)) return fail();
        return true;
    }
    template <class State, class Frame>
    bool recording(State& state, Frame& frame) noexcept {
        if (!writable(state, frame)) return false;
        auto& r = recording_[slot_of(frame)];
        if (r.generation == lifetime::sentinel) return fail();
        ++r.generation;
        return true;
    }
    bool descriptor_write(D3D12_CPU_DESCRIPTOR_HANDLE handle) noexcept {
        if (!allow_work() || !handle.ptr) return fail();
        for (std::size_t i = 0; i < frame_count_; ++i)
            if (live(i) && closure_[i].contains(handle.ptr)) return fail();
        return true;
    }

    template <class State, class Frame>
    bool before_execute(State& state, Frame& frame, lifetime::Site site,
                        Value target, ID3D12Resource* transient = nullptr) noexcept {
        if (!writable(state, frame) || !stage_ || submission_ == lifetime::sentinel) return fail();
        const std::size_t i = slot_of(frame);
        const auto& r = recording_[i];
        if (!r.generation || (site == lifetime::Site::output_copy && !transient) ||
            ((site == lifetime::Site::init_history || site == lifetime::Site::init_upload) && !frame.upload)) return fail();
        Closure& closure = closure_[i];
        closure.clear();
        if (!capture(closure, state, transient)) {
            closure.clear(); // this generation has not crossed Execute
            return fail();
        }
        Ticket next{owner_, i, frame.command_list, frame.allocator, r.generation,
                    ++submission_, submission_, target, site};
        if (!ledger_.reserve(next, owner_.fence->GetCompletedValue())) {
            closure.clear();
            return false;
        }
        ticket_[i] = next;
        return ledger_.arm(next); // may-have-submitted before the void call
    }
    template <class State, class Frame>
    bool signal(State& state, Frame& frame, Value target, bool success) noexcept {
        const std::size_t i = slot_of(frame);
        if (!same(state) || i == slots || ticket_[i].target != target) return fail();
        return success ? ledger_.signal_succeeded(ticket_[i]) : ledger_.signal_failed(ticket_[i]);
    }

    bool wait_admitted(ID3D12Fence* fence, Value target, HANDLE event, DWORD timeout) noexcept {
        if (!active() || ledger_.failed() || !thread() || fence != owner_.fence || event != event_ || timeout != 5000u ||
            !target || target == lifetime::sentinel) return fail();
        for (std::size_t i = 0; i < frame_count_; ++i) {
            if (ticket_[i].target != target) continue;
            const Phase phase = ledger_.phase(ticket_[i]);
            if (phase == Phase::pending || phase == Phase::retired) return true;
        }
        return fail();
    }
    bool after_wait(ID3D12Fence* fence, Value target, bool success) noexcept {
        if (!active() || !thread() || fence != owner_.fence) return fail();
        // Always fresh after the stock wait, including its fast-path/event wake.
        const Value completed = fence->GetCompletedValue();
        for (std::size_t i = 0; i < frame_count_; ++i) {
            if (ticket_[i].target != target) continue;
            if (!ledger_.finish_wait(ticket_[i], owner_, success, completed)) return false;
            closure_[i].clear();
            return true;
        }
        return fail();
    }
    bool observe_wait_start(ID3D12Fence* fence, Value target, Value completed) noexcept {
        if (!active() || ledger_.failed() || !thread() || fence != owner_.fence) return fail();
        // The generated stock wait supplies its one actual GetCompletedValue
        // result here, not a second read or the wait's projected exit code.
        for (std::size_t i = 0; i < frame_count_; ++i)
            if (ticket_[i].target == target)
                return ledger_.observe_before_wait(ticket_[i], owner_, completed);
        return fail();
    }
    bool cleanup_after_failure() noexcept {
        if (!bound_) return true; // no Execute is admitted before bind
        if (!ledger_.failed() || !thread() || closed_ || ledger_.proof_lost()) return false;
        for (std::size_t i = 0; i < frame_count_; ++i) {
            const Phase phase = ledger_.phase(ticket_[i]);
            if (phase == Phase::pending) {
                if (ledger_.retire_after_failure(ticket_[i], owner_, owner_.fence->GetCompletedValue()))
                    closure_[i].clear();
            }
        }
        return ledger_.all_accounted();
    }
    void failure_boundary(const char* reason) noexcept {
        ledger_.invalidate();
        if (bound_ && !closed_ && !cleanup_after_failure()) contain_unresolved(*this, reason);
    }
    void release() noexcept {
        if (closed_) return;
        if (bound_ && !ledger_.all_accounted()) {
            failure_boundary("teardown_has_outstanding_ownership");
        }
        for (auto& closure : closure_) closure.clear();
        if (stage_) { stage_->Release(); stage_ = nullptr; }
        closed_ = true;
    }
    void teardown_entry() noexcept {
        if (bound_ && !closed_ && !ledger_.all_accounted())
            failure_boundary("teardown_before_any_platform_owner_release");
    }
    template <class State>
    ID3D12Resource* destination(State& state, ID3D12GraphicsCommandList* list,
                              ID3D12Resource* source) noexcept {
        if (!same(state) || !allow_work() || !stage_ || !source) { fail(); return nullptr; }
        bool current = false, retained_source = false;
        for (std::size_t i = 0; i < frame_count_; ++i)
            if (recording_[i].list == list && recording_[i].generation && !live(i)) current = true;
        for (const auto& resource : state.resources)
            if (resource.resource == source) retained_source = true;
        const auto desc = source->GetDesc();
        const auto dest = stage_->GetDesc();
        if (!current || !retained_source || desc.Dimension != D3D12_RESOURCE_DIMENSION_BUFFER ||
            desc.Width < 424u || dest.Dimension != D3D12_RESOURCE_DIMENSION_BUFFER || dest.Width != 32u) {
            fail(); return nullptr;
        }
        return stage_;
    }
};

struct LastDispatch {
    std::uint32_t instruction;
    std::uint32_t shader;
    ID3D12PipelineState* pipeline;
};
template <class State>
inline bool after_uav_barrier(NativeSession& owner, State& state,
                             ID3D12GraphicsCommandList* list, ID3D12Resource* source,
                             std::uint32_t resource_id, std::uint32_t instruction,
                             std::uint64_t tick, std::uint64_t local,
                             const LastDispatch& last) noexcept {
    if (resource_id != 7u || last.pipeline == nullptr || instruction != last.instruction + 1u) return true;
    const bool stock_prepare = tick == 1999 && local == 2199 && last.instruction == 8 && last.shader == 2;
    const bool donor_prepare = tick == 2000 && local == 200 && last.instruction == 29 && last.shader == 5;
    const bool donor_refit = tick == 2000 && local == 200 && last.instruction == 31 && last.shader == 6;
    if (!stock_prepare && !donor_prepare && !donor_refit) return true;
    // Ownership and the native destination must be valid before recording.
    // These selectors still do not attest fixture, PSO, bytes or retirement.
    ID3D12Resource* dest = owner.destination(state, list, source);
    if (!dest) return false;
    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = source;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    b.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    list->ResourceBarrier(1, &b);
    if (stock_prepare) list->CopyBufferRegion(dest, 16, source, 52, 8);
    if (donor_prepare) {
        list->CopyBufferRegion(dest, 0, source, 416, 8);
        list->CopyBufferRegion(dest, 24, source, 52, 8);
    }
    if (donor_refit) list->CopyBufferRegion(dest, 8, source, 416, 8);
    b.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    b.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    list->ResourceBarrier(1, &b);
    return true;
}
} // namespace nw::d4tap
