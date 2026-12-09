"""Synthetic NW11 E1 inputs, not Windows execution or physical qualification."""
import copy
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import sys
from subprocess import list2cmdline
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw11_hosted_contract import Origin, UpstreamArm
from nw11_stock_child_receipt import Plan, Scope, ScoutCapture, SpawnObservation, verify
from nw11_warp_scout_receipt import ABSENT, CAPABLE, ExpectedScout, FORMAT


def digest(b):
    return sha256(b).hexdigest()


def encode(obj):
    return json.dumps(obj).encode()


class E1Tests(unittest.TestCase):
    def setUp(self):
        o = Origin("a"*40, "b"*40, "c"*64, 101, 1, "windows-native-proofs", 50, "d"*64)
        so = ExpectedScout("Bateriusz/nodewerk", o.source, o.tree, o.plan_sha256,
                           51, o.run, o.attempt, "3"*64)
        sc = Scope(51, 101, 1, "4"*64, "5"*64)
        mesh = UpstreamArm("mesh", "1"*64, "2"*64,
                           (("nw11_torus_amplification_as_dxil.dxil", "6"*64),
                            ("nw11_torus_meshlet_ms_dxil.dxil", "7"*64)))
        self.plan = p = Plan(o, mesh, so, sc, r"C:\sealed inputs\role.exe", r"C:\scope",
                             r"C:\scope\fresh.json", "00000000:00000abc", "e"*32)
        warp = dict(luid=p.luid, software=True, vendor_id=1, device_id=2)
        self.e0 = dict(format=FORMAT, origin=asdict(so), warp=warp, adapters=[dict(warp)],
                       device=dict(fl12_create_hr=0, luid=p.luid),
                       queries=dict(shader_model=dict(hr=0, value=0x65), mesh_tier=dict(hr=0, value=10),
                                    ray_tier=dict(hr=0, value=10)), outcomes=dict(mesh=CAPABLE, ray=ABSENT))
        self.raw = dict(format="nw11-raw-run.v1", version=1, task="NW-11", status="eligible",
                        launch_id=p.nonce, executable_sha256=mesh.pe_sha256, package_sha256=mesh.nwp_sha256,
                        process_id=8, process_creation_filetime=11,
                        adapter=dict(adapter_name="software", adapter_luid=p.luid, vendor_id=1, device_id=2),
                        timing=dict(warmup_start_qpc_ms=1001, measurement_start_qpc_ms=1002,
                                    measurement_end_qpc_ms=2045),
                        measurement=dict(gpu_time_samples=[3.5, 1.0], cpu_submit_samples=[0.1, 0.2]))
        self.stdout = b""
        self.stderr = b"NODEWERK_SELECTED_ADAPTER_LUID=00000000:00000ABC\r\n"
        self.scout = ScoutCapture(sc, digest(encode(self.e0)))
        self.child = SpawnObservation(
            scope=sc, image=p.image, image_sha256=p.arm.pe_sha256, argv=p.argv(),
            command_line=list2cmdline(p.argv()), cwd=p.cwd, exclusive_report=p.report,
            direct=True, nonce=p.nonce, pid=8, created_filetime=11, started_qpc_ms=1000,
            finished_qpc_ms=2200, deadline_ms=60000, exit_code=0, timed_out=False, cleanup_ok=True,
            stdout_sha256=digest(self.stdout), stderr_sha256=digest(self.stderr),
            report_sha256=digest(encode(self.raw)))

    def check(self, *, child=None, scout=None, plan=None, **changes):
        captures = dict(scout_bytes=encode(self.e0), stdout=self.stdout,
                        stderr=self.stderr, report=encode(self.raw))
        captures.update(changes)
        return verify(plan or self.plan, scout or self.scout, child or self.child, **captures)

    def test_scoped_positive_and_other_role(self):
        self.assertEqual(self.check(), "PORTABLE_E1_CONSISTENT")
        ray = UpstreamArm("ray", "8"*64, "9"*64, (("nw11_scene_rayquery_ps_dxil.dxil", "c"*64),
                                                  ("nw11_deform_cs_dxil.dxil", "d"*64)))
        p = replace(self.plan, arm=ray)
        self.raw.update(executable_sha256=ray.pe_sha256, package_sha256=ray.nwp_sha256)
        child = replace(self.child, image_sha256=ray.pe_sha256, report_sha256=digest(encode(self.raw)))
        with self.assertRaisesRegex(ValueError, "qualify"):
            self.check(plan=p, child=child)
        self.e0["queries"]["ray_tier"]["value"] = 12
        self.e0["outcomes"]["ray"] = CAPABLE
        self.assertEqual(self.check(plan=p, child=child, scout=replace(self.scout, digest=digest(encode(self.e0)))),
                         "PORTABLE_E1_CONSISTENT")

    def test_effective_launch_with_otherwise_valid_report(self):
        args = self.plan.argv()
        for bad in (tuple(x for x in args if x != "--headless"), args + ("--headless",),
                    args + ("--self-check",), args + ("--capture-dir", "captures"),
                    tuple("2" if i == args.index("--run-seconds") + 1 else x for i, x in enumerate(args)),
                    tuple("1" if x == "0" else x for x in args),
                    tuple(r"C:\other\fresh.json" if x == self.plan.report else x for x in args)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(child=replace(self.child, argv=bad, command_line=list2cmdline(bad)))
        for k, v in (("command_line", "wrapper"), ("image", r"C:\other\role.exe"), ("direct", False),
                     ("exclusive_report", r"C:\other\fresh.json"), ("cwd", r"C:\other"),
                     ("nonce", "a"*32), ("image_sha256", "9"*64)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.check(child=replace(self.child, **{k: v}))

    def test_identical_luid_foreign_live_scope_or_scout_origin(self):
        for k, v in (("boot", "1"*64), ("epoch", "2"*64), ("job", 999), ("run", 102), ("attempt", 2)):
            foreign = replace(self.plan.scope, **{k: v})
            for record in ("scout", "child"):
                with self.subTest(k=k, record=record), self.assertRaises(ValueError):
                    self.check(**{record: replace(getattr(self, record), scope=foreign)})
        with self.assertRaises(ValueError):
            self.check(plan=replace(self.plan, producer=replace(self.plan.producer, tree="f"*40)))

    def test_process_completion_and_deadline(self):
        for k, v in (("exit_code", 4), ("exit_code", False), ("timed_out", True),
                     ("cleanup_ok", False), ("pid", 9), ("created_filetime", 12),
                     ("deadline_ms", 61000), ("finished_qpc_ms", 61001),
                     ("started_qpc_ms", 1010), ("finished_qpc_ms", 2030)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.check(child=replace(self.child, **{k: v}))

    def with_measurement(self, finish, gpu, cpu, parent_finish=2200):
        report = copy.deepcopy(self.raw)
        report["timing"]["measurement_end_qpc_ms"] = finish
        report["measurement"].update(gpu_time_samples=gpu, cpu_submit_samples=cpu)
        raw = encode(report)
        return self.check(report=raw, child=replace(self.child, report_sha256=digest(raw),
                                                    finished_qpc_ms=parent_finish))

    def test_prescribed_second_inside_parent_lifetime(self):
        for finish, end in ((1002.25, 2200), (1003, 2200), (1003, 1004), (2001.99, 2200)):
            with self.subTest(finish=finish, end=end), self.assertRaisesRegex(ValueError, "short"):
                self.with_measurement(finish, [0.1], [0.03], end)
        self.assertEqual(self.with_measurement(2002, [10], [3]), "PORTABLE_E1_CONSISTENT")
        # A final frame can run well beyond the requested second. CPU and
        # GPU may overlap; both totals fit individually but not when added.
        self.assertEqual(self.with_measurement(3402, [700, 1500], [600, 1550], 3500),
                         "PORTABLE_E1_CONSISTENT")

    def test_synchronous_streams_cannot_outlast_enclosing_span(self):
        for gpu, cpu in (([180001], [1]), ([1], [180001]), ([750, 750], [0, 0]),
                         ([1, 1], [600, 600]), ([1100], [1]), ([1e308, 1e308], [0, 0])):
            with self.subTest(gpu=gpu, cpu=cpu), self.assertRaisesRegex(ValueError, "enclosing"):
                self.with_measurement(2045, gpu, cpu)

    def test_joint_frame_envelope(self):
        # Both separate streams total 801 ms, but opposite frames each
        # require at least 800 ms in a 1043 ms measured bracket.
        with self.assertRaisesRegex(ValueError, "enclosing"):
            self.with_measurement(2045, [800, 1], [1, 800])
        # These overlapping bounds fit exactly: 800 + 243 = 1043 ms.
        self.assertEqual(self.with_measurement(2045, [800, 243], [799, 243]),
                         "PORTABLE_E1_CONSISTENT")

    def test_only_final_frame_can_cross_loop_entry_cutoff(self):
        # Sufficient whole-loop time, insufficient time to ENTER final frame.
        for gpu, cpu in (([1, 1], [1500, 100]), ([600, 1, 10], [1, 600, 10])):
            with self.subTest(gpu=gpu, cpu=cpu), self.assertRaisesRegex(ValueError, "prefix"):
                self.with_measurement(3402, gpu, cpu, 3500)
        # A binary32 reading can round a prefix just under the cutoff to
        # 1000; don't reject at equality. One slow frame has an empty prefix.
        for gpu, cpu in (([1000, 1350], [999, 1300]), ([2300], [2200])):
            with self.subTest(gpu=gpu, cpu=cpu):
                self.assertEqual(self.with_measurement(3402, gpu, cpu, 3500),
                                 "PORTABLE_E1_CONSISTENT")

    def test_raw_bytes_authentication(self):
        for k in ("stdout", "stderr", "report", "scout_bytes"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.check(**{k: b"another launch"})
        for stderr in (b"", self.stderr*2, self.stderr.replace(b"ABC", b"ABD"),
                       b"invalid "+self.stderr):
            with self.subTest(stderr=stderr), self.assertRaises(ValueError):
                self.check(stderr=stderr, child=replace(self.child, stderr_sha256=digest(stderr)))

    def test_even_authentic_wrong_report_does_not_pass(self):
        for k, v in (("format", "other"), ("launch_id", "9"*32), ("version", True),
                     ("process_id", 9), ("package_sha256", "5"*64),
                     ("executable_sha256", "5"*64), ("adapter.vendor_id", True),
                     ("adapter.adapter_luid", "00000000:00000abe"),
                     ("measurement.cpu_submit_samples", []), ("measurement.gpu_time_samples", [0, 0]),
                     ("measurement.cpu_submit_samples", [True, 1]), ("measurement.gpu_time_samples", [1,float("inf")]),
                     ("timing.warmup_start_qpc_ms", 2020)):
            row = copy.deepcopy(self.raw)
            fields = k.split(".")
            (row if len(fields) == 1 else row[fields[0]])[fields[-1]] = v
            raw = encode(row)
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.check(report=raw, child=replace(self.child, report_sha256=digest(raw)))


if __name__ == "__main__":
    unittest.main()
