#pragma once

// Portable bridge from the validated NFS1 scene to the renderer's unjittered
// camera constants. No NVIDIA or Windows imports and no per-frame allocation.
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <vector>
#include "package/film_scalar_map_wire.h"

namespace nw::player {

struct DlssCamera {
    // Row-major, row vectors, D3D clip depth [0, 1], NOT reverse-Z.
    float viewToClip[16]{}, clipToView[16]{}, clipToPrevClip[16]{}, prevClipToClip[16]{};
    float position[3]{}, up[3]{}, right[3]{}, forward[3]{};
    float nearPlane{}, farPlane{}, fovRadians{}, aspect{};
};

namespace dlss_camera_detail {

using Vec3 = std::array<float, 3>;
using Vec3D = std::array<double, 3>;
using Matrix = std::array<double, 16>;
constexpr auto noTick = (std::numeric_limits<std::uint32_t>::max)();
constexpr std::size_t nfsHeader = 120, shotStride = 84, keyStride = 20;

// Package decoding has already checked the complete wire table (including
// sorted shots, key spans, and resets). Independently verify the three byte
// spans needed by this renderer and every selected index before dereferencing.
class View {
public:
    explicit View(std::span<const std::uint8_t> bytes) noexcept : bytes_(bytes) {
        if (bytes_.size() < nfsHeader || Word(0) != 0x3153464eu) return;
        keyBase = Word(44); keyCount = Word(24);
        shotBase = Word(80); shotCount = Word(84);
        resetBase = Word(96); resetCount = Word(100);
        const auto activityBase = Word(104), tailBase = Word(112), tailCount = Word(116);
        if (!shotCount || keyBase < nfsHeader || keyBase > shotBase || shotBase > resetBase ||
            resetBase > activityBase || activityBase > tailBase ||
            !Section(keyBase, keyCount, keyStride, shotBase) ||
            !Section(shotBase, shotCount, shotStride, resetBase) ||
            !Section(resetBase, resetCount, sizeof(std::uint32_t), activityBase) ||
            !Section(tailBase, tailCount, sizeof(std::uint32_t), bytes_.size())) return;
        // The package reader validates the actual texels and planes once before upload;
        // the per-frame camera view only verifies the bounded tail layout.
        const auto coreEnd = std::uint64_t(tailBase) + sizeof(std::uint32_t) * std::uint64_t(tailCount);
        if (!package::filmwire::ValidSceneTail(bytes_, Word(4), coreEnd,
                                               package::filmwire::SceneTailValidation::Layout)) return;
        duration = Word(Shot(shotCount - 1u) + 4u);
        valid = duration != 0u && duration != noTick && Word(shotBase) == 0u;
    }

    std::uint32_t Word(std::size_t p) const noexcept {
        return std::uint32_t(bytes_[p]) | (std::uint32_t(bytes_[p + 1u]) << 8u) |
            (std::uint32_t(bytes_[p + 2u]) << 16u) | (std::uint32_t(bytes_[p + 3u]) << 24u);
    }
    float Float(std::size_t p) const noexcept { return std::bit_cast<float>(Word(p)); }
    Vec3 Vector(std::size_t p) const noexcept { return {Float(p), Float(p + 4u), Float(p + 8u)}; }
    std::size_t Shot(std::uint32_t i) const noexcept {
        return std::size_t(shotBase) + shotStride * std::size_t(i);
    }
    std::size_t Key(std::uint32_t i) const noexcept {
        return std::size_t(keyBase) + keyStride * std::size_t(i);
    }
    std::uint32_t ShotIndex(std::uint32_t tick) const noexcept {
        std::uint32_t lo = 0, hi = shotCount - 1u;
        while (lo < hi) {
            const auto m = lo + (hi - lo + 1u) / 2u;
            if (Word(Shot(m)) <= tick) lo = m;
            else hi = m - 1u;
        }
        return lo;
    }
    bool CutBetween(std::uint32_t from, std::uint32_t to) const noexcept {
        std::uint32_t lo = 0, hi = resetCount;
        while (lo < hi) {
            const auto m = lo + (hi - lo) / 2u;
            if (ResetTick(m) <= from) lo = m + 1u;
            else hi = m;
        }
        return lo < resetCount && ResetTick(lo) <= to;
    }

