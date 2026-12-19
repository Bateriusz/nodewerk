"""Pure NW-58 developer EXE admission and check-only lifecycle.

This module consumes fabricated or externally observed facts; it does not
inspect paths or tools, compute hashes, own a clock, or run children. A check
receipt is useful only against its live in-memory operation, and does not
authorize a helper, configure/build, filesystem write or export. Package never
enters the developer check.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from nw08_export_request import DeveloperPreflight, ExportAction, GraphKind


class HostRoute(Enum):
    WINDOWS_X64_CHECKOUT = "windows_x64_checkout"
    PORTABLE_STUDIO = "portable_studio"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class Activation(Enum):
    EXACT = "exact"
    NOT_ACTIVATED = "not_activated"
    FOREIGN = "foreign"
    UNKNOWN = "unknown"


class Evidence(Enum):
    EXACT = "exact"
    ABSENT = "absent"
    FOREIGN = "foreign"
    WRONG_VERSION = "wrong_version"
    WRONG_ARCHITECTURE = "wrong_architecture"
    UNKNOWN = "unknown"


class Subject(Enum):
    INSTALLATION = "installation"
    ACTIVATION = "activation"
    PIN_MANIFESTS = "pin_manifests"
    CXX_COMPILER = "cxx_compiler"
    LINKER = "linker"
    SDK_UCRT = "sdk_ucrt"
    RESOURCE_COMPILER = "resource_compiler"
    MT = "manifest_tool"
    AR = "archiver"
    INCLUDE_LIB_ORDER = "include_lib_order"
    CMAKE = "cmake"
    CMAKE_MODULES = "cmake_modules"
    NINJA = "ninja"
    DXC = "dxc"
    DXCOMPILER_DLL = "dxcompiler_dll"
    DXIL_DLL = "dxil_dll"
    HELPER_SOURCE = "helper_source"
    HELPER_IMAGE = "helper_image"
    GOLDEN_DIGEST = "golden_digest"
    HELPER_RUNNER_SCOPE = "helper_runner_scope"
    STOCK_SOURCE_VIEW = "stock_source_view"
    STOCK_PRESET = "stock_preset"
    NO_USER_PRESETS = "no_user_presets"
    STOCK_TOOLCHAIN_SCRIPT = "stock_toolchain_script"
    CONFIGURE_INPUTS = "configure_inputs"
    FRESH_OWNED_BUILD_ROOT = "fresh_owned_build_root"
    CONTROLLED_CHILD_ENV = "controlled_child_env"
    EXACT_ADMITTED_IMAGES = "exact_admitted_images"
    AUXILIARY_EXECUTABLE_CLOSURE = "auxiliary_executable_closure"
    SCENE_TEMPLATE_CUSTODY = "scene_template_custody"
    EFFECTIVE_CONFIG = "effective_config"
    EFFECTIVE_MT = "effective_mt"
    EFFECTIVE_AR = "effective_ar"
    EFFECTIVE_COMMAND_CLOSURE = "effective_command_closure"


class Gate(Enum):
    CHECK = "check"
    HELPER = "helper"
    CONFIGURE_PRELAUNCH = "configure_prelaunch"
    CONFIGURE_EFFECTIVE = "configure_effective"


class Fault(Enum):
    PORTABLE_STUDIO = "portable_studio"
    UNSUPPORTED_HOST_OR_ROUTE = "unsupported_host_or_route"
    MISSING = "missing"
    NOT_ACTIVATED = "not_activated"
    FOREIGN_FIRST_MATCH = "foreign_first_match"
    FOREIGN_IDENTITY = "foreign_identity"
    WRONG_VERSION = "wrong_version"
    WRONG_ARCHITECTURE = "wrong_architecture"
    UNVERIFIED_IDENTITY = "unverified_identity"
    INVALID_OBSERVATION = "invalid_observation"
    PROBE_FAILED = "probe_failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    RETIREMENT_UNCONFIRMED = "retirement_unconfirmed"
    STALE_OPERATION = "stale_operation"
    CHECK_ALREADY_PENDING = "check_already_pending"
    CHECK_REQUIRED = "check_required"
    EXPLICIT_CONTINUATION_REQUIRED = "explicit_continuation_required"


_REMEDIES = {
    Fault.PORTABLE_STUDIO: "Use checkout-backed Studio from the activated pinned x64 developer environment.",
    Fault.UNSUPPORTED_HOST_OR_ROUTE: "Use the supported Windows x64 checkout route for developer EXE.",
    Fault.MISSING: "Use the pinned installation with the required component present.",
    Fault.NOT_ACTIVATED: "Start Studio from the pinned x64 developer shell.",
    Fault.FOREIGN_FIRST_MATCH: "Remove the shadowing input from the developer environment and rerun Check.",
    Fault.FOREIGN_IDENTITY: "Use the admitted stock inputs and rerun the identity check.",
    Fault.WRONG_VERSION: "Select the repository-pinned version and rerun Check.",
    Fault.WRONG_ARCHITECTURE: "Select the pinned x64 tool or dependency.",
    Fault.UNVERIFIED_IDENTITY: "Obtain complete checkout/tool identity evidence without running an unknown tool.",
    Fault.INVALID_OBSERVATION: "Reject the malformed or duplicate evidence and repeat the scoped observation.",
    Fault.PROBE_FAILED: "Resolve the failed developer observation before retrying.",
    Fault.TIMED_OUT: "Start a new Check only after the previous bounded operation retires.",
    Fault.CANCELLED: "Start a new explicit Check if developer EXE is still needed.",
    Fault.RETIREMENT_UNCONFIRMED: "Retire the original owned operation before retrying.",
    Fault.STALE_OPERATION: "Start a fresh Check for the current EXE request and environment.",
    Fault.CHECK_ALREADY_PENDING: "Wait for or cancel the current Check before starting another.",
    Fault.CHECK_REQUIRED: "Run an explicit developer EXE Check first.",
    Fault.EXPLICIT_CONTINUATION_REQUIRED: "Choose explicit EXE continuation; Check does not start a build.",
}
_STATUS = {
    Fault.PORTABLE_STUDIO: DeveloperPreflight.PORTABLE_STUDIO,
    Fault.MISSING: DeveloperPreflight.MISSING,
    Fault.NOT_ACTIVATED: DeveloperPreflight.NOT_ACTIVATED,
    Fault.WRONG_VERSION: DeveloperPreflight.WRONG_VERSION,
    Fault.WRONG_ARCHITECTURE: DeveloperPreflight.WRONG_ARCHITECTURE,
    Fault.CHECK_REQUIRED: DeveloperPreflight.NOT_CHECKED,
}
_MISMATCHES = {
    Evidence.ABSENT: Fault.MISSING,
    Evidence.WRONG_VERSION: Fault.WRONG_VERSION,
    Evidence.WRONG_ARCHITECTURE: Fault.WRONG_ARCHITECTURE,
    Evidence.UNKNOWN: Fault.UNVERIFIED_IDENTITY,
}
_FIRST_MATCH = {
    Subject.CXX_COMPILER, Subject.LINKER, Subject.RESOURCE_COMPILER, Subject.MT,
    Subject.AR, Subject.INCLUDE_LIB_ORDER,
}
_CHECK = (
    Subject.PIN_MANIFESTS, Subject.CXX_COMPILER, Subject.LINKER, Subject.SDK_UCRT,
    Subject.RESOURCE_COMPILER, Subject.MT, Subject.AR, Subject.INCLUDE_LIB_ORDER,
    Subject.CMAKE, Subject.CMAKE_MODULES, Subject.NINJA, Subject.DXC,
    Subject.DXCOMPILER_DLL, Subject.DXIL_DLL,
)
_HELPER = (Subject.HELPER_SOURCE, Subject.HELPER_IMAGE, Subject.GOLDEN_DIGEST, Subject.HELPER_RUNNER_SCOPE)
_CONFIGURE = (
    Subject.STOCK_SOURCE_VIEW, Subject.STOCK_PRESET, Subject.NO_USER_PRESETS,
    Subject.STOCK_TOOLCHAIN_SCRIPT, Subject.CONFIGURE_INPUTS, Subject.CMAKE_MODULES,
    Subject.FRESH_OWNED_BUILD_ROOT, Subject.CONTROLLED_CHILD_ENV,
    Subject.EXACT_ADMITTED_IMAGES, Subject.AUXILIARY_EXECUTABLE_CLOSURE, Subject.MT, Subject.AR,
)
_EFFECTIVE = (
    Subject.EFFECTIVE_CONFIG, Subject.EFFECTIVE_MT, Subject.EFFECTIVE_AR, Subject.EFFECTIVE_COMMAND_CLOSURE,
)


@dataclass(frozen=True)
class Finding:
    fault: Fault
    gate: Gate = Gate.CHECK
    subject: Subject | None = None

    @property
    def remedy(self) -> str:
        return _REMEDIES[self.fault]

    @property
    def developer_status(self) -> DeveloperPreflight:
        return _STATUS.get(self.fault, DeveloperPreflight.UNVERIFIED_IDENTITY)


@dataclass(frozen=True)
class MemberFact:
    subject: Subject
    evidence: Evidence


@dataclass(frozen=True)
class DeveloperFacts:
    route: HostRoute
    installation: Evidence
    activation: Activation
    members: tuple[MemberFact, ...]


def expected_subjects(gate: Gate, kind: GraphKind) -> tuple[Subject, ...]:
    if type(gate) is not Gate or type(kind) is not GraphKind:
        raise ValueError("An exact gate and graph kind are required.")
    if gate is Gate.CHECK:
        return _CHECK
    if gate is Gate.HELPER:
        return _HELPER
    if gate is Gate.CONFIGURE_PRELAUNCH:
        return _CONFIGURE + ((Subject.SCENE_TEMPLATE_CUSTODY,) if kind is GraphKind.SCENE else ())
    return _EFFECTIVE


def _mismatch(evidence: Evidence, gate: Gate, subject: Subject) -> Finding:
    if evidence is Evidence.FOREIGN:
        fault = Fault.FOREIGN_FIRST_MATCH if subject in _FIRST_MATCH else Fault.FOREIGN_IDENTITY
    else:
        fault = _MISMATCHES[evidence]
    return Finding(fault, gate, subject)


def assess_members(gate: Gate, kind: GraphKind, members: tuple[MemberFact, ...]) -> Finding | None:
    """Check one stage's exact subject set; absent evidence does not prove absence."""
    wanted = expected_subjects(gate, kind)
    if type(members) is not tuple:
        return Finding(Fault.INVALID_OBSERVATION, gate)
    observed = {}
    for member in members:
        if (type(member) is not MemberFact or type(member.subject) is not Subject
                or type(member.evidence) is not Evidence):
            return Finding(Fault.INVALID_OBSERVATION, gate)
        if member.subject not in wanted or member.subject in observed:
            return Finding(Fault.INVALID_OBSERVATION, gate, member.subject)
        observed[member.subject] = member.evidence
    for subject in wanted:
        evidence = observed.get(subject, Evidence.UNKNOWN)
        if evidence is not Evidence.EXACT:
            return _mismatch(evidence, gate, subject)
    return None


