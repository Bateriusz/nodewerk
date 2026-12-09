"""Portable controls for the same helper invoked by the temporary Windows CI step."""
import copy
import importlib.util
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = "tools/nw11/hosted_supervisor/qualify_job.py"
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
        native_names = q.git(ROOT, "ls-tree", "--name-only", "-z", "HEAD:"+q.NATIVE)
        for fname in native_names.decode().rstrip("\0").split("\0"):
            name = q.NATIVE + "/" + fname
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(q.git(ROOT, "cat-file", "blob", "HEAD:"+name))
        for name in (q.WORKFLOW,q.HELPER,q.TEST,q.MANIFEST):
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((ROOT / name).read_bytes())
        self.head = self.commit()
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