    std::uint32_t shotCount{}, keyCount{}, duration{};
    bool valid{};

private:
    bool Section(std::uint32_t base, std::uint32_t count, std::size_t stride,
                 std::size_t limit) const noexcept {
        return base <= limit && limit <= bytes_.size() &&
            count <= (limit - std::size_t(base)) / stride && (base % 4u == 0u);
    }
    std::uint32_t ResetTick(std::uint32_t i) const noexcept {
        return Word(std::size_t(resetBase) + std::size_t(i) * sizeof(std::uint32_t));
    }
    std::span<const std::uint8_t> bytes_;
    std::uint32_t shotBase{}, keyBase{}, resetBase{}, resetCount{};
};

inline bool Finite(Vec3 v) noexcept {
    return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]);
}
inline float Ease(float x) noexcept { return x * x * (3.f - 2.f * x); }
inline Vec3 Lerp(const Vec3& a, const Vec3& b, float weight) noexcept {
    // Track data and operations are FP32, as in film_camera_table.hlsl. The
    // selected renderer's normal GPU/CPU FP32 contraction tolerance applies.
    return {std::fma(b[0] - a[0], weight, a[0]), std::fma(b[1] - a[1], weight, a[1]),
            std::fma(b[2] - a[2], weight, a[2])};
}
inline bool Track(const View& view, std::size_t fallback, std::size_t span,
                  std::uint32_t tick, Vec3& value) noexcept {
    const auto first = view.Word(span), count = view.Word(span + 4u);
    if (first > view.keyCount || count > view.keyCount - first) return false;
    if (!count) value = view.Vector(fallback);
    else if (tick <= view.Word(view.Key(first))) value = view.Vector(view.Key(first) + 4u);
    else if (tick >= view.Word(view.Key(first + count - 1u)))
        value = view.Vector(view.Key(first + count - 1u) + 4u);
    else {
        std::uint32_t lo = 1u, hi = count - 1u;
        while (lo < hi) {
            const auto m = lo + (hi - lo) / 2u;
            if (view.Word(view.Key(first + m)) < tick) lo = m + 1u;
            else hi = m;
        }
        const auto l = view.Key(first + lo - 1u), r = view.Key(first + lo);
        const auto lt = view.Word(l), rt = view.Word(r), mode = view.Word(r + 16u);
        if (lt >= tick || tick > rt || mode > 2u) return false;
        const auto left = view.Vector(l + 4u);
        if (mode == 1u) value = left;
        else {
            const float alpha = float(tick - lt) / float(rt - lt);
            value = Lerp(left, view.Vector(r + 4u), mode == 2u ? Ease(alpha) : alpha);
        }
    }
    return Finite(value);
}