def assess_developer_check(kind: GraphKind, facts: DeveloperFacts) -> Finding | None:
    """Classify the non-building Check. The caller still owns fact authenticity."""
    if type(kind) is not GraphKind or type(facts) is not DeveloperFacts or type(facts.route) is not HostRoute:
        return Finding(Fault.INVALID_OBSERVATION)
    if facts.route is HostRoute.PORTABLE_STUDIO:
        return Finding(Fault.PORTABLE_STUDIO)
    if facts.route is HostRoute.UNSUPPORTED:
        return Finding(Fault.UNSUPPORTED_HOST_OR_ROUTE)
    if facts.route is HostRoute.UNKNOWN:
        return Finding(Fault.UNVERIFIED_IDENTITY)
    if type(facts.installation) is not Evidence or type(facts.activation) is not Activation:
        return Finding(Fault.INVALID_OBSERVATION)
    if facts.installation is not Evidence.EXACT:
        return _mismatch(facts.installation, Gate.CHECK, Subject.INSTALLATION)
    if facts.activation is Activation.NOT_ACTIVATED:
        return Finding(Fault.NOT_ACTIVATED, subject=Subject.ACTIVATION)
    if facts.activation is Activation.FOREIGN:
        return Finding(Fault.FOREIGN_IDENTITY, subject=Subject.ACTIVATION)
    if facts.activation is Activation.UNKNOWN:
        return Finding(Fault.UNVERIFIED_IDENTITY, subject=Subject.ACTIVATION)
    return assess_members(Gate.CHECK, kind, facts.members)


