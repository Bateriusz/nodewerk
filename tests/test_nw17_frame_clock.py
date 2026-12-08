"""Exact shared temporal contract, without requiring the proprietary runtime."""
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def test_sdk_and_authored_history_clocks_remain_independent(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert cxx, "C++20 compiler required"
    source = tmp_path / "clock.cpp"
    source.write_text(r'''
#include "player/dlss_frame_clock.h"
#include "player/package_player.h"
#include <cassert>
int main() {
    using namespace nw::player;
    DlssFrameClock sdk;
    SampledHistoryCache authored;
    assert(sdk.resetAt(800, false));
    authored.Commit(400, 800);
    sdk.commit(800);
    // No SDK submission at 1200. This is the scene predecessor for 1600,
    // **not** the previous DLSS frame. Building the authored sample must not
    // cause a reset or alter the SDK's input, even during re-rendered History.
    assert(authored.Select(1200) == SampledHistoryCache::Reuse::Rebuild);
    authored.Commit(1200, 1600);
    assert(authored.previous == 1200 && sdk.last == 800);
    assert(!sdk.resetAt(1600, false));
    assert(sdk.resetAt(1600, true)); // crossed a shot/transport discontinuity
    sdk.commit(1600);
    assert(sdk.resetAt(1600, false) && sdk.resetAt(1200, false));
    // A skipped/minimized/failed recording publishes no new SDK provenance.
    sdk.invalidate();
    assert(sdk.resetAt(2400, false) && sdk.last == DlssFrameClock::invalid);
    assert(authored.previous == 1200 && authored.current == 1600);
    sdk.commit(2400);
    assert(!sdk.resetAt(3200, false) && sdk.last == 2400);
    for (unsigned tick = 0; tick < 7200; tick += 400) {
        auto x = DlssJitter(tick, 7), y = DlssJitter(tick, 11);
        assert(x >= -0.5f && x <= 0.5f && y >= -0.5f && y <= 0.5f);
        assert(x == DlssJitter(tick+6800,7) && y == DlssJitter(tick+6800,11));
    }
}
''', encoding="utf-8")
    exe = tmp_path / "clock.exe"
    if Path(cxx).stem.lower() == "cl":
        command = [cxx, "/nologo", "/std:c++20", "/W4", "/WX", f"/I{ROOT/'src'}", str(source), f"/Fe:{exe}"]
    else:
        command = [cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
                   "-I"+str(ROOT/"src"), str(source), "-o", str(exe)]
    subprocess.run(command, cwd=tmp_path, check=True)
    subprocess.run([str(exe)], cwd=tmp_path, check=True)