inline double Dot(const Vec3D& a, const Vec3D& b) noexcept {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
inline Vec3D Cross(const Vec3D& a, const Vec3D& b) noexcept {
    return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
inline bool Normalize(Vec3D& v) noexcept {
    const double n = std::sqrt(Dot(v, v));
    if (!std::isfinite(n) || n <= 0.) return false;
    for (double& axis : v) axis /= n;
    return true;
}

struct Sample {
    Vec3 position{};
    // Order matches the film shader: cross(forward, authoredUp), then
    // cross(right, forward). Camera-space X is screen right, Y is screen up,
    // and Z is positive forward irrespective of the world basis orientation.
    std::array<Vec3D, 3> axes{};
    float nearPlane{}, farPlane{}, fovRadians{}, aspect{};
    Matrix projection{}, inverse{};
};

inline bool Pose(const View& view, std::size_t shot, std::uint32_t tick,
                 Vec3& eye, Vec3& target) noexcept {
    return Track(view, shot + 16u, shot + 68u, tick, eye) &&
        Track(view, shot + 28u, shot + 76u, tick, target);
}
inline bool Read(const View& view, std::uint32_t tick, Sample& result) noexcept {
    tick = (std::min)(tick, view.duration);
    const auto index = view.ShotIndex(tick);
    const auto shot = view.Shot(index);
    const auto start = view.Word(shot), end = view.Word(shot + 4u);
    const auto duration = view.Word(shot + 8u), mode = view.Word(shot + 12u);
    if (start > tick || end <= start || end < tick || (end == tick && end != view.duration) ||
        duration > end - start || mode > 2u) return false;
    Vec3 eye{}, target{};
    if (!Pose(view, shot, tick, eye, target)) return false;
    if (index && mode && tick - start < duration) {
        Vec3 oldEye{}, oldTarget{};
        if (!Pose(view, view.Shot(index - 1u), tick, oldEye, oldTarget)) return false;
        const float fraction = float(tick - start) / float(duration);
        const float weight = mode == 2u ? Ease(fraction) : fraction;
        eye = Lerp(oldEye, eye, weight);
        target = Lerp(oldTarget, target, weight);
    }
    const auto authoredUp = view.Vector(shot + 40u);
    if (!Finite(eye) || !Finite(target) || !Finite(authoredUp)) return false;
    // Subtract in the renderer's FP32 domain first. Normalize/multiply the
    // orthogonal basis in double for stable near-origin relative matrices.
    const Vec3 delta{target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]};
    if (!Finite(delta)) return false;
    Vec3D forward{delta[0], delta[1], delta[2]};
    if (!Normalize(forward)) return false;
    auto right = Cross(forward, {authoredUp[0], authoredUp[1], authoredUp[2]});
    if (!Normalize(right)) return false;
    auto up = Cross(right, forward);
    if (!Normalize(up)) return false;
    const float fov = view.Float(shot + 52u);
    const float aspect = view.Float(shot + 56u);
    const float nearPlane = view.Float(shot + 60u), farPlane = view.Float(shot + 64u);
    if (!(fov > 0.f && fov < 180.f && aspect > 0.f && nearPlane > 0.f && farPlane > nearPlane &&
          std::isfinite(aspect) && std::isfinite(farPlane))) return false;
    constexpr float radians = 0.017453292519943295769f;
    const float fovRadians = fov * radians;
    const double tanHalf = std::tan(double(fovRadians) * 0.5);
    if (!std::isfinite(tanHalf) || tanHalf <= 0.) return false;
    const double x = 1. / (double(aspect) * tanHalf), y = 1. / tanHalf;
    const double a = double(farPlane) / (double(farPlane) - nearPlane), b = -double(nearPlane) * a;
    result = {eye, {right, up, forward}, nearPlane, farPlane, fovRadians, aspect,
              {x,0,0,0, 0,y,0,0, 0,0,a,1, 0,0,b,0},
              {1./x,0,0,0, 0,1./y,0,0, 0,0,0,1./b, 0,0,1,-a/b}};
    return true;
}
inline Matrix Multiply(const Matrix& a, const Matrix& b) noexcept {
    Matrix result{};
    for (std::size_t row = 0; row != 4; ++row)
        for (std::size_t column = 0; column != 4; ++column)
            for (std::size_t i = 0; i != 4; ++i)
                result[row * 4 + column] += a[row * 4 + i] * b[i * 4 + column];
    return result;
}
inline Matrix RelativeView(const Sample& from, const Sample& to) noexcept {
    Matrix view{};
    // Subtract origins BEFORE projecting into the other basis; absolute
    // view↔world translations can catastrophically cancel far from origin.
    const Vec3D delta{double(from.position[0]) - to.position[0],
                      double(from.position[1]) - to.position[1],
                      double(from.position[2]) - to.position[2]};
    for (std::size_t column = 0; column != 3; ++column) {
        for (std::size_t row = 0; row != 3; ++row)
            view[row * 4 + column] = Dot(from.axes[row], to.axes[column]);
        view[12 + column] = Dot(delta, to.axes[column]);
    }
    view[15] = 1.;
    return view;
}
inline bool Store(const Matrix& source, float (&output)[16]) noexcept {
    constexpr double limit = (std::numeric_limits<float>::max)();
    for (std::size_t i = 0; i != source.size(); ++i) {
        if (!std::isfinite(source[i]) || std::abs(source[i]) > limit) return false;
        output[i] = static_cast<float>(source[i]);
    }
    return true;
}

} // namespace dlss_camera_detail

