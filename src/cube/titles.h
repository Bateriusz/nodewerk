#pragma once
#include <windows.h>
#include <cstdint>
#include <cstddef>

namespace cube {
struct Bytes { const std::uint8_t* data; std::size_t size; };
inline Bytes resource(int id) {
    auto item = FindResourceW(nullptr, MAKEINTRESOURCEW(id), MAKEINTRESOURCEW(10));
    auto loaded = item ? LoadResource(nullptr, item) : nullptr;
    return {loaded ? static_cast<const std::uint8_t*>(LockResource(loaded)) : nullptr,
            item ? SizeofResource(nullptr, item) : 0u};
}

// White intensity over the rendered scene reproduces the source blend
// src + dst*(1-src). A layered popup keeps the swap-chain buffers reusable.
class TitleWindow {
    HWND window_{};
    HDC dc_{};
    HBITMAP image_{};
    HGDIOBJ original_{};
    int x_{},y_{},width_{},height_{};
    int opacity_=-1;
    HWND owner_{};
public:
    ~TitleWindow() {
        if (window_) DestroyWindow(window_);
        if (original_) SelectObject(dc_,original_);
        if (image_) DeleteObject(image_);
        if (dc_) DeleteDC(dc_);
    }
    bool create(int x,int y,int w,int h,Bytes mask,const wchar_t* text=nullptr) {
        x_=x; y_=y; width_=w; height_=h;
        if (!text && (!mask.data || mask.size!=static_cast<std::size_t>(w)*h)) return false;
        window_=CreateWindowExW(WS_EX_LAYERED|WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,
                                L"STATIC",L"",WS_POPUP,0,0,w,h,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
        dc_=CreateCompatibleDC(nullptr);
        BITMAPINFO info{};
        info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);
        info.bmiHeader.biWidth=w; info.bmiHeader.biHeight=-h;
        info.bmiHeader.biPlanes=1; info.bmiHeader.biBitCount=32;
        void* storage=nullptr;
        image_=CreateDIBSection(dc_,&info,DIB_RGB_COLORS,&storage,nullptr,0);
        if (!window_ || !dc_ || !image_ || !storage) return false;
        original_=SelectObject(dc_,image_);
        auto pixels=static_cast<std::uint32_t*>(storage);
        if (text) {
            RECT rect{0,0,w,h};
            FillRect(dc_,&rect,static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
            auto font=CreateFontW(-64,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,
                                 OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,ANTIALIASED_QUALITY,DEFAULT_PITCH,L"Segoe UI");
            auto old=SelectObject(dc_,font);
            SetBkMode(dc_,TRANSPARENT); SetTextColor(dc_,RGB(255,255,255));
            int drawn=DrawTextW(dc_,text,-1,&rect,DT_CENTER|DT_VCENTER|DT_SINGLELINE|DT_NOPREFIX);
            SelectObject(dc_,old); DeleteObject(font); GdiFlush();
            if (!drawn) return false;
            for (int i=0;i<w*h;++i) pixels[i]|=0xff000000u;
        } else {
            for (int i=0;i<w*h;++i) pixels[i]=0x01010101u*mask.data[i];
        }
        return true;
    }
    bool show(HWND host,int alpha) {
        if (opacity_==alpha && (!alpha || host==owner_)) return true;
        if (!alpha) { ShowWindow(window_,SW_HIDE); opacity_=0; return true; }
        SetWindowLongPtrW(window_,GWLP_HWNDPARENT,reinterpret_cast<LONG_PTR>(host));
        POINT dest{x_,y_},src{}; SIZE size{width_,height_};
        if (!ClientToScreen(host,&dest)) return false;
        BLENDFUNCTION blend{AC_SRC_OVER,0,static_cast<BYTE>(alpha),AC_SRC_ALPHA};
        if (!UpdateLayeredWindow(window_,nullptr,&dest,&size,dc_,&src,0,&blend,ULW_ALPHA)) return false;
        ShowWindow(window_,SW_SHOWNOACTIVATE);
        owner_=host; opacity_=alpha;
        return true;
    }
};
}
