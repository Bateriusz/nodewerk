from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_developer_preflight import (  # noqa: E402
    Activation,
    CheckContext,
    CheckObservation,
    CheckOutcome,
    CheckPhase,
    CheckTicket,
    CheckWindow,
    DeveloperCheck,
    DeveloperFacts,
    Evidence,
    Fault,
    Finding,
    Gate,
    HostRoute,
    MemberFact,
    MemberIdentity,
    MemberReceipt,
    Subject,
    WindowSample,
    assess_developer_check,
    assess_members,
    expected_subjects,
)
from nw08_export_request import DeveloperPreflight, ExportAction, GraphKind  # noqa: E402


def good_members(gate=Gate.CHECK, kind=GraphKind.SCENE):
    return tuple(MemberFact(subject, Evidence.EXACT) for subject in expected_subjects(gate, kind))


def change_member(gate, kind, subject, state):
    return tuple(replace(member, evidence=state) if member.subject is subject else member
                 for member in good_members(gate, kind))


def good_facts():
    return DeveloperFacts(HostRoute.WINDOWS_X64_CHECKOUT, Evidence.EXACT, Activation.EXACT, good_members())


def check_context(**values):
    return replace(CheckContext(ExportAction.EXE, GraphKind.SCENE, 9, "scene-owner-A", "scene-exe",
                                "checkout-A", "pins-A", "activation-A", "window-A"), **values)


def window(ctx):
    return CheckWindow(ctx.window_identity, 10, 30)


def start(lane, ctx):
    return lane.begin_check(ctx, window=window(ctx))


def point(ctx, tick=20):
    return WindowSample(ctx.window_identity, tick)


def receipt(ticket, sample):
    return MemberReceipt(ticket, sample, tuple(
        MemberIdentity(subject, f"exact-observed-instance:{subject.value}")
        for subject in expected_subjects(Gate.CHECK, ticket.context.graph_kind)
    ))


def observed(ticket, facts=None, *, outcome=CheckOutcome.OBSERVED, retired=True, context=None, sample=None):
    value = good_facts() if facts is None and outcome is CheckOutcome.OBSERVED else facts
    return CheckObservation(ticket, context if context is not None else ticket.context, outcome, retired, value,
                            receipt(ticket, sample) if sample is not None else None)


def finish(lane, ctx, ticket, facts=None, **kw):
    sample = point(ticket.context)
    return lane.complete_check(ctx, observed(ticket, facts, sample=sample, **kw), sample=sample)


def proceed(lane, ctx, ticket, *, explicit=True):
    sample = point(ctx, 22)
    return lane.continue_exe(ctx, ticket, explicit=explicit, sample=sample, receipt=receipt(ticket, sample))


