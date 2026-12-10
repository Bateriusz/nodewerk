// Verification host only: use the pinned DXC's normal validator, never its
// edit-in-place mode. A successful call can still return a repaired signature;
// this is evidence about the supplied bytes only if that result is identical.
#include "dxc/dxcapi.h"
#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <vector>

int main(int argc, char **argv) {
  if (argc != 2) return 1;
  std::ifstream input(argv[1], std::ios::binary);
  if (!input) return 2;
  const std::vector<char> bytes{std::istreambuf_iterator<char>(input), {}};
  if (input.bad() || bytes.empty() ||
      bytes.size() > std::numeric_limits<UINT32>::max()) return 3;
  // This is a one-shot subprocess. On failure it terminates; no COM object
  // or artifact is reused in another comparison.
  IDxcUtils *utils = nullptr;
  IDxcValidator *validator = nullptr;
  IDxcBlobEncoding *source = nullptr;
  IDxcOperationResult *operation = nullptr;
  IDxcBlob *result = nullptr;
  HRESULT status = E_FAIL;
  if (FAILED(DxcCreateInstance(CLSID_DxcUtils, IID_PPV_ARGS(&utils))) ||
      FAILED(DxcCreateInstance(CLSID_DxcValidator, IID_PPV_ARGS(&validator))) ||
      FAILED(utils->CreateBlob(bytes.data(), static_cast<UINT32>(bytes.size()),
                               CP_ACP, &source)) ||
      FAILED(validator->Validate(source, DxcValidatorFlags_Default, &operation)) ||
      !operation || FAILED(operation->GetStatus(&status)) || FAILED(status) ||
      FAILED(operation->GetResult(&result)) || !result) return 4;
  const bool same = result->GetBufferSize() == bytes.size() &&
                    std::memcmp(result->GetBufferPointer(), bytes.data(), bytes.size()) == 0;
  result->Release();
  operation->Release();
  source->Release();
  validator->Release();
  utils->Release();
  return same ? 0 : 5;
}
