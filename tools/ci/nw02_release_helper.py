"""Inert NW-02 release-helper custody. No workflow selects this module.

Callers must independently check the actual plan (product_plan.check), pass
the already-open proof/verification owner and provide private runner scratch.
No generated headers, player, build directory, or ambient helper is installed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import time
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
from ci import candidate_receipt, linux_owned, payload, product_plan, release_inputs, runner_budget, wait_oracle

ROLE = "release-template"
PRODUCER = "windows-production"
MEMBER = release_inputs.SHARED_DIGEST
SIGNATURE = "release-signature.json"
MEMBERS = frozenset((*release_inputs.MEMBERS, MEMBER, SIGNATURE, payload.FILE))
GROUPS = ("studio", "geometry", "compact", "film", "reconstruction")
MODE = "nw02-release-helper.v1"
TOOLCHAIN = "cmake/toolchains/msvc-x64.cmake"
TOOLS = ("CMAKE_TOOLCHAIN_FILE", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
         "NW_DXC_EXECUTABLE", "CMAKE_MAKE_PROGRAM")
MAX_ZIP = 16 * 1024**2
MAX_EXPANDED = 32 * 1024**2
MAX_JSON = 64 * 1024
BLOCK = 65536
PRIVATE = "nw02-release-helper"
SHA = re.compile(r"[0-9a-f]{64}")
REV = re.compile(r"[0-9a-f]{40}")


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def selected(plan, *, current):
    """Match the stock producer's selection; no failed lookup can change it."""
    return (current is True and plan.get("hosted_render_policy") == "bounded-v1"
            and plan.get("section_loft_contract") is True
            and plan["jobs"].get("windows-whole-film-proof") is True
            and plan["jobs"].get(PRODUCER) is True
            and plan.get("delivery") != "film-local"
            and (plan.get("release_template") is True or plan.get("cube_player") is False)
            and any(plan["groups"].get(k) is True for k in GROUPS))


@dataclass(frozen=True)
class Origin:
    repository: str
    run: int
    attempt: int
    plan: str
    source: str
    tree: str
    provider_head: str

    def __post_init__(self):
        require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository)
                and all(type(n) is int and 0 < n < 10**20 for n in (self.run, self.attempt))
                and SHA.fullmatch(self.plan)
                and all(REV.fullmatch(s) for s in (self.source, self.tree, self.provider_head)),
                "invalid NW-02 provider origin")

    @classmethod
    def from_env(cls, plan):
        # The worker has already called product_plan.check(plan). For a PR
        # that check independently authenticates the synthetic merge (with the
        # advertised head as its second parent). Actions job/archive metadata
        # identify that PR head, not the synthetic checkout or sealed source.
        event, source, _base, head, _profile = product_plan.facts()
        require(event == plan["event"] and source == plan["revision"] == os.environ["GITHUB_SHA"],
                "foreign event or historical NW-02 checkout")
        if event == "pull_request":
            require(isinstance(head, str) and REV.fullmatch(head) and head != source,
                    "invalid authenticated NW-02 PR head")
        else:
            head = source
        return cls(os.environ["GITHUB_REPOSITORY"], int(os.environ["GITHUB_RUN_ID"]),
                   int(os.environ["GITHUB_RUN_ATTEMPT"]), plan["id"], source, plan["tree"], head)


@dataclass(frozen=True)
class Provider:
    origin: Origin
    job: int
    artifact: int
    archive_sha256: str
    payload_sha256: str
    archive_size: int