class CheckPhase(Enum):
    PACKAGE_BYPASS = "package_bypass"
    NOT_CHECKED = "not_checked"
    CHECK_PENDING = "check_pending"
    CHECK_PASSED = "check_passed"
    REFUSED = "refused"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    CONTINUATION_ELIGIBLE = "continuation_eligible"


class CheckOutcome(Enum):
    OBSERVED = "observed"
    PROBE_FAILED = "probe_failed"
    TIMED_OUT = "timed_out"
    RETIREMENT_UNCONFIRMED = "retirement_unconfirmed"


_PROBE_FAULT = {
    CheckOutcome.PROBE_FAILED: Fault.PROBE_FAILED,
    CheckOutcome.TIMED_OUT: Fault.TIMED_OUT,
}


@dataclass(frozen=True)
class CheckContext:
    """Controller-supplied change tokens, not attested by this module."""

    action: ExportAction
    graph_kind: GraphKind
    graph_generation: int
    graph_owner_identity: str
    route_identity: str
    checkout_identity: str
    pin_identity: str
    activation_identity: str
    window_identity: str


@dataclass(frozen=True)
class CheckWindow:
    """Supervisor's admitted monotonic interval in caller-chosen integer units."""

    identity: str
    opened_at: int
    deadline: int


@dataclass(frozen=True)
class WindowSample:
    """A fresh supervisor sample in the admitted window's same clock domain."""

    identity: str
    tick: int


