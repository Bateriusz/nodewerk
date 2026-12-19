"""Detached R6 state-machine reference. There is deliberately no live adapter.

All input is local fixture data. Inert receipts neither expose the original
bytes nor grant a launch. The journal only models the required atomic API;
its shared RAM state is not a durable journal or restart/host qualification.
"""
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
import json
import math
from threading import Lock

import neutral_rgt1_receive_linux as r


class JournalModel:
    def __init__(self):
        self._lock = Lock()
        self._consumed = set()

    def consume(self, key):
        with self._lock:
            if key in self._consumed:
                return False
            self._consumed.add(key)
            return True


@dataclass(frozen=True)
class Snapshot:
    # Provider-verified and reviewer-frozen identities are independent inputs
    # to this model. Real endpoint / inventory verification is not implemented.
    synthetic: str
    roster_sha256: str
    source_sha256: str

    def __post_init__(self):
        r.need(r.hex_id(self.synthetic) and r.hex_id(self.roster_sha256, 64)
               and r.hex_id(self.source_sha256, 64), "r6-invalid-source-snapshot")


@dataclass(frozen=True)
class JobPage:
    # Fake, already-decoded attempt-specific listing. These fields must later
    # come from the trusted provider, including the complete pagination state.
    run: int
    attempt: int
    number: int
    total: int
    next_page: int | None
    rows: tuple


def require_sole_job(page, attempt, expected):
    # This route requires exactly one job. There can therefore be no second
    # page, and oversized, missing or inconsistent lists need no traversal.
    r.need(type(page) is JobPage and type(page.run) is int and page.run == attempt.run
           and type(page.attempt) is int and page.attempt == attempt.number
           and type(page.number) is int and page.number == 1
           and type(page.total) is int and page.total == 1
           and page.next_page is None and type(page.rows) is tuple and len(page.rows) == 1,
           "r6-incomplete-attempt-job-roster")
    job = page.rows[0]
    r.need(type(job) is dict and type(job.get("id")) is int and job["id"] == attempt.job
           and type(job.get("run_id")) is int and job["run_id"] == attempt.run
           and type(job.get("run_attempt")) is int and job["run_attempt"] == attempt.number
           and job == expected, "r6-foreign-attempt-job-roster")


def require_pull_authority(pull):
    # A fork can share the commit and main ref. Bind the destination too.
    r.need(type(pull) is dict and type(pull.get("number")) is int
           and pull["number"] == r.PR, "r6-invalid-pull-authority")
    for side in ("head", "base"):
        endpoint = pull.get(side)
        r.need(type(endpoint) is dict and type(endpoint.get("repo")) is dict
               and endpoint["repo"].get("full_name") == r.REPOSITORY,
               "r6-invalid-pull-authority")


class FixtureProvider:
    # Supply inert mappings and bytes only, no open calls or URLs.
    def __init__(self, clock, metadata, source, original, closing, *, jobs, times=(1, 2, 3)):
        self.clock = clock
        self.metadata, self.source = deepcopy(metadata), source
        self.original, self.closing = original, deepcopy(closing)
        self.jobs = deepcopy(jobs)
        self.times = tuple(times)
        self.calls = []
        r.need(type(self.original) is bytes and len(self.original) <= r.LIMIT,
               "r6-fixture-byte-bound")

    def exchange(self, stage, attempt):
        self.calls.append((stage, attempt.run, attempt.number, attempt.artifact))
        self.clock.advance_to(self.times[stage])
        return (deepcopy(self.metadata), self.source, deepcopy(self.jobs)) if stage == 0 else (
            BytesIO(self.original) if stage == 1 else deepcopy(self.closing))


def simulate(attempt, provider, journal, frozen, *, minimum_work):
    """Only direct intake rehearsal. No protocol from this function to a worker."""
    r.need(type(provider) is FixtureProvider and type(journal) is JournalModel
           and type(frozen) is Snapshot and type(attempt) is r.Attempt,
           "r6-no-admitted-inert-capability")
    r.need(type(minimum_work) in (float, int) and math.isfinite(minimum_work)
           and 0 < minimum_work < r.WORK_SECONDS, "r6-unbounded-work")
    key = (r.REPOSITORY, attempt.run, attempt.number, attempt.artifact)
    start = last = provider.clock()
    r.need(type(start) is r.ClockReading, "r6-unbounded-clock")
    acquisition_end = start.monotonic + r.ACQUISITION_SECONDS
    work_end = start.monotonic + r.WORK_SECONDS
    hard_end = work_end + r.RETIRE_SECONDS

    def check():
        nonlocal last
        now = provider.clock()
        r.need(type(now) is r.ClockReading and now.monotonic >= last.monotonic
               and now.utc >= last.utc
               and abs((now.utc-start.utc)-(now.monotonic-start.monotonic))
               <= now.error+start.error+1e-6, "r6-clock-discontinuity")
        r.need(now.monotonic < acquisition_end
               and work_end-now.monotonic > minimum_work, "r6-budget")
        last = now
        return now

    # Burn even failed attempts. Recreating the controller with the same
    # journal authority cannot reopen the reservation.
    check()
    r.need(journal.consume(key), "r6-attempt-consumed")
    check()
    facts, observed, jobs = provider.exchange(0, attempt)
    require_pull_authority(facts.get("pull"))
    require_sole_job(jobs, attempt, facts.get("job"))
    compact, head, base, pin, expiry = r.seal_read_facts(attempt, facts, check())
    r.need(facts["pull"].get("draft") is True and observed == frozen
           and compact["source_archive"]["sha256"] == frozen.source_sha256,
           "r6-stale-source-snapshot")
    from datetime import datetime
    # Provider step summaries truncate to whole seconds. Use the same
    # conservative upper edge as the stock log check, not the reported instant.
    upload_upper = datetime.fromisoformat(compact["steps"][-1][1]).timestamp() + 1

    def bounds():
        sample = check()
        r.need(upload_upper <= sample.utc-sample.error and sample.utc+sample.error < expiry,
               "r6-boundary-time")
        return sample

    bounds()
    with provider.exchange(1, attempt) as stream:
        bounds()
        raw = r.read_original(lambda: stream, pin)
    bounds()
    suffix = provider.exchange(2, attempt)
    r.need(type(suffix) is dict, "r6-stale-closing-snapshot")
    require_pull_authority(suffix.get("pull"))
    r.need(suffix.keys() == {"pull", "current_main", "source"}
           and suffix["source"] == frozen and suffix["pull"].get("draft") is True,
           "r6-stale-closing-snapshot")
    r.bind_candidate(attempt, suffix["pull"], suffix["current_main"], head, base)
    sample = bounds()
    sealed = json.dumps({"scope": "R6-inert-only", "authority": compact,
                         "synthetic": frozen.synthetic, "roster": frozen.roster_sha256,
                         "original": r.sha(raw), "observed": sample.monotonic},
                        sort_keys=True, allow_nan=False).encode()
    bounds()
    return r.LinuxBudget(r.sha(sealed), work_end, hard_end, rehearsal=True)
