#include "dlss_vendor.h"

#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <iterator>
#include <new>
#include <string>

// Pinned, unmodified public NVIDIA Streamline headers. Suppress diagnostics
// inside vendor headers only (e.g. intentional casts in the signature helper).
#ifdef _MSC_VER
#pragma warning(push, 0)
#endif
#include <sl.h>
#include <sl_dlss.h>
#include <sl_security.h>
#ifdef _MSC_VER
#pragma warning(pop)
#endif
static_assert(SL_VERSION_MAJOR == 2 && SL_VERSION_MINOR == 14 && SL_VERSION_PATCH == 16,
              "Use the NW-17 pinned Streamline public headers");

namespace nw::player {
namespace {
constexpr auto kFeature = sl::kFeatureDLSS;
const sl::ViewportHandle kViewport{0};
constexpr const wchar_t* kFiles[]{L"sl.interposer.dll", L"sl.common.dll",
                                   L"sl.dlss.dll", L"nvngx_dlss.dll"};
constexpr std::int32_t code(sl::Result value) { return static_cast<std::int32_t>(value); }

// Streamline is process-global. The callback can run on SL's log worker,
// notably when the 2.14.16 DLSS plug-in fails to relay an internal NGX bool
// through slEvaluateFeature. Don't call any graphics/SL functions from here.
std::atomic_flag sessionClaim = ATOMIC_FLAG_INIT;
std::atomic<bool> reportedNgxError{false};
void observe(sl::LogType type, const char* message) {
    if (type == sl::LogType::eError && message && std::strstr(message, "NGX evaluate feature"))
        reportedNgxError.store(true, std::memory_order_release);
}

std::wstring runtimeDirectory() {
    // Never use graph strings, PATH, working directory or a download URL.
    std::wstring path(512, L'\0');
    for (;;) {
        const auto length = GetModuleFileNameW(nullptr, path.data(), static_cast<DWORD>(path.size()));
        if (length == 0) return {};
        if (length < path.size()) { path.resize(length); break; }
        if (path.size() == 32768) return {};
        path.resize(path.size() * 2);
    }
    const auto slash = path.find_last_of(L"\\/");
    if (slash == std::wstring::npos) return {};
    return path.substr(0, slash + 1) + L"streamline";
}

// The signed release interposer validates its plug-ins. Disallow unrelated
// DLLs and development overrides next to them, and keep each file locked for
// read throughout this session (no path-based verification/use replacement).
bool lockRuntime(const std::wstring& directory, HANDLE (&locked)[4]) {
    const auto attrs = GetFileAttributesW(directory.c_str());
    if (attrs == INVALID_FILE_ATTRIBUTES || !(attrs & FILE_ATTRIBUTE_DIRECTORY) ||
        (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    WIN32_FIND_DATAW entry{};
    const auto search = FindFirstFileW((directory + L"\\*").c_str(), &entry);
    if (search == INVALID_HANDLE_VALUE) return false;
    bool valid = true;
    do {
        if (!wcscmp(entry.cFileName, L".") || !wcscmp(entry.cFileName, L"..")) continue;
        bool known = false;
        for (const auto* name : kFiles) known |= _wcsicmp(entry.cFileName, name) == 0;
        if (!known || (entry.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))) {
            valid = false; break;
        }
    } while (FindNextFileW(search, &entry));
    const auto end = GetLastError();
    FindClose(search);
    if (!valid || end != ERROR_NO_MORE_FILES) return false;
    for (unsigned i = 0; i != 4; ++i) {
        const auto path = directory + L"\\" + kFiles[i];
        locked[i] = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                                OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        BY_HANDLE_FILE_INFORMATION info{};
        if (locked[i] == INVALID_HANDLE_VALUE || !GetFileInformationByHandle(locked[i], &info) ||
            (info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY))) return false;
    }
    return true;
}

template<class Fn>
bool resolve(HMODULE mod, const char* name, Fn*& out) {
    // Match the exact public PFun_* type, never rely on a guessed ABI. Casting
    // through void* also avoids MSVC's unsafe-unrelated-function-cast warning.
    out = reinterpret_cast<Fn*>(reinterpret_cast<void*>(GetProcAddress(mod, name)));
    return out != nullptr;
}
// The vendor helper verifies the interposer's extra Streamline signature;
// the production interposer verifies sl.common/sl.dlss in turn. The separate
// NGX payload isn't an SL plug-in. Verify *its* trusted Authenticode signing
// chain and exact organization before any SDK code can load it. Bind the
// signer to the OS-verified state, not an arbitrary certificate in the file.
bool trustedNgx(const std::wstring& path, HANDLE file) {
    auto trust = GetModuleHandleW(L"wintrust.dll");
    auto crypt = GetModuleHandleW(L"crypt32.dll");
    decltype(&WinVerifyTrust) verify{};
    decltype(&WTHelperProvDataFromStateData) provider{};
    decltype(&WTHelperGetProvSignerFromChain) signer{};
    decltype(&WTHelperGetProvCertFromChain) certificate{};
    decltype(&CertGetNameStringW) name{};
    if (!trust || !crypt || !resolve(trust, "WinVerifyTrust", verify) ||
        !resolve(trust, "WTHelperProvDataFromStateData", provider) ||
        !resolve(trust, "WTHelperGetProvSignerFromChain", signer) ||
        !resolve(trust, "WTHelperGetProvCertFromChain", certificate) ||
        !resolve(crypt, "CertGetNameStringW", name)) return false;
    WINTRUST_FILE_INFO info{};
    info.cbStruct = sizeof(info); info.pcwszFilePath = path.c_str(); info.hFile = file;
    WINTRUST_DATA data{};
    data.cbStruct = sizeof(data); data.dwUIChoice = WTD_UI_NONE;
    data.fdwRevocationChecks = WTD_REVOKE_NONE; data.dwUnionChoice = WTD_CHOICE_FILE;
    data.pFile = &info; data.dwStateAction = WTD_STATEACTION_VERIFY;
    data.dwProvFlags = WTD_CACHE_ONLY_URL_RETRIEVAL;
    GUID action = WINTRUST_ACTION_GENERIC_VERIFY_V2;
    bool ok = false;
    if (verify(nullptr, &action, &data) == ERROR_SUCCESS) {
        auto* chain = provider(data.hWVTStateData);
        auto* signature = chain ? signer(chain, 0, FALSE, 0) : nullptr;
        auto* leaf = signature ? certificate(signature, 0) : nullptr;
        wchar_t org[128]{};
        if (leaf && leaf->pCert && name(leaf->pCert, CERT_NAME_ATTR_TYPE, 0,
            const_cast<char*>(szOID_ORGANIZATION_NAME), org, 128))
            ok = _wcsicmp(org, L"NVIDIA Corporation") == 0;
    }
    data.dwStateAction = WTD_STATEACTION_CLOSE;
    verify(nullptr, &action, &data);
    return ok;
}

template<class Fn>
sl::Result featureFunction(PFun_slGetFeatureFunction* get, const char* name, Fn*& out) {
    void* fn{};
    auto r = get(kFeature, name, fn);
    out = reinterpret_cast<Fn*>(fn);
    return r == sl::Result::eOk && !out ? sl::Result::eErrorMissingOrInvalidAPI : r;
}

bool equal(DlssExtent a, DlssExtent b) { return a.width == b.width && a.height == b.height; }
bool texture(ID3D12Resource* resource, DlssExtent e, DXGI_FORMAT a, DXGI_FORMAT b, bool output) {
    if (!resource) return false;
    const auto desc = resource->GetDesc();
    return desc.Dimension == D3D12_RESOURCE_DIMENSION_TEXTURE2D && desc.Width == e.width &&
           desc.Height == e.height && desc.DepthOrArraySize == 1 && desc.MipLevels == 1 &&
           desc.SampleDesc.Count == 1 && (desc.Format == a || desc.Format == b) &&
           (!output || (desc.Flags & D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS));
}

void matrix(sl::float4x4& dst, const float (&src)[16]) {
    for (unsigned i = 0; i != 4; ++i) dst.setRow(i, {src[i*4], src[i*4+1], src[i*4+2], src[i*4+3]});
}
sl::float3 vec(const float (&v)[3]) { return {v[0], v[1], v[2]}; }
} // namespace

struct DlssVendor::Impl {
    HMODULE module{};
    HANDLE locked[4]{};
    bool initialized{}, configured{}, viewportUsed{}, hasProxy{};
    DlssExtent input{}, output{};
    DlssMode mode{};
    std::uint32_t sequence{};
    IDXGISwapChain3* headless{};
    HWND bookkeepingWindow{};
    SL_FUN_DECL(slInit);
    SL_FUN_DECL(slShutdown);
    SL_FUN_DECL(slIsFeatureSupported);
    SL_FUN_DECL(slGetFeatureVersion);
    SL_FUN_DECL(slSetD3DDevice);
    SL_FUN_DECL(slGetFeatureFunction);
    SL_FUN_DECL(slGetNewFrameToken);
    SL_FUN_DECL(slSetConstants);
    SL_FUN_DECL(slSetTagForFrame);
    SL_FUN_DECL(slEvaluateFeature);
    SL_FUN_DECL(slFreeResources);
    SL_FUN_DECL(slUpgradeInterface);
    SL_FUN_DECL(slGetNativeInterface);
    SL_FUN_DECL(slDLSSGetOptimalSettings);
    SL_FUN_DECL(slDLSSSetOptions);
};

bool DlssVendor::fail(const char* stage, std::int32_t result) {
    stage_ = stage; result_ = result; return false;
}

bool DlssVendor::initialize(ID3D12Device* device) {
    if (impl_ || !device) return fail("initialize-arguments", E_INVALIDARG);
    if (sessionClaim.test_and_set(std::memory_order_acquire)) return fail("runtime-in-use", E_UNEXPECTED);
    impl_ = new(std::nothrow) Impl{};
    if (!impl_) { sessionClaim.clear(std::memory_order_release); return fail("allocate-state", E_OUTOFMEMORY); }
    reportedNgxError.store(false, std::memory_order_release);
    auto& p = *impl_;
    const auto abort = [this](const char* stage, std::int32_t value) {
        shutdown(); return fail(stage, value);
    };
    const auto dir = runtimeDirectory();
    if (dir.empty() || !lockRuntime(dir, p.locked))
        return abort("runtime-missing-or-invalid", HRESULT_FROM_WIN32(ERROR_BAD_CONFIGURATION));
    const auto path = dir + L"\\" + kFiles[0];
    if (!sl::security::verifyEmbeddedSignature(path.c_str()))
        return abort("interposer-signature", E_ACCESSDENIED);
    if (!trustedNgx(dir + L"\\" + kFiles[3], p.locked[3])) return abort("ngx-signature", E_ACCESSDENIED);
    p.module = LoadLibraryExW(path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!p.module) return abort("load-interposer", HRESULT_FROM_WIN32(GetLastError()));
#define NW_RESOLVE(name) if (!resolve(p.module, #name, p.name)) return abort(#name, HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND))
    NW_RESOLVE(slInit); NW_RESOLVE(slShutdown); NW_RESOLVE(slIsFeatureSupported);
    NW_RESOLVE(slGetFeatureVersion); NW_RESOLVE(slSetD3DDevice); NW_RESOLVE(slGetFeatureFunction);
    NW_RESOLVE(slGetNewFrameToken); NW_RESOLVE(slSetConstants); NW_RESOLVE(slSetTagForFrame);
    NW_RESOLVE(slEvaluateFeature); NW_RESOLVE(slFreeResources); NW_RESOLVE(slUpgradeInterface); NW_RESOLVE(slGetNativeInterface);
#undef NW_RESOLVE
    sl::Preferences prefs{};
    // Assign, don't OR defaults: neither eAllowOTA nor eLoadDownloadedPlugins.
    prefs.flags = sl::PreferenceFlags::eDisableCLStateTracking | sl::PreferenceFlags::eUseManualHooking |
                  sl::PreferenceFlags::eUseDXGIFactoryProxy | sl::PreferenceFlags::eUseFrameBasedResourceTagging;
    prefs.renderAPI = sl::RenderAPI::eD3D12; prefs.logMessageCallback = observe;
    const wchar_t* pluginDirs[]{dir.c_str()};
    prefs.pathsToPlugins = pluginDirs; prefs.numPathsToPlugins = 1;
    prefs.featuresToLoad = &kFeature; prefs.numFeaturesToLoad = 1;
    prefs.engine = sl::EngineType::eCustom; prefs.engineVersion = "nodewerk-NW17";
    // UUIDv5(NAMESPACE_URL, "https://github.com/Bateriusz/nodewerk").
    // This is a nodewerk project ID, not an NVIDIA-assigned application ID.
    prefs.projectId = "622ec0b7-569f-5487-b027-d8b8271464b3";
    // The pinned release can start a detached NGX updater worker even with
    // optional updates disabled (sl.ota/ota.cpp). slShutdown ends the session
    // and frees feature state, but cannot join that private worker. Keep the
    // authenticated interposer mapped until *process* exit; otherwise a quick
    // close/unsupported-device fallback may unmap code the worker still uses.
    HMODULE pinned{};
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN, path.c_str(), &pinned) || pinned != p.module)
        return abort("pin-interposer-lifetime", E_FAIL);
    auto r = p.slInit(prefs, sl::kSDKVersion);
    if (r != sl::Result::eOk) return abort("slInit", code(r));
    p.initialized = true;
    // A driver profile may override the SDK OTA flags. Do not silently use
    // different Streamline plugins than the locally provisioned release.
    if (!GetModuleHandleW((dir + L"\\" + kFiles[1]).c_str()) ||
        !GetModuleHandleW((dir + L"\\" + kFiles[2]).c_str()))
        return abort("unprovisioned-plugin-path", HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH));
    auto luid = device->GetAdapterLuid();
    sl::AdapterInfo adapter{};
    adapter.deviceLUID = reinterpret_cast<std::uint8_t*>(&luid);
    adapter.deviceLUIDSizeInBytes = sizeof(luid);
    if ((r = p.slIsFeatureSupported(kFeature, adapter)) != sl::Result::eOk)
        return abort("slIsFeatureSupported", code(r));
    if ((r = p.slSetD3DDevice(device)) != sl::Result::eOk) return abort("slSetD3DDevice", code(r));
    sl::FeatureVersion version{};
    if ((r = p.slGetFeatureVersion(kFeature, version)) != sl::Result::eOk) return abort("slGetFeatureVersion", code(r));
    if (version.versionSL != sl::Version{2,14,16}) return abort("runtime-version", HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH));
    std::fprintf(stderr, "NW17_SDK_VERSION streamline=%u.%u.%u ngx=%u.%u.%u\n",
        version.versionSL.major, version.versionSL.minor, version.versionSL.build,
        version.versionNGX.major, version.versionNGX.minor, version.versionNGX.build);
    if ((r = featureFunction(p.slGetFeatureFunction, "slDLSSGetOptimalSettings", p.slDLSSGetOptimalSettings)) != sl::Result::eOk)
        return abort("slDLSSGetOptimalSettings-import", code(r));
    if ((r = featureFunction(p.slGetFeatureFunction, "slDLSSSetOptions", p.slDLSSSetOptions)) != sl::Result::eOk)
        return abort("slDLSSSetOptions-import", code(r));
    stage_ = "initialized"; result_ = 0; return true;
}

