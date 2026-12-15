"""Dormant NW-58 neutral Job/pipe observation controls. No launcher or receiver.

The caller supplies independently acquired facts, not child self-reports.
Frozen identities stand for admitted native handles/profile/image/startup
and exact environment, not values this module can authenticate. A verified
arm is mechanism evidence only, never READY or authority to run anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from nw08_developer_preflight import CheckWindow, WindowSample


class Arm(Enum):
    POSITIVE = "positive"
    CANCEL_BEFORE_RESUME = "cancel_before_resume"
    DESCENDANT_CANCEL = "owned_descendant_cancel"
    OUTPUT_BOUND = "output_bound"


class Lane(Enum):
    STANDARD_ACCOUNT = "standard_account_mechanism"
    HOSTED_ADMIN = "hosted_admin_mechanism"


class TokenClass(Enum):
    STANDARD_ACCOUNT = "standard_account"
    ADMINISTRATOR = "administrator"
    OTHER = "other"


class Membership(Enum):
    CREATE_TIME_JOB_LIST = "create_time_job_list"
    CREATION_IN_JOB = "in_job_inheritance"


class Stream(Enum):
    OUT = "stdout"
    ERR = "stderr"


class EventKind(Enum):
    CREATE = "create"
    RESUME = "resume"
    OUTPUT = "output"
    CANCEL = "cancel"
    SUPERSEDE = "supersede"
    TERMINATE = "terminate"
    EXIT = "exit"
    PROCESS_HANDLES_CLOSED = "process_handles_closed"
    JOB_ZERO = "job_zero"
    EOF = "eof"
    PUMP_RETIRED = "pump_retired"
    OWNER_HANDLES_CLOSED = "owner_handles_closed"


class Fault(Enum):
    INVALID_AUTHORITY = "invalid_authority"
    INVALID_EVENT = "invalid_event"
    UNSUPPORTED_JOB = "unsupported_job"
    TIMED_OUT = "timed_out"
    SUPERSEDED = "superseded"
    CANCELLED = "cancelled"
    OVERFLOW = "overflow"
    WRONG_EXIT = "wrong_exit"
    RETIREMENT_UNCONFIRMED = "retirement_unconfirmed"


STREAM_CAP = 512
TERMINATION_EXIT = 0x4E573858
# Fixture evidence ticks are milliseconds. These are containment limits only.
WORK_CAP = 6_000
RETIRE_CAP = 4_000
OWNER_CAP = 45_000
NATURAL_BACKSTOP = 20_000
_MAX_EVENTS = 64
_EXPECTED = {
    Arm.POSITIVE: (b"NW58-FIXTURE-OK\n", b"NW58-FIXTURE-ERR\n"),
    Arm.CANCEL_BEFORE_RESUME: (b"", b""),
    Arm.DESCENDANT_CANCEL: (b"NW58-FIXTURE-CHILD\nNW58-FIXTURE-DESCENDANT\n", b""),
}
_EXPECTED_FIRST = {
    Arm.POSITIVE: None, Arm.CANCEL_BEFORE_RESUME: Fault.CANCELLED,
    Arm.DESCENDANT_CANCEL: Fault.CANCELLED, Arm.OUTPUT_BOUND: Fault.OVERFLOW,
}


@dataclass(frozen=True)
class LaunchBinding:
    primary: str
    profile: str
    token_class: TokenClass
    no_thread_token: bool
    image: str
    startup_and_loader: str
    environment: str
    cwd: str
    stdio: tuple[str, str, str]  # ordered EOF stdin, stdout, stderr endpoint identities


@dataclass(frozen=True, eq=False)
class FixtureTicket:
    arm: Arm
    lane: Lane
    job: str
    window: CheckWindow
    hard_end: int
    owner_start: int
    owner_end: int
    binding: LaunchBinding


@dataclass(frozen=True)
class JobFacts:
    job: str
    create_time_supported: bool
    nesting_admitted: bool
    kill_on_close: bool
    noninheritable: bool
    no_breakaway: bool


@dataclass(frozen=True)
class HeldProcess:
    identity: str  # exact retained native process instance, not a bare PID
    created: int  # supervisor's same-domain creation observation tick
    parent: str | None
    job: str


@dataclass(frozen=True)
class Created:
    process: HeldProcess
    job: JobFacts
    membership: Membership
    arm: Arm  # admitted fixed literal, not child content
    created_suspended: bool
    binding: LaunchBinding


@dataclass(frozen=True)
class StreamFact:
    stream: Stream
    endpoint: str


@dataclass(frozen=True)
class Output:
    stream: StreamFact
    count: int
    data: bytes = b""  # exact below cap; overflow reports only a saturated count


@dataclass(frozen=True)
class LivePair:
    root: HeldProcess
    child: HeldProcess
    both_unsignaled: bool


@dataclass(frozen=True)
class JobTermination:
    job: str
    reserved_exit: int
    confirmed: bool  # request succeeded; not proof of process retirement


@dataclass(frozen=True)
class Exit:
    process: HeldProcess
    signaled: bool
    code: int


@dataclass(frozen=True)
class JobOccupancy:
    job: str
    active: int


@dataclass(frozen=True)
class Closed:
    identities: tuple[str, ...]
    confirmed: bool


@dataclass(frozen=True)
class Event:
    ticket: FixtureTicket
    sample: WindowSample
    kind: EventKind
    fact: Created | HeldProcess | Output | StreamFact | LivePair | JobTermination | Exit | JobOccupancy | Closed | None


@dataclass(frozen=True)
class Result:
    verified: bool
    first_fault: Fault | None
    retirement_confirmed: bool
    secondary: Fault | None = None


def _id(value: object) -> bool:
    return type(value) is str and bool(value.strip())


def _uint(value: object) -> bool:
    return type(value) is int and value >= 0


def _binding(value: LaunchBinding) -> bool:
    return (type(value) is LaunchBinding and type(value.token_class) is TokenClass
            and value.no_thread_token is True and type(value.stdio) is tuple and len(value.stdio) == 3
            and all(_id(item) for item in (value.primary, value.profile, value.image, value.startup_and_loader,
                                           value.environment, value.cwd, *value.stdio))
            and len(set(value.stdio)) == 3)


def _plan(ticket: FixtureTicket) -> bool:
    if (type(ticket) is not FixtureTicket or type(ticket.arm) is not Arm or type(ticket.lane) is not Lane
            or not _binding(ticket.binding) or not _id(ticket.job)):
        return False
    expected = TokenClass.STANDARD_ACCOUNT if ticket.lane is Lane.STANDARD_ACCOUNT else TokenClass.ADMINISTRATOR
    window = ticket.window
    return (ticket.binding.token_class is expected and ticket.job not in ticket.binding.stdio
            and type(window) is CheckWindow and _id(window.identity)
            and all(_uint(t) for t in (window.opened_at, window.deadline, ticket.hard_end,
                                       ticket.owner_start, ticket.owner_end))
            and 0 < ticket.owner_end - ticket.owner_start <= OWNER_CAP
            and ticket.owner_start <= window.opened_at
            and 0 < window.deadline - window.opened_at <= WORK_CAP
            and window.deadline < ticket.hard_end <= min(window.deadline + RETIRE_CAP, ticket.owner_end))


def _process(value: HeldProcess) -> bool:
    return (type(value) is HeldProcess and _id(value.identity) and _uint(value.created) and _id(value.job)
            and (value.parent is None or _id(value.parent)))


def _closed(fact: Closed, expected: tuple[str, ...]) -> bool:
    return (type(fact) is Closed and fact.confirmed is True and type(fact.identities) is tuple
            and all(_id(item) for item in fact.identities) and fact.identities == expected)


class _ArmProof:
    """Replay one bounded transcript; no event schedules a process or clears custody."""

    def __init__(self, ticket: FixtureTicket):
        self.ticket = ticket
        self.last = ticket.window.opened_at
        self.root: HeldProcess | None = None
        self.child: HeldProcess | None = None
        self.resumed = self.terminated = self.processes_closed = self.zero = self.closed = False
        self.outputs = {Stream.OUT: b"", Stream.ERR: b""}
        self.eof: set[Stream] = set()
        self.pumps: set[Stream] = set()
        self.exited: set[str] = set()
        self.first: Fault | None = None
        self.first_tick: int | None = None
        self.secondary: Fault | None = None
        self.custody_uncertain = False

    def _latch(self, fault: Fault) -> None:
        if self.first is None:
            self.first = fault
            self.first_tick = min(self.last, self.ticket.window.deadline)
        elif self.secondary is None:
            self.secondary = fault

    def _stream(self, fact: StreamFact) -> bool:
        return (type(fact) is StreamFact and type(fact.stream) is Stream and _id(fact.endpoint)
                and fact.endpoint == self.ticket.binding.stdio[1 if fact.stream is Stream.OUT else 2])

    def _ids(self) -> tuple[str, ...]:
        return tuple(p.identity for p in (self.root, self.child) if p is not None)

    def _create(self, fact: Created) -> Fault | None:
        ticket = self.ticket
        if (type(fact) is not Created or not _process(fact.process)
                or not ticket.window.opened_at <= fact.process.created <= self.last
                or type(fact.created_suspended) is not bool):
            return Fault.INVALID_EVENT
        j = fact.job
        if (type(j) is not JobFacts or not _id(j.job) or j.job != ticket.job
                or fact.process.job != ticket.job):
            return Fault.INVALID_AUTHORITY
        if not (j.create_time_supported is True and j.nesting_admitted is True and j.kill_on_close is True
                and j.noninheritable is True and j.no_breakaway is True):
            return Fault.UNSUPPORTED_JOB
        if not _binding(fact.binding) or fact.binding != ticket.binding or fact.arm is not ticket.arm:
            return Fault.INVALID_AUTHORITY
        p = fact.process
        if p.identity == ticket.job or p.identity in ticket.binding.stdio:
            return Fault.INVALID_AUTHORITY
        if self.root is None:
            if fact.membership is not Membership.CREATE_TIME_JOB_LIST or p.parent is not None:
                return Fault.UNSUPPORTED_JOB
            if not fact.created_suspended:
                return Fault.INVALID_AUTHORITY
            self.root = p
        elif (ticket.arm is Arm.DESCENDANT_CANCEL and self.resumed and self.child is None
              and self.root.identity not in self.exited and p.created >= self.root.created
              and p.identity != self.root.identity and p.parent == self.root.identity
              and fact.membership is Membership.CREATION_IN_JOB and not fact.created_suspended):
            self.child = p
        else:
            return Fault.INVALID_AUTHORITY
        return None

    def _output(self, fact: Output) -> Fault | None:
        if (not self.resumed or type(fact) is not Output or not self._stream(fact.stream)
                or fact.stream.stream in self.eof or not _uint(fact.count) or not 0 < fact.count <= STREAM_CAP + 1
                or type(fact.data) is not bytes):
            return Fault.INVALID_EVENT
        stream = fact.stream.stream
        if len(self.outputs[stream]) + fact.count > STREAM_CAP:
            return Fault.OVERFLOW if fact.data == b"" else Fault.INVALID_EVENT
        if len(fact.data) != fact.count:
            return Fault.INVALID_EVENT
        self.outputs[stream] += fact.data
        return None

    def _cancel(self, fact: LivePair | HeldProcess) -> Fault:
        if self.ticket.arm is Arm.CANCEL_BEFORE_RESUME:
            if (_process(fact) and fact == self.root and not self.resumed and not self.exited):
                return Fault.CANCELLED
        elif self.ticket.arm is Arm.DESCENDANT_CANCEL and type(fact) is LivePair:
            if (self.resumed and self.child is not None and not self.exited
                    and _process(fact.root) and _process(fact.child)
                    and fact.root == self.root and fact.child == self.child and fact.both_unsignaled is True
                    and self.ticket.hard_end < min(fact.root.created, fact.child.created) + NATURAL_BACKSTOP
                    and self._fixed_output()):
                return Fault.CANCELLED
        return Fault.INVALID_EVENT

    def _fixed_output(self) -> bool:
        return (self.outputs[Stream.OUT], self.outputs[Stream.ERR]) == _EXPECTED.get(self.ticket.arm)

    def _active(self, kind: EventKind, fact: object) -> Fault | None:
        if kind is EventKind.CREATE:
            return self._create(fact)
        if kind is EventKind.RESUME:
            if not _process(fact) or fact != self.root or self.resumed or self.exited:
                return Fault.INVALID_EVENT
            self.resumed = True
            return None
        if kind is EventKind.OUTPUT:
            return self._output(fact)
        if kind is EventKind.CANCEL:
            return self._cancel(fact)
        return Fault.SUPERSEDED if kind is EventKind.SUPERSEDE and fact is None else Fault.INVALID_EVENT

    def _retire(self, kind: EventKind, fact: object) -> Fault | None:
        if self.root is None:
            return Fault.INVALID_EVENT
        if kind is EventKind.TERMINATE:
            if (self.first is None or self.terminated or self.exited == set(self._ids())
                    or type(fact) is not JobTermination
                    or not _id(fact.job) or fact.job != self.ticket.job or not _uint(fact.reserved_exit)
                    or fact.reserved_exit != TERMINATION_EXIT or fact.confirmed is not True):
                return Fault.INVALID_EVENT
            self.terminated = True
        elif kind is EventKind.EXIT:
            if (type(fact) is not Exit or not _process(fact.process) or fact.process not in (self.root, self.child)
                    or fact.process.identity in self.exited or fact.signaled is not True or not _uint(fact.code)):
                return Fault.INVALID_EVENT
            self.exited.add(fact.process.identity)
            if self.terminated and fact.code != TERMINATION_EXIT:
                return Fault.WRONG_EXIT
            if not self.terminated and (
                fact.code != 0 or not self.resumed or self.ticket.arm not in (Arm.POSITIVE, Arm.OUTPUT_BOUND)
            ):
                return Fault.WRONG_EXIT
        elif kind is EventKind.PROCESS_HANDLES_CLOSED:
            if self.processes_closed or set(self._ids()) != self.exited or not _closed(fact, self._ids()):
                return Fault.INVALID_EVENT
            self.processes_closed = True
        elif kind is EventKind.JOB_ZERO:
            if (self.zero or not self.processes_closed or type(fact) is not JobOccupancy or not _id(fact.job)
                    or fact.job != self.ticket.job or not _uint(fact.active) or fact.active != 0):
                return Fault.INVALID_EVENT
            self.zero = True
        elif kind in (EventKind.EOF, EventKind.PUMP_RETIRED):
            if not self._stream(fact):
                return Fault.INVALID_EVENT
            done = self.eof if kind is EventKind.EOF else self.pumps
            if fact.stream in done or (kind is EventKind.PUMP_RETIRED and fact.stream not in self.eof):
                return Fault.INVALID_EVENT
            done.add(fact.stream)
        elif kind is EventKind.OWNER_HANDLES_CLOSED:
            if self.closed or not self.zero or self.pumps != set(Stream) or not _closed(
                fact, (self.ticket.job, *self.ticket.binding.stdio),
            ):
                return Fault.INVALID_EVENT
            self.closed = True
        else:
            return Fault.INVALID_EVENT
        return None

    def observe(self, event: Event) -> None:
        exact_created = type(event) is Event and event.ticket is self.ticket and event.kind is EventKind.CREATE
        if exact_created:
            # Until this observed creation is fully validated, even a later
            # confirmed zero for another recorded Job cannot discharge it.
            prior_uncertainty = self.custody_uncertain
            self.custody_uncertain = True
        if (type(event) is not Event or event.ticket is not self.ticket or type(event.kind) is not EventKind
                or type(event.sample) is not WindowSample or not _id(event.sample.identity)
                or event.sample.identity != self.ticket.window.identity or not _uint(event.sample.tick)):
            self._latch(Fault.INVALID_EVENT)
            return
        tick = event.sample.tick
        if tick < self.last or self.closed:
            self._latch(Fault.INVALID_EVENT)
            return
        self.last = tick
        retirement_end = self.ticket.hard_end
        if self.first_tick is not None:
            retirement_end = min(retirement_end, self.first_tick + RETIRE_CAP)
        if tick > retirement_end:
            self._latch(Fault.TIMED_OUT)
            return
        kind = event.kind
        if kind in (EventKind.CREATE, EventKind.RESUME, EventKind.OUTPUT, EventKind.CANCEL, EventKind.SUPERSEDE):
            if tick >= self.ticket.window.deadline:
                self._latch(Fault.TIMED_OUT)
                return
            if self.first is not None:
                self._latch(Fault.INVALID_EVENT)
                return
            fault = self._active(kind, event.fact)
        else:
            if self.first is None and tick >= self.ticket.window.deadline:
                self._latch(Fault.TIMED_OUT)
            fault = self._retire(kind, event.fact)
        if fault is not None:
            self._latch(fault)
        elif exact_created:
            self.custody_uncertain = prior_uncertainty

    def result(self) -> Result:
        arm = self.ticket.arm
        exact = self.first is _EXPECTED_FIRST[arm] and self.secondary is None
        output_ok = arm is Arm.OUTPUT_BOUND or self._fixed_output()
        topology = self.child is not None if arm is Arm.DESCENDANT_CANCEL else self.child is None
        release = self.resumed == (arm is not Arm.CANCEL_BEFORE_RESUME)
        termination = self.terminated if arm in (Arm.CANCEL_BEFORE_RESUME, Arm.DESCENDANT_CANCEL) else True
        confirmed = self.closed and not self.custody_uncertain
        if exact and confirmed and output_ok and topology and release and termination:
            return Result(True, self.first, True)
        fault = self.first or (Fault.INVALID_EVENT if confirmed else Fault.RETIREMENT_UNCONFIRMED)
        return Result(False, fault, confirmed, self.secondary)


def check_arm(ticket: FixtureTicket, transcript: tuple[Event, ...]) -> Result:
    """Check one fixed arm within its supplied owner window.

    Never reads or runs a tool, authenticates sources, or verifies a roster of
    separate runs. Even an expected CANCEL/overflow is only arm evidence.
    """
    if not _plan(ticket):
        return Result(False, Fault.INVALID_AUTHORITY, False)
    if type(transcript) is not tuple or len(transcript) > _MAX_EVENTS:
        return Result(False, Fault.INVALID_EVENT, False)
    proof = _ArmProof(ticket)
    for event in transcript:
        proof.observe(event)
    return proof.result()
