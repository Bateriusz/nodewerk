"""Temporary, manual-only #389 shadow of stock NW-02 predecessor custody."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
from ci import (linux_owned, nw02_release_helper as custody,
                product_plan, runner_budget, wait_oracle)

PICK = "nw02_release_helper_observation"
EXPECTED = "nw02_release_helper_expected"
TOKEN = "NW02_OBSERVATION_TOKEN"
REQUEST = "NW02_OBSERVATION_REQUEST"
FIELD = "nw02_release_helper_shadow"
MODE = "nw02-release-helper-shadow.v1"
WORKFLOW = ".github/workflows/ci.yml"
PROOF_JOB = "windows-whole-film-proof"
VERIFIER_JOB = "ci-verdict"
PROOF_STEP = "Execute bounded neutral closed-section precision cases on Common"
PUBLISH_STEP = "Publish bounded closed-section evidence"
PUBLICATION = "NW02 shadow publication "
LOG_MARK = "NW02_SHADOW_V1 "
LOG_CAP = 16 * 1024**2
PROOF_ZIP_CAP = 32 * 1024**2
PROOF_EXPANDED_CAP = 64 * 1024**2
PROOF_JSON_CAP = 512 * 1024
CLEANUP = 20.
WIN_WORK = 150.
LINUX_WORK = 60.
PROBE_WORK = 12.
# The Windows job has a real 30-minute cap. The verifier's Actions default
# is greater; use a strictly narrower local ceiling, not a workflow change.
JOB_CEILING = 30 * 60
SKEW = 6.
STOCK_INPUTS = {
    "native_production_workers": "auto",
    "film_build_workers": "auto",
    "native_build_jobs": "auto",
    "film_build_jobs": "auto",
    "film_toolchain_setup": "default",
    "studio_digest_helper": "default",
}
SOURCE_REF = re.compile(r"refs/heads/[A-Za-z0-9._/-]{1,200}")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
NUM = re.compile(r"[1-9][0-9]{0,19}")
NO_CHILD_CREDENTIALS = {
    TOKEN, "GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_URL",
}
require = custody.require


@dataclass(frozen=True)
class Intent:
    pr: int
    branch_ref: str
    head_sha: str
    base_sha: str


@dataclass(frozen=True)
class Publication:
    identifier: int
    archive: str
    payload: str
    name: str
    proof_step: int
    upload_step: int
    publication_step: int


def take_token():
    """Scope the token to an explicit variable before any caller subprocess."""
    token = os.environ.pop(TOKEN, "")
    if token:
        for name in NO_CHILD_CREDENTIALS:
            os.environ.pop(name, None)
    return token


def _small_json(raw, maximum):
    def pairs(xs):
        result = dict(xs)
        require(len(result) == len(xs), "duplicate NW-02 shadow JSON key")
        return result

    require(0 < len(raw) <= maximum, "invalid NW-02 shadow JSON size")
    result = json.loads(raw, object_pairs_hook=pairs)
    require(type(result) is dict, "invalid NW-02 shadow JSON shape")
    return result


def _branch_ok(s):
    if not isinstance(s, str) or not SOURCE_REF.fullmatch(s):
        return False
    branch = s.removeprefix("refs/heads/")
    return (branch != "main" and ".." not in branch and not branch.endswith(".")
            and all(part and not part.startswith(".") and not part.endswith(".lock")
                    for part in branch.split("/")))


def intent_from_event(event, env):
    """The independently entered payload, not a reflection of the runtime H."""
    inputs = {} if event is None else event.get("inputs")
    if inputs is None:
        inputs = {}
    require(type(inputs) is dict, "invalid NW-02 shadow event inputs")
    flag, expected = inputs.get(PICK, "false"), inputs.get(EXPECTED, "")
    require((type(flag) is bool or (type(flag) is str and flag in ("false", "true")))
            and type(expected) is str, "invalid NW-02 shadow selection")
    if flag is False or flag == "false":
        require(not expected, "NW-02 shadow intent without a selected observation")
        return None
    wire = _small_json(expected.encode("utf-8"), 512)
    require(set(wire) == {"pr", "branch_ref", "head_sha", "base_sha"}
            and type(wire["pr"]) is int and 0 < wire["pr"] < 10**12
            and _branch_ok(wire["branch_ref"])
            and all(type(wire[k]) is str and custody.REV.fullmatch(wire[k])
                    for k in ("head_sha", "base_sha"))
            and wire["head_sha"] != wire["base_sha"], "invalid NW-02 shadow intent")
    wanted = Intent(**wire)
    repo = env.get("GITHUB_REPOSITORY", "")
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and NUM.fullmatch(env.get("GITHUB_RUN_ID", ""))
            and REPO.fullmatch(repo)
            and type(event.get("repository")) is dict
            and event["repository"].get("full_name") == repo
            and event.get("ref") in (wanted.branch_ref, wanted.branch_ref.removeprefix("refs/heads/"))
            and env.get("GITHUB_REF") == wanted.branch_ref
            and env.get("GITHUB_SHA") == wanted.head_sha
            and env.get("GITHUB_WORKFLOW_REF") == f"{repo}/{WORKFLOW}@{wanted.branch_ref}"
            and env.get("GITHUB_WORKFLOW_SHA") == wanted.head_sha,
            "NW-02 shadow event, workflow, intent or attempt mismatch")
    require(set(inputs).issubset({PICK, EXPECTED, *STOCK_INPUTS})
            and all(inputs.get(k, v) == v for k, v in STOCK_INPUTS.items()),
            "NW-02 shadow requires default direct CI dispatch inputs")
    return wanted


def _event():
    # The provider event, parsed through the ordinary CI source selector.
    # Only the small separately entered intent has the extra size/schema bound.
    return product_plan.runner_event()


def _select(plan, token):
    wanted = intent_from_event(_event(), os.environ)
    if wanted is None:
        require(not token, "unexpected unselected NW-02 shadow credential")
        return None
    require(bool(token) and not any(ch in token for ch in "\r\n")
            and plan["event"] == "workflow_dispatch" and plan["delivery"] == "none"
            and plan["revision"] == wanted.head_sha
            and plan.get("section_loft_proof") is False
            and custody.selected(plan, current=True),
            "NW-02 shadow request does not select eligible stock plan roles")
    return wanted


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_METADATA = re.compile(r"/(?:git/ref/heads/[A-Za-z0-9._/-]{1,200}|pulls/[1-9][0-9]{0,19}|"
                       r"actions/(?:runs|artifacts)/[1-9][0-9]{0,19})")
_ARCHIVE = re.compile(r"/actions/artifacts/[1-9][0-9]{0,19}/zip")
_STEP_LOG = re.compile(r"/actions/jobs/[1-9][0-9]{0,19}/steps/[1-9][0-9]{0,19}/logs")
_STEP_API_VERSION = "2026-03-10"
_STORAGE = re.compile(r"(?:[a-z0-9-]+\.)+(?:actions\.githubusercontent\.com|blob\.core\.windows\.net)")
LOG_CLOCK = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z) (.*)")


class _BoundedProvider:
    """One explicit, tokenless storage hop; metadata never follows redirects."""

    def __init__(self, repo, token, *, expires, opener=None):
        require(bool(REPO.fullmatch(repo)) and bool(token) and not any(ch in token for ch in "\r\n"),
                "invalid NW-02 shadow API authority")
        self.repo, self._token, self.expires = repo, token, expires
        self._opener = opener or build_opener(_NoRedirect())

    def _time(self):
        remaining = self.expires - time.monotonic()
        require(remaining > 0, "NW-02 shadow provider metadata deadline")
        return min(12., remaining)

    def _official(self, path):
        headers = {
            "Authorization": "Bearer " + self._token,
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache, no-store",
            "User-Agent": "nodewerk-nw02-shadow",
        }
        if _STEP_LOG.fullmatch(path):
            headers["X-GitHub-Api-Version"] = _STEP_API_VERSION
        return Request(f"https://api.github.com/repos/{self.repo}{path}", headers=headers, method="GET")

    def get(self, path):
        require(_METADATA.fullmatch(path), "invalid NW-02 shadow metadata route")
        # NoRedirect converts redirect responses into HTTPError and never
        # issues another request, including a same-origin redirect.
        with self._opener.open(self._official(path), timeout=self._time()) as response:
            require(response.code == 200 and response.headers.get("Age", "0") == "0",
                    "NW-02 shadow metadata was not a fresh provider response")
            raw = response.read(2 * 1024**2 + 1)
        self._time()
        return _small_json(raw, 2 * 1024**2)

    def download(self, path):
        require(_ARCHIVE.fullmatch(path) or _STEP_LOG.fullmatch(path),
                "invalid NW-02 shadow binary route")
        try:
            response = self._opener.open(self._official(path), timeout=self._time())
        except HTTPError as exc:
            with exc:
                locations = exc.headers.get_all("Location", [])
                require(exc.code == 302 and len(locations) == 1,
                        "NW-02 shadow binary provider did not return one authorized hop")
                target = locations[0]
        else:
            response.close()
            raise ValueError("NW-02 shadow binary provider did not return one authorized hop")
        u = urlsplit(target)
        require(0 < len(target) <= 8192 and all(0x20 < ord(ch) < 0x7f for ch in target)
                and u.scheme == "https" and u.hostname and u.netloc == u.hostname
                and not u.fragment and u.path.startswith("/")
                and (u.hostname in {"api.github.com", "github.com", "actions.githubusercontent.com"}
                     or _STORAGE.fullmatch(u.hostname)),
                "invalid NW-02 shadow storage hop")
        # Fresh Request: no Authorization, cookie, proxy header or provider
        # metadata is copied, even when the Location is same-origin.
        req = Request(target, headers={"User-Agent": "nodewerk-nw02-shadow"}, method="GET")
        response = self._opener.open(req, timeout=self._time())
        if response.code != 200:
            response.close()
            raise ValueError("NW-02 shadow storage hop did not end in a payload")
        return response


def _bounded_body(response, end, cap):
    raw = bytearray()
    while True:
        require(time.monotonic() < end, "NW-02 shadow transfer deadline")
        block = response.read(custody.BLOCK)
        require(time.monotonic() < end and len(raw) + len(block) <= cap,
                "NW-02 shadow transfer exceeds its deadline or byte cap")
        if not block:
            break
        raw.extend(block)
    require(bool(raw), "missing NW-02 shadow provider response body")
    return bytes(raw)


def _provider(api, origin, end, *, wait):
    # The stock wait_oracle hard metadata worker disallows redirects.
    ready_end = min(end, time.monotonic() + 30.) if wait else end
    return custody._provider(wait_oracle.Api(origin.repository, api._token, ready_end,
                           hard_io=True), origin, wait=wait)


def _receive(api, origin, end, *, wait):
    provider = _provider(api, origin, end, wait=wait)
    with api.download(f"/actions/artifacts/{provider.artifact}/zip") as response:
        raw = custody._read_archive(response, provider, end=end)
    return (custody._admitted_bytes(raw, provider, custody._hash((ROOT / custody.TOOLCHAIN).read_bytes())),
            provider)


def _refs(api, wanted, *, require_pr):
    def check(ref, expected):
        path = "/git/ref/" + quote(ref.removeprefix("refs/"), safe="/")
        fact = api.get(path)
        obj = fact.get("object")
        require(fact.get("ref") == ref and type(obj) is dict and obj.get("type") == "commit"
                and obj.get("sha") == expected, "NW-02 shadow provider ref moved")

    check("refs/heads/main", wanted.base_sha)
    check(wanted.branch_ref, wanted.head_sha)
    if require_pr:
        pr = api.get(f"/pulls/{wanted.pr}")
        base, head = pr["base"], pr["head"]
        repo = api.repo
        require(pr.get("state") == "open" and pr.get("number") == wanted.pr
                and base["repo"]["full_name"] == head["repo"]["full_name"] == repo
                and base["ref"] == "main" and base["sha"] == wanted.base_sha
                and "refs/heads/" + head["ref"] == wanted.branch_ref
                and head["sha"] == wanted.head_sha, "NW-02 shadow PR moved or is foreign")


def _checkout(plan, wanted, end):
    origin = custody.Origin.from_env(plan)
    call = custody._command(end)
    custody._checkout(origin, call)
    r = call("base", ["git", "merge-base", "--is-ancestor", wanted.base_sha, wanted.head_sha],
             cwd=ROOT, timeout=6)
    require(r.returncode == 0, "NW-02 shadow base is not carried by the checkout")
    return origin


def _provider_origin(api, origin, wanted):
    row = api.get(f"/actions/runs/{origin.run}")
    require(row.get("id") == origin.run and type(row.get("run_attempt")) is int
            and row["run_attempt"] == 1 and row.get("event") == "workflow_dispatch"
            and row.get("path") == WORKFLOW and row.get("head_sha") == wanted.head_sha
            and row.get("head_branch") == wanted.branch_ref.removeprefix("refs/heads/")
            and row.get("repository", {}).get("full_name") == origin.repository
            and row.get("head_repository", {}).get("full_name") == origin.repository
            and row.get("status") == "in_progress" and row.get("conclusion") is None,
            "NW-02 shadow Actions run or attempt differs")


def _role(jobs, origin, name, *, completed):
    rows = [r for r in jobs if r.get("name") == name]
    require(len(rows) == 1, "missing or duplicate NW-02 shadow role")
    row, = rows
    target = ("completed", "success") if completed else ("in_progress", None)
    require(row.get("run_id") == origin.run and type(row.get("run_attempt")) is int
            and row["run_attempt"] == 1 and row.get("head_sha") == origin.provider_head
            and type(row.get("id")) is int and row["id"] > 0
            and (row.get("status"), row.get("conclusion")) == target,
            "NW-02 shadow exact role is foreign or not successful")
    return row


def _started(job, provider_clock, mono):
    stamp = job.get("started_at", "")
    require(type(stamp) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp)
            and type(provider_clock) in (float, int) and math.isfinite(provider_clock),
            "NW-02 shadow job has no trusted start clock")
    start = datetime.fromisoformat(stamp).timestamp()
    require(start <= provider_clock and provider_clock - start < JOB_CEILING,
            "NW-02 shadow job has no remaining admitted window")
    return mono + start + JOB_CEILING - max(provider_clock, time.time() + SKEW)


def _step(job, name):
    rows = job.get("steps")
    require(type(rows) is list and bool(rows)
            and all(type(s) is dict and type(s.get("number")) is int
                    and 0 < s["number"] < 10**20 for s in rows),
            "invalid NW-02 shadow provider step inventory")
    require(len({s["number"] for s in rows}) == len(rows), "duplicate NW-02 shadow provider step number")
    hits = [s for s in rows if s.get("name") == name]
    require(len(hits) == 1 and hits[0].get("status") == "completed"
            and hits[0].get("conclusion") == "success", "NW-02 shadow proof step did not pass")
    return hits[0]["number"]


def _publication(job, plan, claim):
    stamp = product_plan.digest(claim)
    observed = _step(job, PROOF_STEP)
    published = _step(job, PUBLISH_STEP)
    rows = [s for s in job.get("steps", []) if str(s.get("name", "")).startswith(PUBLICATION)]
    require(len(rows) == 1, "missing or duplicate NW-02 shadow publication marker")
    mark, = rows
    parts = mark["name"].removeprefix(PUBLICATION).split(" ")
    attested = _step(job, mark["name"])
    require(len(parts) == 4 and parts[0] == stamp and NUM.fullmatch(parts[1])
            and all(custody.SHA.fullmatch(x) for x in parts[2:])
            and observed < published < attested,
            "NW-02 shadow publication does not bind proof, receipt and upload")
    return Publication(int(parts[1]), parts[2], parts[3],
                       f'section-loft-bounded-{plan["revision"]}-1', observed, published, attested)


def _log_evidence(raw, expected_custody, received):
    """Use provider-ordered records of the exact selected proof step."""
    base, whole = product_plan.digest(expected_custody), product_plan.digest(received)
    expected = [
        re.compile(r"RETIRED CI nw02-shadow/admit exit=0 elapsed=[0-9]+\.[0-9]{3}s"),
        re.compile(re.escape(LOG_MARK + "golden " + base)),
        re.compile(r"RETIRED CI nw02-shadow/retire exit=0 elapsed=[0-9]+\.[0-9]{3}s"),
        re.compile(re.escape(LOG_MARK + "retired " + base)),
        re.compile(re.escape(LOG_MARK + "complete " + whole)),
    ]
    seen = []
    for line in raw.decode("utf-8", "strict").splitlines():
        # A cropped/redacted/malformed timestamp on a participating marker is
        # a failure, even if an otherwise valid matching marker also occurs.
        if not (LOG_MARK in line or "RETIRED CI nw02-shadow/admit " in line
                or "RETIRED CI nw02-shadow/retire " in line):
            continue
        row = LOG_CLOCK.fullmatch(line)
        require(row is not None, "NW-02 shadow provider marker lacks an exact UTC record")
        ts, record = row.groups()
        require(len(seen) < len(expected) and bool(expected[len(seen)].fullmatch(record)),
                "NW-02 shadow provider marker is foreign, redacted, duplicate or out of order")
        observed = datetime.fromisoformat(ts)
        require(not seen or observed >= seen[-1], "NW-02 shadow provider marker UTC order differs")
        seen.append(observed)
    require(len(seen) == len(expected), "missing or truncated NW-02 shadow provider chronology")


def _proof_logs(api, consumer, marker, expected, received, end):
    number = _step(consumer, PROOF_STEP)
    require(type(marker.proof_step) is int and number == marker.proof_step and type(consumer.get("id")) is int
            and 0 < consumer["id"] < 10**20,
            "NW-02 shadow proof step number or owner crossed its publication witness")
    # The job ID was independently authenticated to this run/attempt.
    # No whole-job fallback: that would allow other steps to supply markers.
    with api.download(f'/actions/jobs/{consumer["id"]}/steps/{number}/logs') as logs:
        _log_evidence(_bounded_body(logs, end, LOG_CAP), expected, received)


def _artifact(api, origin, wanted, marker):
    ident, arch, name = marker.identifier, marker.archive, marker.name
    artifact = api.get(f"/actions/artifacts/{ident}")
    run = artifact.get("workflow_run")
    require(artifact.get("id") == ident and artifact.get("name") == name
            and artifact.get("expired") is False and artifact.get("digest") == "sha256:" + arch
            and type(artifact.get("size_in_bytes")) is int
            and 0 < artifact["size_in_bytes"] <= PROOF_ZIP_CAP
            and type(run) is dict and run.get("id") == origin.run and run.get("head_sha") == wanted.head_sha
            and run.get("head_branch") == wanted.branch_ref.removeprefix("refs/heads/"),
            "foreign NW-02 shadow original bounded proof artifact")
    return artifact["size_in_bytes"]


def _sealed_original(api, origin, wanted, marker, claim, end):
    size = _artifact(api, origin, wanted, marker)
    ident, arch, payload = marker.identifier, marker.archive, marker.payload
    with api.download(f"/actions/artifacts/{ident}/zip") as response:
        raw = _bounded_body(response, end, size)
    require(len(raw) == size and hashlib.sha256(raw).hexdigest() == arch,
            "NW-02 shadow original bounded proof archive bytes differ")
    with ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        names = {i.filename for i in members}
        require(2 < len(names) == len(members) <= 32 and {"receipt.json", "ci-payload.json"} <= names
                and sum(i.file_size for i in members) <= PROOF_EXPANDED_CAP
                and all(i.filename == i.orig_filename and re.fullmatch(r"[a-z0-9_.-]+", i.filename)
                        and not i.filename.startswith(".") and i.file_size > 0
                        and i.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                        and stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
                        and not i.flag_bits & 1 for i in members),
                "invalid NW-02 shadow bounded proof archive inventory")
        files, content = {}, {}
        for item in members:
            require(time.monotonic() < end, "NW-02 shadow bounded proof ZIP deadline")
            if item.filename in ("receipt.json", "ci-payload.json"):
                require(item.file_size <= PROOF_JSON_CAP, "oversized NW-02 shadow sealed proof JSON")
            with archive.open(item) as file:
                data = _bounded_body(file, end, item.file_size)
            require(len(data) == item.file_size, "NW-02 shadow bounded proof member size differs")
            if item.filename != "ci-payload.json":
                files[item.filename] = hashlib.sha256(data).hexdigest()
            if item.filename in ("receipt.json", "ci-payload.json"):
                content[item.filename] = _small_json(data, PROOF_JSON_CAP)
    manifest = {"version": 1, "source": origin.source, "tree": origin.tree, "plan": origin.plan,
                "configuration": product_plan.BOUNDED_LOFT_ROLE, "files": files,
                "run": str(origin.run), "attempt": "1"}
    require(product_plan.digest(content["ci-payload.json"]) == product_plan.digest(manifest) == payload
            and product_plan.digest(content["receipt.json"].get(FIELD)) == product_plan.digest(claim),
            "NW-02 shadow original uploaded proof has a foreign sealed receipt")
    return size


def _pair(jobs, origin):
    return (_role(jobs, origin, custody.PRODUCER, completed=True),
            _role(jobs, origin, PROOF_JOB, completed=True))


def _provider_from_inventory(api, origin, jobs, end):
    class FixedInventory:
        def __init__(self):
            self.end = end
        def jobs(self, run, attempt):
            require(run == origin.run and attempt == 1, "foreign NW-02 shadow closing inventory")
            return jobs
        def get(self, path, *, allow_missing=False):
            # Missing or retired artifacts are failures at the closing join,
            # even if discovery would have allowed pending initial upload.
            return api.get(path)

    return custody._provider(FixedInventory(), origin, wait=False)


def _near_close(api, origin, wanted, plan, role, pair, received, provider, marker, size, end):
    # Re-observe the live exact attempt and both completed roles after all
    # downloads. Do not rely on the earlier discovery or a later reseal.
    _provider_origin(api, origin, wanted)
    mapi = wait_oracle.Api(origin.repository, api._token, end, provider_clock=True)
    verdict, jobs, deadline = _probe_job(mapi, origin, VERIFIER_JOB)
    end = min(end, deadline - CLEANUP)
    api.expires = end
    fresh_pair = _pair(jobs, origin)
    require(verdict["id"] == role["id"] and end > time.monotonic()
            and tuple(row["id"] for row in fresh_pair) == tuple(row["id"] for row in pair)
            and _publication(fresh_pair[1], plan, received) == marker,
            "stale or changed NW-02 shadow near-close role or upload")
    # Use this same fresh inventory for marker provenance, not another job
    # lookup with a different attempt or producer. The metadata fetch is fresh.
    producer = _provider_from_inventory(api, origin, jobs, end)
    require(producer == provider and producer.job == fresh_pair[0]["id"]
            and _artifact(api, origin, wanted, marker) == size,
            "stale or changed NW-02 shadow near-close stock producer or archive")
    _refs(api, wanted, require_pr=True)
    _checkout(plan, wanted, end)
    _provider_origin(api, origin, wanted)
    require(time.monotonic() < end, "NW-02 shadow near-close exceeded its inherited cutoff")


def _scratch(path):
    if not path.is_absolute():
        raise ValueError("NW-02 shadow scratch is not absolute")
    custody._private_path(path)
    return path


def _put(path, value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(len(data) <= custody.MAX_JSON, "NW-02 shadow result exceeds fixed capacity")
    with path.open("xb") as file:
        file.write(data)


def _get(path):
    require(path.is_file() and not path.is_symlink() and path.resolve(strict=True) == path,
            "NW-02 shadow result is not private")
    with path.open("rb") as file:
        return _small_json(file.read(custody.MAX_JSON + 1), custody.MAX_JSON)


def _private_env(plan, request, token):
    env = runner_budget.child_environment(1)
    for k in NO_CHILD_CREDENTIALS:
        env.pop(k, None)
    env["PLAN"] = json.dumps(plan, separators=(",", ":"))
    env[REQUEST] = json.dumps(request, separators=(",", ":"), allow_nan=False)
    if token:
        env[TOKEN] = token
    return env


def _probe_job(mapi, origin, name):
    jobs = mapi.jobs(origin.run, 1)
    role = _role(jobs, origin, name, completed=False)
    return role, jobs, _started(role, mapi.server_now, time.monotonic())


def _exact_prime_tool_receipt(report, tools):
    measured = {k: tools[k] for k in (custody.TOOLS[0], custody.TOOLS[1], custody.TOOLS[2])}
    require(type(report) is dict and report == measured,
            "NW-02 shadow admitted pinned tool receipt differs from provider")


def _whole_claim(intent, provider, digest, measured, consumer):
    return {"mode": MODE, "intent": asdict(intent), "custody": custody._claim(provider, digest),
            "tools": measured, "consumer": consumer, "golden": True}


def _worker(phase, scratch, end):
    token = take_token()
    for k in NO_CHILD_CREDENTIALS:
        os.environ.pop(k, None)
    request = _small_json(os.environ.pop(REQUEST).encode(), custody.MAX_JSON)
    require(math.isfinite(end) and time.monotonic() < end, "NW-02 shadow expired at admission")
    _scratch(scratch)
    if phase == "retire":
        require(not token, "unexpected NW-02 retirement credential")
        custody._worker("retire", scratch, end, request)
        require(not os.path.lexists(scratch / custody.PRIVATE), "NW-02 shadow retirement left a private member")
        return
    plan = _small_json(os.environ["PLAN"].encode(), 1024**2)
    product_plan.check(plan)
    wanted = _select(plan, token)
    require(wanted is not None, "NW-02 shadow worker is not selected")
    origin = _checkout(plan, wanted, end)
    api = _BoundedProvider(origin.repository, token, expires=end)
    if phase == "planner":
        require(os.environ.get("GITHUB_JOB") == "plan", "foreign NW-02 shadow planner")
        _refs(api, wanted, require_pr=True)
        require(time.monotonic() < end, "NW-02 shadow planner expired")
        return
    windows = phase in ("windows-probe", "admit", "windows-finish")
    job = PROOF_JOB if windows else VERIFIER_JOB
    require(os.environ.get("GITHUB_JOB") == job and sys.platform == ("win32" if windows else "linux"),
            "foreign NW-02 shadow owner")
    _provider_origin(api, origin, wanted)
    mapi = wait_oracle.Api(origin.repository, token, end, provider_clock=True)
    role, jobs, job_end = _probe_job(mapi, origin, job)
    end = min(end, job_end - CLEANUP)
    api.expires = end
    require(time.monotonic() < end, "NW-02 shadow job window expired")
    # Windows has contents:read and actions:read, not pull-requests:read.
    # Check provider ref facts independently using its unchanged privileges.
    # Both the planner and the verifier also check authoritative PR metadata.
    _refs(api, wanted, require_pr=not windows)
    if phase in ("windows-probe", "linux-probe"):
        _put(scratch / "probe.json", {"job": role["id"], "hard_end": job_end})
        return
    require(request.get("job") == role["id"], "NW-02 shadow owner changed")
    if phase == "windows-finish":
        # Fresh provider facts before the complete admission/retirement result.
        require(not os.path.lexists(custody._private_path(scratch)),
                "NW-02 shadow helper reappeared after retirement")
        require(time.monotonic() < end, "NW-02 shadow recheck exceeded inherited window")
        return
    (helper, tools, digest), provider = _receive(api, origin, end, wait=windows)
    # From here, no tool/probe process inherits a GitHub token. The scoped
    # Python API client remains local and supplies only provider GETs.
    call = custody._command(end)
    if windows:
        import nw03_compiler as compiler
        custody._active_tools(tools, call, compiler=compiler)
        custody._stage(helper, digest, custody._private_path(scratch), call, compiler=compiler)
        measured = {k: tools[k] for k in (custody.TOOLS[0], custody.TOOLS[1], custody.TOOLS[2])}
        _exact_prime_tool_receipt(measured, tools)
        report = _whole_claim(wanted, provider, digest, measured, role["id"])
    else:
        pair = _pair(jobs, origin)
        require(pair[0]["id"] == provider.job, "NW-02 shadow producer role differs from original archive")
        consumer = pair[1]
        received = request["claim"]
        measured = received["tools"]
        _exact_prime_tool_receipt(measured, tools)
        expected = _whole_claim(wanted, provider, digest, measured, consumer["id"])
        _check_complete_claim(received, expected)
        marker = _publication(consumer, plan, received)
        _proof_logs(api, consumer, marker, expected, received, end)
        size = _sealed_original(api, origin, wanted, marker, received, end)
        _near_close(api, origin, wanted, plan, role, pair, received, provider, marker, size, end)
        return
    _refs(api, wanted, require_pr=not windows)
    _checkout(plan, wanted, end)
    require(time.monotonic() < end, "NW-02 shadow worker exceeded inherited window")
    _put(scratch / "observation.json", report)


def _check_complete_claim(received, expected):
    require(type(received) is dict and set(received) == {*expected, "retired", "timing"}
            and received["retired"] is True, "missing complete retiring NW-02 shadow observation")
    custody._verify_claim(expected, {k: received[k] for k in expected})
    timing = received["timing"]
    require(type(timing) is dict and set(timing) == {"probe_s", "admit_s", "retire_s", "finish_s"}
            and all(type(s) in (int, float) and math.isfinite(s) and 0 <= s <= WIN_WORK
                    for s in timing.values()) and sum(timing.values()) <= WIN_WORK + CLEANUP,
            "invalid NW-02 shadow observation timings")


def _make_scratch():
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(root.is_dir() and not root.is_relative_to(ROOT), "foreign NW-02 shadow runner scratch")
    return _scratch(Path(tempfile.mkdtemp(prefix="loft-nw02-shadow-", dir=root)).resolve(strict=True))


def _command(phase, scratch, cutoff):
    return [sys.executable, "-I", str(Path(__file__).resolve()), phase, str(scratch), repr(cutoff)]


def _windows(phase, plan, scratch, work_end, hard_end, token, request):
    now = time.monotonic()
    work = min(work_end, hard_end - CLEANUP) - now
    require(work > 0.05, "insufficient NW-02 Windows shadow window")
    owner = runner_budget.OwnedBuilds(work, work, work, CLEANUP, hard_end=hard_end)
    owner.call("nw02-shadow/" + phase, owner.family(), _command(phase, scratch, owner.work_end),
               cwd=ROOT, env=_private_env(plan, request, token), phase="build")


def _linux(phase, plan, scratch, work_end, hard_end, token, request):
    work = min(work_end, hard_end - CLEANUP) - time.monotonic()
    require(work > 0.05, "insufficient NW-02 Linux shadow window")
    owner = linux_owned.LinuxOwner(work, CLEANUP, hard_end=hard_end)
    name = "nw02-shadow/" + phase
    cmd = linux_owned.Command(name, _command(phase, scratch, owner.work_end), ROOT,
                              _private_env(plan, request, token), work, deadline=owner.work_end)
    owner.run([cmd], workers=1)


def _lease(scratch, caller_end):
    p = _get(scratch / "probe.json")
    require(set(p) == {"job", "hard_end"} and type(p["job"]) is int and p["job"] > 0
            and type(p["hard_end"]) is float and math.isfinite(p["hard_end"]),
            "invalid NW-02 shadow job lease")
    return p["job"], min(caller_end, p["hard_end"])


def plan_gate(plan, token):
    """The existing planner calls this unconditionally before publishing plan."""
    if _select(plan, token) is None:
        return
    scratch = _make_scratch()
    begin = time.monotonic()
    _linux("planner", plan, scratch, begin + 20., begin + 20. + CLEANUP, token, {})
    scratch.rmdir()


def observe_windows(plan, token, proof_owner):
    wanted = _select(plan, token)
    if wanted is None:
        return None
    require(proof_owner is not None and sys.platform == "win32", "NW-02 shadow has no stock proof owner")
    scratch = _make_scratch()
    began = time.monotonic()
    phase_work = min(proof_owner.work_end, began + WIN_WORK)
    phase_hard = min(proof_owner.hard_end, phase_work + CLEANUP)
    _windows("windows-probe", plan, scratch, min(phase_work, began + PROBE_WORK),
             min(phase_hard, began + PROBE_WORK + CLEANUP), token, {})
    after_probe = time.monotonic()
    job, phase_hard = _lease(scratch, phase_hard)
    _windows("admit", plan, scratch, phase_work, phase_hard, token, {"job": job})
    report = _get(scratch / "observation.json")
    require(report.get("consumer") == job and report.get("intent") == asdict(wanted)
            and custody.SHA.fullmatch(report["custody"]["helper_sha256"]),
            "foreign NW-02 Windows shadow report")
    after_admit = time.monotonic()
    work_digest = product_plan.digest(report)
    print(LOG_MARK + "golden " + work_digest, flush=True)
    # Retirement rehashes the exact helper; does not receive/forward tokens.
    _windows("retire", plan, scratch, phase_work, phase_hard, "",
             {"helper_sha256": report["custody"]["helper_sha256"]})
    require(not os.path.lexists(scratch / custody.PRIVATE), "NW-02 shadow helper still present after retirement")
    after_retire = time.monotonic()
    print(LOG_MARK + "retired " + work_digest, flush=True)
    _windows("windows-finish", plan, scratch, phase_work, phase_hard, token, {"job": job})
    done = time.monotonic()
    report.update(retired=True, timing={"probe_s": round(after_probe - began, 6),
        "admit_s": round(after_admit - after_probe, 6), "retire_s": round(after_retire - after_admit, 6),
        "finish_s": round(done - after_retire, 6)})
    _check_complete_claim(report, {k: v for k, v in report.items() if k not in ("retired", "timing")})
    (scratch / "probe.json").unlink()
    (scratch / "observation.json").unlink()
    scratch.rmdir()
    print("NW-02 shadow stock golden and owned retirement passed (no helper reuse).", flush=True)
    return report


def receive_linux(plan, token, *, present, claim):
    wanted = _select(plan, token)
    if wanted is None:
        require(not present, "unexpected NW-02 shadow claim on unselected stock route")
        return
    require(present and type(claim) is dict and claim.get("intent") == asdict(wanted),
            "missing or foreign sealed NW-02 shadow claim")
    scratch = _make_scratch()
    began = time.monotonic()
    phase_work, phase_hard = began + LINUX_WORK, began + LINUX_WORK + CLEANUP
    _linux("linux-probe", plan, scratch, began + PROBE_WORK,
           began + PROBE_WORK + CLEANUP, token, {})
    job, phase_hard = _lease(scratch, phase_hard)
    _linux("verify", plan, scratch, phase_work, phase_hard, token, {"job": job, "claim": claim})
    (scratch / "probe.json").unlink()
    scratch.rmdir()
    print("Independently verified original same-attempt NW-02 shadow custody (no timings claim).", flush=True)


def bind_completed_proof(observation):
    """Executed by the existing proof after the stock receipt is written."""
    require(os.environ.get("GITHUB_JOB") == PROOF_JOB and bool(os.environ.get("GITHUB_OUTPUT")),
            "foreign NW-02 shadow proof output owner")
    digest = product_plan.digest(observation)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        print("nw02_shadow_receipt=" + digest, file=file)
    print(LOG_MARK + "complete " + digest, flush=True)


def attest_upload(path):
    """Selected-only provider marker binds the existing upload outputs."""
    require(not take_token() and os.environ.get("GITHUB_JOB") == PROOF_JOB,
            "foreign NW-02 shadow upload marker owner")
    plan = _small_json(os.environ["PLAN"].encode(), 1024**2)
    product_plan.check(plan)
    want = intent_from_event(_event(), os.environ)
    require(want is not None and custody.selected(plan, current=True)
            and plan["revision"] == want.head_sha, "foreign NW-02 shadow upload marker plan")
    ident, archive, payload, stamp = (os.environ[f"NW02_{key}"] for key in
        ("PROOF_ARTIFACT_ID", "PROOF_ARCHIVE", "PROOF_PAYLOAD", "PROOF_RECEIPT"))
    require(NUM.fullmatch(ident) and all(custody.SHA.fullmatch(x) for x in (archive, payload, stamp)),
            "invalid NW-02 shadow authenticated upload arguments")
    with path.open("rb") as file:
        receipt = _small_json(file.read(PROOF_JSON_CAP + 1), PROOF_JSON_CAP)
    require(type(receipt.get(FIELD)) is dict and product_plan.digest(receipt[FIELD]) == stamp
            and receipt[FIELD].get("intent") == asdict(want) and receipt[FIELD].get("retired") is True
            and receipt.get("run") == os.environ.get("GITHUB_RUN_ID") and receipt.get("attempt") == "1",
            "NW-02 shadow uploaded receipt does not match the completed proof output")
    print("NW-02 shadow stock upload identity bound.", flush=True)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "attest-upload":
            attest_upload(Path(sys.argv[2]))
            sys.exit(0)
        require(len(sys.argv) == 4 and sys.argv[1] in {
            "planner", "windows-probe", "linux-probe", "admit", "verify", "retire", "windows-finish"},
            "invalid NW-02 shadow worker invocation")
        _worker(sys.argv[1], Path(sys.argv[2]), float(sys.argv[3]))
    except Exception as exc:
        # Never render an exception URL, request, token, or provider body.
        # Controlled validation errors carry only constant phase diagnostics.
        why = str(exc) if type(exc) is ValueError and str(exc).startswith(("NW-02 ", "foreign NW-02 ",
            "wrong NW-02 ", "invalid NW-02 ", "missing NW-02 ", "unexpected NW-02 ",
            "selected NW-02 ", "insufficient NW-02 ", "no NW-02 ")) else type(exc).__name__
        sys.exit(f"NW-02 shadow failed: {why}")