@dataclass(frozen=True, eq=False)
class CheckTicket:
    """An identity token valid only for the issuing Check instance."""

    context: CheckContext
    window: CheckWindow


@dataclass(frozen=True)
class MemberIdentity:
    subject: Subject
    identity: str


@dataclass(frozen=True)
class MemberReceipt:
    """Exact Check inventory identities observed for this ticket and sample.

    These opaque tokens represent the actually selected members/closures, not
    their EXACT classifications or a substitute for native observation. The
    future supervisor must sample live and issue an independent later receipt
    at continuation; this pure consumer cannot attest a supplied clock or fact.
    """

    ticket: CheckTicket
    sample: WindowSample
    members: tuple[MemberIdentity, ...]


@dataclass(frozen=True)
class CheckObservation:
    ticket: CheckTicket
    observed_context: CheckContext
    outcome: CheckOutcome
    retirement_confirmed: bool
    facts: DeveloperFacts | None = None
    receipt: MemberReceipt | None = None


@dataclass(frozen=True)
class CheckDecision:
    phase: CheckPhase
    ticket: CheckTicket | None = None
    first_cause: Finding | None = None
    revocation: Finding | None = None
    retirement_unconfirmed: bool = False
    receipt: MemberReceipt | None = None

    @property
    def finding(self) -> Finding | None:
        return self.first_cause or self.revocation or (
            Finding(Fault.RETIREMENT_UNCONFIRMED) if self.retirement_unconfirmed else None
        )

    @property
    def developer_status(self) -> DeveloperPreflight:
        if self.phase is CheckPhase.CHECK_PASSED:
            return DeveloperPreflight.READY
        if self.finding is not None:
            return self.finding.developer_status
        return DeveloperPreflight.NOT_CHECKED