class DeveloperFactTests(unittest.TestCase):
    def test_exact_fabricated_check_passes_for_both_graph_kinds_without_helper(self):
        for kind in GraphKind:
            self.assertIsNone(assess_developer_check(kind, good_facts()))
        self.assertNotIn(Subject.HELPER_IMAGE, expected_subjects(Gate.CHECK, GraphKind.SCENE))
        self.assertNotIn(Subject.FRESH_OWNED_BUILD_ROOT, expected_subjects(Gate.CHECK, GraphKind.COMPOSITION))

    def test_portable_and_unsupported_or_unknown_host_results_are_distinct(self):
        for route, reason in ((HostRoute.PORTABLE_STUDIO, Fault.PORTABLE_STUDIO),
                              (HostRoute.UNSUPPORTED, Fault.UNSUPPORTED_HOST_OR_ROUTE),
                              (HostRoute.UNKNOWN, Fault.UNVERIFIED_IDENTITY)):
            with self.subTest(route=route):
                facts = DeveloperFacts(route, Evidence.UNKNOWN, Activation.UNKNOWN, ())
                finding = assess_developer_check(GraphKind.SCENE, facts)
                self.assertIs(finding.fault, reason)
                self.assertTrue(finding.remedy)

    def test_known_unactivated_missing_and_unverifiable_are_not_conflated(self):
        for installation, activation, finding in (
            (Evidence.EXACT, Activation.NOT_ACTIVATED, Finding(Fault.NOT_ACTIVATED, subject=Subject.ACTIVATION)),
            (Evidence.ABSENT, Activation.NOT_ACTIVATED, Finding(Fault.MISSING, subject=Subject.INSTALLATION)),
            (Evidence.UNKNOWN, Activation.NOT_ACTIVATED, Finding(Fault.UNVERIFIED_IDENTITY, subject=Subject.INSTALLATION)),
            (Evidence.EXACT, Activation.UNKNOWN, Finding(Fault.UNVERIFIED_IDENTITY, subject=Subject.ACTIVATION)),
            (Evidence.EXACT, Activation.FOREIGN, Finding(Fault.FOREIGN_IDENTITY, subject=Subject.ACTIVATION)),
        ):
            facts = replace(good_facts(), installation=installation, activation=activation)
            with self.subTest(facts=facts):
                self.assertEqual(assess_developer_check(GraphKind.SCENE, facts), finding)

    def test_foreign_first_matches_cannot_resolve_to_exe_ready(self):
        for subject in (Subject.CXX_COMPILER, Subject.LINKER, Subject.RESOURCE_COMPILER,
                        Subject.MT, Subject.AR, Subject.INCLUDE_LIB_ORDER):
            with self.subTest(subject=subject):
                facts = replace(good_facts(), members=change_member(Gate.CHECK, GraphKind.SCENE,
                                                                  subject, Evidence.FOREIGN))
                finding = assess_developer_check(GraphKind.SCENE, facts)
                self.assertEqual(finding, Finding(Fault.FOREIGN_FIRST_MATCH, subject=subject))
                self.assertIn("shadowing", finding.remedy)
        self.assertIn(Subject.LINKER, expected_subjects(Gate.CHECK, GraphKind.SCENE))

    def test_wrong_version_wrong_architecture_and_missing_dxc_members_are_explicit(self):
        for subject, evidence, reason in (
            (Subject.NINJA, Evidence.WRONG_VERSION, Fault.WRONG_VERSION),
            (Subject.CMAKE, Evidence.WRONG_ARCHITECTURE, Fault.WRONG_ARCHITECTURE),
            (Subject.DXCOMPILER_DLL, Evidence.ABSENT, Fault.MISSING),
            (Subject.DXIL_DLL, Evidence.FOREIGN, Fault.FOREIGN_IDENTITY),
            (Subject.SDK_UCRT, Evidence.FOREIGN, Fault.FOREIGN_IDENTITY),
        ):
            with self.subTest(subject=subject):
                facts = replace(good_facts(), members=change_member(Gate.CHECK, GraphKind.SCENE,
                                                                  subject, evidence))
                self.assertEqual(assess_developer_check(GraphKind.SCENE, facts), Finding(reason, subject=subject))

    def test_omitted_duplicate_malformed_and_wrong_gate_rows_fail_closed(self):
        rows = good_members()
        for bad, expected in (
            (rows[:-1], Fault.UNVERIFIED_IDENTITY),
            (rows + (rows[0],), Fault.INVALID_OBSERVATION),
            (rows + (MemberFact(Subject.HELPER_IMAGE, Evidence.EXACT),), Fault.INVALID_OBSERVATION),
            (list(rows), Fault.INVALID_OBSERVATION),
            ((MemberFact(Subject.PIN_MANIFESTS, "exact"),), Fault.INVALID_OBSERVATION),
        ):
            with self.subTest(expected=expected):
                finding = assess_developer_check(GraphKind.COMPOSITION, replace(good_facts(), members=bad))
                self.assertIs(finding.fault, expected)

    def test_helper_canonical_source_golden_and_command_scope_are_separately_admitted(self):
        gate, kind = Gate.HELPER, GraphKind.SCENE
        self.assertIsNone(assess_members(gate, kind, good_members(gate, kind)))
        for subject in expected_subjects(gate, kind):
            row = change_member(gate, kind, subject, Evidence.FOREIGN)
            self.assertEqual(assess_members(gate, kind, row), Finding(Fault.FOREIGN_IDENTITY, gate, subject))
        self.assertIs(assess_members(gate, kind, good_members()).fault, Fault.INVALID_OBSERVATION)

    def test_preconfigure_foreign_sources_hooks_templates_and_missing_auxiliaries_are_refused(self):
        gate, kind = Gate.CONFIGURE_PRELAUNCH, GraphKind.SCENE
        for subject in (Subject.STOCK_SOURCE_VIEW, Subject.STOCK_PRESET, Subject.NO_USER_PRESETS,
                        Subject.STOCK_TOOLCHAIN_SCRIPT, Subject.CONFIGURE_INPUTS, Subject.CMAKE_MODULES,
                        Subject.FRESH_OWNED_BUILD_ROOT, Subject.CONTROLLED_CHILD_ENV,
                        Subject.EXACT_ADMITTED_IMAGES, Subject.AUXILIARY_EXECUTABLE_CLOSURE,
                        Subject.SCENE_TEMPLATE_CUSTODY, Subject.MT, Subject.AR):
            with self.subTest(subject=subject):
                rows = change_member(gate, kind, subject, Evidence.FOREIGN)
                result = assess_members(gate, kind, rows)
                self.assertIs(result.subject, subject)
                self.assertIs(result.fault, Fault.FOREIGN_FIRST_MATCH if subject in (Subject.MT, Subject.AR)
                              else Fault.FOREIGN_IDENTITY)
        for subject in (Subject.MT, Subject.AR):
            rows = change_member(gate, kind, subject, Evidence.ABSENT)
            self.assertEqual(assess_members(gate, kind, rows), Finding(Fault.MISSING, gate, subject))

    def test_scene_template_evidence_is_neither_optional_for_scene_nor_used_by_composition(self):
        gate = Gate.CONFIGURE_PRELAUNCH
        scene, film = GraphKind.SCENE, GraphKind.COMPOSITION
        self.assertIsNone(assess_members(gate, scene, good_members(gate, scene)))
        self.assertIsNone(assess_members(gate, film, good_members(gate, film)))
        self.assertEqual(assess_members(gate, scene, good_members(gate, film)),
                         Finding(Fault.UNVERIFIED_IDENTITY, gate, Subject.SCENE_TEMPLATE_CUSTODY))
        self.assertEqual(assess_members(gate, film, good_members(gate, scene)),
                         Finding(Fault.INVALID_OBSERVATION, gate, Subject.SCENE_TEMPLATE_CUSTODY))

    def test_effective_config_mismatch_is_distinct_from_prelaunch_and_always_rechecked(self):
        gate, kind = Gate.CONFIGURE_EFFECTIVE, GraphKind.COMPOSITION
        self.assertIsNone(assess_members(Gate.CONFIGURE_PRELAUNCH, kind, good_members(Gate.CONFIGURE_PRELAUNCH, kind)))
        for subject in expected_subjects(gate, kind):
            self.assertEqual(assess_members(gate, kind, change_member(gate, kind, subject, Evidence.FOREIGN)),
                             Finding(Fault.FOREIGN_IDENTITY, gate, subject))

    def test_fact_objects_and_member_sequence_are_immutable(self):
        facts = good_facts()
        with self.assertRaises(FrozenInstanceError):
            facts.activation = Activation.FOREIGN
        with self.assertRaises(FrozenInstanceError):
            facts.members[0].evidence = Evidence.UNKNOWN
        with self.assertRaises(TypeError):
            facts.members[0] = MemberFact(Subject.PIN_MANIFESTS, Evidence.UNKNOWN)