bool DlssVendor::configure(DlssMode mode, DlssExtent output, DlssExtent& input) {
    input = {};
    if (!impl_ || !output.width || !output.height) return fail("configure-arguments", E_INVALIDARG);
    auto& p = *impl_;
    if (p.configured && p.mode == mode && equal(p.output, output)) { input = p.input; return true; }
    // Called after the engine has retired every use of the previous viewport.
    p.configured = false;
    if (p.viewportUsed) {
        auto release = p.slFreeResources(kFeature, kViewport);
        if (release != sl::Result::eOk) return fail("slFreeResources", code(release));
        p.viewportUsed = false;
    }
    sl::DLSSOptions options{};
    options.mode = mode == DlssMode::Dlaa ? sl::DLSSMode::eDLAA : sl::DLSSMode::eMaxQuality;
    options.outputWidth = output.width; options.outputHeight = output.height;
    options.colorBuffersHDR = sl::Boolean::eTrue;
    options.useAutoExposure = sl::Boolean::eTrue; // no artificial/stale exposure texture
    options.preExposure = 1.0f; options.exposureScale = 1.0f;
    sl::DLSSOptimalSettings settings{};
    auto r = p.slDLSSGetOptimalSettings(options, settings);
    if (r != sl::Result::eOk) return fail("slDLSSGetOptimalSettings", code(r));
    const DlssExtent actual{settings.optimalRenderWidth, settings.optimalRenderHeight};
    if (!actual.width || !actual.height || actual.width > output.width || actual.height > output.height ||
        (mode == DlssMode::Dlaa ? !equal(actual,output) : equal(actual,output)))
        return fail("invalid-sdk-optimal-extent", E_INVALIDARG);
    if ((r = p.slDLSSSetOptions(kViewport, options)) != sl::Result::eOk) return fail("slDLSSSetOptions", code(r));
    p.input = actual; p.output = output; p.mode = mode; p.configured = true; input = actual;
    stage_ = "configured"; result_ = 0; return true;
}

