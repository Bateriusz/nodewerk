#include "win32_window.h"

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#endif

namespace nw::platform {

#if defined(_WIN32)
namespace {

constexpr const wchar_t* kWindowClassName = L"NodewerkNw04PlayerWindow";

LRESULT CALLBACK Nw04WindowProc(HWND hwnd, UINT message, WPARAM wparam,
                                LPARAM lparam) {
    switch (message) {
        case WM_SIZE: {
            auto* window = reinterpret_cast<Win32Window*>(
                GetWindowLongPtrW(hwnd, GWLP_USERDATA));
            if (window != nullptr) {
                const bool minimized =
                    wparam == static_cast<WPARAM>(SIZE_MINIMIZED);
                window->ApplySize(
                    minimized ? 0u : static_cast<std::uint32_t>(LOWORD(lparam)),
                    minimized ? 0u
                              : static_cast<std::uint32_t>(HIWORD(lparam)),
                    minimized);
            }
            return 0;
        }
        case WM_GETMINMAXINFO: {
            auto* info = reinterpret_cast<MINMAXINFO*>(lparam);
            if (info != nullptr) {
                info->ptMinTrackSize.x = 64;
                info->ptMinTrackSize.y = 64;
            }
            return 0;
        }
        case WM_CLOSE:
            DestroyWindow(hwnd);
            return 0;
        case WM_DESTROY:
            PostQuitMessage(0);
            return 0;
        case WM_ERASEBKGND:
            return 1;
        default:
            return DefWindowProcW(hwnd, message, wparam, lparam);
    }
}

} // namespace
#endif

Win32Window::~Win32Window() { Destroy(); }

bool Win32Window::Create(const WindowConfig& config) noexcept {
    if (created_) {
        return true;
    }
    width_ = config.width;
    height_ = config.height;
#if defined(_WIN32)
    if (config.borrowed_handle) {
        RECT client{};
        if (!GetClientRect(static_cast<HWND>(config.borrowed_handle), &client)) return false;
        width_ = static_cast<std::uint32_t>(client.right - client.left);
        height_ = static_cast<std::uint32_t>(client.bottom - client.top);
        native_handle_ = config.borrowed_handle;
        borrowed_ = created_ = true;
        closed_ = false;
        return true;
    }
    HINSTANCE instance = GetModuleHandleW(nullptr);
    WNDCLASSEXW window_class{};
    window_class.cbSize = static_cast<UINT>(sizeof(window_class));
    window_class.style = static_cast<DWORD>(CS_HREDRAW | CS_VREDRAW | CS_OWNDC);
    window_class.lpfnWndProc = &Nw04WindowProc;
    window_class.hInstance = instance;
    window_class.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    window_class.hbrBackground = reinterpret_cast<HBRUSH>(GetStockObject(BLACK_BRUSH));
    window_class.lpszClassName = kWindowClassName;
    if (RegisterClassExW(&window_class) == 0u) {
        const DWORD error = GetLastError();
        if (error != static_cast<DWORD>(ERROR_CLASS_ALREADY_EXISTS)) {
            return false;
        }
    }
    // Native-pixel borderless presentation must not inherit the desktop's
    // logical DPI virtualization. Use the primary monitor, not the work area.
    if (config.borderless) (void)SetProcessDPIAware();
    RECT rect{0, 0, static_cast<LONG>(config.width),
              static_cast<LONG>(config.height)};
    const DWORD style = config.borderless ? WS_POPUP : WS_OVERLAPPEDWINDOW;
    AdjustWindowRectEx(&rect, style, FALSE, 0u);
    const int window_width = static_cast<int>(rect.right - rect.left);
    const int window_height = static_cast<int>(rect.bottom - rect.top);
    const int x = config.borderless ? (GetSystemMetrics(SM_CXSCREEN) - window_width) / 2 : CW_USEDEFAULT;
    const int y = config.borderless ? (GetSystemMetrics(SM_CYSCREEN) - window_height) / 2 : CW_USEDEFAULT;
    HWND hwnd = CreateWindowExW(
        0u, kWindowClassName, L"Nodewerk NW-04 Player", style,
        x, y, window_width, window_height, nullptr,
        nullptr, instance, nullptr);
    if (hwnd == nullptr) {
        return false;
    }
    native_handle_ = hwnd;
    created_ = true;
    closed_ = false;
    minimized_ = false;
    SetWindowLongPtrW(hwnd, GWLP_USERDATA,
                      reinterpret_cast<LONG_PTR>(this));
    if (config.visible) {
        ShowWindow(hwnd, config.maximized && !config.borderless ? SW_SHOWMAXIMIZED : SW_SHOW);
        UpdateWindow(hwnd);
    }
    RECT client{};
    if (GetClientRect(hwnd, &client) == FALSE) {
        Destroy();
        return false;
    }
    width_ = static_cast<std::uint32_t>(client.right - client.left);
    height_ = static_cast<std::uint32_t>(client.bottom - client.top);
    return true;
#else
    // GPU-less host simulation: model the same lifecycle without a window.
    borrowed_ = false;
    native_handle_ = nullptr;
    created_ = true;
    closed_ = false;
    minimized_ = false;
    return true;
#endif
}

void Win32Window::Destroy() noexcept {
#if defined(_WIN32)
    if (native_handle_ != nullptr) {
        HWND hwnd = static_cast<HWND>(native_handle_);
        if (!borrowed_ && IsWindow(hwnd) != FALSE) {
            DestroyWindow(hwnd);
        }
    }
#endif
    borrowed_ = false;
    native_handle_ = nullptr;
    created_ = false;
    closed_ = true;
    minimized_ = false;
}

bool Win32Window::PumpMessages() noexcept {
    if (!created_ || closed_) {
        return false;
    }
#if defined(_WIN32)
    MSG message{};
    while (PeekMessageW(&message, nullptr, 0u, 0u, PM_REMOVE) != FALSE) {
        if (message.message == static_cast<UINT>(WM_QUIT)) {
            closed_ = true;
            return false;
        }
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    if (native_handle_ != nullptr) {
        HWND hwnd = static_cast<HWND>(native_handle_);
        if (IsWindow(hwnd) == FALSE) {
            closed_ = true;
            return false;
        }
        RECT client{};
        if (GetClientRect(hwnd, &client) != FALSE) {
            width_ = static_cast<std::uint32_t>(client.right - client.left);
            height_ = static_cast<std::uint32_t>(client.bottom - client.top);
            // Track both transitions.  An ordinary restore must clear the
            // minimized state even when the client size is unchanged.
            minimized_ = IsIconic(hwnd) != FALSE;
        }
    }
#endif
    return !closed_;
}

bool Win32Window::IsMinimized() const noexcept {
    if (minimized_ || width_ == 0u || height_ == 0u) {
        return true;
    }
#if defined(_WIN32)
    if (native_handle_ != nullptr &&
        IsIconic(static_cast<HWND>(native_handle_)) != FALSE) {
        return true;
    }
#endif
    return false;
}

bool Win32Window::IsClosed() const noexcept { return closed_; }

bool Win32Window::IsCreated() const noexcept { return created_; }

void Win32Window::GetClientSize(std::uint32_t* width,
                                std::uint32_t* height) const noexcept {
    if (width != nullptr) *width = width_;
    if (height != nullptr) *height = height_;
}

void Win32Window::RequestClientSize(std::uint32_t width,
                                    std::uint32_t height) noexcept {
    width_ = width;
    height_ = height;
    minimized_ = (width == 0u || height == 0u);
#if defined(_WIN32)
    if (native_handle_ != nullptr) {
        HWND hwnd = static_cast<HWND>(native_handle_);
        RECT rect{0, 0, static_cast<LONG>(width), static_cast<LONG>(height)};
        const DWORD style = static_cast<DWORD>(GetWindowLongPtrW(hwnd, GWL_STYLE));
        AdjustWindowRectEx(&rect, style, FALSE, 0u);
        SetWindowPos(hwnd, nullptr, 0, 0,
                     static_cast<int>(rect.right - rect.left),
                     static_cast<int>(rect.bottom - rect.top),
                     static_cast<UINT>(SWP_NOMOVE | SWP_NOZORDER |
                                       SWP_NOACTIVATE));
        RECT client{};
        if (GetClientRect(hwnd, &client) != FALSE) {
            width_ = static_cast<std::uint32_t>(client.right - client.left);
            height_ = static_cast<std::uint32_t>(client.bottom - client.top);
        }
    }
#endif
}

void* Win32Window::NativeHandle() const noexcept { return native_handle_; }

void Win32Window::SetSimulatedMinimized(bool minimized) noexcept {
#if defined(_WIN32)
    if (native_handle_ != nullptr) {
        HWND hwnd = static_cast<HWND>(native_handle_);
        ShowWindow(hwnd, minimized ? SW_MINIMIZE : SW_RESTORE);
        (void)PumpMessages();
    }
#endif
    minimized_ = minimized;
}

void Win32Window::ApplySize(std::uint32_t width,
                            std::uint32_t height,
                            bool minimized) noexcept {
    minimized_ = minimized;
    if (!minimized) {
        width_ = width;
        height_ = height;
    }
}

} // namespace nw::platform
