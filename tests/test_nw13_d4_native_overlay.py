"""D4 N3-L1 source/compile admission and explicit API-double controls.

No generated Player is linked/run. Doubled native interfaces and hand-written
preprocessor fixtures do not establish an SDK build, GPU event or containment.
"""
from hashlib import sha256
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from unittest import mock
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "tools/nw13/native_observer"
spec = importlib.util.spec_from_file_location("d4_test_native_overlay", DIR/"make_overlay.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def preprocessor_double():
    # A deliberately small admission-parser fixture, not real /EP evidence.
    rows = ["ExitCode WaitForFenceValue();", "(WaitForFenceValue)(f,t,e,d);"]
    for role in m.ACTIVE_SITES:
        rows.extend([f"d4tap::lifetime::Site::{role}, next_fence_value_;",
                     "queue->ExecuteCommandLists(1,lists); queue->Signal(fence,target);",
                     "nw154_owner_->signal(*state, frame, fence_value, true);",
                     "nw154_owner_->signal(*state, frame, fence_value, false);"])
    rows.extend(["Nw154CheckedWait(nw154_owner_.get(),f,t,e,d);" for _ in range(10)])
    rows.extend(["nw154_wait_owner->observe_wait_start(fence,value,completed);",
                 "if(result==ExitCode::DeviceRemoved)owner->real_removal();"])
    rows.extend(["ExitCode PackagePlayer::readbackDisplayOutput(){ display_copy_not_admitted; }",
                 "bool PackagePlayer::IsAuthoringRetainedResource(){ return false; }",
                 "teardown_before_any_platform_owner_release player_failure_before_arguments",
                 "copy_failure_before_deferred_allocation"])
    return "\n".join(rows).encode()


def compiler_double(args, **kwargs):
    if "/EP" not in args:
        output = m.object_destination(args,Path.cwd())
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_bytes(b"explicit inert object-emission control")
    return subprocess.CompletedProcess(args, 0, stdout=preprocessor_double() if "/EP" in args else b"",
                                       stderr=b"")


class NativeOverlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            ordinary = base/"ordinary"
            m.stock.generate(ROOT, ordinary)
            cls.ordinary = {name:(ordinary/name).read_bytes() for name in m.PINS}
            m.generate(base/"first", ordinary)
            m.generate(base/"second", ordinary)
            cls.first = {p.name:p.read_bytes() for p in (base/"first").iterdir()}
            cls.second = {p.name:p.read_bytes() for p in (base/"second").iterdir()}

    def test_pins_repeated_actual_generation_and_independent_reverse(self):
        self.assertEqual(self.first, self.second)
        self.assertEqual(set(self.first), {*m.PINS, "stage_tap.h"})
        self.assertEqual(self.first["stage_tap.h"], (DIR/"stage_tap.h").read_bytes())
        for name, ordinary in self.ordinary.items():
            self.assertEqual(sha256(ordinary).hexdigest(), m.PINS[name])
            result, active, tags = [], None, []
            for line in self.first[name].splitlines(keepends=True):
                if line.startswith(b"// NW154_N1_BEGIN "):
                    self.assertIsNone(active)
                    active = line.split()[2]
                    self.assertNotIn(active, tags)
                    tags.append(active)
                elif line.startswith(b"// NW154_N1_END "):
                    self.assertEqual(line.split()[2], active)
                    active = None
                elif active is None:
                    result.append(line)
            self.assertIsNone(active)
            self.assertTrue(tags)
            self.assertEqual(b"".join(result), ordinary)

    def test_both_pins_and_configured_stock_copy(self):
        for name in m.PINS:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "drift"):
                m.derived({**self.ordinary, name: self.ordinary[name] + b"\n"})
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            ordinary = base/"ordinary"
            ordinary.mkdir()
            for name, data in self.ordinary.items():
                (ordinary/name).write_bytes(data)
            (ordinary/"package_player.cpp").write_text("foreign")
            with self.assertRaisesRegex(ValueError, "does not match"):
                m.generate(base/"observer", ordinary)
            self.assertFalse((base/"observer").exists())

    def test_stock_input_immutable_and_old_foreign_outputs_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            ordinary, out = base/"ordinary", base/"private"
            m.stock.generate(ROOT, ordinary)
            for path in (ordinary, ordinary/"child", base):
                with self.assertRaisesRegex(ValueError, "disjoint"):
                    m.generate(path, ordinary)
            out.mkdir()
            (out/"package_player.h").hardlink_to(ordinary/"package_player.h")
            with self.assertRaisesRegex(ValueError, "foreign existing"):
                m.generate(out, ordinary)
            self.assertEqual(self.ordinary, {k:(ordinary/k).read_bytes() for k in m.PINS})
            self.assertFalse((out/"package_player.cpp").exists())

    def test_real_stock_cache_origin_must_match(self):
        with tempfile.TemporaryDirectory() as d:
            studio = Path(d)/"studio"
            studio.mkdir()
            runtime = Path(d)/"runtime"
            cache = studio/"CMakeCache.txt"
            paths = {"CMAKE_HOME_DIRECTORY": ROOT/"src/studio", "CMAKE_CACHEFILE_DIR": studio,
                     "CMAKE_TOOLCHAIN_FILE": ROOT/"cmake/toolchains/msvc-x64.cmake",
                     "NW_STUDIO_ROOT": ROOT, "NW_STUDIO_RUNTIME_BUILD_DIR": runtime}
            options = {"CMAKE_BUILD_TYPE":"MinSizeRel", "CMAKE_GENERATOR":"Ninja", "NW_BUILD_PROFILE":"release",
                       "NW_USE_INBOX_UCRT":"ON", "NW_ENFORCE_PINNED_TOOLCHAIN":"ON", "NW_ENABLE_DLSS":"OFF",
                       "NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg"}
            contents = "".join(f"{k}:PATH={v}\n" for k,v in paths.items()) + "".join(
                f"{k}:STRING={v}\n" for k,v in options.items())
            cache.write_text(contents)
            m.verify_stock_build(studio, runtime)
            for altered in (contents.replace(str(ROOT/"src/studio"), str(studio)),
                            contents.replace("MinSizeRel","Release"), contents+"NW_ENABLE_DLSS:BOOL=OFF\n"):
                cache.write_text(altered)
                with self.assertRaises(ValueError):
                    m.verify_stock_build(studio, runtime)

    def test_context_controls_even_without_outer_digest_check(self):
        text = self.ordinary["package_player.cpp"]
        for name,left,right,_ in m.CPP:
            anchor = (left+right).encode()
            self.assertEqual(text.count(anchor), 1)
            for variant in (text.replace(anchor,b"",1), text+b"\n"+anchor):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "context missing or duplicated"):
                    m.instrument(variant, m.CPP)

    def test_real_call_positions_distinguish_split_display_and_init(self):
        cpp = self.first["package_player.cpp"].decode()
        dispatch = "list->Dispatch(op.group_x, dispatch_groups_y, op.group_z);"
        p, q = cpp.index(dispatch), cpp.rindex(dispatch)
        self.assertLess(p, cpp.index("// NW154_N1_BEGIN dispatch"))
        self.assertLess(cpp.index("// NW154_N1_BEGIN dispatch"), q)
        self.assertEqual(cpp.count("nw154_last = {op.instruction_index, op.shader_id, pipeline};"), 1)
        self.assertLess(cpp.index("list->ResourceBarrier(1u, &uav_barrier);"),
                        cpp.index("// NW154_N1_BEGIN barrier"))
        self.assertIn("slot->uav_accessed_in_frame = true;\n// NW154_N1_BEGIN barrier", cpp)
        render = cpp.split("ExitCode PackagePlayer::ExecuteFrameInstructions(",1)[1]
        render, readback = render.split("ExitCode PackagePlayer::ReadbackOutputBuffer(",1)
        readback, display = readback.split("ExitCode PackagePlayer::readbackDisplayOutput(",1)
        self.assertEqual(cpp.count("->ExecuteCommandLists("), 9)
        self.assertEqual(cpp.count("->Signal("), 9)
        for role in m.ACTIVE_SITES:
            admission = cpp.index("d4tap::lifetime::Site::"+role+", next_fence_value_")
            execute = cpp.index("->ExecuteCommandLists(", admission)
            signal = cpp.index("->Signal(", execute)
            failed = cpp.index("nw154_owner_->signal(*state, frame, fence_value, false)", signal)
            success = cpp.index("nw154_owner_->signal(*state, frame, fence_value, true)", failed)
            self.assertLess(admission, execute)
            self.assertLess(execute, signal)
            self.assertLess(signal, failed)
            self.assertLess(failed, success)
            if role == "init_dispatch":
                self.assertLess(success, cpp.index("const ExitCode wait = WaitForFenceValue(", success))
            else:
                self.assertLess(success, cpp.index("frame.fence_value = fence_value", success))
        self.assertEqual(cpp.count('"optional_init_not_admitted"'), 3)
        self.assertLess(display.index("display_copy_not_admitted"), display.index("#if 0"))
        self.assertLess(display.index("#if 0"), display.index("->ExecuteCommandLists("))
        self.assertIn("#endif // N3-L1 display exclusion", display)
        self.assertNotIn("d4tap::queue_edge", cpp)
        self.assertIn("#define WaitForFenceValue(...) Nw154CheckedWait(nw154_owner_.get(), __VA_ARGS__)", cpp)
        self.assertIn('nw154_owner_->bind(*state)', cpp)
        self.assertIn('nw154_owner_->begin(this, pkg.resources.size()', cpp)
        self.assertIn('nw154_owner_->teardown_entry()', cpp)
        self.assertIn('copy_failure_before_deferred_allocation', readback)
        self.assertLess(readback.index('copy_failure_before_deferred_allocation'),
                        readback.index('deferred_readbacks.emplace_back'))

    def test_fixed_three_boundaries_four_slices_no_sink_or_launch(self):
        h = self.first["stage_tap.h"].decode()
        self.assertEqual(re.findall(r"CopyBufferRegion\(dest, (\d+), source, (\d+), (\d+)\)", h),
                         [("16","52","8"),("0","416","8"),("24","52","8"),("8","416","8")])
        self.assertEqual(re.findall(r"tick == (\d+) && local == (\d+) && last.instruction == (\d+) && last.shader == (\d+)", h),
                         [("1999","2199","8","2"),("2000","200","29","5"),("2000","200","31","6")])
        self.assertEqual(h.count("list->ResourceBarrier(1, &b)"),2)
        self.assertNotIn("->Map(",h)
        self.assertNotRegex(h,r"\b(?:main|WinMain|DllMain)\s*\(")
        self.assertRegex(h,r"const Custody\* required_custody\([^;{]+\)\s*noexcept;")
        self.assertRegex(h,r"\[\[noreturn\]\] void contain_unresolved\([^;{]+\)\s*noexcept;")
        self.assertNotIn("stage_destination", h)
        self.assertIn("D3D12_HEAP_TYPE_READBACK", h)
        self.assertLess(h.index("if (!dest) return false;"), h.index("list->ResourceBarrier(1, &b)"))
        active = "\n".join(l for l in (DIR/"CMakeLists.txt").read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertEqual(re.findall(r"(?im)^\s*add_library\((\w+) (\w+) (\w+)", active),
                         [("nw154_native_object","OBJECT","EXCLUDE_FROM_ALL")])
        self.assertNotRegex(active.lower(),r"\b(?:add_executable|install|try_run|add_test|add_subdirectory|target_link_libraries|add_custom_target)\s*\(")
        self.assertNotIn("$<TARGET_OBJECTS:",active)
        self.assertIn("cmake/ToolchainManifest.cmake",active)
        self.assertIn("nw_apply_player_profile(nw154_native_object)",active)
        self.assertIn("NW08_AUTHORING_RUNTIME=1",active)

    def test_compile_command_retains_shared_flags_and_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            def make(name, overlay, target):
                folder = base/name
                folder.mkdir()
                src = folder/"generated"/overlay
                args = ["cl.exe","/I"+str(src),"/I"+str(base/"shared-shaders"),
                        "/DNW08_AUTHORING_RUNTIME=1","/WX","/c",
                        "/FoCMakeFiles/"+target+".dir/generated/"+overlay+"/package_player.cpp.obj",
                        "/FdCMakeFiles/"+target+".dir/"+target+".pdb", str(src/"package_player.cpp")]
                entry = dict(directory=str(folder), file=str(src/"package_player.cpp"), arguments=args)
                (folder/"compile_commands.json").write_text(json.dumps([entry]))
                return folder,src,target,args,entry
            a = make("stock","nw08-authoring-runtime","nw08_player_bootstrap")
            b = make("private","nw154-object","nw154_native_object")
            def norm(r):
                return m.normalize(m.db_command(r[0],r[1]/"package_player.cpp"),*r[:3])
            self.assertEqual(norm(a),norm(b))
            for ix,val in ((0,"foreign-cl.exe"),(2,"/Iwrong-shaders"),(3,"/DNW08_AUTHORING_RUNTIME=0"),(4,"/W0")):
                args = list(b[3]); args[ix] = val
                self.assertNotEqual(m.normalize(args,*b[:3]),norm(a))
            with self.assertRaisesRegex(ValueError, "response file"):
                m.normalize(b[3]+["@uninspected.rsp"],*b[:3])
            args = list(b[3]); args[-3] = "/Foforeign/package_player.cpp.obj"
            with self.assertRaisesRegex(ValueError, "foreign compiler output"):
                m.normalize(args,*b[:3])
            (a[0]/"compile_commands.json").write_text(json.dumps([a[4],a[4]]))
            with self.assertRaisesRegex(ValueError, "one matching"):
                norm(a)


    def test_strict_header_inventory_on_first_and_repeated_builds(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            stock, diag = base/"ordinary", base/"private"
            m.stock.generate(ROOT, stock)
            m.generate(diag, stock)
            stamps = {p.name:p.stat().st_mtime_ns for p in diag.iterdir()}
            m.generate(diag, stock)
            m.generate(diag, stock, check_only=True)
            self.assertEqual(stamps,{p.name:p.stat().st_mtime_ns for p in diag.iterdir()})
            for folder in (stock,diag):
                for name in ("display_fixture_dxil.h","compute_fixture_dxil.h","unrelated.h"):
                    stale = folder/name
                    stale.write_bytes(b"stale shadow")
                    for check in (False,True):
                        with self.subTest(root=folder.name, name=name, reuse=check), self.assertRaisesRegex(ValueError,"inventory"):
                            m.generate(diag, stock, check_only=check)
                    self.assertEqual(stale.read_bytes(),b"stale shadow")
                    stale.unlink()

    def fake_build(self, root):
        # Synthetic SDK/header bytes, generated real Studio TU. Only the two
        # fixture shader digests will be substituted in the test process.
        stock, diag, runtime = [root/n for n in ("studio","private","runtime")]
        a = stock/"generated/nw08-authoring-runtime"
        b = diag/"generated/nw154-object"
        m.stock.generate(ROOT, a)
        m.generate(b, a)
        version = json.loads((ROOT/"benchmarks/toolchain-manifest.v1.json").read_bytes())[
            "pinned_dependencies"]["windows_sdk_version"]
        sdk,vc = root/"kit",root/"vc"
        inc = sdk/"Include"/version
        dx = runtime/"shaders/generated"
        files = {dx:("compute_fixture_dxil.h","display_fixture_dxil.h"),
                 inc/"um":("d3d12.h","windows.h"),inc/"shared":("dxgi1_6.h","sdkddkver.h"),
                 inc/"ucrt":("corecrt.h",),vc/"include":("cstdint","vcruntime.h","yvals_core.h")}
        for folder,names in files.items():
            folder.mkdir(parents=True)
            for name in names:
                (folder/name).write_bytes(name.encode())
        pins = {name:sha256(name.encode()).hexdigest() for name in files[dx]}
        compiler = vc/"bin/Hostx64/x64/cl.exe"
        compiler.parent.mkdir(parents=True)
        compiler.write_bytes(b"not an executable")
        env = {k:"" for k in m.ENV_KEYS}
        env.update(INCLUDE=";".join(map(str,(vc/"include",inc/"um",inc/"shared",inc/"ucrt"))),
                   VCToolsInstallDir=str(vc), WindowsSdkDir=str(sdk),WindowsSDKVersion=version)
        (diag/"nw154-configure-environment.txt").write_bytes(
            b"".join(k.encode()+b"="+sha256(env[k].encode()).hexdigest().encode()+b"\n" for k in m.ENV_KEYS))
        opts={"CMAKE_BUILD_TYPE":"MinSizeRel","CMAKE_GENERATOR":"Ninja","NW_BUILD_PROFILE":"release",
              "NW_USE_INBOX_UCRT":"ON","NW_ENFORCE_PINNED_TOOLCHAIN":"ON","NW_ENABLE_DLSS":"OFF",
              "NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg","CMAKE_HOME_DIRECTORY":ROOT/"src/studio",
              "CMAKE_CACHEFILE_DIR":stock,"NW_STUDIO_ROOT":ROOT,"NW_STUDIO_RUNTIME_BUILD_DIR":runtime,
              "CMAKE_TOOLCHAIN_FILE":ROOT/"cmake/toolchains/msvc-x64.cmake"}
        (stock/"CMakeCache.txt").write_text("".join(f"{k}:STRING={v}\n" for k,v in opts.items()))
        for build,folder,target in ((stock,a,"nw08_player_bootstrap"),(diag,b,"nw154_native_object")):
            args = [str(compiler),*("/I"+str(r) for r in (folder,dx,ROOT/"src",ROOT/"src/player",ROOT/"src/platform")),
                    "/DNW08_AUTHORING_RUNTIME=1","/WX","/c","/FoCMakeFiles/"+target+".dir/package_player.cpp.obj",
                    "/FdCMakeFiles/"+target+".dir/"+target+".pdb",str(folder/"package_player.cpp")]
            row={"arguments":args,"file":str(folder/"package_player.cpp"),"directory":str(build)}
            (build/"compile_commands.json").write_text(json.dumps([row]))
        opts=["--stock-build",str(stock),"--private-build",str(diag),"--runtime",str(runtime),"--compile",
              *args[:1],"/showIncludes",*args[1:]]
        return diag,a,b,dx,env,pins,opts

    def test_incremental_compile_gate(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts = self.fake_build(Path(d))
            stamp = {p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in b.iterdir()}
            with mock.patch.dict(os.environ,env,clear=True), mock.patch.object(m,"DXIL_SHA",pins), \
                 mock.patch.object(Path,"cwd",return_value=diag), mock.patch.object(sys,"argv",["test",*opts]), \
                 mock.patch.object(sys,"platform","win32"), \
                 mock.patch.object(subprocess,"run",side_effect=compiler_double) as delegate:
                self.assertEqual(m.main(),0)
                for k,v,pattern in (("CL","/FIforeign.h","implicit"),("_CL_","/DWRONG","implicit"),
                                    ("INCLUDE",str(Path(d)/"other"),"compile environment")):
                    with mock.patch.dict(os.environ,{k:v}), self.assertRaisesRegex(ValueError,pattern):
                        m.main()
                for folder in (a,b,dx):
                    name = "d3d12.h" if folder == dx else "display_fixture_dxil.h"
                    stale = folder/name
                    stale.write_bytes(b"foreign")
                    with self.assertRaisesRegex(ValueError,"shadowed|inventory"):
                        m.main()
                    self.assertEqual(stale.read_bytes(),b"foreign")
                    stale.unlink()
                with mock.patch.object(sys,"argv",["test",*opts,"/FIbad.h"]), self.assertRaisesRegex(ValueError,"argv differs"):
                    m.main()
                self.assertEqual(delegate.call_count,2)
                self.assertEqual(m.main(),0)
                self.assertEqual(delegate.call_count,4)
            self.assertEqual(stamp,{p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in b.iterdir()})
            cm=(DIR/"CMakeLists.txt").read_text()
            self.assertRegex(cm,r"set_property\(TARGET nw154_native_object PROPERTY CXX_COMPILER_LAUNCHER[^)]*?--compile\)")

    @unittest.skipUnless(shutil.which("ninja"), "optional Ninja incremental scheduling witness")
    def test_ninja_object_only_rebuild_rechecks_implicit_flags(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts = self.fake_build(Path(d))
            driver = diag/"test_driver.py"
            # Exercise the actual admission entry point; never start a compiler.
            driver.write_text("import sys,subprocess\nfrom pathlib import Path\n"
                              "from unittest.mock import patch\nsys.path.insert(0,"+repr(str(DIR))+")\n"
                              "import make_overlay as m\nm.DXIL_SHA="+repr(pins)+"\n"
                              "def note(args,**kw):\n"
                              " if '/EP' in args: return subprocess.CompletedProcess(args,0,stdout="+repr(preprocessor_double())+",stderr=b'')\n"
                              " output=m.object_destination(args,Path.cwd())\n output.parent.mkdir(parents=True,exist_ok=True)\n"
                              " output.write_bytes(b'explicit inert object-emission control')\n"
                              " Path('unit.obj').write_bytes(b'test marker')\n"
                              " return subprocess.CompletedProcess(args,0)\n"
                              "with patch.object(sys,'platform','win32'), patch.object(subprocess,'run',side_effect=note): raise SystemExit(m.main())\n")
            words = [sys.executable,"-B",str(driver),*opts]
            cmd = subprocess.list2cmdline(words) if os.name=="nt" else shlex.join(words)
            (diag/"build.ninja").write_text("rule object\n command = "+cmd.replace("$","$$")+
                                             "\nbuild unit.obj: object generated/nw154-object/package_player.cpp\n")
            active = {**os.environ,**env,"CL":"","_CL_":""}
            marks = {p.name:p.stat().st_mtime_ns for p in b.iterdir()}
            def build(e):
                return subprocess.run([shutil.which("ninja"),"-C",str(diag),"unit.obj"],
                                      capture_output=True,text=True,env=e)
            self.assertEqual(build(active).returncode,0)
            self.assertEqual((diag/"unit.obj").read_bytes(),b"test marker")
            (diag/"unit.obj").unlink()
            stale = build({**active,"_CL_":"/FIstale.h"})
            self.assertNotEqual(stale.returncode,0)
            self.assertIn("implicit compiler switches",stale.stdout+stale.stderr)
            self.assertFalse((diag/"unit.obj").exists())
            self.assertEqual(build(active).returncode,0)
            self.assertEqual(marks,{p.name:p.stat().st_mtime_ns for p in b.iterdir()})


    def test_shared_shader_bucket_cannot_replace_real_standard_headers(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts = self.fake_build(Path(d))
            # Derive the legitimate additional files independently from the
            # stock writer's actual top-level target list, not a filename glob.
            cm = (ROOT/"CMakeLists.txt").read_text()
            start = cm.index("foreach(_nw06_shader")
            loop = cm[start:cm.index("endforeach()",start)]
            names = set(re.findall(r'"(nw06_[a-z_]+):',loop))
            self.assertEqual(len(names),9)
            self.assertIn('shaders/generated/'+chr(36)+'{_nw06_name}_dxil.h',loop)
            siblings = {n+"_dxil.h" for n in names}
            self.assertEqual(siblings,m.NW06_HEADER_SIBLINGS)
            for name in siblings:
                (dx/name).write_bytes(b"legitimate, not consumed by this TU")
            for name in ("array","algorithm","span"):
                self.assertIn(("#include <"+name+">").encode(),self.ordinary["package_player.cpp"])
                # Without a stale generated file these represent the real supplied VC leaves.
                (Path(env["VCToolsInstallDir"])/"include"/name).write_text("ordinary VC fixture")
            fixed = {name:(dx/name).read_bytes() for name in pins}
            with mock.patch.dict(os.environ,env,clear=True), mock.patch.object(m,"DXIL_SHA",pins), \
                 mock.patch.object(Path,"cwd",return_value=diag), mock.patch.object(sys,"argv",["test",*opts]), \
                 mock.patch.object(sys,"platform","win32"), \
                 mock.patch.object(subprocess,"run",side_effect=compiler_double) as delegate:
                self.assertEqual(m.main(),0)
                for name in ("array","algorithm","span","nw06_unauthorized_dxil.h","subtree"):
                    child = dx/name
                    if name=="subtree":
                        child.mkdir()
                    else:
                        child.write_text("stale; do not remove")
                    with self.subTest(name=name), self.assertRaisesRegex(ValueError,"inventory"):
                        m.main()
                    self.assertTrue(child.exists())
                    self.assertEqual(delegate.call_count,2)
                    self.assertEqual(fixed,{n:(dx/n).read_bytes() for n in pins})
                    child.rmdir() if name=="subtree" else child.unlink()
                (dx/"display_fixture_dxil.h").unlink()
                with self.assertRaisesRegex(ValueError,"missing or changed"):
                    m.main()
                self.assertEqual(delegate.call_count,2)
                (dx/"display_fixture_dxil.h").write_bytes(fixed["display_fixture_dxil.h"])
                self.assertEqual(m.main(),0)
                self.assertEqual(delegate.call_count,4)

    def test_preprocessed_reachability_parser_controls_are_explicit_doubles(self):
        good = preprocessor_double()
        self.assertEqual(m.verify_preprocessed(good)["active_sites"], list(m.ACTIVE_SITES))
        cases = {
            "extra Execute": good+b"\nqueue->ExecuteCommandLists(1,lists);",
            "missing Signal": good.replace(b"queue->Signal(fence,target);",b"",1),
            "missing role": good.replace(b"Site::init_history",b"Site::display_copy",1),
            "missing success guard": good.replace(b"fence_value, true",b"fence_value, false",1),
            "optional remains": good+b"\noptional_init_not_admitted",
            "legacy allocation remains": good+b"\nstate->deferred_readbacks.emplace_back(r,n);",
            "display Map remains": good.replace(b"display_copy_not_admitted;", b"display_copy_not_admitted; readback->Map(0,0,0);"),
            "unwrapped wait": good+b"\nWaitForFenceValue(f,t,e,d);",
            "missing member wait": good.replace(b"Nw154CheckedWait(nw154_owner_.get(),f,t,e,d);",b"",1),
            "lost original wait observation": good.replace(b"nw154_wait_owner->observe_wait_start(fence,value,completed);",b""),
            "lost typed removal": good.replace(b"if(result==ExitCode::DeviceRemoved)owner->real_removal();",b""),
            "missing no-unwind boundary": good.replace(b"teardown_before_any_platform_owner_release",b""),
            "binary data": good+b"\x00",
        }
        for name, data in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.verify_preprocessed(data)

    def test_preprocessor_gate_preserves_options_and_blocks_object_on_failure(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts = self.fake_build(Path(d))
            args = opts[opts.index("--compile")+1:]
            expected = [v for v in args if v not in ("/c","/showIncludes") and
                        not v.startswith(("/Fo","/Fd"))]+["/EP"]
            self.assertEqual(m.preprocessor_command(args), expected)
            for flag in ("/E","/EP","/P","/Yuheader.h","/Ycother.h","/Fpforeign.pch"):
                with self.subTest(flag=flag), self.assertRaisesRegex(ValueError,"forbidden|preprocessing/PCH"):
                    m.preprocessor_command(args+[flag])
            with mock.patch.object(sys,"platform","linux"), mock.patch.object(subprocess,"run") as call:
                with self.assertRaisesRegex(ValueError,"requires Windows"):
                    m.compile_object(args,b,diag)
                call.assert_not_called()
            receipt = diag/"nw154-object-compile.json"
            with mock.patch.object(sys,"platform","win32"):
                for result,reason in ((subprocess.CompletedProcess([],2,stdout=b"",stderr=b"failed"),"preprocessing failed"),
                                      (subprocess.CompletedProcess([],0,stdout=b"unqualified",stderr=b""),"inventory differs")):
                    receipt.write_text("old unrelated success")
                    with mock.patch.object(subprocess,"run",return_value=result) as call:
                        with self.assertRaisesRegex(ValueError,reason):
                            m.compile_object(args,b,diag)
                        self.assertEqual(call.call_count,1)
                        self.assertFalse(receipt.exists())
                results = [subprocess.CompletedProcess([],0,stdout=preprocessor_double(),stderr=b""),
                           subprocess.CompletedProcess([],37)]
                with mock.patch.object(subprocess,"run",side_effect=results) as call:
                    self.assertEqual(m.compile_object(args,b,diag),37)
                    self.assertEqual(call.call_args_list[1].args[0],args)
                    self.assertFalse(receipt.exists())


    def test_compile_attempt_invalidates_prior_receipt_before_admission(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts=self.fake_build(Path(d))
            receipt=diag/"nw154-object-compile.json"
            for gate in ("verify_commands","generate","admit_compile"):
                receipt.write_text('{"object_exit":0,"old":true}')
                with mock.patch.dict(os.environ,env,clear=True), mock.patch.object(m,"DXIL_SHA",pins), \
                     mock.patch.object(Path,"cwd",return_value=diag), mock.patch.object(sys,"argv",["test",*opts]), \
                     mock.patch.object(m,gate,side_effect=ValueError("controlled admission refusal")), \
                     mock.patch.object(subprocess,"run") as call:
                    with self.subTest(gate=gate),self.assertRaisesRegex(ValueError,"controlled admission refusal"):
                        m.main()
                    self.assertFalse(receipt.exists())
                    call.assert_not_called()

    def test_object_only_modes_and_single_canonical_destination(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts=self.fake_build(Path(d))
            args=opts[opts.index("--compile")+1:]
            with mock.patch.object(Path,"cwd",return_value=diag):
                m.admit_compile(args,args,diag,env)
                for flag in ("/Zs","-Zs","/E","/EP","/P","/link","@foreign.rsp"):
                    with self.subTest(flag=flag),self.assertRaises(ValueError):
                        m.admit_compile([*args,flag],[*args,flag],diag,env)
            output=m.object_destination(args,diag)
            output.parent.mkdir(parents=True)
            variants=[[*args,"/Fo"+str(output)],
                      [a for a in args if not a.startswith("/Fo")],
                      ["/Fo"+str(diag/"outside.obj") if a.startswith("/Fo") else a for a in args]]
            for variant in variants:
                with self.subTest(argv=variant),self.assertRaises(ValueError):
                    m.object_destination(variant,diag)
            peer=diag/"peer.obj";peer.write_bytes(b"preserve peer")
            output.symlink_to(peer)
            with self.assertRaisesRegex(ValueError,"not an ordinary"):
                m.object_destination(args,diag)
            self.assertEqual(peer.read_bytes(),b"preserve peer")

    def test_compile_receipt_requires_fresh_observed_object_and_atomic_publish(self):
        with tempfile.TemporaryDirectory() as d:
            diag,a,b,dx,env,pins,opts=self.fake_build(Path(d))
            args=opts[opts.index("--compile")+1:]
            output=m.object_destination(args,diag);output.parent.mkdir(parents=True)
            receipt=diag/"nw154-object-compile.json"
            pp=subprocess.CompletedProcess([],0,stdout=preprocessor_double(),stderr=b"")
            for arm in ("absent","stale","empty","symlink","hardlink"):
                output.unlink(missing_ok=True)
                if arm=="stale":output.write_bytes(b"old unrelated object")
                peer=diag/"peer.obj";peer.write_bytes(b"unchanged peer")
                def run(command,**kwargs):
                    if "/EP" in command:return pp
                    self.assertFalse(output.exists())
                    if arm=="empty":output.write_bytes(b"")
                    if arm=="symlink":output.symlink_to(peer)
                    if arm=="hardlink":output.hardlink_to(peer)
                    return subprocess.CompletedProcess(command,0)
                with mock.patch.object(sys,"platform","win32"), mock.patch.object(subprocess,"run",side_effect=run):
                    with self.subTest(arm=arm),self.assertRaisesRegex(ValueError,"object output"):
                        m.compile_object(args,b,diag)
                    self.assertFalse(receipt.exists())
                    self.assertEqual(peer.read_bytes(),b"unchanged peer")
            output.unlink(missing_ok=True)
            output.write_bytes(b"old unrelated object")
            def emit(command,**kwargs):
                if "/EP" in command:return pp
                self.assertFalse(output.exists())
                output.write_bytes(b"new inert object bytes")
                return subprocess.CompletedProcess(command,0)
            with mock.patch.object(sys,"platform","win32"), mock.patch.object(subprocess,"run",side_effect=emit), \
                 mock.patch.object(os,"replace",wraps=os.replace) as replace:
                self.assertEqual(m.compile_object(args,b,diag),0)
                replace.assert_called_once()
                record=json.loads(receipt.read_text())
                self.assertEqual(record["object"],{"path":output.relative_to(diag).as_posix(),"bytes":22,
                                                    "sha256":sha256(b"new inert object bytes").hexdigest()})
                self.assertEqual(record["object_exit"],0)
                self.assertEqual(record["kind"],"compile_only")
                self.assertEqual(record["source_sha256"],
                                 {p.name:sha256(p.read_bytes()).hexdigest() for p in b.iterdir()})
                self.assertEqual(list(diag.glob("nw154-object-compile.*.tmp")),[])


API_DOUBLE_HEADER = r'''#pragma once
// Inert controlled API definitions for the private C++ ownership logic.
// Not the Windows SDK, COM runtime, an adapter, or native retirement evidence.
#include <cassert>
#include <cstddef>
#include <cstdint>
using DWORD = std::uint32_t;
using SIZE_T = std::size_t;
using HANDLE = void*;
using HRESULT = std::int32_t;
inline DWORD GetCurrentThreadId() noexcept { return 7; }
#define FAILED(value) ((value) < 0)
#define IID_PPV_ARGS(pointer) pointer
inline unsigned fake_adds = 0, fake_releases = 0;
struct IUnknown {
    unsigned references = 1;
    void AddRef() noexcept { ++references; ++fake_adds; }
    void Release() noexcept { assert(references); --references; ++fake_releases; }
};
enum { D3D12_RESOURCE_BARRIER_TYPE_TRANSITION = 1,
       D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES = -1,
       D3D12_RESOURCE_STATE_UNORDERED_ACCESS = 1,
       D3D12_RESOURCE_STATE_COPY_SOURCE = 2,
       D3D12_RESOURCE_STATE_COPY_DEST = 3,
       D3D12_HEAP_TYPE_READBACK = 1,
       D3D12_RESOURCE_DIMENSION_BUFFER = 1,
       D3D12_TEXTURE_LAYOUT_ROW_MAJOR = 1,
       D3D12_HEAP_FLAG_NONE = 0 };
struct D3D12_HEAP_PROPERTIES { int Type = 0; };
struct D3D12_RESOURCE_DESC {
    int Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    std::uint64_t Width = 1024;
    unsigned Height = 1, DepthOrArraySize = 1, MipLevels = 1;
    struct { unsigned Count = 1; } SampleDesc;
    int Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
};
struct D3D12_CPU_DESCRIPTOR_HANDLE { SIZE_T ptr = 0; };
struct ID3D12PipelineState : IUnknown {};
struct ID3D12RootSignature : IUnknown {};
struct ID3D12CommandQueue : IUnknown {};
struct ID3D12CommandAllocator : IUnknown {};
struct ID3D12Heap : IUnknown {};
struct ID3D12Fence : IUnknown {
    std::uint64_t completed = 0;
    unsigned reads = 0;
    bool scripted_first = false;
    std::uint64_t first_value = 0;
    unsigned event_calls = 0;
    HRESULT SetEventOnCompletion(std::uint64_t, HANDLE) noexcept { ++event_calls; return 0; }
    std::uint64_t GetCompletedValue() noexcept {
        ++reads;
        if (scripted_first) { scripted_first = false; return first_value; }
        return completed;
    }
};
inline constexpr DWORD WAIT_TIMEOUT=258, WAIT_OBJECT_0=0;
inline DWORD fake_wait_result=WAIT_OBJECT_0;
inline unsigned fake_wait_calls=0;
inline ID3D12Fence* fake_wait_completion=nullptr;
inline std::uint64_t fake_wait_complete_value=0;
inline DWORD WaitForSingleObject(HANDLE, DWORD timeout) noexcept {
    assert(timeout==5000);++fake_wait_calls;
    if(fake_wait_completion)fake_wait_completion->completed=fake_wait_complete_value;
    return fake_wait_result;
}
struct ID3D12Resource : IUnknown {
    D3D12_RESOURCE_DESC description{};
    D3D12_RESOURCE_DESC GetDesc() const noexcept { return description; }
};
struct D3D12_RESOURCE_BARRIER {
    int Type = 0;
    struct {
        ID3D12Resource* pResource = nullptr;
        int Subresource = 0, StateBefore = 0, StateAfter = 0;
    } Transition;
};
struct ID3D12GraphicsCommandList : IUnknown {
    unsigned copies = 0, barriers = 0;
    void ResourceBarrier(unsigned n, D3D12_RESOURCE_BARRIER*) noexcept { barriers += n; }
    void CopyBufferRegion(ID3D12Resource* destination, std::uint64_t,
                          ID3D12Resource* source, std::uint64_t, std::uint64_t) noexcept {
        assert(destination && source); ++copies;
    }
};
struct ID3D12Device : IUnknown {
    bool create_ok = true;
    ID3D12Resource stage;
    unsigned creations = 0;
    HRESULT CreateCommittedResource(const D3D12_HEAP_PROPERTIES*, int,
            const D3D12_RESOURCE_DESC* desc, int, void*, ID3D12Resource** destination) noexcept {
        ++creations;
        if (!create_ok) { *destination = nullptr; return -1; }
        stage.description = *desc;
        *destination = &stage;
        return 0;
    }
};
'''


LEDGER_POLICY_CPP = r'''// Host-only policy tests. D3D declarations are test doubles; no D3D calls.
#include "stage_tap.h"
#include <cassert>
#include <cstdio>
#include <type_traits>
using namespace nw::d4tap::lifetime;
struct Fixture {
    int session{}, foreign_session{};
    ID3D12CommandQueue q{}, q2{};
    ID3D12Fence f{}, f2{};
    ID3D12GraphicsCommandList lists[3]{};
    ID3D12CommandAllocator alloc[3]{};
    Owner o{&session,1,&q,&f,1};
    Owner foreign{&foreign_session,1,&q2,&f2,1};
    Ledger<2> l;
    Fixture() { assert(l.bind(o,10)); }
    Ticket ticket(std::size_t slot=0, Value target=11, Value submission=1,
                  Value recording=1, Value closure=1, Site site=Site::init_upload) {
        return {o,slot,&lists[slot],&alloc[slot],recording,submission,closure,target,site};
    }
    void issue(const Ticket& t, Value completed=10) {
        assert(l.reserve(t,completed)); assert(l.arm(t)); assert(l.signal_succeeded(t));
    }
};
int main() {
    static_assert(!std::is_copy_constructible_v<Ledger<2>>);
    unsigned n=0;
    auto test=[&](const char* name, auto run){run();++n;std::printf("PASS %s\n",name);};
    test("two pending init slots and completion overshoot", []{
        Fixture x; auto a=x.ticket(),b=x.ticket(1,13,2,1,2,Site::init_history);
        x.issue(a); x.issue(b); assert(!x.l.all_accounted());
        assert(x.l.finish_wait(a,x.o,true,12)); assert(x.l.usable(a)); assert(!x.l.usable(b));
        assert(x.l.finish_wait(b,x.o,true,13)); assert(x.l.usable(b)); assert(x.l.all_accounted());
        auto c=x.ticket(0,15,3,2,3,Site::render); x.issue(c,13); assert(!x.l.usable(a));
        assert(x.l.finish_wait(c,x.o,true,15)); assert(x.l.usable(c)); assert(x.l.all_accounted());
    });
    test("highest issued duplicate",[]{Fixture x; auto a=x.ticket(0,20);x.issue(a);auto b=x.ticket(1,20,2,1,2);assert(!x.l.reserve(b,10));assert(x.l.failed()&&!x.l.all_accounted());});
    test("highest issued rewind",[]{Fixture x; auto a=x.ticket(0,20);x.issue(a);auto b=x.ticket(1,15,2,1,2);assert(!x.l.reserve(b,10));assert(x.l.failed()&&!x.l.all_accounted());});
    test("completed target not fresh",[]{Fixture x;assert(!x.l.reserve(x.ticket(0,10),10));assert(x.l.failed()&&x.l.all_accounted());});
    test("zero target",[]{Fixture x;assert(!x.l.reserve(x.ticket(0,0),10));assert(x.l.failed());});
    test("sentinel target",[]{Fixture x;assert(!x.l.reserve(x.ticket(0,sentinel),10));assert(x.l.failed());});
    test("missing closure",[]{Fixture x;assert(!x.l.reserve(x.ticket(0,11,1,1,0),10));assert(x.l.all_accounted());});
    test("missing list",[]{Fixture x;auto a=x.ticket();a.list=nullptr;assert(!x.l.reserve(a,10));assert(x.l.all_accounted());});
    test("missing allocator",[]{Fixture x;auto a=x.ticket();a.allocator=nullptr;assert(!x.l.reserve(a,10));assert(x.l.all_accounted());});
    test("foreign owner",[]{Fixture x;auto a=x.ticket();a.owner=x.foreign;assert(!x.l.reserve(a,10));assert(x.l.all_accounted());});
    test("unadmitted site",[]{Fixture x;auto a=x.ticket();a.site=static_cast<Site>(99);assert(!x.l.reserve(a,10));assert(x.l.all_accounted());});
    test("capacity refusal",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(2,12,2,1,2);assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());assert(x.l.retire_after_failure(a,x.o,11));assert(x.l.all_accounted());assert(!x.l.usable(a));});
    test("live slot reuse",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(0,12,2,2,2);assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());});
    test("live list alias",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(1,12,2,1,2);b.list=a.list;assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());});
    test("live allocator alias",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(1,12,2,1,2);b.allocator=a.allocator;assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());});
    test("live closure alias",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(1,12,2,1,1);assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());});
    test("stale recording generation",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(x.l.finish_wait(a,x.o,true,11));auto b=x.ticket(0,12,2,1,2);assert(!x.l.reserve(b,11));assert(x.l.all_accounted());});
    test("stale submission generation",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(1,12,1,1,2);assert(!x.l.reserve(b,10));assert(!x.l.all_accounted());});
    test("reserved before Execute can cancel",[]{Fixture x;auto a=x.ticket();assert(x.l.reserve(a,10));assert(!x.l.all_accounted());assert(x.l.cancel_before_execute(a));assert(x.l.failed()&&x.l.all_accounted()&&!x.l.usable(a));});
    test("armed cannot cancel",[]{Fixture x;auto a=x.ticket();assert(x.l.reserve(a,10));assert(x.l.arm(a));assert(!x.l.cancel_before_execute(a));assert(!x.l.all_accounted());});
    for(auto site:{Site::init_dispatch,Site::init_history,Site::init_upload,Site::render,Site::output_copy}) {
        test("failed Signal remains unresolved for admitted role",[site]{Fixture x;auto a=x.ticket(0,11,1,1,1,site);assert(x.l.reserve(a,10)&&x.l.arm(a));assert(!x.l.signal_failed(a));assert(x.l.phase(a)==Phase::failed_signal);assert(!x.l.signal_succeeded(a));assert(!x.l.retire_after_failure(a,x.o,11));assert(!x.l.usable(a)&&!x.l.all_accounted());});
    }
    test("one unfenced generation survives older pending retirement",[]{Fixture x;auto a=x.ticket();x.issue(a);auto b=x.ticket(1,12,2,1,2);assert(x.l.reserve(b,10)&&x.l.arm(b));assert(!x.l.signal_failed(b));assert(x.l.retire_after_failure(a,x.o,11));assert(!x.l.retire_after_failure(b,x.o,12));assert(!x.l.all_accounted());});
    test("timeout then late cleanup only",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,false,10));assert(!x.l.all_accounted());assert(x.l.retire_after_failure(a,x.o,11));assert(x.l.all_accounted()&&!x.l.usable(a));assert(!x.l.reserve(x.ticket(1,12,2,1,2),11));});
    test("event wake below target",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,true,10));assert(!x.l.all_accounted());assert(x.l.retire_after_failure(a,x.o,11));assert(!x.l.usable(a));});
    test("foreign completion not authority",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.foreign,true,11));assert(!x.l.all_accounted());assert(x.l.retire_after_failure(a,x.o,11));assert(!x.l.usable(a));});
    test("removal sentinel destroys numeric proof",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,true,sentinel));assert(x.l.proof_lost());assert(!x.l.retire_after_failure(a,x.o,11));assert(!x.l.all_accounted());});
    test("failed wait with removal sentinel destroys proof",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,false,sentinel));assert(x.l.proof_lost());assert(!x.l.retire_after_failure(a,x.o,11));assert(!x.l.all_accounted());});
    test("failed wait with completed target still cleanup only",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,false,11));assert(!x.l.usable(a)&&!x.l.all_accounted());assert(x.l.retire_after_failure(a,x.o,11));assert(x.l.all_accounted()&&!x.l.usable(a));});
    test("impossible external signal above issued target",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,true,12));assert(x.l.proof_lost());assert(!x.l.retire_after_failure(a,x.o,11));assert(!x.l.all_accounted());});
    test("rewound completed value destroys proof",[]{Fixture x;auto a=x.ticket();x.issue(a);assert(!x.l.finish_wait(a,x.o,true,9));assert(x.l.proof_lost());assert(!x.l.retire_after_failure(a,x.o,11));});
    test("forged ticket cannot signal or retire",[]{Fixture x;auto a=x.ticket();assert(x.l.reserve(a,10)&&x.l.arm(a));auto b=a;b.closure=2;assert(!x.l.signal_succeeded(b));assert(!x.l.signal_succeeded(a));assert(!x.l.retire_after_failure(a,x.o,11));assert(!x.l.all_accounted());});
    test("no rebind",[]{Fixture x;assert(!x.l.bind(x.o,10));assert(x.l.failed());});
    test("prior failure cannot enable new work",[]{Fixture x;x.l.invalidate();assert(!x.l.reserve(x.ticket(),10));assert(!x.l.usable(x.ticket()));});
    test("normal output copy",[]{Fixture x;auto a=x.ticket(0,13,1,1,1,Site::output_copy);x.issue(a);assert(x.l.finish_wait(a,x.o,true,13));assert(x.l.usable(a)&&x.l.all_accounted());});
    std::printf("%u policy cases passed\n",n);
}
'''


NATIVE_ADAPTER_CPP = r'''#include "stage_tap.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

using namespace nw::d4tap;
using namespace nw::d4tap::lifetime;
namespace { const Custody* binding = nullptr; }
namespace nw::d4tap {
const Custody* required_custody(NativeSession&, const void*) noexcept { return binding; }
[[noreturn]] void contain_unresolved(NativeSession&, const char* reason) noexcept {
    // Controlled process exit is only an inert assertion observation. It is
    // deliberately not an implementation of native quarantine or GPU cleanup.
    std::printf("CONTAIN %s releases=%u\n", reason, fake_releases);
    std::fflush(stdout);
    std::_Exit(73);
}
}
struct Frame {
    ID3D12CommandAllocator* allocator;
    ID3D12GraphicsCommandList* command_list;
    ID3D12Resource* upload;
    std::uint64_t upload_size = 1024, fence_value = 0;
};
struct Resource {
    ID3D12Resource* resource;
    ID3D12Resource* upload = nullptr;
    D3D12_CPU_DESCRIPTOR_HANDLE cpu_handle{}, srv_cpu_handle{}, rtv_cpu_handle{}, dsv_cpu_handle{};
};
struct State {
    IUnknown *factory=nullptr, *adapter=nullptr, *rtv_heap=nullptr, *cbv_srv_uav_heap=nullptr,
             *sampler_heap=nullptr, *package_rtv_heap=nullptr, *package_dsv_heap=nullptr,
             *display_root_signature=nullptr, *display_pipeline=nullptr, *display_texture=nullptr,
             *timestamp_heap=nullptr, *timestamp_readback=nullptr, *indirect_signature=nullptr;
    ID3D12Device* device=nullptr;
    ID3D12CommandQueue* queue=nullptr;
    ID3D12Fence* fence=nullptr;
    HANDLE fence_event=nullptr;
    void *package_heap=nullptr, *swapchain=nullptr;
    struct { bool enabled() const noexcept { return false; } } stage_profile;
    std::vector<IUnknown*> backbuffers;
    std::vector<Frame> frames;
    std::vector<Resource> resources;
    struct Root { ID3D12RootSignature* root_signature; };
    struct Pipeline { ID3D12PipelineState* pipeline_state; };
    std::vector<Root> root_signatures;
    std::vector<Pipeline> pipelines;
};
struct Fixture {
    int player{}, lease{}, event{};
    Custody custody{&player, 17, 7, &lease};
    ID3D12Device device;
    ID3D12CommandQueue queue;
    ID3D12Fence fence;
    ID3D12Heap heap;
    IUnknown factory, adapter, descriptors;
    ID3D12RootSignature root;
    ID3D12PipelineState pso;
    ID3D12CommandAllocator alloc[3];
    ID3D12GraphicsCommandList list[3];
    ID3D12Resource upload[3], resource, transient;
    State state;
    NativeSession owner; // destroyed before the controlled objects above
    Fixture(bool bind_owner=true, bool create_stage=true) {
        fake_adds=fake_releases=0;
        fake_wait_calls=0;fake_wait_result=WAIT_OBJECT_0;fake_wait_completion=nullptr;
        state.factory=&factory; state.adapter=&adapter; state.device=&device;
        state.queue=&queue; state.fence=&fence; state.fence_event=&event;
        state.package_heap=&heap; state.cbv_srv_uav_heap=&descriptors;
        for(unsigned i=0;i<3;++i) state.frames.push_back({&alloc[i],&list[i],&upload[i]});
        state.resources.push_back({&resource,nullptr,{100},{200},{300},{400}});
        state.root_signatures.push_back({&root}); state.pipelines.push_back({&pso});
        binding=bind_owner?&custody:nullptr;
        const bool begun=owner.begin(&player,1,1,1);
        assert(begun==bind_owner);
        device.create_ok=create_stage;
        if (begun) assert(owner.bind(state)==create_stage);
    }
    void issue(unsigned i, std::uint64_t target, Site site=Site::init_upload) {
        assert(owner.recording(state,state.frames[i]));
        assert(owner.before_execute(state,state.frames[i],site,target,
                                    site==Site::output_copy?&transient:nullptr));
        assert(owner.signal(state,state.frames[i],target,true));
        state.frames[i].fence_value=target;
    }
    void complete(std::uint64_t target, std::uint64_t completed) {
        fence.completed=completed;
        assert(owner.wait_admitted(&fence,target,&event,5000));
        assert(owner.after_wait(&fence,target,true));
    }
};

// Test-only enum and diagnostic boundary; native interfaces below are inert.
// Actual generated release lambda + three exact authored guard blocks are
// inserted by the Python test, so losing a local cleanup call is observable.
enum class ExitCode { Success, GpuSubmissionFailed, DeviceRemoved, ExecutionFenceTimeout };
template<class... Args> ExitCode Fail(ExitCode code, Args...) { return code; }
namespace d4tap = nw::d4tap;
/* EXTRACTED_COPY_GUARD_ADAPTERS */
/* EXTRACTED_STOCK_WAIT_AND_WRAPPER */

int main(int argc, char** argv) {
    if(argc==2 && std::strncmp(argv[1],"wait_",5)==0) {
        Fixture x;x.issue(0,1);
        if(std::strcmp(argv[1],"wait_initial_rewind")==0) {
            x.complete(1,1);x.issue(1,2);fake_releases=0;
            x.fence.first_value=0;x.fence.completed=2;
        } else {
            if(std::strcmp(argv[1],"wait_between_reads_rewind")==0)x.issue(1,3);
            x.fence.first_value=std::strcmp(argv[1],"wait_removed")==0?sentinel:
                std::strcmp(argv[1],"wait_between_reads_rewind")==0?3:2;
            x.fence.completed=1;
        }
        x.fence.scripted_first=true;
        (void)Nw154CheckedWait(&x.owner,&x.fence,
             std::strcmp(argv[1],"wait_initial_rewind")==0?2:1,&x.event,5000);
        return 1;
    }
    if(argc==2 && (std::strncmp(argv[1],"copy_pending_",13)==0 ||
                  std::strncmp(argv[1],"copy_unfenced_",14)==0)) {
        Fixture x;
        const bool pending=std::strncmp(argv[1],"copy_pending_",13)==0;
        const int guard=std::atoi(argv[1]+(pending?13:14));
        if(pending)x.issue(0,1);
        else {
            assert(x.owner.recording(x.state,x.state.frames[0]));
            assert(x.owner.before_execute(x.state,x.state.frames[0],Site::render,1));
            assert(!x.owner.signal(x.state,x.state.frames[0],1,false));
        }
        unsigned removed=0;
        (void)copy_guard(guard,x,removed);
        return 1;
    }
    if(argc==2 && std::strncmp(argv[1],"unfenced_",9)==0) {
        Fixture x;
        const char* role=argv[1]+9;
        const Site site=std::strcmp(role,"init_dispatch")==0?Site::init_dispatch:
            std::strcmp(role,"init_history")==0?Site::init_history:
            std::strcmp(role,"init_upload")==0?Site::init_upload:
            std::strcmp(role,"output_copy")==0?Site::output_copy:Site::render;
        assert(x.owner.recording(x.state,x.state.frames[0]));
        assert(x.owner.before_execute(x.state,x.state.frames[0],site,1,
                                    site==Site::output_copy?&x.transient:nullptr));
        assert(!x.owner.signal(x.state,x.state.frames[0],1,false));
        const unsigned retained=fake_adds;
        assert(retained>10 && fake_releases==0);
        x.fence.completed=1;
        x.owner.failure_boundary("unfenced_before_unwind");
        return 1;
    }
    if(argc==2 && std::strcmp(argv[1],"older_pending")==0) {
        Fixture x;x.issue(0,1);
        assert(!x.owner.before_execute(x.state,x.state.frames[1],Site::render,2));
        assert(fake_releases==0);
        x.owner.failure_boundary("older_pending_survives_refusal");return 1;
    }
    if(argc==2 && std::strcmp(argv[1],"removed")==0) {
        Fixture x;x.issue(0,1);x.fence.completed=1;
        x.owner.real_removal();
        x.owner.failure_boundary("real_removal_has_no_teardown_proof");return 1;
    }
    if(argc==2 && std::strcmp(argv[1],"sentinel")==0) {
        Fixture x;x.issue(0,1);x.fence.completed=sentinel;
        assert(!x.owner.after_wait(&x.fence,1,true));x.fence.completed=1;
        x.owner.failure_boundary("sentinel_cannot_be_repaired_by_number");return 1;
    }
    unsigned count=0;
    auto test=[&](const char* name,auto function){function();++count;std::printf("PASS %s\n",name);};
    test("missing custody refuses before stage allocation",[]{Fixture x(false);assert(x.owner.failed()&&x.device.creations==0&&!x.owner.allow_work());});
    test("missing stage refuses before Execute",[]{Fixture x(true,false);assert(x.owner.failed()&&!x.owner.recording(x.state,x.state.frames[0]));});
    test("actual held closure and two slots retire independently",[]{
        Fixture x;x.issue(0,11);x.issue(1,13,Site::init_history);
        assert(x.resource.references==3&&x.heap.references==3&&x.descriptors.references==3&&x.root.references==3&&x.pso.references==3);
        assert(x.alloc[0].references==3&&x.upload[0].references==3&&x.device.stage.references==3);
        x.complete(11,12);assert(x.resource.references==2&&x.owner.recording(x.state,x.state.frames[0]));
        x.complete(13,13);assert(x.resource.references==1);
        x.owner.release();assert(x.device.stage.references==0&&fake_releases==fake_adds+1);
        const unsigned done=fake_releases;x.owner.release();assert(fake_releases==done);
    });
    test("output transient actually retained until completion",[]{Fixture x;x.issue(0,1,Site::output_copy);assert(x.transient.references==2);x.complete(1,1);assert(x.transient.references==1);});
    test("empty destination veto precedes copy recording",[]{Fixture x;assert(x.owner.recording(x.state,x.state.frames[0]));ID3D12Resource foreign;LastDispatch last{8,2,&x.pso};assert(!after_uav_barrier(x.owner,x.state,&x.list[0],&foreign,7,9,1999,2199,last));assert(x.list[0].copies==0&&x.list[0].barriers==0);});
    test("owned destination records original selected slice",[]{Fixture x;assert(x.owner.recording(x.state,x.state.frames[0]));LastDispatch last{8,2,&x.pso};assert(after_uav_barrier(x.owner,x.state,&x.list[0],&x.resource,7,9,1999,2199,last));assert(x.list[0].copies==1&&x.list[0].barriers==2);});
    test("live descriptor write refused, cleanup remains failure",[]{Fixture x;x.issue(0,1);assert(!x.owner.descriptor_write({100}));x.fence.completed=1;assert(x.owner.cleanup_after_failure());assert(x.owner.failed()&&!x.owner.allow_work());});
    test("disjoint new descriptor allowed with older pending slot",[]{Fixture x;x.issue(0,1);assert(x.owner.descriptor_write({999}));x.complete(1,1);});
    test("live upload CPU write refused",[]{Fixture x;x.issue(0,1);assert(!x.owner.writable(x.state,x.state.frames[0]));x.fence.completed=1;assert(x.owner.cleanup_after_failure());});
    test("live allocator rerecord refused",[]{Fixture x;x.issue(0,1);assert(!x.owner.recording(x.state,x.state.frames[0]));x.fence.completed=1;assert(x.owner.cleanup_after_failure());});
    test("event wake below target is not retirement",[]{Fixture x;x.issue(0,1);assert(!x.owner.after_wait(&x.fence,1,true));assert(x.resource.references==2);x.fence.completed=1;assert(x.owner.cleanup_after_failure()&&x.resource.references==1&&x.owner.failed());});
    test("timeout then actual late read cleanup only",[]{Fixture x;x.issue(0,1);assert(!x.owner.after_wait(&x.fence,1,false));x.fence.completed=1;assert(x.owner.cleanup_after_failure());assert(!x.owner.wait_admitted(&x.fence,1,&x.event,5000));});
    test("failed wait with completed target does not accept",[]{Fixture x;x.issue(0,1);x.fence.completed=1;assert(!x.owner.after_wait(&x.fence,1,false));assert(x.owner.cleanup_after_failure()&&x.owner.failed());});
    test("strict timeout and event identity",[]{Fixture x;x.issue(0,1);assert(!x.owner.wait_admitted(&x.fence,1,&x.event,5001));x.fence.completed=1;assert(x.owner.cleanup_after_failure());});
    test("foreign same-valued fence rejected",[]{Fixture x;x.issue(0,1);ID3D12Fence foreign;foreign.completed=1;assert(!x.owner.after_wait(&foreign,1,true));x.fence.completed=1;assert(x.owner.cleanup_after_failure());});
    test("duplicate reserved target denied before a second Execute",[]{Fixture x;x.issue(0,3);assert(x.owner.recording(x.state,x.state.frames[1]));assert(!x.owner.before_execute(x.state,x.state.frames[1],Site::init_history,3));x.fence.completed=3;assert(x.owner.cleanup_after_failure());});
    test("frame pointer generation mismatch refuses",[]{Fixture x;Frame impostor=x.state.frames[0];assert(!x.owner.recording(x.state,impostor));});
    test("ordinary repeated wait for retired stock target remains valid",[]{Fixture x;x.issue(0,1);x.complete(1,1);x.complete(1,1);assert(!x.owner.failed());});
    test("extracted stock fast wait preserves its two actual reads",[]{
        Fixture x;x.issue(0,1);x.fence.completed=1;const unsigned reads=x.fence.reads;
        assert(Nw154CheckedWait(&x.owner,&x.fence,1,&x.event,5000)==ExitCode::Success);
        assert(x.fence.reads==reads+2&&fake_wait_calls==0&&x.fence.event_calls==0);
        assert(!x.owner.failed()&&x.resource.references==1);
    });
    test("extracted stock event wait keeps normal below-target admission",[]{
        Fixture x;x.issue(0,1);const unsigned reads=x.fence.reads;
        fake_wait_completion=&x.fence;fake_wait_complete_value=1;
        assert(Nw154CheckedWait(&x.owner,&x.fence,1,&x.event,5000)==ExitCode::Success);
        assert(x.fence.reads==reads+2&&fake_wait_calls==1&&x.fence.event_calls==1);
        assert(!x.owner.failed()&&x.resource.references==1);
    });
    test("extracted stock timeout preserves typed error and late cleanup only",[]{
        Fixture x;x.issue(0,1);const unsigned reads=x.fence.reads;
        fake_wait_result=WAIT_TIMEOUT;fake_wait_completion=&x.fence;fake_wait_complete_value=1;
        assert(Nw154CheckedWait(&x.owner,&x.fence,1,&x.event,5000)==ExitCode::ExecutionFenceTimeout);
        assert(x.fence.reads==reads+3&&fake_wait_calls==1&&x.fence.event_calls==1);
        assert(x.owner.failed()&&!x.owner.allow_work()&&x.resource.references==1);
    });
    test("extracted copy refusal releases local readback and accounting exactly once",[]{
        for(int guard=0;guard<3;++guard) {
            Fixture x;unsigned removed=0;
            assert(copy_guard(guard,x,removed)==ExitCode::GpuSubmissionFailed);
            assert(x.owner.failed()&&x.transient.references==0&&removed==1);
            assert(fake_releases==1);x.owner.release();
            assert(fake_releases==2);x.owner.release();assert(fake_releases==2);
        }
    });
    test("actual native closure capacity refuses before arming",[]{
        Fixture x;ID3D12Resource extra[40];
        for(auto& object:extra)x.state.resources.push_back({&object});
        assert(x.owner.recording(x.state,x.state.frames[0]));
        assert(!x.owner.before_execute(x.state,x.state.frames[0],Site::render,1));
        assert(x.owner.failed()&&fake_adds==fake_releases&&x.resource.references==1);
        x.owner.teardown_entry();
    });
    test("completed slot cannot be mapped as acceptance after failure",[]{
        Fixture x;x.issue(0,1);x.fence.completed=1;
        x.owner.failure_boundary("simulated_not_real_removal");
        assert(x.owner.failed()&&!x.owner.allow_work()&&!x.owner.writable(x.state,x.state.frames[0]));
        assert(x.resource.references==1);x.owner.release();
    });
    test("three fixed ticks: four stage slices and three output ownership cycles",[]{
        Fixture x;std::uint64_t target=0;
        for(const auto tick:{400u,1999u,2000u}) {
            auto& frame=x.state.frames[0];assert(x.owner.recording(x.state,frame));
            LastDispatch stock{8,2,&x.pso},prepare{29,5,&x.pso},refit{31,6,&x.pso};
            if(tick==1999)assert(after_uav_barrier(x.owner,x.state,&x.list[0],&x.resource,7,9,tick,2199,stock));
            if(tick==2000) {
                assert(after_uav_barrier(x.owner,x.state,&x.list[0],&x.resource,7,30,tick,200,prepare));
                assert(after_uav_barrier(x.owner,x.state,&x.list[0],&x.resource,7,32,tick,200,refit));
            }
            ++target;assert(x.owner.before_execute(x.state,frame,Site::render,target));
            assert(x.owner.signal(x.state,frame,target,true));x.complete(target,target);
            ++target;x.issue(0,target,Site::output_copy);assert(x.transient.references==2);x.complete(target,target);
        }
        assert(target==6&&x.list[0].copies==4&&x.list[0].barriers==6&&!x.owner.failed());
        x.owner.teardown_entry();x.owner.release();
    });
    std::printf("%u native-adapter API-double cases passed\n",count);
}
'''


class NativeLifetimeDoubleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Compile the exact authored header; no generated Player TU or SDK.
        compiler = shutil.which("g++")
        if compiler is None:
            raise RuntimeError("portable N3-L1 C++ policy controls require g++")
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        folder = Path(cls.folder.name)
        (folder/"d3d12.h").write_text(API_DOUBLE_HEADER)
        ordinary = folder/"ordinary"
        m.stock.generate(ROOT,ordinary)
        cpp = m.derived({name:(ordinary/name).read_bytes() for name in m.PINS})["package_player.cpp"].decode()
        copy = cpp.split("ExitCode PackagePlayer::ReadbackOutputBuffer(",1)[1]
        copy = copy.split("ExitCode PackagePlayer::readbackDisplayOutput(",1)[0]
        release = copy[copy.index("    auto release_now = [&]() {"):copy.index("    auto defer_release = [&]() {")]
        guards = {name:body for name,left,right,body in m.CPP}
        adapters=[]
        for i,name in enumerate(("output_reset_a","copy_execute","copy_signal_success")):
            adapters.append("ExitCode copy_guard_"+str(i)+"(Fixture& x, unsigned& removed) {\n"
                " auto* nw154_owner_=&x.owner; auto* state=&x.state; Frame frame=x.state.frames[0];\n"
                " [[maybe_unused]] const std::uint64_t next_fence_value_=2, fence_value=2;\n"
                " auto* readback=&x.transient; struct { std::uint64_t SizeInBytes=1024; } readback_allocation;\n"
                " auto RemoveEngineResourceAllocation=[&](std::uint64_t bytes){assert(bytes==1024);++removed;};\n"+
                release+guards[name]+" return ExitCode::Success;\n}")
        adapters.append("ExitCode copy_guard(int which, Fixture& x, unsigned& removed) {\n"
                        " if(which==0)return copy_guard_0(x,removed);\n"
                        " if(which==1)return copy_guard_1(x,removed);\n"
                        " return copy_guard_2(x,removed);\n}")
        native = NATIVE_ADAPTER_CPP.replace("/* EXTRACTED_COPY_GUARD_ADAPTERS */", "\n".join(adapters))
        wait=cpp[cpp.index("ExitCode WaitForFenceValue("):cpp.index(m.BEGIN+"checked_wait")]
        wrapper=guards["checked_wait"].split("#define WaitForFenceValue")[0]
        native=native.replace("/* EXTRACTED_STOCK_WAIT_AND_WRAPPER */",wait+wrapper)
        cls.programs = {}
        for name, body in (("ledger", LEDGER_POLICY_CPP), ("adapter", native)):
            source, output = folder/(name+".cpp"), folder/name
            source.write_text(body)
            command = [compiler,"-std=c++20","-Wall","-Wextra","-Wpedantic","-Werror",
                       "-fno-exceptions","-fno-rtti","-D_WIN32","-D_WIN64","-DNW08_AUTHORING_RUNTIME=1",
                       "-DNW06_COMPILE_COMBINED_BINDINGS=1","-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT=1",
                       "-I"+str(folder),"-I"+str(DIR),str(source),"-o",str(output)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise AssertionError(result.stdout+result.stderr)
            cls.programs[name] = output

    def test_retained_ledger_policy_matrix(self):
        result = subprocess.run([self.programs["ledger"]], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(len(re.findall(r"^PASS ",result.stdout,re.M)),38)
        self.assertIn("38 policy cases passed",result.stdout)

    def test_actual_header_native_adapter_on_inert_interfaces(self):
        result = subprocess.run([self.programs["adapter"]], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(len(re.findall(r"^PASS ",result.stdout,re.M)),25)
        self.assertIn("25 native-adapter API-double cases passed",result.stdout)

    def test_unresolved_paths_reach_boundary_before_any_release(self):
        cases = {"unfenced_"+site:"unfenced_before_unwind" for site in m.ACTIVE_SITES}
        cases.update(older_pending="older_pending_survives_refusal",
                     removed="real_removal_has_no_teardown_proof",
                     sentinel="sentinel_cannot_be_repaired_by_number")
        cases.update({f"copy_{phase}_{i}":"copy_local_owner_release"
                      for phase in ("pending","unfenced") for i in range(3)})
        cases.update({"wait_"+arm:"wait_did_not_qualify_retirement"
                      for arm in ("removed","overissued","initial_rewind","between_reads_rewind")})
        for arm,reason in cases.items():
            with self.subTest(arm=arm):
                result = subprocess.run([self.programs["adapter"],arm], capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,73,result.stdout+result.stderr)
                self.assertEqual(result.stdout,"CONTAIN "+reason+" releases=0\n")
                self.assertEqual(result.stderr,"")