def _provider(api, origin, *, wait, clock=time.monotonic, pause=time.sleep):
    """Use only the exact attempt's job inventory and directly attested artifact."""
    owner_id = None
    while clock() < api.end:
        jobs = api.jobs(origin.run, origin.attempt)
        owners = [j for j in jobs if j["name"].split(" / ")[-1] == PRODUCER]
        require(len(owners) <= 1, "ambiguous NW-02 provider")
        if owners:
            owner, = owners
            require(owner.get("run_id") == origin.run and owner.get("run_attempt") == origin.attempt
                    and owner.get("head_sha") == origin.provider_head
                    and type(owner.get("id")) is int and owner["id"] > 0
                    and owner_id in (None, owner["id"])
                    and owner.get("conclusion") in (None, "success")
                    and (owner.get("status"), owner.get("conclusion")) in {
                        ("completed", "success"), ("queued", None), ("in_progress", None),
                        ("waiting", None), ("pending", None), ("requested", None)},
                    "foreign, retired or unsuccessful NW-02 provider")
            owner_id = owner["id"]
            identity = dict(run_id=origin.run, attempt=origin.attempt, plan_id=origin.plan)
            marker = wait_oracle.marker(ROLE, [owner], **identity)
            if marker and (wait or owner.get("conclusion") == "success"):
                artifact = api.get("/actions/artifacts/" + marker[0], allow_missing=True)
                if artifact is not None:
                    require(artifact.get("workflow_run", {}).get("head_sha") == origin.provider_head
                            and type(artifact.get("id")) is int
                            and type(artifact.get("size_in_bytes")) is int
                            and 0 < artifact["size_in_bytes"] <= MAX_ZIP,
                            "foreign or oversized NW-02 artifact")
                    observed = wait_oracle.authenticated(ROLE, [owner], [artifact], **identity)
                    require(observed and clock() < api.end, "invalid or late NW-02 artifact")
                    return Provider(origin, owner_id, artifact["id"], artifact["digest"][7:],
                                    observed["digest"], artifact["size_in_bytes"])
        elif owner_id is not None:
            raise ValueError("NW-02 provider disappeared")
        if not wait:
            break
        remaining = api.end - clock()
        if remaining > 0:
            pause(min(1., remaining))
    raise ValueError("selected NW-02 provider not ready within its deadline")


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _json(raw):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), "duplicate NW-02 JSON key")
        return result

    require(0 < len(raw) <= MAX_JSON, "invalid NW-02 JSON length")
    value = json.loads(raw, object_pairs_hook=pairs)
    require(type(value) is dict, "invalid NW-02 JSON object")
    return value


def _tool_facts(raw, checkout_toolchain):
    sig = _json(raw)
    require(set(sig) == {"effective", "tools"}
            and type(sig["effective"]) is dict and type(sig["tools"]) is dict,
            "invalid NW-02 release signature")
    effective, tools = sig["effective"], sig["tools"]
    require(all(effective.get(k) == v for k, v in release_inputs.EXPECTED.items())
            and effective.get("NW_CI_FAST_BUILD", "OFF") == "OFF",
            "wrong NW-02 stock release profile")
    require(set(tools) == set(TOOLS)
            and all(type(s) is str and SHA.fullmatch(s) for s in tools.values())
            and tools["CMAKE_TOOLCHAIN_FILE"] == checkout_toolchain,
            "wrong NW-02 sealed toolchain identity")
    return tools


def _read_archive(response, provider, *, end, clock=time.monotonic):
    raw = bytearray()
    while True:
        require(clock() < end, "NW-02 archive deadline reached")
        block = response.read(BLOCK)
        require(clock() < end, "NW-02 archive deadline reached")
        if not block:
            break
        require(len(raw) + len(block) <= min(MAX_ZIP, provider.archive_size),
                "NW-02 archive exceeded immutable size")
        raw.extend(block)
    require(len(raw) == provider.archive_size and _hash(raw) == provider.archive_sha256,
            "NW-02 archive does not match provider bytes")
    return raw


def _is_x64_pe(data):
    if len(data) < 64 or data[:2] != b"MZ":
        return False
    offset, = struct.unpack_from("<I", data, 60)
    # COFF machine and PE32+ optional-header magic, not a PE safety claim.
    return (64 <= offset <= len(data) - 26 and data[offset:offset+6] == b"PE\0\0\x64\x86"
            and data[offset+24:offset+26] == b"\x0b\x02")


def _admitted_bytes(raw, provider, checkout_toolchain):
    files = {}
    keep = {}
    with ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        require(len(members) == len(MEMBERS) and {i.orig_filename for i in members} == MEMBERS
                and all(i.orig_filename == i.filename for i in members),
                "unexpected or duplicate NW-02 archive member")
        require(sum(i.file_size for i in members) <= MAX_EXPANDED,
                "expanded NW-02 archive above capacity")
        for info in members:
            kind = stat.S_IFMT(info.external_attr >> 16)
            require(kind in (0, stat.S_IFREG) and not info.flag_bits & 1
                    and info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and info.file_size > 0
                    and (info.filename not in (SIGNATURE, payload.FILE) or info.file_size <= MAX_JSON),
                    "unsafe or oversized NW-02 archive member")
            with archive.open(info) as member:
                data = member.read(info.file_size + 1)
            require(len(data) == info.file_size, "NW-02 archive member size mismatch")
            if info.filename != payload.FILE:
                files[info.filename] = _hash(data)
            if info.filename in (MEMBER, SIGNATURE, payload.FILE):
                keep[info.filename] = data
    origin = provider.origin
    record = {"version": 1, "source": origin.source, "tree": origin.tree, "plan": origin.plan,
              "configuration": ROLE, "files": files}
    supplied = _json(keep[payload.FILE])
    require(type(supplied.get("version")) is int and supplied == record
            and product_plan.digest(record) == provider.payload_sha256,
            "NW-02 release payload identity or member digest mismatch")
    tools = _tool_facts(keep[SIGNATURE], checkout_toolchain)
    helper = keep[MEMBER]
    require(_is_x64_pe(helper), "NW-02 release member is not a Windows x64 PE")
    return helper, tools, files[MEMBER]