def _is_package(context: CheckContext) -> bool:
    return type(context) is CheckContext and context.action is ExportAction.PACKAGE


def _identity(value: object) -> bool:
    return type(value) is str and bool(value.strip())


def _tick(value: object) -> bool:
    return type(value) is int and value >= 0


def _valid_exe_context(context: CheckContext) -> bool:
    return (
        type(context) is CheckContext and context.action is ExportAction.EXE
        and type(context.graph_kind) is GraphKind and _tick(context.graph_generation)
        and all(_identity(value) for value in (
            context.graph_owner_identity, context.route_identity, context.checkout_identity,
            context.pin_identity, context.activation_identity, context.window_identity,
        ))
    )


def _valid_window(context: CheckContext, window: CheckWindow | None) -> bool:
    return (
        type(window) is CheckWindow and _identity(window.identity)
        and window.identity == context.window_identity
        and _tick(window.opened_at) and _tick(window.deadline) and window.opened_at < window.deadline
    )


def _receipt_inventory(
    ticket: CheckTicket, sample: WindowSample, receipt: MemberReceipt | None,
) -> dict[Subject, str] | None:
    if (type(receipt) is not MemberReceipt or receipt.ticket is not ticket
            or receipt.sample is not sample or type(receipt.members) is not tuple):
        return None
    wanted = expected_subjects(Gate.CHECK, ticket.context.graph_kind)
    inventory = {}
    for row in receipt.members:
        if (type(row) is not MemberIdentity or type(row.subject) is not Subject
                or row.subject not in wanted or row.subject in inventory or not _identity(row.identity)):
            return None
        inventory[row.subject] = row.identity
    return inventory if len(inventory) == len(wanted) else None


_LIVE_PHASES = (CheckPhase.CHECK_PENDING, CheckPhase.CHECK_PASSED)


