"""Portable controls for the same helper invoked by the temporary Windows CI step."""
import base64
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
HELPER = "tools/nw11/hosted_supervisor/qualify_job.py"
FROZEN = ROOT / "tools/nw11/hosted_supervisor/fixtures/n3a_frozen.v1.json"
FROZEN_NAMES = {"CMakeLists.txt", "README.md", "check_job.cpp",
                "private_job.cpp", "private_job.hpp"}
spec = importlib.util.spec_from_file_location("nw160_qualification", ROOT / HELPER)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)


class SourceTest(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, *args], stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name","Fixture"), ("user.email","fixture@example.invalid"),
                           ("core.autocrlf","false"), ("commit.gpgsign","false")):
            self.git("config", key, value)
        (self.root / "base.txt").write_text("fixture")
        self.base = self.commit()
        self.git("checkout", "-qb", "candidate")
        # Historical helper admits the original five Git blobs, not whatever
        # happens to be in the evolving native implementation. Base64 preserves
        # their exact bytes even in an EOL-filtered Windows checkout.
        fixture = json.loads(FROZEN.read_text(encoding="utf-8"))
        self.assertEqual(set(fixture), {"tree", "files"})
        self.assertEqual(fixture["tree"], q.TREE)
        self.assertEqual(set(fixture["files"]), FROZEN_NAMES)
        frozen_blobs = {}
        for fname, entry in sorted(fixture["files"].items()):
            self.assertEqual(set(entry), {"mode", "sha", "base64"})
            self.assertEqual(entry["mode"], "100644")
            data = base64.b64decode(entry["base64"], validate=True)
            self.assertEqual(q.blob_id(data), entry["sha"])
            frozen_blobs[fname] = entry["sha"]
            dest = self.root / q.NATIVE / fname
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(0o644)
        for name in (q.WORKFLOW,q.HELPER,q.TEST,q.MANIFEST):
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((ROOT / name).read_bytes())
        self.head = self.commit()
        self.assertEqual(self.git("rev-parse", self.head + ":" + q.NATIVE), q.TREE)
        self.assertEqual(q.entries(self.root, self.head + ":" + q.NATIVE), frozen_blobs)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "candidate", "-m", "integration")
        self.merge = self.git("rev-parse", "HEAD")
        self.event = {"number":163, "action":"synchronize", "repository":{"full_name":q.REPO},
                      "pull_request":{"number":163,
                      "head":{"ref":q.BRANCH,"repo":{"full_name":q.REPO},"sha":self.head},
                      "base":{"ref":"main","repo":{"full_name":q.REPO},"sha":self.base}}}
        self.env={"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"pull_request","GITHUB_JOB":q.JOB,
                  "GITHUB_REF":"refs/pull/163/merge","GITHUB_REPOSITORY":q.REPO,
                  "GITHUB_SHA":self.merge,"GITHUB_WORKFLOW_SHA":self.merge,
                  "GITHUB_WORKFLOW_REF":f"{q.REPO}/{q.WORKFLOW}@refs/pull/163/merge",
                  "GITHUB_RUN_ID":"101","GITHUB_RUN_ATTEMPT":"2"}
        self.plan={"base":self.base,"revision":self.merge,"event":"pull_request","delivery":"none",
                   "jobs":{q.JOB:True},"groups":{"gpu":True},"tree":self.git("rev-parse","HEAD^{tree}"),
                   "id":"1"*64}

    def check(self):
        return q.source(self.root,self.event,self.env,self.plan)

    def new_merge(self):
        # A new integration result with the same actual parents. Model a
        # resolution that changed this integration tree but not the reviewed head.
        self.git("add","-A")
        tree=self.git("write-tree")
        self.merge=self.git("commit-tree",tree,"-p",self.base,"-p",self.head,"-m","integration variant")
        self.git("reset","--hard",self.merge)
        self.env.update(GITHUB_SHA=self.merge,GITHUB_WORKFLOW_SHA=self.merge)
        self.plan.update(revision=self.merge,tree=tree)

    def test_real_git_checkout_with_sibling_helper(self):
        receipt=self.check()
        self.assertEqual(receipt["native_tree"],q.TREE)
        self.assertEqual(receipt["candidate_blobs"],{p:self.git("rev-parse",self.head+":"+p)
                                                        for p in (q.WORKFLOW,q.HELPER,q.TEST)})

    def test_actual_evolving_native_tree_is_not_historical_qualification(self):
        actual_tree = q.git(ROOT, "rev-parse", "HEAD:" + q.NATIVE).decode().strip()
        self.assertNotEqual(actual_tree, q.TREE)
        actual = q.entries(ROOT, "-r", "HEAD:" + q.NATIVE)
        shutil.rmtree(self.root / q.NATIVE)
        for name, oid in actual.items():
            relative = Path(name)
            self.assertFalse(relative.is_absolute())
            self.assertNotIn("..", relative.parts)
            dest = self.root / q.NATIVE / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = q.git(ROOT, "cat-file", "blob", oid)
            self.assertEqual(q.blob_id(data), oid)
            dest.write_bytes(data)
            dest.chmod(0o644)
        self.new_merge()
        self.assertEqual(self.git("rev-parse", "HEAD:" + q.NATIVE), actual_tree)
        with self.assertRaisesRegex(q.Rejected, "native_tree"):
            self.check()

    def test_tracked_sixth_file_rejects_before_configure(self):
        (self.root/q.NATIVE/"extra").write_text("x")
        self.new_merge()
        with self.assertRaisesRegex(q.Rejected,"native_tree"):
            self.check()

    def test_tracked_native_mutation_rejects(self):
        with (self.root/q.NATIVE/"check_job.cpp").open("ab") as f:
            f.write(b" ")
        self.new_merge()
        with self.assertRaisesRegex(q.Rejected,"native_tree"):
            self.check()

    def test_extra_untracked_and_dirty_tracked_reject(self):
        extra=self.root/q.NATIVE/"extra"
        extra.write_text("x")
        with self.assertRaisesRegex(q.Rejected,"extra_file"):
            self.check()
        extra.unlink()
        (self.root/q.NATIVE/"private_job.hpp").write_text("changed")
        with self.assertRaisesRegex(q.Rejected,"checkout"):
            self.check()

    def test_three_distinct_candidate_ids_reject_after_binding(self):
        for name in (q.WORKFLOW,q.HELPER,q.TEST):
            with self.subTest(path=name):
                self.git("checkout","-q",self.head,"--",q.WORKFLOW,q.HELPER,q.TEST)
                with (self.root/name).open("ab") as f:
                    f.write(b"\n# changed\n")
                self.new_merge()
                self.assertEqual(self.git("rev-parse","HEAD:"+q.NATIVE),q.TREE)
                with self.assertRaisesRegex(q.Rejected, "candidate_blob"):
                    self.check()

    def test_wrong_event_and_checkout_contexts(self):
        edits=[(self.event,["number"],164), (self.event,["action"],"labeled"),
               (self.event,["pull_request","head","repo","full_name"],"other/repo"),
               (self.env,["GITHUB_WORKFLOW_SHA"],self.head),(self.env,["GITHUB_SHA"],self.base),
               (self.env,["GITHUB_RUN_ATTEMPT"],"0"),(self.plan,["delivery"],"gpu"),
               (self.plan,["jobs",q.JOB],False),(self.plan,["base"],self.head)]
        for obj, keys, value in edits:
            with self.subTest(keys=keys):
                saved=copy.deepcopy(obj)
                target=obj
                for key in keys[:-1]:
                    target=target[key]
                target[keys[-1]]=value
                try:
                    with self.assertRaises(q.Rejected):
                        self.check()
                finally:
                    obj.clear(); obj.update(saved)


    def test_workspace_peer_outputs_never_supply_build_inputs(self):
        manifest = self.root / q.MANIFEST
        original = q.git(self.root, "cat-file", "blob", self.merge + ":" + q.MANIFEST)
        peer_dir = self.root / "fixture-nw01-output"
        peer_dir.mkdir()
        peer = [peer_dir / "BuildChecks.json"] + [
            peer_dir / (owner + "-" + role + ".json")
            for owner in ("clang", "msvc") for role in ("empty", "clear", "compute")]
        trapped = {manifest, *peer}
        actual_open = Path.open

        def guarded_open(path, *args, **kwargs):
            if path in trapped:
                raise AssertionError("mutable peer path was read or written")
            return actual_open(path, *args, **kwargs)

        identities = None
        for mode in ("stock-measured", "same-source-stale-attempt", "substituted", "absent"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as work:
                for p in trapped:
                    if p.exists():
                        p.unlink()
                if mode != "absent":
                    data = json.loads(original)
                    data["fixture_measurement"] = mode
                    if mode == "substituted":
                        data["selected_toolchain"]["compiler_version"] = "0.0.0"
                    manifest.write_text(json.dumps(data), encoding="utf-8")
                    for p in peer:
                        p.write_text(json.dumps({"mode": mode, "source": self.merge,
                                                 "attempt": 1 if "stale" in mode else 2}),
                                     encoding="utf-8")
                prior = {p: p.read_bytes() if p.exists() else None for p in trapped}
                with mock.patch.object(Path, "open", guarded_open):
                    receipt = self.check()
                    stage = Path(work) / "source"
                    found = q.stage_inputs(self.root, stage, receipt["input_blobs"])
                    self.assertEqual(found, q.verify_stage(stage, receipt["input_blobs"]))
                    self.assertEqual((stage / q.MANIFEST).read_bytes(), original)
                    self.assertEqual(receipt["manifest_blob"], q.blob_id(original))
                if identities is None:
                    identities = found
                self.assertEqual(identities, found)
                self.assertEqual(prior, {p: p.read_bytes() if p.exists() else None for p in trapped})

    def test_committed_manifest_must_match_head(self):
        with (self.root / q.MANIFEST).open("ab") as stream:
            stream.write(b"\n ")
        self.new_merge()
        with self.assertRaisesRegex(q.Rejected, "manifest_blob"):
            self.check()

    def test_stage_rejects_unadmitted_path_before_creation(self):
        receipt = self.check()
        bad = dict(receipt["input_blobs"])
        oid = bad.pop(q.NATIVE + "/README.md")
        bad[q.NATIVE + "/../README.md"] = oid
        with tempfile.TemporaryDirectory() as work:
            stage = Path(work) / "source"
            with self.assertRaisesRegex(q.Rejected, "input_inventory"):
                q.stage_inputs(self.root, stage, bad)
            self.assertFalse(stage.exists())

    def test_staged_mutations_between_configures_refuse(self):
        receipt = self.check()
        with tempfile.TemporaryDirectory() as work:
            for mode in ("manifest", "native", "extra", "directory"):
                with self.subTest(mode=mode):
                    stage = Path(work) / mode
                    q.stage_inputs(self.root, stage, receipt["input_blobs"])
                    q.verify_stage(stage, receipt["input_blobs"])  # first configure admission
                    if mode == "extra":
                        (stage / q.NATIVE / "unexpected.txt").write_text("x")
                    elif mode == "directory":
                        path = stage / q.NATIVE / "README.md"
                        path.unlink()
                        path.mkdir()
                    else:
                        path = stage / (q.MANIFEST if mode == "manifest"
                                        else q.NATIVE + "/private_job.hpp")
                        path.write_bytes(b"changed")
                    with self.assertRaises(q.Rejected):
                        q.verify_stage(stage, receipt["input_blobs"])  # second configure refuses


class ExecutionControls(unittest.TestCase):
    def test_marker_and_exit_independent(self):
        for end in (b"\n",b"\r\n"):
            q.verify_result(0,q.MARKER+end,b"")
        for args in [(1,q.MARKER+b"\n",b""),(0,b"",b""),(0,q.MARKER+b"\n",b"error"),
                     (0,q.MARKER+b"\nagain\n",b""),(0,q.MARKER,b"")]:
            with self.subTest(args=args),self.assertRaises(q.Rejected):
                q.verify_result(*args)

    @staticmethod
    def pe_image():
        v=bytearray(512)
        v[:2]=b"MZ";struct.pack_into("<I",v,60,128)
        v[128:134]=b"PE\0\0\x64\x86";struct.pack_into("<HHH",v,148,240,2,0x20b)
        return v

    def test_actual_files_and_independent_pe(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a.exe",Path(d)/"b.exe"
            thing=self.pe_image();a.write_bytes(thing);b.write_bytes(thing)
            self.assertEqual(*q.pair(a,b))
            with self.assertRaisesRegex(q.Rejected,"same_file"):
                q.pair(a,a)
            thing[-1]=3;b.write_bytes(thing)
            with self.assertRaisesRegex(q.Rejected,"rebuild_mismatch"):
                q.pair(a,b)
            thing[132]=0x42;b.write_bytes(thing)
            with self.assertRaisesRegex(q.Rejected,"x64"):
                q.pair(a,b)

    def test_actual_bounded_child_reader_portably(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            for stage,script,timeout,cap,reason in [
                    ("overflow","print('x'*4097)",2,4096,"output_limit"),
                    ("deadline","import time;time.sleep(3)",.08,4096,"timeout")]:
                with self.subTest(stage=stage),self.assertRaisesRegex(q.Rejected,reason):
                    q.command([sys.executable,"-I","-c",script],stage,d,timeout=timeout,limit=cap)

    def test_strict_monotonic_terminal_boundary(self):
        for elapsed, accepted in ((29.999999999, True), (30.0, False), (31.0, False)):
            with self.subTest(elapsed=elapsed):
                with mock.patch.object(q.time, "monotonic", return_value=elapsed):
                    if accepted:
                        q.before(30.0, "check")
                    else:
                        with self.assertRaisesRegex(q.Rejected, "check.timeout"):
                            q.before(30.0, "check")

    def test_deadline_starts_before_spawn_and_covers_closure(self):
        now = [0.0]
        real_temp = q.tempfile.TemporaryFile

        class Peer:
            returncode = 0

            def __init__(self, args, **kwargs):
                kwargs["stdout"].write(q.MARKER + b"\n")
                kwargs["stdout"].flush()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def poll(self):
                return 0

        class LateClose:
            def __init__(self):
                self.stream = real_temp()

            def __enter__(self):
                return self.stream

            def __exit__(self, *exc):
                self.stream.close()
                now[0] = 30.0

        with tempfile.TemporaryDirectory() as work, mock.patch.object(
                q.time, "monotonic", side_effect=lambda: now[0]):
            with mock.patch.object(q.subprocess, "Popen", side_effect=AssertionError("spawned")):
                def late_create():
                    now[0] = 30.0
                    return real_temp()
                with mock.patch.object(q.tempfile, "TemporaryFile", side_effect=late_create):
                    with self.assertRaisesRegex(q.Rejected, "check.timeout"):
                        q.command(["controlled"], "check", work, timeout=30)
            now[0] = 0.0
            with mock.patch.object(q.subprocess, "Popen", Peer), mock.patch.object(
                    q.tempfile, "TemporaryFile", side_effect=LateClose):
                with self.assertRaisesRegex(q.Rejected, "check.timeout"):
                    q.command(["controlled"], "check", work, timeout=30)

    def test_cache_compiler_linker_ninja_and_cmake_are_verified(self):
        with tempfile.TemporaryDirectory() as d:
            build=Path(d); tools={}
            for name in ("cl","link","ninja","cmake"):
                path=build/(name+".exe");path.touch();tools[name]=path.resolve()
            cache=build/"CMakeCache.txt"
            content="CMAKE_BUILD_TYPE:STRING=Release\nCMAKE_GENERATOR:INTERNAL=Ninja\n"+"".join(
                key+":FILEPATH="+str(tools[name])+"\n" for key,name in [
                    ("CMAKE_CXX_COMPILER","cl"),("CMAKE_LINKER","link"),("CMAKE_MAKE_PROGRAM","ninja"),
                    ("CMAKE_COMMAND","cmake")])
            cache.write_text(content);q.check_config(build,tools)
            cache.write_text(content.replace(str(tools["link"]),str(tools["cl"])))
            with self.assertRaisesRegex(q.Rejected,"CMAKE_LINKER"):
                q.check_config(build,tools)


if __name__ == "__main__":
    unittest.main()
