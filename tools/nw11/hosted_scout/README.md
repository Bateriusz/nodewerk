# Standalone NW-11 hosted scout (nonproduction)

This program queries local DXGI/D3D12 capability. It does not launch a player, submit a command list, prove pixels, or qualify physical RTX. Success of the process means it emitted an E0 observation, not that every feature is supported. It is not part of a shipping target or existing workflow.

**Build only.** Use two clean, separate build directories with the selected checkout's already activated Windows x64 MSVC/SDK environment. The repository's ordinary pinned-toolchain doctor must pass (including the selected linker); keep its compiler/linker/SDK provenance. From the repository root, an example for one empty directory is:

```powershell
cmake -S tools/nw11/hosted_scout -B build/nw160-local-a -G Ninja -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw 'scout configure failed' }
cmake --build build/nw160-local-a --target nw160_hosted_scout
if ($LASTEXITCODE -ne 0) { throw 'scout build failed' }
```

Repeat in a different empty directory. Compare PE bytes and SHA-256, bind an eventual diagnostic-only input to the exact source/tree and toolchain. Do not copy it into a stock or distribution package. Historical branch and current main may have different pinned versions; record the actual tested checkout, never transfer a build claim. The recipe is not a produce/launch authorization.

**Interface for a future supervisor.** Seven positional ASCII fields: source Git SHA, tree Git SHA, plan SHA-256, positive decimal consumer job ID, run ID, attempt, and independently obtained scout PE SHA-256. The scout echoes these values; they authenticate nothing by themselves. A real caller must check the actual launched PE and independent job/session identity and retain dedicated output and exit. On a completed observation stdout contains one E0 JSON record. Failed FL12 creation or a failed feature query can yield a valid *indeterminate* result with the actual HRESULT and no invented value. Unbound adapters, incomplete enumeration and unsupported schema values yield nonzero exit and no completed record; preserve the first failing stage. Consult the existing `nw11_warp_scout_receipt.py` verifier. This slice does not implement a native supervisor or authorize an uncontained launch.

**Portable check (synthetic only).** From the repo root, using an available C++17 compiler and an empty temporary build directory:

```sh
work=$(mktemp -d)
c++ -std=c++17 -Wall -Wextra -Werror tools/nw11/hosted_scout/test_driver.cpp -o "$work/nw160-test-driver" &&
  python3 -B tools/nw11/hosted_scout/check_contract.py "$work/nw160-test-driver"
```

This runs the same C++ enumeration/join and serialization logic with a fake backend and feeds its bytes into the independent E0 decoder. It neither compiles the Windows adapter source nor executes WARP.