class DeveloperCheck:
    """One local in-memory Check lane. Only an explicit caller enters/continues it."""

    def __init__(self) -> None:
        self._current = CheckDecision(CheckPhase.NOT_CHECKED)
        self._awaiting_diagnostic = False
        self._last_tick = 0

    @staticmethod
    def _refuse(fault: Fault) -> CheckDecision:
        return CheckDecision(CheckPhase.REFUSED, first_cause=Finding(fault))

    def _finish(
        self, phase: CheckPhase, ticket: CheckTicket, *,
        first: Finding | None = None, revoke: Finding | None = None,
        quarantined: bool = False, receipt: MemberReceipt | None = None,
        awaiting_diagnostic: bool = False,
    ) -> CheckDecision:
        self._awaiting_diagnostic = awaiting_diagnostic
        self._current = CheckDecision(phase, ticket, first, revoke, quarantined, receipt)
        return self._current

    @staticmethod
    def _context_fault(ticket: CheckTicket, context: CheckContext) -> Finding | None:
        if not _valid_exe_context(context):
            return Finding(Fault.INVALID_OBSERVATION)
        return None if context == ticket.context else Finding(Fault.STALE_OPERATION)

    def _sample_fault(self, ticket: CheckTicket, sample: WindowSample | None) -> Finding | None:
        if (type(sample) is not WindowSample or not _identity(sample.identity)
                or sample.identity != ticket.window.identity or not _tick(sample.tick)
                or sample.tick < self._last_tick):
            return Finding(Fault.INVALID_OBSERVATION)
        self._last_tick = sample.tick
        return Finding(Fault.TIMED_OUT) if sample.tick >= ticket.window.deadline else None

    def _freshness_fault(
        self, ticket: CheckTicket, context: CheckContext, sample: WindowSample | None,
    ) -> Finding | None:
        return self._context_fault(ticket, context) or self._sample_fault(ticket, sample)

    def _revoke(self, ticket: CheckTicket, reason: Finding) -> CheckDecision:
        pending = self._current.phase is CheckPhase.CHECK_PENDING
        return self._finish(CheckPhase.SUPERSEDED, ticket, revoke=reason,
                            quarantined=pending, awaiting_diagnostic=pending)

    def begin_check(self, context: CheckContext, *, window: CheckWindow | None = None) -> CheckDecision:
        if _is_package(context):
            return CheckDecision(CheckPhase.PACKAGE_BYPASS)
        if not _valid_exe_context(context) or not _valid_window(context, window):
            return self._refuse(Fault.INVALID_OBSERVATION)
        if self._current.phase is CheckPhase.CHECK_PENDING:
            if self._current.ticket.context == context:
                return self._refuse(Fault.CHECK_ALREADY_PENDING)
            self._revoke(self._current.ticket, Finding(Fault.STALE_OPERATION))
        if self._current.retirement_unconfirmed:
            return CheckDecision(CheckPhase.REFUSED, retirement_unconfirmed=True)
        self._last_tick = window.opened_at
        return self._finish(CheckPhase.CHECK_PENDING, CheckTicket(context, window))

    def status(self, context: CheckContext, *, sample: WindowSample | None = None) -> CheckDecision:
        if _is_package(context):
            return CheckDecision(CheckPhase.PACKAGE_BYPASS)
        if not _valid_exe_context(context):
            return self._refuse(Fault.INVALID_OBSERVATION)
        current = self._current
        if current.ticket is None:
            return current
        if current.phase in _LIVE_PHASES:
            fault = self._freshness_fault(current.ticket, context, sample)
            if fault is not None:
                revoked = self._revoke(current.ticket, fault)
                return CheckDecision(CheckPhase.NOT_CHECKED) if fault.fault is Fault.STALE_OPERATION else revoked
        return current if context == current.ticket.context else CheckDecision(CheckPhase.NOT_CHECKED)

    def _record_diagnostic(self, first: Finding, *, phase: CheckPhase | None = None) -> CheckDecision:
        """Attach a first cause without importing freshness or retirement into the old result."""
        current = self._current
        return self._finish(phase or current.phase, current.ticket, first=first,
                            revoke=current.revocation, quarantined=current.retirement_unconfirmed)

    def complete_check(
        self, context: CheckContext, observation: CheckObservation, *, sample: WindowSample | None = None,
    ) -> CheckDecision:
        if _is_package(context):
            return CheckDecision(CheckPhase.PACKAGE_BYPASS)
        if type(observation) is not CheckObservation:
            return self._refuse(Fault.INVALID_OBSERVATION)
        current = self._current
        ticket = current.ticket
        if (ticket is None or observation.ticket is not ticket
                or (current.phase is not CheckPhase.CHECK_PENDING and not self._awaiting_diagnostic)):
            return self._refuse(Fault.STALE_OPERATION)

        observed_fault = self._context_fault(ticket, observation.observed_context)
        outcome = observation.outcome
        first = self._observation_cause(ticket, observation) if observed_fault is None else None
        if self._awaiting_diagnostic:
            # Only an exact, grounded failure can fill the old diagnostic slot.
            # Missing/invalid facts, success and retirement-only notifications
            # neither fill the slot nor change the old or active clock.
            if observed_fault is not None or type(outcome) is not CheckOutcome:
                return self._refuse(Fault.INVALID_OBSERVATION)
            if first is None or first.fault is Fault.INVALID_OBSERVATION:
                return current
            return self._record_diagnostic(first)

        revoke = observed_fault or self._freshness_fault(ticket, context, sample)
        if observed_fault is not None or outcome is CheckOutcome.RETIREMENT_UNCONFIRMED:
            return self._finish(CheckPhase.SUPERSEDED if revoke else CheckPhase.REFUSED, ticket,
                                revoke=revoke, quarantined=True, awaiting_diagnostic=True)
        retired = type(outcome) is CheckOutcome and observation.retirement_confirmed is True
        if (outcome is CheckOutcome.OBSERVED and first is None and revoke is None
                and _receipt_inventory(ticket, sample, observation.receipt) is None):
            first = Finding(Fault.INVALID_OBSERVATION)
        if first is not None or revoke is not None or not retired:
            return self._finish(CheckPhase.SUPERSEDED if revoke else CheckPhase.REFUSED, ticket,
                                first=first, revoke=revoke, quarantined=not retired)
        return self._finish(CheckPhase.CHECK_PASSED, ticket, receipt=observation.receipt)

    @staticmethod
    def _observation_cause(ticket: CheckTicket, observation: CheckObservation) -> Finding | None:
        outcome = observation.outcome
        if type(outcome) is not CheckOutcome:
            return Finding(Fault.INVALID_OBSERVATION)
        if outcome in _PROBE_FAULT:
            return Finding(_PROBE_FAULT[outcome])
        if outcome is CheckOutcome.OBSERVED:
            return assess_developer_check(ticket.context.graph_kind, observation.facts)
        return None

    def _stop(self, ticket: CheckTicket, cause: Fault, retirement_confirmed: bool) -> CheckDecision:
        current = self._current
        if (type(ticket) is not CheckTicket or ticket is not current.ticket
                or (current.phase not in _LIVE_PHASES and not self._awaiting_diagnostic)):
            return self._refuse(Fault.STALE_OPERATION)
        first = Finding(cause)
        if self._awaiting_diagnostic:
            return self._record_diagnostic(first, phase=CheckPhase.CANCELLED if cause is Fault.CANCELLED else None)
        phase = CheckPhase.CANCELLED if cause is Fault.CANCELLED else CheckPhase.REFUSED
        uncertain = current.phase is CheckPhase.CHECK_PENDING and retirement_confirmed is not True
        return self._finish(phase, ticket, first=first, quarantined=uncertain)

    def cancel(self, ticket: CheckTicket, *, retirement_confirmed: bool) -> CheckDecision:
        return self._stop(ticket, Fault.CANCELLED, retirement_confirmed)

    def expire(self, ticket: CheckTicket, *, retirement_confirmed: bool) -> CheckDecision:
        """Optional supervisor notification; both handoffs check their own window."""
        return self._stop(ticket, Fault.TIMED_OUT, retirement_confirmed)

    def confirm_retirement(self, ticket: CheckTicket, *, confirmed: bool) -> CheckDecision:
        """Accept explicit retirement evidence for the exact quarantined Check."""
        current = self._current
        if type(ticket) is not CheckTicket or ticket is not current.ticket or not current.retirement_unconfirmed:
            return self._refuse(Fault.STALE_OPERATION)
        if confirmed is not True:
            return current
        return self._finish(current.phase, ticket, first=current.first_cause, revoke=current.revocation,
                            awaiting_diagnostic=self._awaiting_diagnostic)

    def continue_exe(
        self, context: CheckContext, ticket: CheckTicket, *, explicit: bool,
        sample: WindowSample | None = None, receipt: MemberReceipt | None = None,
    ) -> CheckDecision:
        """Consume a matching advisory result once; never start the next stage."""
        if _is_package(context):
            return CheckDecision(CheckPhase.PACKAGE_BYPASS)
        current = self._current
        if type(ticket) is not CheckTicket or ticket is not current.ticket:
            return self._refuse(Fault.STALE_OPERATION)
        if current.phase in _LIVE_PHASES:
            fault = self._freshness_fault(ticket, context, sample)
            if fault is not None:
                return self._revoke(ticket, fault)
        if current.phase is not CheckPhase.CHECK_PASSED:
            return self._refuse(Fault.CHECK_REQUIRED)
        if explicit is not True:
            return self._refuse(Fault.EXPLICIT_CONTINUATION_REQUIRED)
        checked = current.receipt
        current_inventory = _receipt_inventory(ticket, sample, receipt)
        if current_inventory is None or sample.tick <= checked.sample.tick:
            return self._revoke(ticket, Finding(Fault.INVALID_OBSERVATION))
        if current_inventory != _receipt_inventory(ticket, checked.sample, checked):
            return self._revoke(ticket, Finding(Fault.STALE_OPERATION))
        return self._finish(CheckPhase.CONTINUATION_ELIGIBLE, ticket)
