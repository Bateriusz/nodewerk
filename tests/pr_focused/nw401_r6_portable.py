"""Manual CPU controls only. Structural containers cannot qualify native R6."""
from hashlib import blake2s
from pathlib import Path
import sys
import os
import struct
import zipfile
from contextlib import chdir
from unittest.mock import patch
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name) for name in ("tools", "tools/ci/pr_focused", "tests")]

import nw401_r6 as r6
from nw401_r6_overlay import generate_private
from test_nw03_package_contract import make_dxil_container


def dummy(hlsl, target):
    raw = make_dxil_container(shader_type={"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[target])
    return raw[:4] + blake2s(hlsl.encode(), digest_size=16).digest() + raw[20:]


def structural(role):
    return dummy(role.generated.hlsl, role.generated.target)


class StructuralReplay:
    count = 0

    def verify(self, *, hlsl, actual_dxil, entry_point, target, **kwargs):
        self.count += 1
        if actual_dxil != dummy(hlsl, target):
            raise ValueError(f"raster shader replay: sealed {entry_point} differs from independently compiled program")
        return dict.fromkeys(("windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256"),
                             r6.w.digest(actual_dxil))


class Portable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arms, peers = r6.sources()
        cls.packets = r6.assemble(arms, peers, structural, structural, release=True)

    def test_exact_writer_and_negative_sets(self):
        replay = StructuralReplay()
        result = r6.replay_linux(self.packets, replay)
        self.assertEqual(replay.count, 12)  # 8 immutable writers, 2 legal peers, 2 actual mismatches
        for arm, slots in result["writers"]:
            self.assertEqual([slot for slot, _ in slots], [601,604,1108,1109,1112,1116,1117,1120])
        self.assertEqual([row[:4] for row in result["negatives"]],
                         [[9,604,"actual-program-mismatch",0],[11,604,"actual-program-mismatch",0]])
        self.assertNotEqual(result["negatives"][0][-1], result["negatives"][1][-1])

    def test_missing_truncated_or_crossed(self):
        for name in r6.ROSTER:
            missing = self.packets.copy()
            del missing[name]
            with self.assertRaises(ValueError):
                r6.replay_linux(missing, StructuralReplay())
            with self.assertRaises(ValueError):
                r6.replay_linux({**self.packets, name:self.packets[name][:-1]}, StructuralReplay())
        crossed = dict(self.packets)
        crossed["wrong9.nwp"], crossed["wrong11.nwp"] = crossed["wrong11.nwp"], crossed["wrong9.nwp"]
        with self.assertRaisesRegex(ValueError, "outside 604"):
            r6.replay_linux(crossed, StructuralReplay())

    def test_no_substitute_for_actual_mismatch(self):
        class Broken(StructuralReplay):
            def verify(self, **kwargs):
                try:
                    return super().verify(**kwargs)
                except ValueError:
                    raise ValueError("tool timeout") from None
        with self.assertRaisesRegex(ValueError, "did not reach actual-program mismatch"):
            r6.replay_linux(self.packets, Broken())

    def test_overlay_attaches_immediately_before_device(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "generated"
            generate_private(ROOT, output)
            cpp = (output / "package_player.cpp").read_text(encoding="utf-8")
            self.assertEqual(cpp.count("!config_.typed_init_gate(config_.typed_init_gate_context, "
                                       "config_.typed_init_packet_sha256.c_str())))\n"
                                       "        return ExitCode::InvalidArguments;\n"
                                       "    ExitCode code = OpenDeviceAndWindow();"), 1)


    def test_isolated_observer_project_is_self_contained(self):
        import r6_windows
        with tempfile.TemporaryDirectory() as work:
            project = Path(work) / "host"
            r6_windows.private_project(project)
            cmake = (project / "CMakeLists.txt").read_text()
            self.assertIn('set_property(TARGET nw08_player_bootstrap nw08_package_player '
                          'nodewerk-studio-preview PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreadedDebug")', cmake)
            self.assertNotIn("nw_studio_preview_host.cpp", cmake)

    def test_zip_handoff_retains_only_positive_inputs_for_capture(self):
        import r6_receive
        import r6_linux as linux
        def put(kind, files):
            path = Path(kind + ".zip")
            with zipfile.ZipFile(path, "w") as archive:
                for name, value in files.items():
                    archive.writestr(name, value)
            return linux.encode({"digest":linux.digest(path.read_bytes())}).decode()
        with tempfile.TemporaryDirectory() as work, chdir(work):
            original = {**self.packets, "observer.bin":b"fictional observer"}
            permit = {"permit.json":b"permit", "r6-replay.json":b"replay"}
            with patch.dict(os.environ, ORIGINAL=put("original",original), PERMIT=put("permit",permit)):
                r6_receive.receive("capture")
            extracted = {p.name:p.read_bytes() for p in Path("build/r6-original").iterdir()}
            self.assertEqual(extracted, {k:original[k] for k in linux.ALLOWED})
            self.assertFalse(Path("original.zip").exists())
            self.assertEqual(Path("build/permit.json").read_bytes(), b"permit")
        for changed in ("hash","roster"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as work, chdir(work):
                value = put("original", {**original, **({"extra":b"x"} if changed == "roster" else {})})
                with patch.dict(os.environ, ORIGINAL=value if changed == "roster" else '{"digest":"wrong"}'):
                    with self.assertRaisesRegex(ValueError, "foreign roster|archive changed"):
                        r6_receive.receive("permit")

    def test_capture_join_is_structural_only(self):
        import r6_linux as linux
        empty = dict(resources=1, upload=0, descriptor_bytes=64, swapchain=0)
        binding = {"fixture":"offline mock, not qualification"}
        record = r6.replay_linux(self.packets, StructuralReplay())
        record.update(binding=binding, source=r6.SOURCE_SHA, metrics=dict(matched_slots=10,
                      distinct_compiles=10, direct_tool_launches=57), sha256={
                      k:linux.digest(v) for k,v in {**self.packets,"observer.bin":b"offline mock"}.items()})
        with tempfile.TemporaryDirectory() as work, patch.object(linux, "BUILD", Path(work)):
            linux.write(linux.REPLAY,linux.encode(record))
            permit = linux.validate_replay(linux.parse(linux.encode(record)),binding)
            linux.write(linux.PERMIT,linux.encode(permit))
            folder = linux.BUILD / linux.CAPTURE
            folder.mkdir()
            rows, hashes = [], {}
            for arm in r6.ARMS:
                ready = dict(package_sha256=permit["sha256"][f"arm{arm}.nwp"],event="ready",
                             adapter_identity_queried=True,adapter_is_software=True,adapter_vendor_id=0x1414,
                             adapter_device_id=0x8c,adapter_subsystem_id=0,adapter_luid_low=1,
                             adapter_luid_high=0,windows_build_number=1,driver_version="fictional")
                ev = dict(event="typed-retained-init",vertices=1920,indices=240,frames_rendered=0,
                          frames_presented=0,fence_retired=True)
                for part,raw in (("vertices",bytes(24*32)+b"".join(struct.pack("<8f",*row) for row
                                     in r6.w.box_rows(arm))),("indices",struct.pack("<60I",*range(60)))):
                    ev[part+"_copy"] = dict(**empty,readback=len(raw),projected=sum(empty.values())+len(raw))
                    name = f"arm{arm}-{part}.bin"
                    (folder/name).write_bytes(raw)
                    hashes[name] = linux.digest(raw)
                rows.append(dict(ready=ready,event=ev,elapsed_ms=1,flags=arm,retired=True))
            observations = dict(binding=binding,arms=rows,sha256=hashes)
            (folder/"observations.json").write_bytes(linux.encode(observations))
            self.assertIs(linux.join(binding)["physical"],False)
            wrong = (folder/"arm9-vertices.bin").read_bytes()
            (folder/"arm11-vertices.bin").write_bytes(wrong)
            with self.assertRaisesRegex(ValueError,"changed capture"):
                linux.join(binding)
            hashes["arm11-vertices.bin"] = linux.digest(wrong)
            (folder/"observations.json").write_bytes(linux.encode(observations))
            with self.assertRaisesRegex(ValueError,"wrong independent box oracle"):
                linux.join(binding)


    def test_isolated_staging_only_exposes_selected_regular_inputs(self):
        import r6_linux as linux
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            checkout, bundle = root / "checkout", root / "bundle"
            (checkout / "tools").mkdir(parents=True)
            bundle.mkdir()
            (checkout / "outside").write_bytes(b"not an admitted input")
            (checkout / "tools" / "__pycache__").mkdir()
            (checkout / "tools" / "__pycache__" / "tool.pyc").write_bytes(b"not an authorized source")
            source = checkout / "tools" / "tool.py"
            source.write_bytes(b"stock source")
            with patch.object(linux, "ROOT", checkout):
                linux.stage_inputs(["tools"], bundle)
                self.assertEqual(list(bundle.iterdir()), [bundle / "tools"])
                copied = bundle / "tools" / "tool.py"
                self.assertEqual(list((bundle / "tools").iterdir()), [copied])
                self.assertEqual(copied.read_bytes(), source.read_bytes())
                self.assertEqual(copied.stat().st_mode & 0o777, 0o444)
                (checkout / "tools" / "foreign").symlink_to(checkout / "outside")
                (root/"next").mkdir()
                with self.assertRaisesRegex(ValueError, "non-regular"):
                    linux.stage_inputs(["tools"], root/"next")

    def test_isolated_startup_failure_uses_safe_scoped_diagnostic(self):
        import r6_linux as linux
        from subprocess import CompletedProcess
        fake = b"Failed to set up mount namespacing: No such file or directory"
        checked = []
        def run(cmd, **kwargs):
            checked.append(cmd)
            if "systemd-run" in cmd[2]:
                mounts = [arg for arg in cmd if "BindReadOnlyPaths=" in arg]
                self.assertEqual(len(mounts), 1)
                self.assertRegex(mounts[0], r"^--property=BindReadOnlyPaths=/run/nw401-r6-[^/]+:/opt/r6$")
                self.assertIn("--property=WorkingDirectory=/opt/r6", cmd)
                self.assertIn("--property=ProtectHome=tmpfs", cmd)
                self.assertIn("--property=PrivateTmp=yes", cmd)
                self.assertEqual([arg for arg in cmd if arg.startswith("--property=RestrictAddressFamilies=")],
                                 ["--property=RestrictAddressFamilies="])
                self.assertIn("--property=ExitType=cgroup", cmd)
                self.assertNotEqual(kwargs["stderr"],linux.subprocess.DEVNULL)
                kwargs["stderr"].write(b"arbitrary unapproved failure output ignored")
                return CompletedProcess(cmd, 1)
            if "journalctl" in cmd[2]:
                self.assertEqual(cmd[cmd.index("--unit")+1],
                                 next(arg.removeprefix("--unit=") for arg in checked[2] if arg.startswith("--unit=")))
                kwargs["stdout"].write(fake)
            return CompletedProcess(cmd, 0)
        with patch.object(linux, "stage_inputs") as stage, patch.object(linux, "owned_stage", return_value=True), \
                patch.object(linux, "cgroup_empty", return_value=True), patch.object(linux.subprocess, "run", run):
            with self.assertRaisesRegex(ValueError, r"replay: mount-namespace failed \(status 1\)"):
                linux.isolated("replay", {"fictional":True})
        self.assertEqual([cmd[2] for cmd in checked], ["/usr/bin/mkdir", "/usr/bin/cp",
                         "/usr/bin/systemd-run", "/usr/bin/journalctl", "/usr/bin/systemctl", "/usr/bin/rm"])
        self.assertEqual(stage.call_args.args[0],
                         ["tools", "tests/pr_focused", "build/r6-original", "build/r6-dxc.tar.gz"])
        self.assertEqual(linux.failure_stage(linux.ENTERED+b"\nopaque tool failure", fake), "receiver")


    def test_isolated_client_failure_cleans_only_after_unit_and_cgroup_retirement(self):
        import r6_linux as linux
        from subprocess import CompletedProcess, TimeoutExpired
        for client, stop in (("timeout", "ok"), ("timeout", "unconfirmed"),
                             ("nonzero", "ok"), ("nonzero", "live-cgroup"),
                             ("nonzero", "never-started")):
            commands = []
            def run(cmd, **kwargs):
                command = cmd[2].rsplit("/", 1)[-1]
                commands.append((command, cmd[3]))
                if command == "systemd-run":
                    if client == "timeout":
                        raise TimeoutExpired(cmd, kwargs["timeout"])
                    kwargs["stderr"].write(linux.ENTERED+b"\nopaque failure")
                    return CompletedProcess(cmd, 1)
                if command == "systemctl":
                    if cmd[3] == "stop" and stop in ("unconfirmed", "never-started"):
                        raise TimeoutExpired(cmd, kwargs["timeout"])
                    if cmd[3] == "show":
                        stdout = b"LoadState=not-found\nActiveState=inactive\n" if stop == "never-started" else b""
                        return CompletedProcess(cmd, 1, stdout=stdout)
                return CompletedProcess(cmd, 0)
            clean = stop in ("ok", "never-started")
            with self.subTest(client=client, stop=stop), patch.object(linux, "stage_inputs"), \
                    patch.object(linux, "owned_stage", return_value=True), \
                    patch.object(linux, "cgroup_empty", return_value=stop != "live-cgroup"), \
                    patch.object(linux.subprocess, "run", run):
                pattern = ("unit retired" if client == "timeout" else "receiver failed") if clean else "staging retained"
                with self.assertRaisesRegex(TimeoutError if client == "timeout" else ValueError, pattern):
                    linux.isolated("join", {"fictional":True})
            self.assertEqual([x[0] for x in commands[:4]], ["mkdir", "cp", "systemd-run", "systemctl"])
            self.assertEqual(commands[3][1], "stop")
            self.assertEqual("rm" in [x[0] for x in commands], clean)


    def test_isolated_preflight_requires_exact_socket_denials(self):
        import errno
        import socket
        import r6_linux as linux
        calls = []
        def denied(family, kind):
            calls.append((family,kind))
            raise OSError(errno.EAFNOSUPPORT, "denied by seccomp")
        with patch.object(socket, "socket", denied):
            linux.deny_socket_preflight()
        self.assertEqual(calls, [(family,socket.SOCK_STREAM)
                                for family in (socket.AF_UNIX,socket.AF_INET,socket.AF_INET6)])
        with patch.object(socket, "socket", side_effect=OSError(errno.EPERM, "different refusal")):
            with self.assertRaisesRegex(ValueError, "unexpected socket denial"):
                linux.deny_socket_preflight()
        from contextlib import nullcontext
        with patch.object(socket, "socket", return_value=nullcontext()):
            with self.assertRaisesRegex(ValueError, "allowlist not enforced"):
                linux.deny_socket_preflight()


if __name__ == "__main__":
    unittest.main(verbosity=2)
