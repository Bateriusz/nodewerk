"""N2-P.1: portable custody consistency, not a Windows supervisor or attestation.

The trusted test boundary supplies *two* observation capabilities and already
observed, ordered events. No worker-controlled JSON, PID lookup, clock, spawn,
pipe, timeout or job object is implemented here. Missing observations cannot pass.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json

from nw11_stock_child_receipt import MAX_OUTPUT, Plan, Scope, ScoutCapture, SpawnObservation, U64, verify
from nw11_warp_scout_receipt import CAPABLE, MAX_BYTES as MAX_SCOUT_RECEIPT, inspect_receipt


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
class Endpoints:
    # Parent's retained read endpoints paired with this spawn's stdio allocation.
    # Opaque object identity, not a byte digest, channel name or reusable fd.
    stdout: object
    stderr: object


@dataclass(frozen=True)
class Stream:
    source: object        # endpoint actually drained
    data: bytes
    eof_source: object    # endpoint actually observed to reach EOF; None if absent

    def bytes_from(self, endpoint, limit):
        need(self.source is endpoint and self.eof_source is endpoint
             and type(self.data) is bytes, "foreign stream or missing dedicated EOF")
        need(len(self.data) <= limit, "diagnostic capture exceeds byte limit")
        return self.data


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
    pipes: Endpoints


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
    stdout: Stream        # the scout receipt comes only from this stdout
    stderr: Stream


@dataclass(frozen=True)
class StockOutput:
    process: object
    observed: SpawnObservation  # parent-owned actual launch and byte commitments
    stdout: Stream
    stderr: Stream



@dataclass(frozen=True)
class BootRead:
    acquisition: object     # new, trusted OS boot sample; not the session label
    digest: str


@dataclass(frozen=True)
class FileId:
    # FileIdInfo returned by an independently held/opened filesystem object.
    volume: int
    index: int

    def valid(self):
        return integer(self.volume, 0) and integer(self.index, 1, (1 << 128) - 1)

    def matches(self, other):
        return type(other) is FileId and other.valid() and self == other


@dataclass(frozen=True)
class ReportSlot:
    # Parent owns the fresh directory. Do not pre-create the stock report file.
    directory_handle: object
    directory_id: FileId
    directory_path: str
    report_path: str
    private: bool
    non_reparse: bool
    absent_before_spawn: bool


@dataclass(frozen=True)
class ReportOpened:
    # After child exit and EOF; observations from the parent's actual open.
    directory_handle: object
    directory_id: FileId
    report_path: str
    file_handle: object
    file_id: FileId
    regular_non_reparse: bool
    links: int


@dataclass(frozen=True)
class ReportRead:
    file_handle: object     # handle supplying bytes
    read_id: FileId         # identity queried on that handle
    directory_handle: object
    directory_id: FileId
    named_path: str
    named_id: FileId        # separate final lookup in anchored directory
    regular_non_reparse: bool
    links: int
    data: bytes


@dataclass(frozen=True)
class Closed:
    objects: tuple[object, ...]  # successfully released by their owning channel


@dataclass(frozen=True)
class StockStart:
    grant: object
    dispatch_qpc: int      # worker bracket sampled immediately before direct spawn


@dataclass(frozen=True)
class Seal:
    closed: Closed          # outside monitor independently closed its remaining objects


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
        self.live = set()      # currently active in this job
        self.retained = set()  # process handles still held until final cleanup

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
             and p.pid not in self.retained,
             "wrong direct suspended spawn")
        need(type(x.pipes) is Endpoints, "missing pipe allocation")
        self.unique(p.process, p.thread, x.pipes.stdout, x.pipes.stderr)
        self.live.add(p.pid)
        self.retained.add(p.pid)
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
        return p, r.call_qpc, x.pipes

    def retire(self, p, release_tick, owner):
        x = self.take(Exit, owner)
        need(x.process is p.process and type(x.code) is int and x.code == 0
             and integer(x.observed_qpc, release_tick, self.now),
             "wrong process or unsuccessful exit")
        self.live.remove(p.pid)
        return x.observed_qpc

    def boot(self):
        b = self.take(BootRead, self.s.worker)
        self.unique(b.acquisition)
        need(b.digest == self.s.scope.boot, "OS boot changed or absent")

    @staticmethod
    def closed(receipt, expected):
        need(type(receipt) is Closed and type(receipt.objects) is tuple
             and len(receipt.objects) == len(expected)
             and {id(x) for x in receipt.objects} == {id(x) for x in expected},
             "missing or foreign cleanup")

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
        worker, worker_release, worker_pipes = self.launch("worker", m, m, g)
        self.account(1, {worker.pid})
        self.boot()
        scout, scout_release, scout_pipes = self.launch("scout", w, worker.process, g, self.p.scout_origin.scout_pe_sha256)
        self.retire(scout, scout_release, w)
        e0 = self.take(ScoutOutput, w)
        need(e0.process is scout.process and type(e0.stdout) is Stream and type(e0.stderr) is Stream
             and type(e0.capture) is ScoutCapture and e0.capture.scope == s.scope, "scout custody")
        receipt = e0.stdout.bytes_from(scout_pipes.stdout, MAX_SCOUT_RECEIPT)
        # stderr is not an E0 receipt. Use the existing diagnostic-stream
        # bound, not a feature claim, a product cap, or a zero-stderr requirement.
        e0.stderr.bytes_from(scout_pipes.stderr, MAX_OUTPUT)
        need(sha256(receipt).hexdigest() == e0.capture.digest, "scout custody")
        roles = inspect_receipt(receipt, expected=self.p.scout_origin)
        need(roles[self.p.arm.role] == CAPABLE and json.loads(receipt)["warp"]["luid"] == self.p.luid,
             "scout did not qualify role and adapter")
        self.account(2, {worker.pid})
        self.phase = "stock"
        g = self.grant()  # take() still enforces the PREVIOUS deadline at the transition
        slot = self.take(ReportSlot, w)
        need(slot.directory_path == self.p.cwd and slot.report_path == self.p.report
             and slot.private is True and slot.non_reparse is True and slot.absent_before_spawn is True
             and type(slot.directory_id) is FileId and slot.directory_id.valid(), "invalid private report slot")
        self.unique(slot.directory_handle)
        slot_tick = self.now
        start = self.take(StockStart, w)
        need(start.grant is g and integer(start.dispatch_qpc, slot_tick, self.now), "foreign stock launch bracket")
        player, player_release, stock_pipes = self.launch("stock", w, worker.process, g, self.p.arm.pe_sha256)
        exit_tick = self.retire(player, player_release, w)
        out = self.take(StockOutput, w)
        c = out.observed
        need(out.process is player.process and type(out.stdout) is Stream and type(out.stderr) is Stream
             and type(c) is SpawnObservation and c.scope == s.scope
             and (c.pid, c.created_filetime) == (player.pid, player.created),
             "stock custody")
        stdout = out.stdout.bytes_from(stock_pipes.stdout, MAX_OUTPUT)
        stderr = out.stderr.bytes_from(stock_pipes.stderr, MAX_OUTPUT)
        # Child bracket from the worker on this host's QPC also has to fit
        # the supervisor's actual phase; delayed delivery cannot extend it.
        need(c.started_qpc_ms == float(start.dispatch_qpc) * 1000 / s.frequency
             and c.finished_qpc_ms == float(exit_tick) * 1000 / s.frequency,
             "foreign stock time bracket")
        opened = self.take(ReportOpened, w)
        need(opened.directory_handle is slot.directory_handle and slot.directory_id.matches(opened.directory_id)
             and opened.report_path == slot.report_path and opened.regular_non_reparse is True
             and type(opened.file_id) is FileId and opened.file_id.valid()
             and opened.file_id.volume == slot.directory_id.volume and opened.file_id != slot.directory_id
             and integer(opened.links, 1, 1), "report opened outside protected slot")
        self.unique(opened.file_handle)
        read = self.take(ReportRead, w)
        need(read.file_handle is opened.file_handle and opened.file_id.matches(read.read_id)
             and read.directory_handle is slot.directory_handle and slot.directory_id.matches(read.directory_id)
             and read.named_path == slot.report_path and opened.file_id.matches(read.named_id)
             and read.regular_non_reparse is True and integer(read.links, 1, 1)
             and type(read.data) is bytes, "report readback identity changed")
        need(len(read.data) <= MAX_OUTPUT, "diagnostic report exceeds byte limit")
        self.boot()
        # A successful wait/empty job cannot override an unsuccessful closeout.
        need(c.cleanup_ok is True, "stock parent cleanup unverified")
        self.closed(self.take(Closed, w), (scout.process, scout.thread, scout_pipes.stdout,
                    scout_pipes.stderr, player.process, player.thread, stock_pipes.stdout,
                    stock_pipes.stderr, slot.directory_handle, opened.file_handle))
        worker_exit = self.retire(worker, worker_release, m)
        need(worker_exit >= exit_tick, "worker retired before its stock child")
        self.account(3, set())
        # The monitor also owns its duplicates of both direct-child process objects.
        self.closed(self.take(Seal, m).closed, (worker.process, worker.thread, worker_pipes.stdout,
                                                worker_pipes.stderr, scout.process, player.process, s.job))
        sentinel = object()
        need(next(self.events, sentinel) is sentinel, "events after final seal")
        self.stage = "stock/E1.2"
        verify(self.p, e0.capture, c, scout_bytes=receipt, stdout=stdout,
               stderr=stderr, report=read.data)
        warm = json.loads(read.data)["timing"]["warmup_start_qpc_ms"]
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
