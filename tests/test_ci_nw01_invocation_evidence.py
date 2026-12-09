"""Synthetic-only exact identity, sealed-member and two-phase decision controls."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))

import nw01_invocation_evidence as a0


_AUTH = a0.SyntheticFixture.A0
_CLEAN, _ADA, _BLACKWELL = tuple(a0.Operation)
_PASSED = (a0.Check.PASSED,) * len(a0.BUILD_CHECK_ORDER)


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def h(label):
    return hash_bytes(("offline-a0/" + label).encode("ascii"))


def capture(operation):
    return ("synthetic independently witnessed capture " + operation.value).encode("ascii")


def seeded(*, role=a0.Role.FULL, exit_code=2, reason=a0.Reason.PHYSICAL_PENDING, checks=_PASSED,
           applicable=(_CLEAN, _BLACKWELL), missing=(_CLEAN, _BLACKWELL), hosted=True, include_product=True,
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
        tuple(a0.Obligation(op, h("adapter/" + op.value), h("session/" + op.value), h("preissued token/" + op.value))
              for op in applicable))
    received = a0.SubmittedInvocation(ident._replace(), archive, tuple(a0.Member(k, b) for k, b in ref), tools, report)
    return expected, received


def witness(expected, operation, *, seal=None, result=a0.Check.PASSED, raw=None):
    wanted = next(v for v in expected.applicable if v.operation is operation)
    raw = capture(operation) if raw is None else raw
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
                self.assertEqual(result.pending.missing, (_CLEAN, _BLACKWELL))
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
        forged = received.report._replace(missing=(_BLACKWELL,))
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
                           (witness(exact, _CLEAN), witness(exact, _BLACKWELL)))
        invalid, same = seeded(role=a0.Role.BUILD_CHECKS)
        self.assert_assess(a0.Result.INVALID_PROOF, 1, invalid, same)

    def test_pending_reason_and_exact_missing_subset_are_recomputed(self):
        for settings in (dict(missing=(_BLACKWELL,)), dict(reason=a0.Reason.ESSENTIAL_UNAVAILABLE),
                         dict(exit_code=3), dict(exit_code=0, reason=a0.Reason.COMPLETE, missing=()),
                         dict(checks=(a0.Check.UNAVAILABLE, *_PASSED[1:]))):
            expected, received = seeded(**settings)
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received)
        expected, received = seeded(missing=(_BLACKWELL,))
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
        c, r = (witness(expected, op, seal=seal) for op in (_CLEAN, _BLACKWELL))
        for supplied, outcome in (
            ((c, r), a0.ReturnResult.SYNTHETIC_RECONCILED),
            ((c,), a0.ReturnResult.RETURN_INCOMPLETE),
            ((), a0.ReturnResult.RETURN_INCOMPLETE),
            ((c, c), a0.ReturnResult.INVALID_RETURN),
            ((r, c), a0.ReturnResult.INVALID_RETURN),
            ((c, r._replace(raw=b"altered")), a0.ReturnResult.INVALID_RETURN),
            ((c, witness(expected, _BLACKWELL, seal=h("stale original"))), a0.ReturnResult.INVALID_RETURN),
            ((c, witness(expected, _BLACKWELL, seal=seal, result=a0.Check.FAILED)), a0.ReturnResult.RETURN_FAILURE),
        ):
            with self.subTest(outcome=outcome):
                check = a0.reconcile(_AUTH, expected, received, supplied)
                self.assertEqual(check, a0.Reconciliation(outcome, original))
        self.assertEqual(a0.assess_invocation(_AUTH, expected, received), original)
        self.assertEqual(received.report.exit_code, 2)

    def test_independent_ada_blackwell_and_clean_are_distinct_and_all_must_return(self):
        roles = (_CLEAN, _ADA, _BLACKWELL)
        expected, received = seeded(applicable=roles, missing=roles)
        original = self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received)
        self.assertEqual(original.pending.missing, roles)
        clean, ada, blackwell = (witness(expected, op, seal=original.pending.seal) for op in roles)
        ada_anchor, blackwell_anchor = (w.observed.obligation for w in (ada, blackwell))

        def change_return(value, *, obligation=None, raw=None):
            new_raw = value.raw if raw is None else raw
            fact = value.observed._replace(
                obligation=value.observed.obligation if obligation is None else obligation,
                raw_sha256=hash_bytes(new_raw))
            return a0.Witness(fact, fact._replace(), new_raw)

        for supplied, outcome in (
            ((clean, ada, blackwell), a0.ReturnResult.SYNTHETIC_RECONCILED),
            ((clean, ada), a0.ReturnResult.RETURN_INCOMPLETE),
            ((clean, blackwell), a0.ReturnResult.RETURN_INCOMPLETE),
            ((ada, blackwell), a0.ReturnResult.RETURN_INCOMPLETE),
            ((clean, ada, ada), a0.ReturnResult.INVALID_RETURN),
            ((clean, blackwell, ada), a0.ReturnResult.INVALID_RETURN),
            ((clean, ada, change_return(blackwell, obligation=blackwell_anchor._replace(
                operation=_ADA))), a0.ReturnResult.INVALID_RETURN),
            ((clean, ada, change_return(blackwell, obligation=blackwell_anchor._replace(
                session_sha256=ada_anchor.session_sha256))), a0.ReturnResult.INVALID_RETURN),
            ((clean, ada, change_return(blackwell, obligation=blackwell_anchor._replace(
                adapter_sha256=ada_anchor.adapter_sha256))), a0.ReturnResult.INVALID_RETURN),
            ((clean, ada, change_return(blackwell, raw=ada.raw)), a0.ReturnResult.INVALID_RETURN),
            ((clean, change_return(ada, obligation=ada_anchor._replace(
                capture_token=blackwell_anchor.capture_token), raw=blackwell.raw),
              change_return(blackwell, obligation=blackwell_anchor._replace(
                  capture_token=ada_anchor.capture_token), raw=ada.raw)), a0.ReturnResult.INVALID_RETURN),
            ((clean, ada, change_return(blackwell, obligation=blackwell_anchor._replace(
                capture_token=h("stale capture token")))), a0.ReturnResult.INVALID_RETURN),
        ):
            with self.subTest(outcome=outcome, supplied=supplied):
                self.assertEqual(a0.reconcile(_AUTH, expected, received, supplied),
                                 a0.Reconciliation(outcome, original))
        for field in ("adapter_sha256", "session_sha256", "capture_token"):
            duplicate = blackwell_anchor._replace(**{field: getattr(ada_anchor, field)})
            self.assert_assess(a0.Result.INVALID_PROOF, 1, expected._replace(
                applicable=(*expected.applicable[:2], duplicate)), received)
        self.assertEqual(received.report.exit_code, 2)

    def test_future_capture_bytes_are_observed_after_seal_not_pre_enrolled(self):
        roles = (_ADA, _BLACKWELL)
        expected, received = seeded(applicable=roles, missing=roles)
        original = self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received)
        seal = original.pending.seal

        # The model accepts fresh result bytes known only to separate intake,
        # not to any enrollment or to the earlier Full report/status bytes.
        def fresh_result(operation, ordinal):
            return b"new result after pending:" + bytes.fromhex(seal) + operation.value.encode() + bytes([ordinal])

        for ordinal in (1, 2):
            returned = tuple(witness(expected, op, seal=seal, raw=fresh_result(op, ordinal)) for op in roles)
            self.assertEqual(a0.reconcile(_AUTH, expected, received, returned),
                             a0.Reconciliation(a0.ReturnResult.SYNTHETIC_RECONCILED, original))
            self.assertEqual(a0.reconcile(_AUTH, expected, received, returned[:1]),
                             a0.Reconciliation(a0.ReturnResult.RETURN_INCOMPLETE, original))
            ada, blackwell = returned
            self.assertNotEqual(blackwell.observed.raw_sha256, blackwell.observed.obligation.capture_token)
            stale = blackwell.claimed._replace(raw_sha256=hash_bytes(fresh_result(_BLACKWELL, 0)))
            forged = blackwell.claimed._replace(raw_sha256=hash_bytes(ada.raw))
            for bad in (blackwell._replace(claimed=forged),
                        blackwell._replace(claimed=stale, observed=stale),
                        blackwell._replace(raw=ada.raw, claimed=forged)):
                self.assertEqual(a0.reconcile(_AUTH, expected, received, (ada, bad)),
                                 a0.Reconciliation(a0.ReturnResult.INVALID_RETURN, original))
        self.assertEqual(a0.assess_invocation(_AUTH, expected, received), original)
        self.assertEqual(received.report.exit_code, 2)

    def test_return_cannot_replay_an_independently_admitted_initial_capture_digest(self):
        roles = (_ADA, _BLACKWELL)
        expected, received = seeded(applicable=roles, missing=(_BLACKWELL,))
        ada = witness(expected, _ADA)
        original = self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received, (ada,))
        duplicate = witness(expected, _BLACKWELL, seal=original.pending.seal, raw=ada.raw)
        self.assertEqual(a0.reconcile(_AUTH, expected, received, (duplicate,), initial=(ada,)),
                         a0.Reconciliation(a0.ReturnResult.INVALID_RETURN, original))
        fresh = witness(expected, _BLACKWELL, seal=original.pending.seal)
        self.assertEqual(a0.reconcile(_AUTH, expected, received, (fresh,), initial=(ada,)),
                         a0.Reconciliation(a0.ReturnResult.SYNTHETIC_RECONCILED, original))

    def test_generic_rtx_and_unexpected_tier_refused_single_ada_only_if_independent(self):
        expected, received = seeded(applicable=(_ADA,), missing=(_ADA,))
        original = self.assert_assess(a0.Result.NONCERTIFYING_CANDIDATE, 2, expected, received)
        ada = witness(expected, _ADA, seal=original.pending.seal)
        self.assertEqual(a0.reconcile(_AUTH, expected, received, (ada,)),
                         a0.Reconciliation(a0.ReturnResult.SYNTHETIC_RECONCILED, original))
        for role in (_BLACKWELL, _CLEAN, "nw01-physical-rtx"):
            claimed = ada.observed._replace(obligation=ada.observed.obligation._replace(operation=role))
            self.assertEqual(a0.reconcile(_AUTH, expected, received, (ada._replace(
                observed=claimed, claimed=claimed),)).result, a0.ReturnResult.INVALID_RETURN)
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected, received._replace(
            report=received.report._replace(missing=("nw01-physical-rtx",))))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, expected._replace(applicable=(
            expected.applicable[0]._replace(operation="nw01-physical-rtx"),)), received)
        both, _ = seeded(applicable=(_ADA, _BLACKWELL), missing=(_ADA, _BLACKWELL))
        self.assert_assess(a0.Result.INVALID_PROOF, 1, both, received)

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
                        dict(obligation=w.observed.obligation._replace(operation=_BLACKWELL))):
            fact = w.observed._replace(**changes)
            result = a0.reconcile(_AUTH, expected, received, (w._replace(observed=fact, claimed=fact),))
            self.assertEqual(result, a0.Reconciliation(a0.ReturnResult.INVALID_RETURN, original))