class DeveloperCheckTests(unittest.TestCase):
    def test_passive_status_does_not_make_a_check_or_enable_exe(self):
        lane, ctx = DeveloperCheck(), check_context()
        status = lane.status(ctx, sample=point(ctx))
        self.assertIs(status.phase, CheckPhase.NOT_CHECKED)
        self.assertIsNone(status.ticket)
        self.assertIs(status.developer_status, DeveloperPreflight.NOT_CHECKED)
        forged = CheckTicket(ctx, window(ctx))
        no = finish(lane, ctx, forged)
        self.assertIs(no.finding.fault, Fault.STALE_OPERATION)
        self.assertEqual(lane.status(ctx, sample=point(ctx)), status)

    def test_explicit_check_returns_pending_then_ready_without_automatic_continuation(self):
        lane, ctx = DeveloperCheck(), check_context()
        begin = start(lane, ctx)
        self.assertIs(begin.phase, CheckPhase.CHECK_PENDING)
        self.assertIs(begin.developer_status, DeveloperPreflight.NOT_CHECKED)
        self.assertIs(start(lane, ctx).finding.fault, Fault.CHECK_ALREADY_PENDING)
        pending = lane.continue_exe(ctx, begin.ticket, explicit=True, sample=point(ctx, 19))
        self.assertIs(pending.finding.fault, Fault.CHECK_REQUIRED)
        checked = finish(lane, ctx, begin.ticket)
        self.assertIs(checked.phase, CheckPhase.CHECK_PASSED)
        self.assertIs(checked.developer_status, DeveloperPreflight.READY)
        self.assertEqual(lane.status(ctx, sample=point(ctx)), checked)
        self.assertIs(proceed(lane, ctx, begin.ticket, explicit=False).finding.fault,
                      Fault.EXPLICIT_CONTINUATION_REQUIRED)
        self.assertIs(proceed(lane, ctx, begin.ticket, explicit=True).phase, CheckPhase.CONTINUATION_ELIGIBLE)
        self.assertIs(proceed(lane, ctx, begin.ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)

    def test_package_bypasses_every_entry_and_does_not_touch_pending_exe(self):
        lane, ctx = DeveloperCheck(), check_context()
        pending = start(lane, ctx)
        package = replace(ctx, action=ExportAction.PACKAGE, activation_identity="", window_identity="")
        for result in (
            lane.begin_check(package), lane.status(package), lane.complete_check(package, object()),
            lane.continue_exe(package, object(), explicit=True),
        ):
            self.assertIs(result.phase, CheckPhase.PACKAGE_BYPASS)
            self.assertIsNone(result.ticket)
        self.assertEqual(lane.status(ctx, sample=point(ctx)), pending)

    def test_cancel_before_or_after_ready_revokes_late_observation(self):
        for pass_first in (False, True):
            with self.subTest(pass_first=pass_first):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                if pass_first:
                    finish(lane, ctx, ticket)
                self.assertIs(lane.cancel(ticket, retirement_confirmed=True).phase, CheckPhase.CANCELLED)
                self.assertIs(finish(lane, ctx, ticket).finding.fault, Fault.STALE_OPERATION)
                self.assertIs(proceed(lane, ctx, ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)
                self.assertIs(start(lane, ctx).phase, CheckPhase.CHECK_PENDING)

    def test_changed_context_before_ready_blocks_duplicate_check_until_retirement(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        other = replace(ctx, graph_generation=12)
        self.assertIs(start(lane, other).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(finish(lane, other, ticket).revocation.fault, Fault.STALE_OPERATION)
        self.assertIs(lane.confirm_retirement(CheckTicket(ctx, window(ctx)), confirmed=True).finding.fault, Fault.STALE_OPERATION)
        self.assertTrue(lane.confirm_retirement(ticket, confirmed=False).retirement_unconfirmed)
        self.assertFalse(lane.confirm_retirement(ticket, confirmed=True).retirement_unconfirmed)
        self.assertIs(start(lane, other).phase, CheckPhase.CHECK_PENDING)

    def test_refusal_is_actionable_and_old_callback_cannot_invalidate_retried_check(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        missing = replace(good_facts(), installation=Evidence.ABSENT)
        denied = finish(lane, ctx, ticket, missing)
        self.assertIs(denied.phase, CheckPhase.REFUSED)
        self.assertIs(denied.developer_status, DeveloperPreflight.MISSING)
        self.assertTrue(denied.finding.remedy)
        updated = replace(ctx, activation_identity="activation-B")
        second = start(lane, updated)
        self.assertIs(finish(lane, ctx, ticket).finding.fault, Fault.STALE_OPERATION)
        self.assertIs(proceed(lane, ctx, ticket, explicit=True).finding.fault, Fault.STALE_OPERATION)
        self.assertEqual(lane.status(updated, sample=point(updated)), second)
        self.assertIs(finish(lane, updated, second.ticket).phase, CheckPhase.CHECK_PASSED)

    def test_changed_activation_route_window_checkout_pins_or_generation_revokes_ready(self):
        current = check_context()
        for key, changed in (
            ("graph_kind", GraphKind.COMPOSITION), ("graph_generation", 10), ("graph_owner_identity", "new-session"),
            ("route_identity", "scene-other"),
            ("checkout_identity", "checkout-B"), ("pin_identity", "pins-B"),
            ("activation_identity", "activation-B"), ("window_identity", "window-B"),
        ):
            with self.subTest(key=key):
                lane = DeveloperCheck()
                ticket = start(lane, current).ticket
                self.assertIs(finish(lane, current, ticket).phase, CheckPhase.CHECK_PASSED)
                fresh = replace(current, **{key: changed})
                self.assertIs(proceed(lane, fresh, ticket, explicit=True).finding.fault, Fault.STALE_OPERATION)
                self.assertIs(lane.status(current, sample=point(current)).phase, CheckPhase.SUPERSEDED)
                self.assertIs(lane.status(fresh).phase, CheckPhase.NOT_CHECKED)
                self.assertIs(start(lane, fresh).phase, CheckPhase.CHECK_PENDING)

    def test_facts_from_changed_observation_context_do_not_make_ready(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        other = replace(ctx, window_identity="another")
        bad = finish(lane, ctx, ticket, context=other)
        self.assertIs(bad.phase, CheckPhase.SUPERSEDED)
        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_forged_and_foreign_lane_ticket_are_rejected_without_state_change(self):
        lane, peer, ctx = DeveloperCheck(), DeveloperCheck(), check_context()
        pending = start(lane, ctx)
        for external in (CheckTicket(ctx, window(ctx)), start(peer, ctx).ticket):
            with self.subTest(external=external):
                refused = finish(lane, ctx, external)
                self.assertIs(refused.finding.fault, Fault.STALE_OPERATION)
                self.assertEqual(lane.status(ctx, sample=point(ctx)), pending)

    def test_retirement_unconfirmed_blocks_retry_even_when_observations_otherwise_pass(self):
        for outcome, retired in ((CheckOutcome.OBSERVED, False), (CheckOutcome.OBSERVED, 1),
                                 (CheckOutcome.RETIREMENT_UNCONFIRMED, True)):
            with self.subTest(outcome=outcome, retired=retired):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                denied = finish(lane, ctx, ticket, outcome=outcome, retired=retired)
                self.assertIs(denied.finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                self.assertFalse(lane.confirm_retirement(ticket, confirmed=True).retirement_unconfirmed)
                self.assertIs(start(lane, ctx).phase, CheckPhase.CHECK_PENDING)

    def test_probe_timeout_and_cancel_with_unknown_retirement_remain_distinct(self):
        for outcome, fault in ((CheckOutcome.PROBE_FAILED, Fault.PROBE_FAILED),
                               (CheckOutcome.TIMED_OUT, Fault.TIMED_OUT)):
            lane, ctx = DeveloperCheck(), check_context()
            ticket = start(lane, ctx).ticket
            denied = finish(lane, ctx, ticket, outcome=outcome)
            self.assertIs(denied.finding.fault, fault)
            self.assertIs(lane.status(ctx, sample=point(ctx)).phase, CheckPhase.REFUSED)
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        cancelled = lane.cancel(ticket, retirement_confirmed=False)
        self.assertIs(cancelled.phase, CheckPhase.CANCELLED)
        self.assertIs(cancelled.first_cause.fault, Fault.CANCELLED)
        self.assertIsNone(cancelled.revocation)
        self.assertTrue(cancelled.retirement_unconfirmed)
        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertEqual(lane.confirm_retirement(ticket, confirmed=1), cancelled)
        self.assertIs(finish(lane, ctx, ticket, outcome=CheckOutcome.TIMED_OUT).finding.fault, Fault.STALE_OPERATION)
        self.assertIs(lane.confirm_retirement(ticket, confirmed=True).first_cause.fault, Fault.CANCELLED)

    def test_explicit_cancellation_after_revocation_keeps_both_reasons_and_quarantine(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        other = replace(ctx, graph_owner_identity="reopened")
        self.assertIs(lane.status(other).phase, CheckPhase.NOT_CHECKED)
        cancelled = lane.cancel(ticket, retirement_confirmed=False)
        self.assertIs(cancelled.phase, CheckPhase.CANCELLED)
        self.assertIs(cancelled.first_cause.fault, Fault.CANCELLED)
        self.assertIs(cancelled.revocation.fault, Fault.STALE_OPERATION)
        self.assertTrue(cancelled.retirement_unconfirmed)
        self.assertIs(start(lane, other).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(lane.confirm_retirement(ticket, confirmed=True).first_cause.fault, Fault.CANCELLED)
        self.assertIs(start(lane, other).phase, CheckPhase.CHECK_PENDING)

    def test_first_probe_fault_is_preserved_when_retirement_is_unconfirmed(self):
        for outcome, fault in ((CheckOutcome.PROBE_FAILED, Fault.PROBE_FAILED),
                               (CheckOutcome.TIMED_OUT, Fault.TIMED_OUT)):
            with self.subTest(outcome=outcome):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                denied = finish(lane, ctx, ticket, outcome=outcome, retired=False)
                self.assertIs(denied.finding.fault, fault)
                self.assertTrue(denied.retirement_unconfirmed)
                self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_expired_checked_result_is_not_reusable(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        finish(lane, ctx, ticket)
        self.assertIs(lane.expire(ticket, retirement_confirmed=True).finding.fault, Fault.TIMED_OUT)
        self.assertIs(proceed(lane, ctx, ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)

    def test_invalid_operation_identity_and_fabricated_facts_do_not_become_ready(self):
        lane, ctx = DeveloperCheck(), check_context()
        for invalid in (replace(ctx, activation_identity=""), replace(ctx, pin_identity=2),
                        replace(ctx, graph_generation=True), replace(ctx, graph_kind="scene")):
            with self.subTest(context=invalid):
                self.assertIs(start(lane, invalid).finding.fault, Fault.INVALID_OBSERVATION)
                self.assertIs(lane.status(ctx, sample=point(ctx)).phase, CheckPhase.NOT_CHECKED)
        ticket = start(lane, ctx).ticket
        err = lane.complete_check(ctx, CheckObservation(ticket, ctx, "observed", True, good_facts()), sample=point(ctx))
        self.assertIs(err.finding.fault, Fault.INVALID_OBSERVATION)

    def test_expired_same_window_rejects_late_observation_without_expire_callback(self):
        for tick in (30, 31):
            with self.subTest(tick=tick):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                late = point(ctx, tick)
                denied = lane.complete_check(ctx, observed(ticket, sample=late), sample=late)
                self.assertIs(denied.phase, CheckPhase.SUPERSEDED)
                self.assertIs(denied.revocation.fault, Fault.TIMED_OUT)
                self.assertIsNone(denied.receipt)
                self.assertFalse(denied.retirement_unconfirmed)
                self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)

    def test_stale_ready_rejects_continuation_without_expire_callback_or_explicit_probe_failure(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        self.assertIs(finish(lane, ctx, ticket).phase, CheckPhase.CHECK_PASSED)
        late = point(ctx, 30)
        denied = lane.continue_exe(ctx, ticket, explicit=True, sample=late, receipt=receipt(ticket, late))
        self.assertIs(denied.revocation.fault, Fault.TIMED_OUT)
        self.assertIsNone(denied.first_cause)
        self.assertIsNone(denied.receipt)
        self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)

    def test_supplied_window_shape_and_sample_domain_fail_closed(self):
        ctx = check_context()
        for bad in (None, window(check_context(window_identity="other")), CheckWindow("window-A", True, 30),
                    CheckWindow("window-A", 10, True), CheckWindow("window-A", 30, 30),
                    CheckWindow("window-A", -1, 30)):
            with self.subTest(window=bad):
                lane = DeveloperCheck()
                denied = lane.begin_check(ctx, window=bad)
                self.assertIs(denied.finding.fault, Fault.INVALID_OBSERVATION)
                self.assertIsNone(denied.ticket)
        for bad in (None, object(), point(ctx, True), point(ctx, 9), WindowSample("foreign", 22)):
            with self.subTest(sample=bad):
                lane = DeveloperCheck()
                ticket = start(lane, ctx).ticket
                denied = lane.complete_check(ctx, observed(ticket, sample=bad), sample=bad)
                self.assertIs(denied.revocation.fault, Fault.INVALID_OBSERVATION)
                self.assertIsNone(denied.receipt)
                lane = DeveloperCheck()
                ticket = start(lane, ctx).ticket
                finish(lane, ctx, ticket)
                denied = lane.continue_exe(ctx, ticket, explicit=True, sample=bad)
                self.assertIs(denied.revocation.fault, Fault.INVALID_OBSERVATION)
                self.assertIsNone(denied.receipt)

    def test_ready_status_uses_current_window_and_detects_rollback(self):
        for sample, fault in ((None, Fault.INVALID_OBSERVATION), (30, Fault.TIMED_OUT), (21, Fault.INVALID_OBSERVATION)):
            with self.subTest(sample=sample):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                finish(lane, ctx, ticket)
                self.assertIs(lane.status(ctx, sample=point(ctx, 24)).phase, CheckPhase.CHECK_PASSED)
                stale = lane.status(ctx, sample=point(ctx, sample) if sample is not None else None)
                self.assertIs(stale.revocation.fault, fault)
                self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)

    def test_context_validation_checks_types_before_equality_for_observed_and_current(self):
        ctx = check_context(graph_generation=1)
        for invalid in (replace(ctx, graph_generation=True), replace(ctx, graph_owner_identity=" "),
                        replace(ctx, action="exe"), replace(ctx, pin_identity=1), object()):
            for invalid_observed in (False, True):
                with self.subTest(invalid=invalid, invalid_observed=invalid_observed):
                    lane = DeveloperCheck()
                    ticket = start(lane, ctx).ticket
                    if invalid_observed:
                        denied = finish(lane, ctx, ticket, context=invalid)
                    else:
                        denied = finish(lane, invalid, ticket)
                    self.assertIs(denied.phase, CheckPhase.SUPERSEDED)
                    self.assertIs(denied.revocation.fault, Fault.INVALID_OBSERVATION)
                    self.assertIsNone(denied.receipt)
                    self.assertIs(denied.retirement_unconfirmed, invalid_observed)
        lane = DeveloperCheck()
        ticket = start(lane, ctx).ticket
        finish(lane, ctx, ticket)
        sample = point(ctx, 24)
        denied = lane.continue_exe(replace(ctx, graph_generation=True), ticket, explicit=True,
                                   sample=sample, receipt=receipt(ticket, sample))
        self.assertIs(denied.revocation.fault, Fault.INVALID_OBSERVATION)

    def test_check_receipt_is_immutable_and_requires_exact_all_member_observed_identity(self):
        ctx = check_context()
        for malform in (
            lambda checked: None,
            lambda checked: replace(checked, sample=replace(checked.sample)),
            lambda checked: replace(checked, ticket=CheckTicket(ctx, window(ctx))),
            lambda checked: replace(checked, members=checked.members[:-1]),
            lambda checked: replace(checked, members=checked.members + checked.members[:1]),
            lambda checked: replace(checked, members=(MemberIdentity(Subject.HELPER_IMAGE, "extra"),) + checked.members),
            lambda checked: replace(checked, members=(replace(checked.members[0], identity=True),) + checked.members[1:]),
        ):
            with self.subTest(malform=malform):
                lane = DeveloperCheck()
                ticket = start(lane, ctx).ticket
                sample = point(ctx)
                genuine = observed(ticket, sample=sample)
                with self.assertRaises(FrozenInstanceError):
                    genuine.receipt.members[0].identity = "changed"
                denied = lane.complete_check(ctx, replace(genuine, receipt=malform(genuine.receipt)), sample=sample)
                self.assertIs(denied.first_cause.fault, Fault.INVALID_OBSERVATION)
                self.assertIsNone(denied.receipt)

    def test_continuation_rejects_missing_stale_or_changed_member_receipt_with_same_activation(self):
        ctx = check_context()
        for arm in ("missing", "old receipt", "same tick", "changed linker", "changed SDK"):
            with self.subTest(arm=arm):
                lane = DeveloperCheck()
                ticket = start(lane, ctx).ticket
                checked = finish(lane, ctx, ticket).receipt
                sample = point(ctx, 20 if arm == "same tick" else 22)
                fresh = receipt(ticket, sample)
                if arm == "missing":
                    fresh = None
                elif arm == "old receipt":
                    fresh = checked
                elif arm.startswith("changed"):
                    subject = Subject.LINKER if arm == "changed linker" else Subject.SDK_UCRT
                    fresh = replace(fresh, members=tuple(
                        replace(row, identity="different-effective-instance") if row.subject is subject else row
                        for row in fresh.members
                    ))
                refused = lane.continue_exe(ctx, ticket, explicit=True, sample=sample, receipt=fresh)
                self.assertIs(refused.phase, CheckPhase.SUPERSEDED)
                self.assertIs(refused.revocation.fault,
                              Fault.STALE_OPERATION if arm.startswith("changed") else Fault.INVALID_OBSERVATION)
                self.assertIsNone(refused.receipt)
                self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)

    def test_matching_independently_sampled_receipt_uses_inventory_not_row_order(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        checked = finish(lane, ctx, ticket)
        sample = point(ctx, 29)
        fresh = replace(receipt(ticket, sample), members=tuple(reversed(checked.receipt.members)))
        self.assertIs(lane.continue_exe(ctx, ticket, explicit=True, sample=sample, receipt=fresh).phase,
                      CheckPhase.CONTINUATION_ELIGIBLE)

    def test_authenticated_stale_context_timeout_survives_revocation_and_retirement(self):
        for changed_before_callback, retired in ((False, True), (False, False), (True, False)):
            with self.subTest(prior=changed_before_callback, retired=retired):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                other = replace(ctx, graph_owner_identity="reopened-same-kind-and-generation")
                if changed_before_callback:
                    self.assertIs(lane.status(other).phase, CheckPhase.NOT_CHECKED)
                result = finish(lane, other, ticket, outcome=CheckOutcome.TIMED_OUT, retired=retired)
                self.assertIs(result.phase, CheckPhase.SUPERSEDED)
                self.assertIs(result.first_cause.fault, Fault.TIMED_OUT)
                self.assertIs(result.revocation.fault, Fault.STALE_OPERATION)
                self.assertIs(result.retirement_unconfirmed, not retired)
                self.assertIsNone(result.receipt)
                if not retired:
                    self.assertIs(start(lane, other).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                    after = lane.confirm_retirement(ticket, confirmed=True)
                    self.assertIs(after.first_cause.fault, Fault.TIMED_OUT)
                    self.assertIs(after.revocation.fault, Fault.STALE_OPERATION)
                self.assertIs(start(lane, other).phase, CheckPhase.CHECK_PENDING)

    def test_foreign_member_first_cause_survives_uncertain_retirement(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        facts = replace(good_facts(), members=change_member(Gate.CHECK, GraphKind.SCENE, Subject.LINKER,
                                                           Evidence.FOREIGN))
        fault = Finding(Fault.FOREIGN_FIRST_MATCH, subject=Subject.LINKER)
        refused = finish(lane, ctx, ticket, facts, retired=False)
        self.assertEqual(refused.first_cause, fault)
        self.assertIsNone(refused.revocation)
        self.assertTrue(refused.retirement_unconfirmed)
        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(finish(lane, ctx, ticket, outcome=CheckOutcome.TIMED_OUT).finding.fault, Fault.STALE_OPERATION)
        self.assertEqual(lane.confirm_retirement(ticket, confirmed=True).first_cause, fault)

    def test_untrusted_context_does_not_supply_first_cause_or_retirement_for_original(self):
        lane, ctx = DeveloperCheck(), check_context(graph_generation=1)
        ticket = start(lane, ctx).ticket
        malformed = replace(ctx, graph_generation=True)
        refused = finish(lane, ctx, ticket, context=malformed, outcome=CheckOutcome.TIMED_OUT)
        self.assertIsNone(refused.first_cause)
        self.assertIs(refused.revocation.fault, Fault.INVALID_OBSERVATION)
        self.assertTrue(refused.retirement_unconfirmed)
        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_pending_status_advances_high_water_and_only_accepts_current_callbacks(self):
        for callback_tick, allowed in ((23, False), (24, True), (25, True)):
            with self.subTest(callback_tick=callback_tick):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                self.assertIs(lane.status(ctx, sample=point(ctx, 24)).phase, CheckPhase.CHECK_PENDING)
                callback = point(ctx, callback_tick)
                result = lane.complete_check(ctx, observed(ticket, sample=callback), sample=callback)
                if allowed:
                    self.assertIs(result.phase, CheckPhase.CHECK_PASSED)
                else:
                    self.assertIs(result.revocation.fault, Fault.INVALID_OBSERVATION)
                    self.assertIsNone(result.receipt)
                    self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)

    def test_pending_status_rejects_bad_sample_and_quarantines_exact_pending_ticket(self):
        for sample in (None, point(check_context(), 23), WindowSample("foreign", 25), point(check_context(), True)):
            with self.subTest(sample=sample):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = start(lane, ctx).ticket
                lane.status(ctx, sample=point(ctx, 24))
                revoked = lane.status(ctx, sample=sample)
                self.assertIs(revoked.phase, CheckPhase.SUPERSEDED)
                self.assertIs(revoked.revocation.fault, Fault.INVALID_OBSERVATION)
                self.assertTrue(revoked.retirement_unconfirmed)
                self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                self.assertFalse(lane.confirm_retirement(ticket, confirmed=True).retirement_unconfirmed)

    def test_pending_status_at_deadline_then_older_success_never_becomes_ready(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = start(lane, ctx).ticket
        revoked = lane.status(ctx, sample=point(ctx, 30))
        self.assertIs(revoked.phase, CheckPhase.SUPERSEDED)
        self.assertIs(revoked.revocation.fault, Fault.TIMED_OUT)
        self.assertTrue(revoked.retirement_unconfirmed)
        result = finish(lane, ctx, ticket)
        self.assertEqual(result, revoked)
        self.assertIsNone(result.receipt)
        self.assertIs(proceed(lane, ctx, ticket).finding.fault, Fault.CHECK_REQUIRED)
        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_superseded_original_first_diagnostic_survives_either_retirement_order(self):
        scenarios = (
            (CheckOutcome.TIMED_OUT, None, Finding(Fault.TIMED_OUT)),
            (CheckOutcome.OBSERVED, replace(good_facts(), members=change_member(
                Gate.CHECK, GraphKind.SCENE, Subject.LINKER, Evidence.FOREIGN)),
             Finding(Fault.FOREIGN_FIRST_MATCH, subject=Subject.LINKER)),
        )
        for outcome, facts, expected in scenarios:
            for retire_first in (True, False):
                with self.subTest(outcome=outcome, retire_first=retire_first):
                    lane, ctx = DeveloperCheck(), check_context()
                    other = replace(ctx, graph_owner_identity="reopened")
                    ticket = start(lane, ctx).ticket
                    self.assertIs(lane.status(other).phase, CheckPhase.NOT_CHECKED)
                    if retire_first:
                        self.assertFalse(lane.confirm_retirement(ticket, confirmed=True).retirement_unconfirmed)
                    callback = observed(ticket, facts, outcome=outcome, retired=False)
                    # No live-window authority is needed to keep a historical
                    # failure; a foreign or old sample cannot revive this Check.
                    result = lane.complete_check(other, callback, sample=WindowSample("foreign", True))
                    self.assertEqual(result.first_cause, expected)
                    self.assertIs(result.revocation.fault, Fault.STALE_OPERATION)
                    self.assertIs(result.phase, CheckPhase.SUPERSEDED)
                    self.assertIs(result.retirement_unconfirmed, not retire_first)
                    self.assertIsNone(result.receipt)
                    if not retire_first:
                        self.assertIs(start(lane, other).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                        result = lane.confirm_retirement(ticket, confirmed=True)
                    self.assertEqual(result.first_cause, expected)
                    self.assertFalse(result.retirement_unconfirmed)
                    duplicate = finish(lane, other, ticket, outcome=CheckOutcome.PROBE_FAILED)
                    self.assertIs(duplicate.finding.fault, Fault.STALE_OPERATION)
                    replacement = start(lane, other)
                    self.assertIs(replacement.phase, CheckPhase.CHECK_PENDING)
                    mine = lane.status(other, sample=point(other, 24))
                    self.assertEqual(mine, replacement)
                    refused = lane.complete_check(other, callback, sample=point(other, 29))
                    self.assertIs(refused.finding.fault, Fault.STALE_OPERATION)
                    self.assertEqual(lane.status(other, sample=point(other, 24)), replacement)
                    valid = point(other, 25)
                    self.assertIs(lane.complete_check(other, observed(replacement.ticket, sample=valid),
                                                      sample=valid).phase, CheckPhase.CHECK_PASSED)

    def test_first_old_callback_after_replacement_cannot_add_diagnostic_or_quarantine(self):
        lane, ctx = DeveloperCheck(), check_context()
        other = replace(ctx, graph_owner_identity="reopened")
        old = start(lane, ctx).ticket
        lane.status(other)
        lane.confirm_retirement(old, confirmed=True)
        replacement = start(lane, other)
        denied = finish(lane, other, old, outcome=CheckOutcome.TIMED_OUT, retired=False)
        self.assertIs(denied.finding.fault, Fault.STALE_OPERATION)
        self.assertIsNone(denied.ticket)
        self.assertEqual(lane.status(other, sample=point(other)), replacement)
        self.assertIs(finish(lane, other, replacement.ticket).phase, CheckPhase.CHECK_PASSED)

    def test_nonterminal_or_untrusted_historical_observation_does_not_consume_diagnostic_slot(self):
        lane, ctx = DeveloperCheck(), check_context()
        other = replace(ctx, graph_owner_identity="reopened")
        old = start(lane, ctx).ticket
        lane.status(other)
        retired = lane.confirm_retirement(old, confirmed=True)
        untrusted = finish(lane, other, old, outcome=CheckOutcome.TIMED_OUT, context=other)
        self.assertIs(untrusted.finding.fault, Fault.INVALID_OBSERVATION)
        unconfirmed = finish(lane, other, old, outcome=CheckOutcome.RETIREMENT_UNCONFIRMED, retired=False)
        self.assertEqual(unconfirmed, retired)
        received = finish(lane, other, old, outcome=CheckOutcome.TIMED_OUT, retired=False)
        self.assertIs(received.first_cause.fault, Fault.TIMED_OUT)
        self.assertFalse(received.retirement_unconfirmed)

    def test_pending_clock_entry_points_share_high_water_and_deadline(self):
        for entry in ("status", "continue"):
            for tick, first_fault, callback_fault in (
                (24, Fault.CHECK_REQUIRED, Fault.INVALID_OBSERVATION),
                (30, Fault.TIMED_OUT, Fault.TIMED_OUT),
                (True, Fault.INVALID_OBSERVATION, Fault.INVALID_OBSERVATION),
            ):
                with self.subTest(entry=entry, tick=tick):
                    lane, ctx = DeveloperCheck(), check_context()
                    ticket = start(lane, ctx).ticket
                    sample = point(ctx, tick)
                    decision = (lane.status(ctx, sample=sample) if entry == "status"
                                else lane.continue_exe(ctx, ticket, explicit=True, sample=sample))
                    if entry == "status" and tick == 24:
                        self.assertIs(decision.phase, CheckPhase.CHECK_PENDING)
                    else:
                        self.assertIs(decision.finding.fault, first_fault)
                    arrived = finish(lane, ctx, ticket)
                    self.assertIs(arrived.phase, CheckPhase.SUPERSEDED)
                    self.assertIs(arrived.revocation.fault, callback_fault)
                    self.assertIsNone(arrived.receipt)
                    self.assertIs(lane.continue_exe(ctx, ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)
                    if arrived.retirement_unconfirmed:
                        self.assertIs(start(lane, ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                        lane.confirm_retirement(ticket, confirmed=True)
                    self.assertIs(start(lane, ctx).phase, CheckPhase.CHECK_PENDING)

    def test_retirement_first_event_transition_table_preserves_diagnostic_without_reactivation(self):
        for reopened in (False, True):
            for ordering in (("diagnostic", "retired"), ("retired", "diagnostic"), ("retired", "replacement", "diagnostic")):
                for source in ("foreign", "expire"):
                    with self.subTest(reopened=reopened, ordering=ordering, source=source):
                        lane, ctx = DeveloperCheck(), check_context()
                        current = replace(ctx, graph_owner_identity="reopened") if reopened else ctx
                        old = start(lane, ctx).ticket
                        first = finish(lane, current, old, outcome=CheckOutcome.RETIREMENT_UNCONFIRMED)
                        wanted_phase = CheckPhase.SUPERSEDED if reopened else CheckPhase.REFUSED
                        self.assertIs(first.phase, wanted_phase)
                        self.assertTrue(first.retirement_unconfirmed)
                        self.assertIsNone(first.first_cause)
                        self.assertIs(start(lane, current).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

                        replacement = None
                        prior = first
                        for event in ordering:
                            if event == "retired":
                                prior = lane.confirm_retirement(old, confirmed=True)
                                self.assertFalse(prior.retirement_unconfirmed)
                            elif event == "replacement":
                                replacement = start(lane, current)
                                self.assertIs(replacement.phase, CheckPhase.CHECK_PENDING)
                            else:
                                # Missing facts cannot fill the still-current
                                # diagnostic slot; nor may their stale sample.
                                empty = lane.complete_check(current, CheckObservation(
                                    old, ctx, CheckOutcome.OBSERVED, False,
                                ), sample=point(ctx, 11))
                                if replacement is None:
                                    self.assertEqual(empty, prior)
                                if source == "expire":
                                    result = lane.expire(old, retirement_confirmed=False)
                                    expected = Finding(Fault.TIMED_OUT)
                                else:
                                    observations = replace(good_facts(), members=change_member(
                                        Gate.CHECK, GraphKind.SCENE, Subject.LINKER, Evidence.FOREIGN,
                                    ))
                                    result = finish(lane, current, old, observations, retired=False)
                                    expected = Finding(Fault.FOREIGN_FIRST_MATCH, subject=Subject.LINKER)
                                if replacement is not None:
                                    self.assertIs(result.finding.fault, Fault.STALE_OPERATION)
                                    self.assertEqual(lane.status(current, sample=point(current)), replacement)
                                else:
                                    self.assertEqual(result.first_cause, expected)
                                    self.assertIs(result.phase, wanted_phase)
                                    self.assertEqual(result.revocation, prior.revocation)
                                    self.assertEqual(result.retirement_unconfirmed, prior.retirement_unconfirmed)
                                    self.assertIsNone(result.receipt)
                                    prior = result
                        if replacement is None:
                            self.assertIs(lane.continue_exe(current, old, explicit=True).finding.fault,
                                          Fault.CHECK_REQUIRED)
                            replacement = start(lane, current)
                        self.assertIs(finish(lane, current, replacement.ticket).phase, CheckPhase.CHECK_PASSED)

    def test_package_bypasses_pending_continuation_window_and_retirement_only_callback(self):
        lane, ctx = DeveloperCheck(), check_context()
        pending = start(lane, ctx)
        package = replace(ctx, action=ExportAction.PACKAGE, window_identity="", graph_owner_identity="")
        for result in (
            lane.status(package, sample=point(ctx, 30)),
            lane.complete_check(package, observed(pending.ticket, outcome=CheckOutcome.RETIREMENT_UNCONFIRMED),
                                sample=point(ctx, 30)),
            lane.continue_exe(package, pending.ticket, explicit=True, sample=point(ctx, 30)),
        ):
            self.assertIs(result.phase, CheckPhase.PACKAGE_BYPASS)
        self.assertEqual(lane.status(ctx, sample=point(ctx)), pending)
        self.assertIs(finish(lane, ctx, pending.ticket).phase, CheckPhase.CHECK_PASSED)


if __name__ == "__main__":
    unittest.main()