// The authoritative last shot end exists in both sampled-History and
// stateless NFS1. The ordinary History-only package parameter is intentionally
// not required to clamp sampled color, guide, and SDK jitter to the same tick.
inline std::uint32_t DlssCameraDuration(const std::vector<std::uint8_t>& nfs1) noexcept {
    const dlss_camera_detail::View view(nfs1);
    return view.valid ? view.duration : 0u;
}

// Reset only when the interval actually crosses an authored boundary. Host
// seeks/reconfiguration/suspension are separate invalidations, and a normal
// forward interval may omit intermediate presentation requests. Same/earlier
// tick is a restart, not an additional observation of the same jitter phase.
inline bool DlssCameraRequiresReset(const std::vector<std::uint8_t>& nfs1,
                                    std::uint32_t previousVendorTick,
                                    std::uint32_t presentationTick,
                                    std::span<const std::uint32_t> extraResetTicks = {}) noexcept {
    using namespace dlss_camera_detail;
    const View view(nfs1);
    if (!view.valid || presentationTick <= previousVendorTick || presentationTick > view.duration)
        return true;
    if (view.CutBetween(previousVendorTick, presentationTick)) return true;
    if (!extraResetTicks.empty()) {
        const auto extra = std::upper_bound(extraResetTicks.begin(), extraResetTicks.end(), previousVendorTick);
        if (extra != extraResetTicks.end() && *extra <= presentationTick) return true;
    }
    // NFS1 permits a zero-width nominal blend. Its actual camera function
    // jumps as a cut even when that shot's mode carries a blend type.
    const auto first = view.ShotIndex(previousVendorTick), last = view.ShotIndex(presentationTick);
    for (std::uint32_t i = first + 1u; i <= last; ++i) {
        const auto shot = view.Shot(i);
        if (view.Word(shot + 8u) == 0u || view.Word(shot + 12u) == 0u) return true;
    }
    return false;
}

// Use the last actually submitted SDK tick, not the authored History sample.
// A reset supplies the current tick both times, producing exact identity
// transforms. Field vectors retain the actual film camera orientation.
inline bool BuildDlssCamera(const std::vector<std::uint8_t>& nfs1, std::uint32_t presentationTick,
                            std::uint32_t previousVendorTick, DlssCamera& output) noexcept {
    using namespace dlss_camera_detail;
    const View view(nfs1);
    Sample now{}, previous{};
    DlssCamera result{};
    if (!view.valid || !Read(view, presentationTick, now) ||
        !Store(now.projection, result.viewToClip) || !Store(now.inverse, result.clipToView) ||
        result.viewToClip[0] == 0.f || result.viewToClip[5] == 0.f || result.viewToClip[14] == 0.f ||
        result.clipToView[0] == 0.f || result.clipToView[5] == 0.f || result.clipToView[11] == 0.f)
        return false;
    if ((std::min)(presentationTick, view.duration) == (std::min)(previousVendorTick, view.duration)) {
        for (std::size_t i = 0; i < 16; i += 5) {
            result.clipToPrevClip[i] = 1.f;
            result.prevClipToClip[i] = 1.f;
        }
    } else {
        if (!Read(view, previousVendorTick, previous)) return false;
        const auto toPrevious = Multiply(Multiply(now.inverse, RelativeView(now, previous)), previous.projection);
        const auto toCurrent = Multiply(Multiply(previous.inverse, RelativeView(previous, now)), now.projection);
        if (!Store(toPrevious, result.clipToPrevClip) || !Store(toCurrent, result.prevClipToClip)) return false;
    }
    for (std::size_t i = 0; i != 3; ++i) {
        result.position[i] = now.position[i];
        result.right[i] = static_cast<float>(now.axes[0][i]);
        result.up[i] = static_cast<float>(now.axes[1][i]);
        result.forward[i] = static_cast<float>(now.axes[2][i]);
    }
    result.nearPlane = now.nearPlane;
    result.farPlane = now.farPlane;
    result.fovRadians = now.fovRadians;
    result.aspect = now.aspect;
    output = result;
    return true;
}

} // namespace nw::player
