from pathlib import Path
import struct
import sys
from types import SimpleNamespace as NS
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import linked_cpu as cpu


class TestObserver(unittest.TestCase):
    def test_binding(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp_path = Path(temp.name)
        a = (cpu.ROOT/"tests/finite_material.nwgraph").read_bytes()
        b = a.replace(br'\"exclude\":[]', br'\"exclude\":[\"foreign\"]')
        graph = tmp_path/"source.nwgraph"
        graph.write_bytes(cpu.adapt("A", a))
        cpu.bind(tmp_path, "A", graph.read_bytes())
        with self.assertRaises(ValueError):
            cpu.bind(tmp_path, "B", cpu.adapt("B", b))
        with self.assertRaises(ValueError):
            cpu.adapt("B", a)
        with self.assertRaises(ValueError):
            cpu.adapt("A", a + b"nw05_output_width 64")


    def test_schedule(self):
        p = NS(rate=48000, end=2400, score_end=2400, width=160, height=90, titles=(),
               credit=None, clips=[NS(start=0, local_start=0, end=2400)])
        h = struct.Struct("<7I")
        a = h.pack(0x31414643, 0, 2400, 2400, 0, 160, 90)
        shaders = [NS(entry_point=e) for e in ("CSMain", "FilmPrepare", "FilmRefit", "FilmCompose")]
        lower = [range(5), range(6), range(13), range(21), None, shaders, None]
        cpu.schedule(p, a, lower, h)
        for i in range(4):
            changed = lower.copy()
            changed[i] = lower[i][:-1]
            with self.assertRaises(ValueError):
                cpu.schedule(p, a, changed, h)
        with self.assertRaises(ValueError):
            cpu.schedule(p, a+b"x", lower, h)
        shaders[-1].entry_point = "CSMain"
        with self.assertRaises(ValueError):
            cpu.schedule(p, a, lower, h)

    def test_owner(self):
        rows = {k: dict(start=1, end=2, safe_to_release=True, status="succeeded", slots=1,
                        tree_empty=True, output_retired=True, cleanup_faults=[], returncode=0)
                for k in ("setup", "configure", "build", "golden", "A", "B")}
        cpu.retired(rows, 2)
        with self.assertRaises(ValueError):
            cpu.retired(rows, 1)
        rows["B"].update(start=2, end=3)
        cpu.retired(rows, 1)
        for key, value in (("tree_empty", False), ("safe_to_release", False),
                           ("cleanup_faults", ["child"]), ("output_retired", False)):
            old = rows["setup"][key]
            rows["setup"][key] = value
            with self.assertRaises(ValueError):
                cpu.retired(rows, 1)
            rows["setup"][key] = old

    def test_origin(self):
        data = dict(path=r"C:\tmp\proof\out\A\source.nwgraph", source=cpu.digest(b"neutral"),
                    unique=4, stats=dict(unique_shader_sources=4, shader_cache_hits=0, shader_dxil_compiles=4))
        args = (r"C:\tmp\proof", "A", b"neutral", 4)
        cpu.check_origin(data, *args)
        for path in (r"C:\tmp\proof\out\B\source.nwgraph", r"C:\tmp\proof\out\A\other.nwgraph"):
            with self.assertRaises(ValueError):
                cpu.check_origin(dict(data, path=path), *args)
        data["stats"]["shader_cache_hits"] = 1
        with self.assertRaises(ValueError):
            cpu.check_origin(data, *args)

    def test_capability(self):
        from dataclasses import dataclass, replace
        import json

        @dataclass
        class Cap:
            toolchain_dxc_version: str
            toolchain_identity: str
            compiler_fingerprint: str
            emitted_shader_targets: tuple
            required_init_instructions: tuple
            required_frame_instructions: tuple
            profile_fingerprint: str = ""

            def computed_profile_fingerprint(self):
                return "profile"

        api = NS(CapabilityRecord=Cap, derive_capability_requirements=lambda *args: {},
                 canonical_json_bytes=lambda obj: json.dumps(obj, sort_keys=True).encode())
        fp = {"dxil": "1.8.2407.7", "optimization": "O2"}
        cap = Cap("1.8.2407.7", "dxc:1.8.2407.7", "sha256:v1:" + cpu.digest(api.canonical_json_bytes(fp)),
                  ("cs_6_0",), (1,), (2,), "profile")
        lower = ([], [], [NS(opcode=1)], [NS(opcode=2)], None, [NS(target="cs_6_0")], None)
        model = NS(capability=cap, shaders=[])
        cpu.check_capability(model, fp, lower, api)
        for key in ("profile_fingerprint", "compiler_fingerprint", "toolchain_identity"):
            model.capability = replace(cap, **{key: "changed"})
            with self.assertRaises(ValueError):
                cpu.check_capability(model, fp, lower, api)

    def test_deadlines_and_order(self):
        rows = {k: dict(start=10+i*2, end=11+i*2, safe_to_release=True, status="succeeded",
                        slots=1, tree_empty=True, output_retired=True, cleanup_faults=[],
                        returncode=0, work_end=430, hard_end=460, primary=None)
                for i, k in enumerate(cpu.PHASES)}
        owner = dict(records=rows, slots=1, cap=1, elapsed=5, start=10, end=490,
                     work_end=430, hard_end=460, seal_start=470)
        cpu.validate_owner(owner)
        for label, key, value in (("configure", "start", 10), ("build", "start", 12),
                                  ("golden", "start", 14), ("A", "start", 16),
                                  ("B", "end", 461), ("setup", "slots", 2),
                                  ("golden", "work_end", 431), ("B", "hard_end", 461)):
            with self.subTest(label=label, key=key), self.assertRaises(ValueError):
                cpu.validate_owner(dict(owner, records=dict(rows, **{label: dict(rows[label], **{key: value})})))
        for key, value in (("elapsed", 801), ("start", 9), ("seal_start", 490), ("work_end", 431)):
            with self.assertRaises(ValueError):
                cpu.validate_owner(dict(owner, **{key: value}))

    def test_worker(self):
        from unittest.mock import patch
        sha = "a"*64
        with tempfile.TemporaryDirectory() as path, patch.object(cpu, "ROOT", Path(path)):
            golden = Path(path)/cpu.GOLDEN
            golden.parent.mkdir(parents=True)
            golden.write_text('{"a":1}')
            row = dict(worker="A", helper=r"C:\tmp\A\nw_graph_cli.exe", before=sha, after=sha,
                       runtime=sha, golden={"a": 1}, inputs_before="inputs", inputs_after="inputs")
            args = ("A", sha, "inputs", r"C:\tmp")
            cpu.check_worker(row, *args)
            for key in row:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    cpu.check_worker(dict(row, **{key: "changed"}), *args)

    def test_dual_failure_and_quarantine(self):
        import json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as path, patch.dict(sys.modules, payload=NS(FILE="seal")):
            out = Path(path)/"out"
            out.mkdir()
            rows = {k: dict(safe_to_release=True) for k in ("A", "B")}
            faults = dict(A="bad compiler", B="timeout")
            for k in rows:
                (out/(k+".log")).write_text(k)
            for safe in (False, True):
                dest = Path(path)/str(safe)
                dest.mkdir()
                (dest/"seal").touch()
                rows["A"]["safe_to_release"] = safe
                cpu.retain_errors(out, dest, rows, faults, "primary", float("inf"))
                record = json.loads((dest/"failure.json").read_bytes())
                self.assertEqual(record["faults"], faults)
                self.assertEqual(record["quarantine"], not safe)
                self.assertFalse((dest/"seal").exists())
                for k in rows:
                    self.assertEqual((dest/(k+".log")).exists(), safe)

    def test_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            for label in cpu.PHASES:
                (path/(label+".log")).touch()
            for label in ("owner", "tools", "tracked", "golden", "A", "B"):
                (path/(label+".json")).touch()
            for arm in cpu.HASHES:
                (path/arm).mkdir()
                for name in ("linked.nwp", "source.nwgraph", "compile.json", "roles.json"):
                    (path/arm/name).touch()
            cpu.inventory(path)
            (path/"extra").touch()
            with self.assertRaises(ValueError):
                cpu.inventory(path)
            (path/"extra").unlink()
            (path/"golden.json").unlink()
            with self.assertRaises(ValueError):
                cpu.inventory(path)
