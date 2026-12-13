"""Disposable full-source native singleton and genuine custody controls.

Synthetic protocol/depth inputs below are not native evidence. The portable
planner test runs the actual generated C++ plan and diagnostic selection.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(ROOT / "tools/ci/pr_focused"), str(ROOT / "tests")]
import ordered_surfaces_source_native as witness
from test_nw06_retained_wire import standalone
from test_nw20_whole_player import SOURCES


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_ordered_surfaces_source_order_windows():
    witness.produce()


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_ordered_surfaces_source_links_windows():
    import ordered_surfaces_links_native as links
    links.produce()


def test_full_frame_receiver_works_without_site_packages_and_rejects_nonfinite_words(tmp_path):
    # The hosted reader needs no numerical wheel. Exercise the real receiver
    # with site imports disabled, including values that min/max alone can miss.
    script = r'''
import json, math, struct, sys
from pathlib import Path
root, folder = map(Path, sys.argv[1:])
sys.path[:0] = [str(root/'tools'), str(root/'tools/ci'), str(root/'tools/ci/pr_focused')]
import ordered_surfaces_source_native as proof
file = folder/'pixels.bin'
pixels = (0.,0.,0.,1., .25,.5,1.,1.)
file.write_bytes(struct.pack('<8f',*pixels))
value = proof.scan_rgba(file,(2,1))
assert value['pixels'] == 2 and value['nonblack_pixels'] == 1 and value['maximum_rgb'] == 1
for replacement in (math.nan, math.inf, -.001, 1.001):
    bad = list(pixels); bad[4] = replacement
    file.write_bytes(struct.pack('<8f',*bad))
    try: proof.scan_rgba(file,(2,1))
    except ValueError: pass
    else: raise AssertionError('malformed pixel accepted')
bad = list(pixels); bad[7] = .5
file.write_bytes(struct.pack('<8f',*bad))
try: proof.scan_rgba(file,(2,1))
except ValueError: pass
else: raise AssertionError('invalid alpha accepted')
print(json.dumps({'site_packages':False,'numeric_negatives':5}))
'''
    result = subprocess.run([sys.executable,'-I','-S','-c',script,str(witness.ROOT),str(tmp_path)],
                            capture_output=True,text=True,timeout=20,check=True)
    assert json.loads(result.stdout) == dict(site_packages=False,numeric_negatives=5)


@pytest.fixture(scope="module")
def neutral():
    document = witness.controls.front_control()
    value = json.loads(document.nodes["render"].params["instances"][0])
    value["batches"].insert(1, deepcopy(value["batches"][0]))
    witness.controls.put_json(document, "render", "instances", value)
    model = standalone(document=document)
    witness.init_witness.bind_program(document, model, release=False, extent=witness.FRONT_EXTENT)
    return document, model


def synthetic_depth(action, model, *, fence=2):
    report = dict(package_sha256="a"*64, tick=action["tick"], diagnostic=witness.diagnostic(action, model))
    bank, = witness.nwp_retained.parse_ownership(model).banks
    depth = next(row.depth for row in bank.rows if row.role == witness.layout.OPAQUE_ROLE)
    report["diagnostic"]["depth_copy"] = dict(resource=depth, texture_format=40, footprint_format=41,
        offset=0, row_pitch=512, row_bytes=384, rows=96, copy_bytes=512*95+384,
        fence_value=fence, fence_completed=fence, restored_state=0x10)
    return report


@pytest.mark.parametrize("mutation", ["ok", "resource", "format", "pitch", "extent", "unretired", "state",
                                     "shader", "selection", "package", "foreign"])
def test_depth_receiver_rejects_resource_state_shader_and_fence_donors(neutral, mutation):
    _, model = neutral
    action = witness.actions(model, front=True)[0]
    value = synthetic_depth(action, model)
    row = value["diagnostic"]["depth_copy"]
    if mutation == "resource": row["resource"] += 1
    elif mutation == "format": row["texture_format"] = 41
    elif mutation == "pitch": row["row_pitch"] = 384
    elif mutation == "extent": row["rows"] = 95
    elif mutation == "unretired": row["fence_completed"] = row["fence_value"]-1
    elif mutation == "state": row["restored_state"] = 0
    elif mutation == "shader": value["diagnostic"]["draw_shaders"][0] += 1
    elif mutation == "selection": value["diagnostic"]["selection"] = {"peer_draws_suppressed": True}
    elif mutation == "package": value["package_sha256"] = "b"*64
    elif mutation == "foreign": row["ignored"] = 1
    if mutation == "ok":
        assert witness.check_depth_report(value, action, model, (96, 96), "a"*64) == row
    else:
        with pytest.raises(ValueError):
            witness.check_depth_report(value, action, model, (96, 96), "a"*64)


def test_observer_build_cannot_bind_an_ordinary_or_donor_configuration(tmp_path):
    source = r"C:\private\diagnostic-cmake"
    build = r"C:\private\reader-evidence-reader-build"
    command = ["cmake", "-S", source, "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Debug", "-DNW_BUILD_PROFILE=dev",
        r"-DCMAKE_TOOLCHAIN_FILE=C:\repo\cmake\toolchains\clang-cl-x64.cmake", r"-DNW_STUDIO_ROOT=C:\repo",
        r"-DNW_STUDIO_RUNTIME_BUILD_DIR=C:\private\runtime"]
    bound = dict(tools=dict(reader=dict(path=build+r"\nodewerk-studio-preview.exe")), slots=2)
    configure = tmp_path / "reader-configure.log"
    configure.write_text(json.dumps(command)+"\n")
    (tmp_path / "reader-build.log").write_text(json.dumps(["cmake", "--build", build, "--target", "nodewerk-studio-preview", "--parallel", "2"])+"\n")
    (tmp_path / "reader-CMakeCache.txt").write_text("CMAKE_HOME_DIRECTORY:INTERNAL="+source+"\n")
    witness.verify_observer_build(tmp_path, bound)
    for foreign in (r"C:\repo\src\studio", r"C:\donor\diagnostic-cmake"):
        bad = list(command); bad[2] = foreign
        configure.write_text(json.dumps(bad)+"\n")
        with pytest.raises(ValueError, match="configure command"):
            witness.verify_observer_build(tmp_path, bound)


def test_stopped_evidence_keeps_first_failure_only_after_confirmed_retirement(tmp_path):
    stage = tmp_path / "private"; stage.mkdir()
    (stage / "compile.log").write_text("actual first compiler failure\n")
    (stage / "partial.d32").write_bytes(struct.pack("<f", .5))
    witness.native.save(stage / "receipt.json", dict(frames_submitted=2, frames_captured=1))
    out = tmp_path / "stopped"; out.mkdir()
    deadline = witness.focused.guard.Deadline(time.monotonic()+5, "synthetic retirement control")
    record = dict(status="stopped", reason="compiler failed")
    witness.retain_stopped(stage, out, record, [dict(phase="packages", safe_to_release=True)], deadline)
    assert (out / "compile.log").read_bytes() == (stage / "compile.log").read_bytes()
    assert (out / "partial.d32").read_bytes() == (stage / "partial.d32").read_bytes()
    stopped = witness.focused.read(out / "receipt.json")
    assert stopped["accepted"] is False and stopped["partial_observation"]["frames_captured"] == 1
    assert not (out / witness.payload.FILE).exists()
    quarantine = tmp_path / "quarantine"; quarantine.mkdir()
    witness.retain_stopped(stage, quarantine, dict(status="stopped"),
        [dict(phase="capture", safe_to_release=False)], deadline)
    assert {p.name for p in quarantine.iterdir()} == {"receipt.json"}
    assert witness.focused.read(quarantine / "receipt.json")["mutable_processes_retired"] is False


def test_fixed_depth_binding_requires_ordinary_winner_and_all_preregistered_samples(tmp_path):
    # Exact flat triangles provide a closed transport control. These values
    # cannot be mistaken for the independent source interval certificate.
    for name in ("order", "depth"):
        (tmp_path / name).mkdir()
    rows = []
    for index in range(6):
        triangles = []
        for layer in range(8):
            z = .5 if layer == 0 else .75
            (tmp_path / "depth" / f"frame_{8*index+layer:03d}.d32").write_bytes(struct.pack("<9f", *([z]*9)))
            triangles.append(dict(instance=layer, triangle=layer, nominal_projected=[[0,0,z],[10,0,z],[0,10,z]],
                                  analytic_geometry_depth_error=1e-6))
        z = .4 if index < 3 else .5
        (tmp_path / "order" / f"frame_{index:03d}.d32").write_bytes(struct.pack("<9f", *([z]*9)))
        if index < 3:
            (tmp_path / "depth" / f"frame_{48+index:03d}.d32").write_bytes(struct.pack("<9f", *([z]*9)))
        tick = (0,38260,250434,292174,302608,333912)[index]
        rows.append(dict(tick=tick, crop=[1,1,4,4], triangles=triangles))
    certificate = dict(observed_initialization=True, samples=54, manifest_sha256=witness.controls.MANIFEST_SHA, rows=rows)
    assert witness.bind_stable_depth(tmp_path, certificate)["samples"] == 54
    fixed = [dict(tick=row["tick"],crop=row["crop"],body=dict(triangle=0)) for row in rows]
    nominal = dict(observed_initialization=True,samples=54,native_raster_acceptance=False,
                   depth_writer_rows=[dict(row=value) for value in (24,25,44,45,46,47)],rows=[])
    for index,row in enumerate(fixed):
        owner,triangle = ((24,93),(25,17),(25,30),(44,0),(44,0),(44,0))[index]
        nominal["rows"].append(dict(**row,samples=[dict(pixel=[x,y],nearest_nominal=dict(
            row=owner,instance=0,triangle=triangle,depth=.4 if index<3 else .5))
            for y in range(1,4) for x in range(1,4)]))
    assert witness.bind_complete_owners(tmp_path,nominal,fixed)["samples"] == 54
    foreign = deepcopy(nominal)
    foreign["rows"][0]["samples"][0]["nearest_nominal"]["row"] = 44
    with pytest.raises(ValueError,match="nominal owner"):
        witness.bind_complete_owners(tmp_path,foreign,fixed)
    foreign = deepcopy(nominal);foreign["depth_writer_rows"].pop(0)
    with pytest.raises(ValueError,match="depth-owner inventory"):
        witness.bind_complete_owners(tmp_path,foreign,fixed)
    bad = deepcopy(certificate); bad["rows"][0]["triangles"][0]["analytic_geometry_depth_error"] = 1.6e-6
    with pytest.raises(ValueError, match="budget exceeded"):
        witness.bind_stable_depth(tmp_path, bad)
    path = tmp_path / "order/frame_000.d32"
    path.write_bytes(struct.pack("<9f", *([.40000003576278687]*9)))
    with pytest.raises(ValueError, match="ordinary source winner"):
        witness.bind_stable_depth(tmp_path, certificate)
    path.write_bytes(struct.pack("<9f", *([.4]*9)))
    bad = deepcopy(certificate); bad["rows"].pop()
    with pytest.raises(ValueError, match="sample set was narrowed"):
        witness.bind_stable_depth(tmp_path, bad)


def test_context_retains_complete_ownership_and_rejects_foreign_or_mutated_package(neutral, monkeypatch):
    document,original_model = neutral
    model = replace(original_model, parameters=list(original_model.parameters))
    context = witness.diagnostic_context(model)
    selected = witness.actions(model,front=True,context=context)
    expected = [witness.diagnostic(row,model) for row in selected]
    def forbidden(*args,**kwargs):raise AssertionError("repeated full ownership parse")
    monkeypatch.setattr(witness.nwp_retained,"parse_ownership",forbidden)
    assert [witness.diagnostic(row,model,context) for row in selected] == expected
    with pytest.raises(ValueError,match="foreign or mutated"):
        witness.diagnostic(selected[0],replace(model),context)
    original = list(model.parameters)
    try:
        model.parameters.append(model.parameters[0])
        with pytest.raises(ValueError,match="foreign or mutated"):
            witness.diagnostic(selected[0],model,context)
    finally:
        model.parameters[:] = original
    assert witness.diagnostic(selected[0],model,context) == expected[0]


def test_generated_actual_plan_preserves_complete_blocks_and_rejects_bad_selection(tmp_path, neutral):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if sys.platform == "win32" or not cxx:
        pytest.skip("portable planner control; native observation has its own focused selector")
    document, model = neutral
    package = tmp_path / "neutral.nwp"
    package.write_bytes(witness.nwp.encode_package(model))
    generated = tmp_path / "generated"
    witness.overlay.generate(ROOT, generated)
    program = tmp_path / "plan.cpp"
    program.write_text(r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
#include <vector>
#include "package/nwp_format.h"
#include "capability_requirements.h"
#include "player_instrumentation.h"
#include "resource_plan.h"
#define private public
#include "package_player.h"
#undef private
int main(int argc,char** argv) {
    assert(argc==2);std::ifstream input(argv[1],std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),{});
    nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
    assert(nw::package::DecodePackage(bytes.data(),bytes.size(),package,diagnostics,true));
    nw::player::PackagePlayer player;
    assert(player.BuildFramePlanForTesting(package));
    auto& config=player.config_;
    config.surface_diagnostic_mode=1;config.observe_retained_surfaces=true;
    config.headless=true;config.enable_validation=true;config.allow_software_adapter=true;
    config.diagnostic_software_adapter_only=true;
    assert(player.PrepareSurfaceDiagnostic());
    player.initialized_=true;player.width_=96;player.height_=96;
    using Type=nw::player::PackagePlayer::FrameOp::Type;
    const auto plan=player.frame_ops_;
    assert(player.surface_order_middle_-player.surface_order_begin_ != player.surface_order_end_-player.surface_order_middle_);
    const auto indices=[&](){std::vector<unsigned> result;for(const auto& op:player.frame_ops_)result.push_back(op.instruction_index);return result;};
    const auto original=indices();
    for(unsigned order:{0u,1u,0u}) {
        assert(player.selectSurfaceDiagnostic(order,0,0,0,47,47,3,3));
        std::puts(player.surfaceDiagnosticJson().c_str());
        auto current=indices();auto sorted=current;std::sort(sorted.begin(),sorted.end());
        auto sorted_original=original;std::sort(sorted_original.begin(),sorted_original.end());assert(sorted==sorted_original);
        if(order==0)assert(current==original);else assert(current!=original);
        // Every complete root-to-draw state block remains byte-for-byte in
        // original instruction order, independent of its new block position.
        std::vector<unsigned> block;
        for(const auto& op:player.frame_ops_) {
            if(op.type==Type::SetGraphicsRootSignature)block.clear();
            block.push_back(op.instruction_index);
            if(op.type==Type::ExecuteIndirect) {
                const auto end=std::find_if(plan.begin(),plan.end(),[&](const auto& old){return old.instruction_index==op.instruction_index;});
                assert(end!=plan.end() && block.size()<=std::size_t(end-plan.begin()+1));
                for(std::size_t j=0;j<block.size();++j)assert(block[j]==(end+1-block.size()+j)->instruction_index);
            }
        }
    }
    assert(!player.selectSurfaceDiagnostic(2,0,0,0,47,47,3,3));
    assert(!player.selectSurfaceDiagnostic(0,0,0,0,95,47,3,3));
    assert(!player.selectSurfaceDiagnostic(0,1,0,0,47,47,3,3));
    config.surface_diagnostic_mode=2;
    auto& rows=player.surface_diagnostic_rows_;
    const auto background=std::find_if(rows.begin(),rows.end(),[](const auto& r){return r.role==6 && r.source_pass==0;});
    assert(background!=rows.end());const auto row=background->row;
    assert(player.selectSurfaceDiagnostic(0,row,background->instance_count-1,background->index_count/3-1,47,47,3,3));
    std::puts(player.surfaceDiagnosticJson().c_str());
    assert(!player.selectSurfaceDiagnostic(0,row,background->instance_count,0,47,47,3,3));
    assert(!player.selectSurfaceDiagnostic(0,row,0,background->index_count/3,47,47,3,3));
    assert(!player.selectSurfaceDiagnostic(0,0,0,0,47,47,3,3));
    config.surface_diagnostic_mode=1;config.enable_validation=false;
    assert(!player.PrepareSurfaceDiagnostic());
    player.initialized_=false;
}
''', encoding="utf-8")
    sources = [str(program), str(generated / "package_player.cpp"), *[str(ROOT / name) for name in SOURCES[2:]]]
    binary = tmp_path / "plan"
    subprocess.run([cxx, "-std=c++20", "-O1", "-DNW_PROFILE_DEV=1", "-DNW08_AUTHORING_RUNTIME=0",
        "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-I", str(generated),
        "-I", str(ROOT / "src"), "-I", str(ROOT / "src/player"), "-I", str(ROOT / "src/package"),
        "-I", str(ROOT / "src/platform"), *sources, "-o", str(binary)], check=True, timeout=90)
    result = subprocess.run([str(binary), str(package)], capture_output=True, text=True, check=True, timeout=10)
    actual = [json.loads(line) for line in result.stdout.splitlines()]
    selected = witness.actions(model, front=True)
    expected = [witness.diagnostic(selected[i], model) for i in (0,1,0)]
    bank, = witness.nwp_retained.parse_ownership(model).banks
    background, = (r for r in bank.rows if r.role == witness.layout.ADDITIVE_ROLE and r.reserved[1] == 0)
    action = dict(selected[0], mode=2, row=background.draw, instance=background.instance_count-1,
                  triangle=background.index_count//3-1)
    assert actual == [*expected, witness.diagnostic(action, model)]


def test_actual_generated_draw_reaches_shader_instance_id_without_start_instance_offset(tmp_path):
    # Execute the generated D3D draw statement against a recording command
    # list. A metadata-only check missed the original StartInstanceLocation
    # error; these are the arguments actually sent by the observer draw path.
    cxx = shutil.which("c++") or shutil.which("clang++")
    if sys.platform == "win32" or not cxx:
        pytest.skip("portable command-argument control")
    generated = tmp_path / "generated"
    witness.overlay.generate(ROOT,generated)
    source = (generated / "package_player.cpp").read_text()
    statements = re.findall(r"list->DrawIndexedInstanced\(3u,[\s\S]*?\);",source)
    assert len(statements) == 1
    program = tmp_path / "draw.cpp"
    program.write_text(r'''
#include <array>
#include <cassert>
#include <cstdint>
struct Commands {
    std::array<std::uint32_t,5> actual{};
    void DrawIndexedInstanced(std::uint32_t a,std::uint32_t b,std::uint32_t c,int d,std::uint32_t e) {
        actual={a,b,c,static_cast<std::uint32_t>(d),e};
    }
};
int main() {
    Commands command;auto* list=&command;
    struct Row {std::uint32_t first_index;} selected{17880u};
    const std::uint32_t surface_depth_triangle_=684u;
    for(std::uint32_t surface_depth_instance_=0;surface_depth_instance_<7;++surface_depth_instance_) {
''' + statements[0] + r'''
        const auto& d=command.actual;
        assert(d[0]==3 && d[1]==surface_depth_instance_+1 && d[2]==19932 && d[3]==0 && d[4]==0);
        // D3D SV_InstanceID starts at zero for this API draw. All IDs through
        // the intended one exist; prefix exclusion is a separate geometry gate.
        assert(d[1]-1==surface_depth_instance_);
    }
}
''',encoding="utf-8")
    binary = tmp_path / "draw"
    subprocess.run([cxx,"-std=c++20",str(program),"-o",str(binary)],check=True,timeout=30)
    subprocess.run([str(binary)],check=True,timeout=10)