def _claim(provider, helper_sha):
    return {"mode": MODE, **asdict(provider), "helper_sha256": helper_sha}


def _verify_claim(expected, claimed):
    # A separately re-observed immutable provider, not a newly sealed
    # consumer receipt, determines both the origin and the member digest.
    require(type(claimed) is dict and product_plan.digest(claimed) == product_plan.digest(expected),
            "NW-02 executed helper receipt disagrees with independently verified provider")


def _command(end):
    def call(phase, argv, *, cwd, timeout):
        remaining = min(timeout, end - time.monotonic())
        require(remaining > 0, f"NW-02 owned deadline before {phase}")
        result = subprocess.run(argv, cwd=cwd, timeout=remaining, capture_output=True,
                                text=True, errors="replace", check=False)
        require(time.monotonic() < end, f"NW-02 owned deadline after {phase}")
        return result
    return call


def _checkout(origin, call):
    result = call("checkout", ["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=ROOT, timeout=30)
    require(result.returncode == 0 and result.stdout.splitlines() == [origin.source, origin.tree],
            "foreign NW-02 checkout")
    result = call("tracked", ["git", "diff", "--quiet", "--no-ext-diff", origin.source, "--"],
                  cwd=ROOT, timeout=30)
    require(result.returncode == 0, "dirty NW-02 checkout")


def _active_tools(tools, call, *, compiler):
    require(not any(os.environ.get(k) for k in ("CL", "_CL_", "LINK", "_LINK_")),
            "NW-02 ambient compiler or linker overrides")
    identity = compiler._active_windows_digest_tools()
    require(identity is not None, "invalid NW-02 pinned SDK or tool search context")
    for path, key in zip(identity[:2], TOOLS[1:3], strict=True):
        require(_hash(path.read_bytes()) == tools[key], "receiver NW-02 cl/link differs from producer")
    require(compiler._probe_windows_nw02_banners(identity, command=call, cwd=ROOT),
            "invalid NW-02 pinned compiler or linker banner")


def _private_path(scratch):
    require(scratch.is_absolute() and scratch.resolve(strict=True) == scratch and scratch.is_dir()
            and not scratch.is_relative_to(ROOT), "NW-02 scratch must be private and outside the checkout")
    return scratch / PRIVATE


def _stage(helper, helper_sha, path, call, *, compiler):
    path.mkdir()
    exe = path / MEMBER
    with exe.open("xb") as stream:
        stream.write(helper)
    with compiler._verified_nw02_executable(exe, path, expected_hash=helper_sha, command=call):
        pass
    _check_private(path, helper_sha)


def _check_private(path, expected):
    exe = path / MEMBER
    st = exe.lstat()
    require(path.resolve(strict=True) == path and exe.resolve(strict=True) == exe
            and stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and 0 < st.st_size <= MAX_EXPANDED
            and _hash(exe.read_bytes()) == expected, "changed NW-02 private helper")


def _receive(origin, token, end, *, wait):
    discovery_end = min(end, time.monotonic() + 30) if wait else end
    api = wait_oracle.Api(origin.repository, token, discovery_end, hard_io=True)
    provider = _provider(api, origin, wait=wait)
    api = candidate_receipt.GitHubAPI(origin.repository, token, expires=end)
    with api.open(f"/actions/artifacts/{provider.artifact}/zip") as response:
        raw = _read_archive(response, provider, end=end)
    return _admitted_bytes(raw, provider, _hash((ROOT / TOOLCHAIN).read_bytes())), provider


def _worker(mode, scratch, end, request):
    path = _private_path(scratch)
    if mode == "retire":
        _check_private(path, request["helper_sha256"])
        # Never rmtree unknown files: there is only one private executable.
        (path / MEMBER).unlink()
        path.rmdir()
        return
    require((mode != "admit" or sys.platform == "win32") and
            os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("GITHUB_JOB") == ("windows-whole-film-proof" if mode == "admit" else "ci-verdict"),
            "wrong NW-02 hosted owner")
    plan = json.loads(os.environ["PLAN"])
    product_plan.check(plan)
    require(selected(plan, current=True), "NW-02 helper not selected by current plan")
    origin = Origin.from_env(plan)
    token = os.environ.pop("GH_TOKEN")
    os.environ.pop("GITHUB_TOKEN", None)
    call = _command(end)
    _checkout(origin, call)
    (helper, tools, helper_sha), provider = _receive(origin, token, end, wait=mode == "admit")
    claim = _claim(provider, helper_sha)
    if mode == "verify":
        _verify_claim(claim, request)
    else:
        import nw03_compiler as compiler
        _active_tools(tools, call, compiler=compiler)
        _stage(helper, helper_sha, path, call, compiler=compiler)
    _checkout(origin, call)
    require(time.monotonic() < end, "NW-02 owned envelope exhausted")
    return claim if mode == "admit" else None


def _owned(mode, owner, job_end, scratch, request, *, work, plan=None):
    """Create no extra job timer: lend only time inside the existing owner."""
    cleanup = min(owner.cleanup, 20)
    # The final verifier is the existing Linux job, not the Windows builder.
    clock = time.monotonic if mode == "verify" else owner.clock
    remaining = min(work, owner.work_end - clock())
    hard_end = min(owner.hard_end, owner.work_end + cleanup, job_end)
    env = runner_budget.child_environment(1)
    if plan is not None:
        env["PLAN"] = json.dumps(plan, separators=(",", ":"))
    env["NW02_CUSTODY_REQUEST"] = json.dumps(request, separators=(",", ":"))
    name = f"nw02-release-helper/{mode}"
    worker = [sys.executable, "-I", str(Path(__file__).resolve()), mode, str(scratch)]
    if mode == "verify":
        bounded = linux_owned.LinuxOwner(remaining, cleanup, hard_end=hard_end)
        command = linux_owned.Command(name, [*worker, repr(bounded.work_end)],
                                     ROOT, env, remaining, deadline=bounded.work_end)
        bounded.run([command], workers=1)
        return None
    bounded = runner_budget.OwnedBuilds(remaining, 30, work, cleanup,
                                        clock=clock, hard_end=hard_end)
    stdout = bytearray()

    def capture(chunk):
        require(len(stdout) + len(chunk) <= MAX_JSON, "oversized NW-02 owned response")
        stdout.extend(chunk)

    bounded.call(name, bounded.family(), [*worker, repr(bounded.work_end)], cwd=ROOT,
                 env=env, phase="build", emit=capture)
    require(bounded.clock() < bounded.work_end, "NW-02 operation retired after its work deadline")
    if mode != "retire":
        return _json(stdout)
    require(not stdout, "unexpected NW-02 retirement receipt")


def admit(plan, *, current, owner, job_end, scratch):
    """Return no lease for the stock unselected route; selected errors escape."""
    if not selected(plan, current=current):
        return None
    return _owned("admit", owner, job_end, scratch, {}, work=150, plan=plan)


def verify(plan, claimed, *, current, owner, job_end, scratch):
    """Separately look up/download the provider with no producer discovery grace."""
    if not selected(plan, current=current):
        require(claimed is None, "unexpected helper receipt on a stock route")
        return None
    require(type(claimed) is dict, "selected NW-02 provider has no consumer receipt")
    return _owned("verify", owner, job_end, scratch, claimed, work=60, plan=plan)


def retire(claim, *, owner, job_end, scratch):
    """Call after proof children retire; failure blocks the enclosing receipt."""
    _owned("retire", owner, job_end, scratch, claim, work=150)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("admit", "verify", "retire"))
    parser.add_argument("scratch", type=Path)
    parser.add_argument("end", type=float)
    args = parser.parse_args()
    require(math.isfinite(args.end) and time.monotonic() < args.end, "expired NW-02 owned worker")
    try:
        result = _worker(args.mode, args.scratch, args.end, _json(os.environ.pop("NW02_CUSTODY_REQUEST").encode()))
    except (ValueError, KeyError, OSError) as exc:
        # Keep the first meaningful failure, but never render transport headers.
        sys.exit(f"NW-02 {args.mode}: {type(exc).__name__}: {exc}")
    if result is not None:
        print(json.dumps(result, sort_keys=True))