bool DlssVendor::createSwapchain(IDXGIFactory4* factory, ID3D12CommandQueue* queue, HWND hwnd,
                                 const DXGI_SWAP_CHAIN_DESC1& desc, IDXGISwapChain3** swap) {
    if (swap) *swap = nullptr;
    if (!impl_ || !factory || !queue || !hwnd || !swap) return fail("swapchain-arguments", E_INVALIDARG);
    auto& p = *impl_;
    // The pinned implementation creates a NEW owning proxy when passed a
    // native factory. A successful no-op (interposer disabled) isn't enough.
    void* upgraded = factory;
    auto r = p.slUpgradeInterface(&upgraded);
    if (r != sl::Result::eOk) return fail("slUpgradeInterface", code(r));
    if (!upgraded || upgraded == factory) return fail("factory-not-proxied", E_NOINTERFACE);
    auto proxyBase = static_cast<IDXGIFactory*>(upgraded);
    IDXGIFactory2* proxy{};
    auto hr = proxyBase->QueryInterface(IID_PPV_ARGS(&proxy));
    proxyBase->Release();
    if (FAILED(hr)) return fail("proxy-factory2", hr);
    IDXGISwapChain1* chain{};
    hr = proxy->CreateSwapChainForHwnd(queue, hwnd, &desc, nullptr, nullptr, &chain);
    proxy->Release();
    if (FAILED(hr)) return fail("proxy-create-swapchain", hr);
    // For ordinary base interfaces slGetNativeInterface returns the input.
    // Refuse to run if Present would silently bypass common plug-in bookkeeping.
    void* native{};
    r = p.slGetNativeInterface(chain, &native);
    const bool wrapped = r == sl::Result::eOk && native && native != chain;
    if (native) static_cast<IUnknown*>(native)->Release();
    if (!wrapped) { chain->Release(); return fail("swapchain-not-proxied", r == sl::Result::eOk ? E_NOINTERFACE : code(r)); }
    hr = chain->QueryInterface(IID_PPV_ARGS(swap));
    chain->Release();
    if (FAILED(hr)) return fail("proxy-swapchain3", hr);
    p.hasProxy = true; return true;
}

