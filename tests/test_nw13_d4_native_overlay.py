"""D4 N1.1 source/compile-command controls. No executable, D3D run or capture."""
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
        for part, role in ((render,"render"),(readback,"output_copy")):
            positions = [part.index(f"d4tap::Role::{role}, d4tap::Edge::{edge}") for edge in
                         ("before_execute","after_execute","signal_failed","signaled","wait_failed","waited")]
            self.assertEqual(positions, sorted(positions))
            self.assertLess(positions[0], part.index("ExecuteCommandLists",positions[0]))
            self.assertLess(part.index("ExecuteCommandLists",positions[0]), positions[1])
            self.assertIn("fence_value, state->fence->GetCompletedValue()", part[positions[-1]:positions[-1]+220])
        self.assertNotIn("d4tap::", display)
        self.assertNotIn("d4tap::queue_edge", cpp.split("ExitCode PackagePlayer::ExecuteFrameInstructions(",1)[0])

    def test_fixed_three_boundaries_four_slices_no_sink_or_launch(self):
        h = self.first["stage_tap.h"].decode()
        self.assertEqual(re.findall(r"CopyBufferRegion\(dest, (\d+), source, (\d+), (\d+)\)", h),
                         [("16","52","8"),("0","416","8"),("24","52","8"),("8","416","8")])
        self.assertEqual(re.findall(r"tick == (\d+) && local == (\d+) && last.instruction == (\d+) && last.shader == (\d+)", h),
                         [("1999","2199","8","2"),("2000","200","29","5"),("2000","200","31","6")])
        self.assertEqual(h.count("list->ResourceBarrier(1, &b)"),2)
        self.assertNotIn("->Map(",h)
        self.assertNotRegex(h,r"\b(?:main|WinMain|DllMain)\s*\(")
        self.assertRegex(h,r"stage_destination\([^;{]+\)\s*noexcept;")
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
                 mock.patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],0)) as delegate:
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
                self.assertEqual(delegate.call_count,1)
                self.assertEqual(m.main(),0)
                self.assertEqual(delegate.call_count,2)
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
                              "def note(*a,**kw):\n Path('unit.obj').write_bytes(b'test marker')\n"
                              " return subprocess.CompletedProcess([],0)\n"
                              "with patch.object(subprocess,'run',side_effect=note): raise SystemExit(m.main())\n")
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
                 mock.patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],0)) as delegate:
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
                    self.assertEqual(delegate.call_count,1)
                    self.assertEqual(fixed,{n:(dx/n).read_bytes() for n in pins})
                    child.rmdir() if name=="subtree" else child.unlink()
                (dx/"display_fixture_dxil.h").unlink()
                with self.assertRaisesRegex(ValueError,"missing or changed"):
                    m.main()
                self.assertEqual(delegate.call_count,1)
                (dx/"display_fixture_dxil.h").write_bytes(fixed["display_fixture_dxil.h"])
                self.assertEqual(m.main(),0)
                self.assertEqual(delegate.call_count,2)
