"""N2-P.1: portable custody consistency, not a Windows supervisor or attestation.

The trusted test boundary supplies *two* observation capabilities and already
observed, ordered events. No worker-controlled JSON, PID lookup, clock, spawn,
pipe, timeout or job object is implemented here. Missing observations cannot pass.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json

from nw11_stock_child_receipt import Plan, Scope, ScoutCapture, SpawnObservation, U64, verify
from nw11_warp_scout_receipt import CAPABLE, inspect_receipt


@dataclass(frozen=True)
class Session:
    scope: Scope           # independently established E1.2 Scope
    job: object            # held job object identity, NOT the CI job number
    monitor: object        # distinct observation channels, not serialized names
    worker: object
    frequency: int


@dataclass(frozen=True)
class Event:
    session: Session
    channel: object
    phase: str
    qpc: int               # outer monotonic observation, including worker delivery
    record: object


@dataclass(frozen=True)
class Grant:
    token: object


@dataclass(frozen=True)
class Accounting:
    job: object
    total: int
    active: int
    pids: tuple[int, ...]  # complete active-ID list from the same quiescent job
    complete: bool


@dataclass(frozen=True)
class FreshJob:
    job: object
    kill_on_close: bool
    nonbreakaway: bool
    monitor_outside: bool


@dataclass(frozen=True, eq=False)
class Pair:
    process: object        # kernel object identity, not a numeric handle value
    thread: object         # original primary thread from the same direct return
    pid: int
    created: int


@dataclass(frozen=True)
class Spawn:
    role: str
    creator: object
    pair: Pair
    grant: object
    image_digest: str
    created_in_job: bool
    suspended: bool
    stdio_only: bool


@dataclass(frozen=True)
class Membership:
    duplicate_of: object   # object referred to by non-inherited monitor duplicate
    pid: int
    created: int
    job: object
    unsignaled: bool
    query_succeeded: bool
    member: bool
    permit: object


@dataclass(frozen=True)
class Release:
    pair: Pair
    permit: object
    previous_suspend_count: int
    call_qpc: int          # immediately before the single resume call on that pair


@dataclass(frozen=True)
class Exit:
    process: object        # retained real process object, never re-opened by PID
    code: int
    observed_qpc: int      # successful wait observed on the retained process


@dataclass(frozen=True)
class ScoutOutput:
    process: object
    capture: ScoutCapture
    receipt: bytes
    stdout_eof: bool
    stderr_eof: bool


@dataclass(frozen=True)
class StockOutput:
    process: object
    observed: SpawnObservation  # parent-owned actual launch and byte commitments
    stdout: bytes
    stderr: bytes
    report: bytes
    stdout_eof: bool
    stderr_eof: bool


@dataclass(frozen=True)
class StockStart:
    grant: object
    dispatch_qpc: int      # worker bracket sampled immediately before direct spawn


@dataclass(frozen=True)
class Seal:
    pass           # outside monitor observed all retirements, drains and closure


@dataclass(frozen=True)
class Timeout:
    pass           # independent watchdog fired; no further progress is admissible


@dataclass(frozen=True)
class Result:
    outcome: str
    stage: str
    cleanup: str


class Reject(ValueError):
    pass


def need(ok, what):
    if not ok:
        raise Reject(what)


def integer(x, low, high=U64):
    return type(x) is int and low <= x <= high


class _Track:
    def __init__(self, plan, session, events):
        self.p, self.s, self.events = plan, session, iter(events)
        self.phase, self.stage, self.now, self.limit = "scout", "setup", -1, None
        self.identities = []  # referenced kernel objects, permit and grant tokens
        self.live = set()     # Windows can reuse numerical PIDs after retirement
        self.births = set()

    def unique(self, *tokens):
        for token in tokens:
            need(token is not None and not any(token is old for old in self.identities),
                 "missing or reused object")
            self.identities.append(token)

    def take(self, kind, channel):
        self.stage = f"{self.phase}/{kind.__name__}"
        e = next(self.events, None)
        need(type(e) is Event and e.session is self.s and e.phase == self.phase
             and integer(e.qpc, 0) and e.qpc >= self.now, "missing or foreign observation/clock")
        self.now = e.qpc
        need(self.limit is None or self.now < self.limit, "absolute deadline expired")
        need(not (e.channel is self.s.monitor and type(e.record) is Timeout), "watchdog fired")
        need(e.channel is channel and type(e.record) is kind, "wrong channel or event order")
        return e.record

    def grant(self):
        grant = self.take(Grant, self.s.monitor)
        self.unique(grant.token)
        self.limit = self.now + 60 * self.s.frequency
        return grant.token

    def account(self, total, pids):
        a = self.take(Accounting, self.s.monitor)
        need(a.job is self.s.job and a.complete is True and integer(a.total, 0)
             and integer(a.active, 0) and a.total == total and a.active == len(pids)
             and type(a.pids) is tuple and len(a.pids) == len(pids)
             and all(integer(i, 1, 0xffffffff) for i in a.pids)
             and set(a.pids) == pids == self.live, "job accounting mismatch")

    def launch(self, role, owner, creator, grant, image=None):
        x = self.take(Spawn, owner)
        p = x.pair
        need(type(p) is Pair and x.role == role and x.creator is creator and x.grant is grant
             and (image is None or x.image_digest == image)
             and x.created_in_job is True and x.suspended is True and x.stdio_only is True
             and integer(p.pid, 1, 0xffffffff) and integer(p.created, 1)
             and p.pid not in self.live and (p.pid, p.created) not in self.births,
             "wrong direct suspended spawn")
        self.unique(p.process, p.thread)
        self.live.add(p.pid)
        self.births.add((p.pid, p.created))
        m = self.take(Membership, self.s.monitor)
        need(m.job is self.s.job and m.duplicate_of is p.process and m.unsignaled is True
             and m.query_succeeded is True and m.member is True
             and integer(m.pid, 1, 0xffffffff) and integer(m.created, 1)
             and (m.pid, m.created) == (p.pid, p.created), "unproved pre-release membership")
        self.unique(m.permit)
        member_tick = self.now
        r = self.take(Release, owner)
        need(r.pair is p and r.permit is m.permit and type(r.previous_suspend_count) is int
             and r.previous_suspend_count == 1 and integer(r.call_qpc, member_tick, self.now), "wrong or already used resume")
        return p, r.call_qpc

    def retire(self, p, release_tick, owner):
        x = self.take(Exit, owner)
        need(x.process is p.process and type(x.code) is int and x.code == 0
             and integer(x.observed_qpc, release_tick, self.now),
             "wrong process or unsuccessful exit")
        self.live.remove(p.pid)
        return x.observed_qpc

    def run(self):
        self.p.check()
        s = self.s
        need(s.scope == self.p.scope and integer(s.frequency, 1), "wrong live scope or clock")
        self.unique(s.job, s.monitor, s.worker)
        m, w = s.monitor, s.worker
        g = self.grant()  # starts before bootstrap or any potentially blocking work
        j = self.take(FreshJob, m)
        need(j.job is s.job and j.kill_on_close is True and j.nonbreakaway is True
             and j.monitor_outside is True, "not a fresh contained job")
        self.account(0, set())
        worker, worker_release = self.launch("worker", m, m, g)
        self.account(1, {worker.pid})
        scout, scout_release = self.launch("scout", w, worker.process, g, self.p.scout_origin.scout_pe_sha256)
        self.retire(scout, scout_release, w)
        e0 = self.take(ScoutOutput, w)
        need(e0.process is scout.process and e0.stdout_eof is True and e0.stderr_eof is True
             and type(e0.capture) is ScoutCapture and e0.capture.scope == s.scope
             and type(e0.receipt) is bytes and sha256(e0.receipt).hexdigest() == e0.capture.digest,
             "scout custody")
        roles = inspect_receipt(e0.receipt, expected=self.p.scout_origin)
        need(roles[self.p.arm.role] == CAPABLE and json.loads(e0.receipt)["warp"]["luid"] == self.p.luid,
             "scout did not qualify role and adapter")
        self.account(2, {worker.pid})
        self.phase = "stock"
        g = self.grant()  # take() still enforces the PREVIOUS deadline at the transition
        grant_tick = self.now
        start = self.take(StockStart, w)
        need(start.grant is g and integer(start.dispatch_qpc, grant_tick, self.now), "foreign stock launch bracket")
        player, player_release = self.launch("stock", w, worker.process, g, self.p.arm.pe_sha256)
        exit_tick = self.retire(player, player_release, w)
        out = self.take(StockOutput, w)
        c = out.observed
        need(out.process is player.process and out.stdout_eof is True and out.stderr_eof is True
             and type(c) is SpawnObservation and c.scope == s.scope
             and (c.pid, c.created_filetime) == (player.pid, player.created),
             "stock custody")
        # Child bracket from the worker on this host's QPC also has to fit
        # the supervisor's actual phase; delayed delivery cannot extend it.
        need(c.started_qpc_ms == float(start.dispatch_qpc) * 1000 / s.frequency
             and c.finished_qpc_ms == float(exit_tick) * 1000 / s.frequency,
             "foreign stock time bracket")
        worker_exit = self.retire(worker, worker_release, m)
        need(worker_exit >= exit_tick, "worker retired before its stock child")
        self.account(3, set())
        self.take(Seal, m)
        sentinel = object()
        need(next(self.events, sentinel) is sentinel, "events after final seal")
        self.stage = "stock/E1.2"
        verify(self.p, e0.capture, c, scout_bytes=e0.receipt, stdout=out.stdout,
               stderr=out.stderr, report=out.report)
        warm = json.loads(out.report)["timing"]["warmup_start_qpc_ms"]
        need(warm >= float(player_release) * 1000 / s.frequency,
             "stock measurement before actual release")
        return Result("PORTABLE_N2_CONSISTENT", "sealed", "verified")


def evaluate(plan: Plan, session: Session, events: tuple[Event, ...]) -> Result:
    """Evaluate an inert, finite transcript. A rejected track cannot be resumed.

    Cleanup on rejection is conservatively unverified unless the independent
    final empty-job accounting and deadline-bound seal were already checked.
    """
    t = _Track(plan, session, events)
    try:
        return t.run()
    except (ValueError, KeyError) as exc:
        cleanup = "verified" if t.stage == "stock/E1.2" else "unverified"
        return Result("REJECTED", f"{t.stage}: {exc}", cleanup)