bool DlssVendor::prepareHeadless(IDXGIFactory4* factory, ID3D12CommandQueue* queue) {
    if (!impl_ || impl_->bookkeepingWindow) return fail("headless-already-created", E_UNEXPECTED);
    auto& p = *impl_;
    // SL 2.14.16 manual hooking needs its presentCommon()/afterPresentCommon()
    // exactly once/frame, including headless work. Composition just forwards
    // to the native factory in this revision; DXGI_PRESENT_TEST is ignored.
    // A hidden STATIC window permits a normal proxied Present with no visible
    // window, activation, screen capture, or readback from a dummy backbuffer.
    p.bookkeepingWindow = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, L"STATIC", L"",
                                         WS_POPUP, 0, 0, 1, 1, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!p.bookkeepingWindow) return fail("headless-lifecycle-window", HRESULT_FROM_WIN32(GetLastError()));
    DXGI_SWAP_CHAIN_DESC1 desc{};
    desc.Width = 1; desc.Height = 1; desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1; desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2; desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    desc.Scaling = DXGI_SCALING_STRETCH; desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
    if (createSwapchain(factory, queue, p.bookkeepingWindow, desc, &p.headless)) return true;
    DestroyWindow(p.bookkeepingWindow); p.bookkeepingWindow = nullptr; return false;
}

