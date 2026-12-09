"""NW-51 A0: an inert synthetic invocation and reconciliation model.

The caller supplies expected context and observation test doubles independently.
This does not authenticate an issuer, parse an archive, or qualify a product,
build host, device or operation.
"""
from enum import Enum
from hashlib import sha256
import json
from typing import NamedTuple


class SyntheticFixture(Enum):
    A0 = "nw51-offline-a0"


class Role(Enum):
    BUILD_CHECKS = "build-checks"
    FULL = "full"


class ProducerOutcome(Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"


class MemberKind(Enum):
    STATUS = "status"
    SELECTED_PE = "selected-pe"
    DEPLOYMENT = "deployment"


class ToolKind(Enum):
    CL = "cl"
    LINK = "link"
    CLANG_CL = "clang-cl"
    LLD_LINK = "lld-link"
    RC = "rc"


class Check(Enum):
    PASSED = "passed"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"


# An exact, versioned order of synthetic concrete build-check slots.
BUILD_CHECK_ORDER = ("compiler", "fixture", "crt", "abi", "pdb", "repro", "size")


class Operation(Enum):
    CLEAN_SYSTEM = "nw01-clean-system"
    RTX_ADA_REFERENCE = "nw01-rtx-ada-reference"
    RTX_BLACKWELL_TIER = "nw01-rtx-blackwell-tier"


class Reason(Enum):
    COMPLETE = "complete"
    CONCRETE_FAILURE = "concrete-failure"
    PHYSICAL_PENDING = "physical-pending"
    ESSENTIAL_UNAVAILABLE = "essential-unavailable"


class Result(Enum):
    REFUSED_AUTHORITY = "refused-authority"
    INVALID_PROOF = "invalid-proof"
    CONCRETE_FAILURE = "concrete-failure"
    ESSENTIAL_UNAVAILABLE = "essential-unavailable"
    SYNTHETIC_BUILD_CHECKS = "synthetic-build-checks"
    SYNTHETIC_FULL = "synthetic-full"
    NONCERTIFYING_CANDIDATE = "noncertifying-candidate"


class ReturnResult(Enum):
    REFUSED_ORIGINAL = "refused-original"
    INVALID_RETURN = "invalid-return"
    RETURN_FAILURE = "return-failure"
    RETURN_INCOMPLETE = "return-incomplete"
    SYNTHETIC_RECONCILED = "synthetic-reconciled"


class Hosted(NamedTuple):
    repository: int
    workflow: int
    job: int
    run: int
    attempt: int
    plan_sha256: str
    artifact: int
    outcome: ProducerOutcome


class Local(NamedTuple):
    invocation_sha256: str


class Identity(NamedTuple):
    scope: SyntheticFixture
    version: int
    source: str
    tree: str
    pin_sha256: str
    role: Role
    transport: Hosted | Local


class MemberSpec(NamedTuple):
    kind: MemberKind
    size: int
    sha256: str


class Member(NamedTuple):
    kind: MemberKind
    raw: bytes


class Tool(NamedTuple):
    kind: ToolKind
    executable_sha256: str
    owner_sha256: str


class Obligation(NamedTuple):
    operation: Operation
    adapter_sha256: str
    session_sha256: str
    capture_token: str  # Preissued opaque ID, never a preimage commitment to future result bytes.


class ExpectedInvocation(NamedTuple):
    identity: Identity
    archive_sha256: str
    members: tuple[MemberSpec, ...]
    tools: tuple[Tool | None, ...]
    applicable: tuple[Obligation, ...]


class BuildReport(NamedTuple):
    exit_code: int
    reason: Reason
    checks: tuple[Check, ...]
    missing: tuple[Operation, ...]


class SubmittedInvocation(NamedTuple):
    identity: Identity
    archive: bytes
    members: tuple[Member, ...]
    tools: tuple[Tool | None, ...]
    report: BuildReport


class WitnessRecord(NamedTuple):
    identity: Identity
    archive_sha256: str
    deployment_sha256: str
    pe_sha256: str
    pending_seal: str | None
    obligation: Obligation
    result: Check
    raw_sha256: str


class Witness(NamedTuple):
    observed: WitnessRecord
    claimed: WitnessRecord
    raw: bytes


class Pending(NamedTuple):
    seal: str
    missing: tuple[Operation, ...]


class Decision(NamedTuple):
    result: Result
    exit_code: int
    pending: Pending | None = None


class Reconciliation(NamedTuple):
    result: ReturnResult
    original: Decision


_SCHEMA = SyntheticFixture.A0
_MEMBER_ORDER = tuple(MemberKind)
_TOOL_ORDER = tuple(ToolKind)
_OPERATION_ORDER = tuple(Operation)
# Only in-memory test buffers are accepted; these are not product size limits.
_MEMBER_LIMIT = 256 * 1024
_ARCHIVE_LIMIT = 1024 * 1024


def _record(value, kind, *validators):
    return (type(value) is kind and len(value) == len(validators)
            and all(check(field) for check, field in zip(validators, value, strict=True)))


def _enum(kind):
    return lambda v: type(v) is kind


def _digest(raw):
    return sha256(raw).hexdigest()


def _hex(value, size):
    return type(value) is str and len(value) == size and all(c in "0123456789abcdef" for c in value)


def _hash(value):
    return _hex(value, 64)


def _git(value):
    return _hex(value, 40)


def _id(value):
    return type(value) is int and 0 < value < 1 << 64


def _byte_buffer(value, limit):
    return type(value) is bytes and 0 < len(value) <= limit


def _transport(value):
    return (_record(value, Hosted, *(_id,) * 5, _hash, _id, _enum(ProducerOutcome))
            or _record(value, Local, _hash))


def _identity(value):
    return _record(value, Identity, lambda v: v is _SCHEMA, lambda v: type(v) is int and v == 1,
                   _git, _git, _hash, _enum(Role), _transport)


def _member_spec(value):
    return _record(value, MemberSpec, _enum(MemberKind),
                   lambda n: type(n) is int and 0 < n <= _MEMBER_LIMIT, _hash)


def _member(value):
    return _record(value, Member, _enum(MemberKind), lambda b: _byte_buffer(b, _MEMBER_LIMIT))


def _ordered(values, universe, validator, key):
    if (type(values) is not tuple or len(values) > len(universe)
            or not all(validator(v) for v in values)):
        return False
    order = [universe.index(key(v)) for v in values]
    return all(a < b for a, b in zip(order, order[1:]))


def _members(values, validator):
    return (_ordered(values, _MEMBER_ORDER, validator, lambda v: v.kind)
            and bool(values) and values[0].kind is MemberKind.STATUS)


def _tools(values):
    return (type(values) is tuple and len(values) == len(_TOOL_ORDER)
            and all(v is None or (_record(v, Tool, _enum(ToolKind), _hash, _hash) and v.kind is kind)
                    for kind, v in zip(_TOOL_ORDER, values, strict=True)))


def _obligation(value):
    return _record(value, Obligation, _enum(Operation), _hash, _hash, _hash)


def _applicable(values):
    if not _ordered(values, _OPERATION_ORDER, _obligation, lambda v: v.operation):
        return False
    # Independently enrolled roles never share a token or session.
    # CleanSystem may reuse an adapter; the two different RTX tiers may not.
    return (len({v.capture_token for v in values}) == len(values)
            and len({v.session_sha256 for v in values}) == len(values)
            and len({v.adapter_sha256 for v in values if v.operation is not Operation.CLEAN_SYSTEM})
            == sum(v.operation is not Operation.CLEAN_SYSTEM for v in values))


def _missing(values):
    return _ordered(values, _OPERATION_ORDER, _enum(Operation), lambda v: v)


def _expected(value):
    return (_record(value, ExpectedInvocation, _identity, _hash,
                    lambda v: _members(v, _member_spec), _tools, _applicable)
            and (value.identity.role is Role.FULL or not value.applicable))


def _report(value):
    return _record(value, BuildReport, lambda v: type(v) is int and 0 <= v <= 3,
                   _enum(Reason), lambda v: type(v) is tuple and len(v) == len(BUILD_CHECK_ORDER)
                   and all(type(check) is Check for check in v), _missing)


def _canonical(scalars):
    return json.dumps(scalars, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def status_bytes(report):
    """Fixed synthetic status member; there is deliberately no archive parser."""
    if not _report(report):
        raise ValueError("invalid synthetic build report")
    return _canonical(["nw51-a0-status-v1", report.exit_code, report.reason.value,
                       [v.value for v in report.checks], [v.value for v in report.missing]])


def _submission(value):
    return _record(value, SubmittedInvocation, _identity, lambda v: _byte_buffer(v, _ARCHIVE_LIMIT),
                   lambda v: _members(v, _member), _tools, _report)


def _member_identity(value):
    return MemberSpec(value.kind, len(value.raw), _digest(value.raw))


def _identity_token(identity):
    t = identity.transport
    if type(t) is Hosted:
        transport = ["hosted", *t[:-1], t.outcome.value]
    else:
        transport = ["local", t.invocation_sha256]
    return [identity.scope.value, identity.version, identity.source, identity.tree,
            identity.pin_sha256, identity.role.value, transport]


def _pending_seal(expected, initial):
    return _digest(_canonical([
        "nw51-a0-original-pending-v3", _identity_token(expected.identity), expected.archive_sha256,
        [[v.kind.value, v.size, v.sha256] for v in expected.members],
        [[v.kind.value, v.executable_sha256, v.owner_sha256] for v in expected.tools],
        [[v.operation.value, v.adapter_sha256, v.session_sha256, v.capture_token]
         for v in expected.applicable],
        [[v.observed.obligation.operation.value, v.observed.raw_sha256] for v in initial],
    ]))


def _witness_record(value):
    return _record(value, WitnessRecord, _identity, _hash, _hash, _hash,
                   lambda v: v is None or _hash(v), _obligation,
                   lambda v: v is Check.PASSED or v is Check.FAILED, _hash)


def _witness(value):
    return _record(value, Witness, _witness_record, _witness_record, lambda v: _byte_buffer(v, _MEMBER_LIMIT))


def _observations(values, expected, allowed, seal, prior_digests=()):
    if not _ordered(values, _OPERATION_ORDER, _witness, lambda v: v.observed.obligation.operation):
        return None
    specs = {v.operation: v for v in expected.applicable}
    members = {v.kind: v.sha256 for v in expected.members}
    if values and (MemberKind.DEPLOYMENT not in members or MemberKind.SELECTED_PE not in members):
        return None
    results = {}
    # Only independently observed digests count; reject role-to-role replay
    # both within this intake and across the already admitted initial roles.
    digests = set(prior_digests)
    for value in values:
        fact = value.observed
        op = fact.obligation.operation
        if (op not in allowed or fact.obligation != specs[op]
                or (fact.identity, fact.archive_sha256, fact.deployment_sha256, fact.pe_sha256, fact.pending_seal)
                != (expected.identity, expected.archive_sha256, members[MemberKind.DEPLOYMENT],
                    members[MemberKind.SELECTED_PE], seal)
                or value.claimed != fact or _digest(value.raw) != fact.raw_sha256
                or fact.raw_sha256 in digests):
            return None
        digests.add(fact.raw_sha256)
        results[op] = fact.result
    return results


def assess_invocation(activation, expected, received, initial=()):
    """Check exact synthetic sealed inputs and derive one closed exit outcome."""
    if activation is not _SCHEMA:
        return Decision(Result.REFUSED_AUTHORITY, 1)
    invalid = Decision(Result.INVALID_PROOF, 1)
    if not _expected(expected) or not _submission(received):
        return invalid
    report = received.report
    if (received.identity != expected.identity or _digest(received.archive) != expected.archive_sha256
            or tuple(map(_member_identity, received.members)) != expected.members
            or received.members[0].raw != status_bytes(report)
            or any(t is not None and t != known for t, known in zip(received.tools, expected.tools, strict=True))):
        return invalid
    applicable = tuple(v.operation for v in expected.applicable)
    observed = _observations(initial, expected, applicable, None)
    if observed is None:
        return invalid
    missing = ()
    producer = expected.identity.transport.outcome if type(expected.identity.transport) is Hosted else None
    if Check.FAILED in report.checks or Check.FAILED in observed.values() or producer is ProducerOutcome.FAILED:
        decision, reason = Decision(Result.CONCRETE_FAILURE, 1), Reason.CONCRETE_FAILURE
    elif (Check.UNAVAILABLE in report.checks or any(v is None for v in received.tools)
          or len(expected.members) != len(_MEMBER_ORDER) or producer is ProducerOutcome.UNAVAILABLE):
        decision, reason = Decision(Result.ESSENTIAL_UNAVAILABLE, 3), Reason.ESSENTIAL_UNAVAILABLE
    else:
        missing = tuple(op for op in applicable if op not in observed)
        if missing:
            decision = Decision(Result.NONCERTIFYING_CANDIDATE, 2, Pending(_pending_seal(expected, initial), missing))
            reason = Reason.PHYSICAL_PENDING
        else:
            result = Result.SYNTHETIC_FULL if expected.identity.role is Role.FULL else Result.SYNTHETIC_BUILD_CHECKS
            decision, reason = Decision(result, 0), Reason.COMPLETE
    if (report.exit_code, report.reason, report.missing) != (decision.exit_code, reason, missing):
        return invalid
    return decision


def reconcile(activation, expected, received, returned, *, initial=()):
    """Independently join a separate synthetic return without rewriting exit 2."""
    original = assess_invocation(activation, expected, received, initial)
    if original.result is not Result.NONCERTIFYING_CANDIDATE:
        return Reconciliation(ReturnResult.REFUSED_ORIGINAL, original)
    pending = original.pending
    # The original decision has already validated every initial observation.
    admitted = tuple(value.observed.raw_sha256 for value in initial)
    observed = _observations(returned, expected, pending.missing, pending.seal, admitted)
    if observed is None:
        result = ReturnResult.INVALID_RETURN
    elif Check.FAILED in observed.values():
        result = ReturnResult.RETURN_FAILURE
    elif len(observed) != len(pending.missing):
        result = ReturnResult.RETURN_INCOMPLETE
    else:
        result = ReturnResult.SYNTHETIC_RECONCILED
    return Reconciliation(result, original)
