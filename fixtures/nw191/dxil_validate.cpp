// Offline CI validator; never shipped in the physical diagnostic archive.
#include <windows.h>
// WIN32_LEAN_AND_MEAN excludes COM/OLE declarations required by dxcapi.h.
#include <objbase.h>
#include <oaidl.h>
#include <dxcapi.h>
#include <wrl/client.h>
#include <fstream>
#include <vector>
#include <cstdint>
using Microsoft::WRL::ComPtr;
int wmain(int argc,wchar_t** argv) {
    if(argc!=3)return 2;
    HMODULE dll=LoadLibraryExW(argv[1],nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if(!dll)return 2;
    auto create=reinterpret_cast<DxcCreateInstanceProc>(reinterpret_cast<void*>(GetProcAddress(dll,"DxcCreateInstance")));
    if(!create)return 2;
    std::ifstream f(argv[2],std::ios::binary|std::ios::ate);
    if(!f)return 2;
    const auto n=f.tellg();if(n<=0||n>64*1024*1024)return 2;
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(n));f.seekg(0);
    if(!f.read(reinterpret_cast<char*>(bytes.data()),static_cast<std::streamsize>(bytes.size())))return 2;
    ComPtr<IDxcLibrary> lib;ComPtr<IDxcValidator> validator;ComPtr<IDxcBlobEncoding> blob;
    ComPtr<IDxcOperationResult> result;
    if(FAILED(create(CLSID_DxcLibrary,IID_PPV_ARGS(lib.GetAddressOf()))) ||
       FAILED(create(CLSID_DxcValidator,IID_PPV_ARGS(validator.GetAddressOf()))) ||
       FAILED(lib->CreateBlobWithEncodingOnHeapCopy(bytes.data(),static_cast<UINT32>(bytes.size()),0,blob.GetAddressOf())) ||
       FAILED(validator->Validate(blob.Get(),DxcValidatorFlags_Default,result.GetAddressOf())))return 3;
    HRESULT status=E_FAIL;
    if(FAILED(result->GetStatus(&status))||FAILED(status))return 4;
    return 0;
}