bool DlssVendor::presentHeadless() {
    if (!impl_ || !impl_->headless) return fail("headless-no-proxy", E_UNEXPECTED);
    const auto hr = impl_->headless->Present(0, 0); // non-test Present even if occluded
    return SUCCEEDED(hr) || fail("headless-lifecycle-present", hr);
}

bool DlssVendor::evaluate(ID3D12GraphicsCommandList* commands, const DlssFrame& frame) {
    if (!impl_ || !commands || !impl_->configured || !impl_->hasProxy) return fail("evaluate-not-ready", E_UNEXPECTED);
    auto& p = *impl_;
    if (reportedNgxError.load(std::memory_order_acquire)) return fail("ngx-evaluation-error-log", code(sl::Result::eErrorNGXFailed));
    constexpr auto hdr16 = DXGI_FORMAT_R16G16B16A16_FLOAT, hdr32 = DXGI_FORMAT_R32G32B32A32_FLOAT;
    if (!texture(frame.color, p.input, hdr16, hdr32, false) || !texture(frame.output, p.output, hdr16, hdr32, true) ||
        !texture(frame.depth, p.input, DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_R32_FLOAT, false) ||
        !texture(frame.bias, p.input, DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_R32_FLOAT, false) ||
        !texture(frame.motion, p.input, DXGI_FORMAT_R16G16_FLOAT, DXGI_FORMAT_R32G32_FLOAT, false) ||
        frame.color == frame.output || !std::isfinite(frame.jitterX) || !std::isfinite(frame.jitterY))
        return fail("invalid-actual-resource", E_INVALIDARG);

    sl::FrameToken* token{};
    auto r = p.slGetNewFrameToken(token, &p.sequence);
    ++p.sequence; // monotonic request index, not a film/SDK-history timestamp
    if (r != sl::Result::eOk || !token) return fail("slGetNewFrameToken", r == sl::Result::eOk ? E_POINTER : code(r));
    sl::Constants c{};
    const auto& cam = frame.camera;
    matrix(c.cameraViewToClip, cam.viewToClip); matrix(c.clipToCameraView, cam.clipToView);
    matrix(c.clipToPrevClip, cam.clipToPrevClip); matrix(c.prevClipToClip, cam.prevClipToClip);
    c.cameraPos = vec(cam.position); c.cameraFwd = vec(cam.forward);
    c.cameraRight = vec(cam.right); c.cameraUp = vec(cam.up);
    c.cameraNear = cam.nearPlane; c.cameraFar = cam.farPlane;
    c.cameraFOV = cam.fovRadians; c.cameraAspectRatio = cam.aspect;
    c.mvecScale = {1,1}; c.jitterOffset = {frame.jitterX, frame.jitterY};
    c.cameraPinholeOffset = {0,0}; c.cameraMotionIncluded = sl::Boolean::eTrue;
    c.depthInverted = sl::Boolean::eFalse; c.motionVectors3D = sl::Boolean::eFalse;
    c.motionVectorsDilated = sl::Boolean::eFalse; c.motionVectorsJittered = sl::Boolean::eFalse;
    c.reset = (frame.reset || !p.viewportUsed) ? sl::Boolean::eTrue : sl::Boolean::eFalse;
    if ((r = p.slSetConstants(c, *token, kViewport)) != sl::Result::eOk) return fail("slSetConstants", code(r));

    const sl::Extent in{0,0,p.input.width,p.input.height}, out{0,0,p.output.width,p.output.height};
    constexpr auto tex = sl::ResourceType::eTex2d;
    sl::Resource color{tex, frame.color, static_cast<unsigned>(frame.colorState)};
    sl::Resource depth{tex, frame.depth, static_cast<unsigned>(frame.depthState)};
    sl::Resource bias{tex, frame.bias, static_cast<unsigned>(frame.biasState)};
    sl::Resource motion{tex, frame.motion, static_cast<unsigned>(frame.motionState)};
    sl::Resource output{tex, frame.output, static_cast<unsigned>(frame.outputState)};
    constexpr auto life = sl::ResourceLifecycle::eValidUntilEvaluate;
    sl::ResourceTag tags[]{
        {&color, sl::kBufferTypeScalingInputColor, life, &in},
        {&depth, sl::kBufferTypeDepth, life, &in},
        {&motion, sl::kBufferTypeMotionVectors, life, &in},
        {&bias, sl::kBufferTypeBiasCurrentColorHint, life, &in},
        {&output, sl::kBufferTypeScalingOutputColor, life, &out},
    };
    if ((r = p.slSetTagForFrame(*token, kViewport, tags, static_cast<std::uint32_t>(std::size(tags)), commands)) != sl::Result::eOk)
        return fail("slSetTagForFrame", code(r));
    const sl::BaseStructure* view[]{&kViewport};
    p.viewportUsed = true;
    r = p.slEvaluateFeature(kFeature, *token, view, 1, commands);
    if (r != sl::Result::eOk) return fail("slEvaluateFeature", code(r));
    if (reportedNgxError.load(std::memory_order_acquire)) return fail("ngx-evaluation-error-log", code(sl::Result::eErrorNGXFailed));
    stage_ = "slEvaluateFeature"; result_ = code(r); return true;
}

void DlssVendor::shutdown() {
    if (!impl_) return;
    auto& p = *impl_;
    if (p.headless) { p.headless->Release(); p.headless = nullptr; }
    if (p.bookkeepingWindow) DestroyWindow(p.bookkeepingWindow);
    if (p.initialized) {
        if (p.viewportUsed) p.slFreeResources(kFeature, kViewport);
        p.slShutdown();
    }
    if (p.module) FreeLibrary(p.module);
    for (auto h : p.locked) if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h);
    delete impl_; impl_ = nullptr;
    sessionClaim.clear(std::memory_order_release);
}
} // namespace nw::player
