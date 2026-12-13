"""Explicit Linux-only #211 replay; not collected by default pytest discovery."""
from hashlib import sha256
import os
from pathlib import Path

import pytest

from test_nw06_retained_sampled_recipe_controls import compile_arms, control, resealed_donor
from raster_shader_verify import RasterShaderReplay, layout
from solid_surface_shader_verify import SolidSurfaceReplay


class ExplicitLinuxReplay:
    """Optional Linux-to-Linux control only; never used by release CI."""

    def __init__(self, tool):
        self.tool = tool
        self.comparator = RasterShaderReplay(tool)
        self.expected = {}

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        role = dict(entry=entry_point, target=target, group=thread_group, family=family)
        if hlsl not in self.expected:
            source = self.tool.work / "expected-source.hlsl"
            code = self.tool.work / "expected-code.dxil"
            source.write_bytes(hlsl.encode())
            assert self.tool._run([self.tool.dxc, "-T", target, "-E", entry_point, "-HV", "2021", "-O2",
                                   "-Qstrip_reflect", "-Qstrip_debug", "-Fo", code.name, source.name]) == b""
            binary = code.read_bytes()
            self.expected[hlsl] = self.comparator.signature(binary, code, "linux", layout(binary, target), role)
        current = self.comparator.signature(actual_dxil, self.tool.work / "actual-code.dxil", "linux",
                                            layout(actual_dxil, target), role)
        if current != self.expected[hlsl]:
            raise ValueError(f"{slot}: real Linux same-entry program differs")
        return sha256(actual_dxil).hexdigest()


def test_real_local_linux_comparator_accepts_each_arm_and_rejects_donor(tmp_path, monkeypatch):
    archive = os.environ.get("NW211_LINUX_DXC_ARCHIVE")
    assert archive, "explicit Linux replay requires NW211_LINUX_DXC_ARCHIVE"
    with SolidSurfaceReplay(archive=Path(archive)) as tools:
        tools._setup()
        monkeypatch.setenv("LD_LIBRARY_PATH", str(tools.root / "lib"))
        compiled = compile_arms(tmp_path, str(tools.dxc), developer=True)
        replay = ExplicitLinuxReplay(tools)
        for arm, raw in compiled.items():
            assert set(control.compare_stock_programs(raw, arm, replay, slot=828)) == {828}
        with pytest.raises(ValueError, match="828: real Linux same-entry"):
            control.compare_stock_programs(resealed_donor(compiled), "neutral", replay, slot=828)
