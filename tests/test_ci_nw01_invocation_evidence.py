"""Synthetic-only exact identity, sealed-member and two-phase decision controls."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))

import nw01_invocation_evidence as a0


_AUTH = a0.SyntheticFixture.A0
_CLEAN, _RTX = tuple(a0.Operation)
_PASSED = (a0.Check.PASSED,) * len(a0.BUILD_CHECK_ORDER)


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def h(label):
    return hash_bytes(("offline-a0/" + label).encode("ascii"))


def seeded(*, role=a0.Role.FULL, exit_code=2, reason=a0.Reason.PHYSICAL_PENDING, checks=_PASSED,
           applicable=(_CLEAN, _RTX), missing=(_CLEAN, _RTX), hosted=True, include_product=True,
           producer=a0.ProducerOutcome.SUCCEEDED):
    """Independently choose known identities and synthetic reference bytes."""
    transport = (a0.Hosted(11, 12, 13, 14, 1, h("plan"), 15, producer) if hosted
                 else a0.Local(h("out of band invocation")))
    ident = a0.Identity(_AUTH, 1, "ca5a195b440340d4f51a3aa3f96e9880b7eb834f",
                        "70892fc6d90ce15baa4ed97fdaa1c42780816b55", h("pin authority"), role, transport)
    tools = tuple(a0.Tool(k, h("tool/" + k.value), h("owner/" + k.value)) for k in a0.ToolKind)
    report = a0.BuildReport(exit_code, reason, checks, missing)
    ref = ((a0.MemberKind.STATUS, a0.status_bytes(report)),)
    if include_product:
        ref += ((a0.MemberKind.SELECTED_PE, b"synthetic PE bytes"),
                (a0.MemberKind.DEPLOYMENT, b"synthetic deployment bytes"))
    archive = b"immutable synthetic protected archive bytes"
    expected = a0.ExpectedInvocation(
        ident, hash_bytes(archive), tuple(a0.MemberSpec(kind, len(raw), hash_bytes(raw)) for kind, raw in ref), tools,
        tuple(a0.Obligation(op, h("adapter/" + op.value), h("session/" + op.value)) for op in applicable))
    received = a0.SubmittedInvocation(ident._replace(), archive, tuple(a0.Member(k, b) for k, b in ref), tools, report)
    return expected, received


def witness(expected, operation, *, seal=None, result=a0.Check.PASSED):
    wanted = next(v for v in expected.applicable if v.operation is operation)
    raw = ("synthetic independently witnessed capture " + operation.value).encode("ascii")
    observed = a0.WitnessRecord(
        expected.identity, expected.archive_sha256,
        next(v.sha256 for v in expected.members if v.kind is a0.MemberKind.DEPLOYMENT),
        next(v.sha256 for v in expected.members if v.kind is a0.MemberKind.SELECTED_PE),
        seal, wanted, result, hash_bytes(raw))
    return a0.Witness(observed, observed._replace(), raw)


class TestNW01InvocationEvidence(unittest.TestCase):
    def assert_assess(self, result, code, expected, received, initial=(), activation=_AUTH):
        outcome = a0.assess_invocation(activation, expected, received, initial)
        self.assertIs(outcome.result, result)
        self.assertEqual(outcome.exit_code, code)
        if result is not a0.Result.NONCERTIFYING_CANDIDATE:
            self.assertIsNone(outcome.pending)
        return outcome

    def test_exact_independent_handoff_is_noncertifying_for_hosted_and_local(self):
        for hosted in (True, False):
            with self.subTest(hosted=hosted):
                expected, received = seeded(hosted=hosted)
                result = self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received)
                self.assertEqual(result.pending.missing, (_CLEAN, _RTX))
                self.assertEqual(len(result.pending.seal), 64)
                self.assertEqual(a0.assess_invocation(_AUTH, expected, received), result)
                self.assertEqual(received.report.exit_code, 2)

    def test_same_head_attempt_role_artifact_and_bytes_do_not_substitute(self):
        expected, received = seeded()
        i, t = received.identity, received.identity.transport
        for changes in (dict(attempt=2), dict(artifact=16), dict(repository=99), dict(workflow=98),
                        dict(job=97), dict(run=96), dict(plan_sha256=h("other plan")),
                        dict(outcome=a0.ProducerOutcome.UNAVAILABLE)):
            with self.subTest(changes=changes):
                self.assert_assess(a0.Result.INVALID_PROOF, 1, expected,
                                   received._replace(identity=i._replace(transport=t._replace(**changes))))
        for changes in (dict(role=a0.Role.BUILD_CHECKS), dict(pin_sha256=h("other pin")), dict(tree="a" * 40),
                        dict(version=0), dict(version=True), dict(source="b" * 40)):
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected,
                               received._replace(identity=i._replace(**changes)))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(archive=received.archive + b"x"))
        loc, original = seeded(hosted=False)
        self.assert_assess(a0.Result.INVALID_PROOF, 1, loc, original._replace(identity=original.identity._replace(
            transport=original.identity.transport._replace(invocation_sha256=h("different local invocation")))))

    def test_real_or_self_asserted_activation_is_refused_before_input_inspection(self):
        expected, received = seeded()
        self.assert_assess(a0.Result.REFUSED_AUTHORITY, 1, expected, received, activation="nw51-offline-a0")

        class SelfAsserted(a0.SubmittedInvocation):
            valid_native = True

        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, SelfAsserted(*received))

    def test_sealed_inventory_members_and_status_are_not_coercible(self):
        expected, received = seeded()
        s, exe, deployment = received.members
        for members in ((s, exe), (s, exe, exe), (s, deployment, exe),
                        (s, exe._replace(raw=b"substituted PE"), deployment),
                        (s, exe._replace(raw=bytearray(exe.raw)), deployment)):
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(members=members))
        forged = received.report._replace(missing=(_RTX,))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(report=forged))
        changed = s._replace(raw=a0.status_bytes(forged))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected,
                           received._replace(report=forged, members=(changed, exe, deployment)))

        class Trap(str):
            def __eq__(self, _other):
                raise AssertionError("untyped equality invoked")

        i = received.identity._replace(pin_sha256=Trap(received.identity.pin_sha256))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(identity=i))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(archive=float("nan")))

    def test_wrong_owned_tool_is_invalid_and_absent_tool_could_only_be_unavailable(self):
        expected, received = seeded()
        *tools, rc = received.tools
        bad = (*tools, rc._replace(owner_sha256=h("wrong RC owner")))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(tools=bad))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(tools=(*tools, None)))
        expected, received = seeded(exit_code=3, reason=a0.Reason.ESSENTIAL_UNAVAILABLE, missing=())
        self.assert_assess(a0.Result.ESSENTIAL_UNAVAILABLE, 3, expected, received._replace(tools=(*tools, None)))

    def test_independent_assessments_distinguish_concrete_failure_and_unavailable(self):
        for status, reason, result, code in (
            (a0.Check.FAILED, a0.Reason.CONCRETE_FAILURE, a0.Result.CONCRETE_FAILURE, 1),
            (a0.Check.UNAVAILABLE, a0.Reason.ESSENTIAL_UNAVAILABLE, a0.Result.ESSENTIAL_UNAVAILABLE, 3),
        ):
            with self.subTest(status=status):
                checks = (status, *_PASSED[1:])
                expected, received = seeded(exit_code=code, reason=reason, checks=checks,
                                            missing=(), include_product=False)
                self.assert_assess(result, code, expected, received)
        expected, received = seeded(exit_code=3, reason=a0.Reason.ESSENTIAL_UNAVAILABLE, missing=(),
                                    include_product=False)
        self.assert_assess(a0.Result.ESSENTIAL_UNAVAILABLE, 3, expected, received)
        expected, received = seeded(include_product=False)
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received)

    def test_hosted_expected_producer_outcome_does_not_certify_an_unsuccessful_producer(self):
        for producer, exit_code, reason, result in (
            (a0.ProducerOutcome.FAILED, 1, a0.Reason.CONCRETE_FAILURE, a0.Result.CONCRETE_FAILURE),
            (a0.ProducerOutcome.UNAVAILABLE, 3, a0.Reason.ESSENTIAL_UNAVAILABLE, a0.Result.ESSENTIAL_UNAVAILABLE),
        ):
            expected, received = seeded(producer=producer, exit_code=exit_code, reason=reason, missing=())
            self.assert_assess(result, exit_code, expected, received)
            expected, received = seeded(producer=producer)
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received)

    def test_check_result_and_physical_applicability_remain_role_specific(self):
        expected, received = seeded(role=a0.Role.BUILD_CHECKS, exit_code=0, reason=a0.Reason.COMPLETE,
                                    applicable=(), missing=())
        self.assert_assess(a0.Result.SYNTHETIC_BUILD_CHECKS, 0, expected, received)
        self.assertEqual(a0.reconcile(_AUTH, expected, received, ()).result, a0.ReturnResult.REFUSED_ORIGINAL)
        expected, received = seeded(exit_code=0, reason=a0.Reason.COMPLETE, applicable=(), missing=())
        self.assert_assess(a0.Result.SYNTHETIC_FULL, 0, expected, received)
        exact, full = seeded(exit_code=0, reason=a0.Reason.COMPLETE, missing=())
        self.assert_assess(a0.Result.SYNTHETIC_FULL, 0, exact, full,
                           (witness(exact, _CLEAN), witness(exact, _RTX)))
        invalid, same = seeded(role=a0.Role.BUILD_CHECKS)
        self.assert_assess(a0.Result.INVALID_PROOF, 1, invalid, same)

    def test_pending_reason_and_exact_missing_subset_are_recomputed(self):
        for settings in (dict(missing=(_RTX,)), dict(reason=a0.Reason.ESSENTIAL_UNAVAILABLE),
                         dict(exit_code=3), dict(exit_code=0, reason=a0.Reason.COMPLETE, missing=()),
                         dict(checks=(a0.Check.UNAVAILABLE, *_PASSED[1:]))):
            expected, received = seeded(**settings)
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received)
        expected, received = seeded(missing=(_RTX,))
        clean = witness(expected, _CLEAN)
        self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received, (clean,))
        expected, received = seeded(exit_code=1, reason=a0.Reason.CONCRETE_FAILURE, missing=())
        negative = witness(expected, _CLEAN, result=a0.Check.FAILED)
        self.assert_assess(a0.Result.CONCRETE_FAILURE, 1, expected, received, (negative,))

    def test_present_invalid_witness_is_not_absent(self):
        expected, received = seeded()
        w = witness(expected, _CLEAN)
        for bad in (None, w._replace(raw=b"changed"), w._replace(claimed=w.claimed._replace(pe_sha256=h("other PE"))),
                    w._replace(observed=w.observed._replace(pending_seal=h("foreign prior seal")))):
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received, (bad,))

    def test_separate_return_join_preserves_original_exit_two_and_rejects_bad_evidence(self):
        expected, received = seeded()
        original = a0.assess_invocation(_AUTH, expected, received)
        seal = original.pending.seal
        c, r = (witness(expected, op, seal=seal) for op in (_CLEAN, _RTX))
        for supplied, outcome in (
            ((c, r), a0.ReturnResult.SYNTHETIC_RECONCILED),
            ((c,), a0.ReturnResult.RETURN_INCOMPLETE),
            ((), a0.ReturnResult.RETURN_INCOMPLETE),
            ((c, c), a0.ReturnResult.INVALID_RETURN),
            ((r, c), a0.ReturnResult.INVALID_RETURN),
            ((c, r._replace(raw=b"altered")), a0.ReturnResult.INVALID_RETURN),
            ((c, witness(expected, _RTX, seal=h("stale original"))), a0.ReturnResult.INVALID_RETURN),
            ((c, witness(expected, _RTX, seal=seal, result=a0.Check.FAILED)), a0.ReturnResult.RETURN_FAILURE),
        ):
            with self.subTest(outcome=outcome):
                check = a0.reconcile(_AUTH, expected, received, supplied)
                self.assertEqual(check, a0.Reconciliation(outcome, original))
        self.assertEqual(a0.assess_invocation(_AUTH, expected, received), original)
        self.assertEqual(received.report.exit_code, 2)

    def test_context_bound_pending_seal_and_return_binding_fields(self):
        expected, received = seeded()
        original = a0.assess_invocation(_AUTH, expected, received)
        seal = original.pending.seal
        i = expected.identity._replace(transport=expected.identity.transport._replace(attempt=2))
        other = a0.assess_invocation(_AUTH, expected._replace(identity=i), received._replace(identity=i))
        self.assertNotEqual(seal, other.pending.seal)
        w = witness(expected, _CLEAN, seal=seal)
        for changes in (dict(identity=i), dict(archive_sha256=h("late archive")),
                        dict(deployment_sha256=h("other deployment")), dict(pe_sha256=h("other PE")),
                        dict(obligation=w.observed.obligation._replace(adapter_sha256=h("other adapter"))),
                        dict(obligation=w.observed.obligation._replace(session_sha256=h("other session"))),
                        dict(obligation=w.observed.obligation._replace(operation=_RTX))):
            fact = w.observed._replace(**changes)
            result = a0.reconcile(_AUTH, expected, received, (w._replace(observed=fact, claimed=fact),))
            self.assertEqual(result, a0.Reconciliation(a0.ReturnResult.INVALID_RETURN, original))
