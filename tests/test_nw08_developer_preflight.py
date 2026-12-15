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
    DeveloperCheck,
    DeveloperFacts,
    Evidence,
    Fault,
    Finding,
    Gate,
    HostRoute,
    MemberFact,
    Subject,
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
    return replace(CheckContext(ExportAction.EXE, GraphKind.SCENE, 9, "scene-exe",
                                "checkout-A", "pins-A", "activation-A", "window-A"), **values)


def observed(ticket, facts=None, *, outcome=CheckOutcome.OBSERVED, retired=True, context=None):
    value = good_facts() if facts is None and outcome is CheckOutcome.OBSERVED else facts
    return CheckObservation(ticket, context or ticket.context, outcome, retired, value)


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
        status = lane.status(ctx)
        self.assertIs(status.phase, CheckPhase.NOT_CHECKED)
        self.assertIsNone(status.ticket)
        self.assertIs(status.developer_status, DeveloperPreflight.NOT_CHECKED)
        forged = CheckTicket(ctx)
        no = lane.complete_check(ctx, observed(forged))
        self.assertIs(no.finding.fault, Fault.STALE_OPERATION)
        self.assertEqual(lane.status(ctx), status)

    def test_explicit_check_returns_pending_then_ready_without_automatic_continuation(self):
        lane, ctx = DeveloperCheck(), check_context()
        begin = lane.begin_check(ctx)
        self.assertIs(begin.phase, CheckPhase.CHECK_PENDING)
        self.assertIs(begin.developer_status, DeveloperPreflight.NOT_CHECKED)
        self.assertIs(lane.begin_check(ctx).finding.fault, Fault.CHECK_ALREADY_PENDING)
        pending = lane.continue_exe(ctx, begin.ticket, explicit=True)
        self.assertIs(pending.finding.fault, Fault.CHECK_REQUIRED)
        checked = lane.complete_check(ctx, observed(begin.ticket))
        self.assertIs(checked.phase, CheckPhase.CHECK_PASSED)
        self.assertIs(checked.developer_status, DeveloperPreflight.READY)
        self.assertEqual(lane.status(ctx), checked)
        self.assertIs(lane.continue_exe(ctx, begin.ticket, explicit=False).finding.fault,
                      Fault.EXPLICIT_CONTINUATION_REQUIRED)
        self.assertIs(lane.continue_exe(ctx, begin.ticket, explicit=True).phase, CheckPhase.CONTINUATION_ELIGIBLE)
        self.assertIs(lane.continue_exe(ctx, begin.ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)

    def test_package_bypasses_every_entry_and_does_not_touch_pending_exe(self):
        lane, ctx = DeveloperCheck(), check_context()
        pending = lane.begin_check(ctx)
        package = replace(ctx, action=ExportAction.PACKAGE, activation_identity="", window_identity="")
        for result in (
            lane.begin_check(package), lane.status(package), lane.complete_check(package, object()),
            lane.continue_exe(package, object(), explicit=True),
        ):
            self.assertIs(result.phase, CheckPhase.PACKAGE_BYPASS)
            self.assertIsNone(result.ticket)
        self.assertEqual(lane.status(ctx), pending)

    def test_cancel_before_or_after_ready_revokes_late_observation(self):
        for pass_first in (False, True):
            with self.subTest(pass_first=pass_first):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = lane.begin_check(ctx).ticket
                if pass_first:
                    lane.complete_check(ctx, observed(ticket))
                self.assertIs(lane.cancel(ticket, retirement_confirmed=True).phase, CheckPhase.CANCELLED)
                self.assertIs(lane.complete_check(ctx, observed(ticket)).finding.fault, Fault.STALE_OPERATION)
                self.assertIs(lane.continue_exe(ctx, ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)
                self.assertIs(lane.begin_check(ctx).phase, CheckPhase.CHECK_PENDING)

    def test_changed_context_before_ready_blocks_duplicate_check_until_retirement(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = lane.begin_check(ctx).ticket
        other = replace(ctx, graph_generation=12)
        self.assertIs(lane.begin_check(other).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(lane.complete_check(other, observed(ticket)).finding.fault, Fault.STALE_OPERATION)
        self.assertIs(lane.confirm_retirement(CheckTicket(ctx), confirmed=True).finding.fault, Fault.STALE_OPERATION)
        self.assertIs(lane.confirm_retirement(ticket, confirmed=False).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(lane.confirm_retirement(ticket, confirmed=True).phase, CheckPhase.NOT_CHECKED)
        self.assertIs(lane.begin_check(other).phase, CheckPhase.CHECK_PENDING)

    def test_refusal_is_actionable_and_old_callback_cannot_invalidate_retried_check(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = lane.begin_check(ctx).ticket
        missing = replace(good_facts(), installation=Evidence.ABSENT)
        denied = lane.complete_check(ctx, observed(ticket, missing))
        self.assertIs(denied.phase, CheckPhase.REFUSED)
        self.assertIs(denied.developer_status, DeveloperPreflight.MISSING)
        self.assertTrue(denied.finding.remedy)
        updated = replace(ctx, activation_identity="activation-B")
        second = lane.begin_check(updated)
        self.assertIs(lane.complete_check(ctx, observed(ticket)).finding.fault, Fault.STALE_OPERATION)
        self.assertIs(lane.continue_exe(ctx, ticket, explicit=True).finding.fault, Fault.STALE_OPERATION)
        self.assertEqual(lane.status(updated), second)
        self.assertIs(lane.complete_check(updated, observed(second.ticket)).phase, CheckPhase.CHECK_PASSED)

    def test_changed_activation_route_window_checkout_pins_or_generation_revokes_ready(self):
        current = check_context()
        for key, changed in (
            ("graph_kind", GraphKind.COMPOSITION), ("graph_generation", 10), ("route_identity", "scene-other"),
            ("checkout_identity", "checkout-B"), ("pin_identity", "pins-B"),
            ("activation_identity", "activation-B"), ("window_identity", "window-B"),
        ):
            with self.subTest(key=key):
                lane = DeveloperCheck()
                ticket = lane.begin_check(current).ticket
                self.assertIs(lane.complete_check(current, observed(ticket)).phase, CheckPhase.CHECK_PASSED)
                fresh = replace(current, **{key: changed})
                self.assertIs(lane.continue_exe(fresh, ticket, explicit=True).finding.fault, Fault.STALE_OPERATION)
                self.assertIs(lane.status(current).phase, CheckPhase.SUPERSEDED)
                self.assertIs(lane.status(fresh).phase, CheckPhase.NOT_CHECKED)
                self.assertIs(lane.begin_check(fresh).phase, CheckPhase.CHECK_PENDING)

    def test_facts_from_changed_observation_context_do_not_make_ready(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = lane.begin_check(ctx).ticket
        other = replace(ctx, window_identity="another")
        bad = lane.complete_check(ctx, observed(ticket, context=other))
        self.assertIs(bad.phase, CheckPhase.SUPERSEDED)
        self.assertIs(lane.begin_check(ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_forged_and_foreign_lane_ticket_are_rejected_without_state_change(self):
        lane, peer, ctx = DeveloperCheck(), DeveloperCheck(), check_context()
        pending = lane.begin_check(ctx)
        for external in (CheckTicket(ctx), peer.begin_check(ctx).ticket):
            with self.subTest(external=external):
                refused = lane.complete_check(ctx, observed(external))
                self.assertIs(refused.finding.fault, Fault.STALE_OPERATION)
                self.assertEqual(lane.status(ctx), pending)

    def test_retirement_unconfirmed_blocks_retry_even_when_observations_otherwise_pass(self):
        for outcome, retired in ((CheckOutcome.OBSERVED, False), (CheckOutcome.OBSERVED, 1),
                                 (CheckOutcome.RETIREMENT_UNCONFIRMED, True)):
            with self.subTest(outcome=outcome, retired=retired):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = lane.begin_check(ctx).ticket
                denied = lane.complete_check(ctx, observed(ticket, outcome=outcome, retired=retired))
                self.assertIs(denied.finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                self.assertIs(lane.begin_check(ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
                self.assertIs(lane.confirm_retirement(ticket, confirmed=True).phase, CheckPhase.NOT_CHECKED)
                self.assertIs(lane.begin_check(ctx).phase, CheckPhase.CHECK_PENDING)

    def test_probe_timeout_and_cancel_with_unknown_retirement_remain_distinct(self):
        for outcome, fault in ((CheckOutcome.PROBE_FAILED, Fault.PROBE_FAILED),
                               (CheckOutcome.TIMED_OUT, Fault.TIMED_OUT)):
            lane, ctx = DeveloperCheck(), check_context()
            ticket = lane.begin_check(ctx).ticket
            denied = lane.complete_check(ctx, observed(ticket, outcome=outcome))
            self.assertIs(denied.finding.fault, fault)
            self.assertIs(lane.status(ctx).phase, CheckPhase.REFUSED)
        lane, ctx = DeveloperCheck(), check_context()
        ticket = lane.begin_check(ctx).ticket
        self.assertIs(lane.cancel(ticket, retirement_confirmed=False).finding.fault, Fault.RETIREMENT_UNCONFIRMED)
        self.assertIs(lane.begin_check(ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_first_probe_fault_is_preserved_when_retirement_is_unconfirmed(self):
        for outcome, fault in ((CheckOutcome.PROBE_FAILED, Fault.PROBE_FAILED),
                               (CheckOutcome.TIMED_OUT, Fault.TIMED_OUT)):
            with self.subTest(outcome=outcome):
                lane, ctx = DeveloperCheck(), check_context()
                ticket = lane.begin_check(ctx).ticket
                denied = lane.complete_check(ctx, observed(ticket, outcome=outcome, retired=False))
                self.assertIs(denied.finding.fault, fault)
                self.assertTrue(denied.retirement_unconfirmed)
                self.assertIs(lane.begin_check(ctx).finding.fault, Fault.RETIREMENT_UNCONFIRMED)

    def test_expired_checked_result_is_not_reusable(self):
        lane, ctx = DeveloperCheck(), check_context()
        ticket = lane.begin_check(ctx).ticket
        lane.complete_check(ctx, observed(ticket))
        self.assertIs(lane.expire(ticket, retirement_confirmed=True).finding.fault, Fault.TIMED_OUT)
        self.assertIs(lane.continue_exe(ctx, ticket, explicit=True).finding.fault, Fault.CHECK_REQUIRED)

    def test_invalid_operation_identity_and_fabricated_facts_do_not_become_ready(self):
        lane, ctx = DeveloperCheck(), check_context()
        for invalid in (replace(ctx, activation_identity=""), replace(ctx, pin_identity=2),
                        replace(ctx, graph_generation=True), replace(ctx, graph_kind="scene")):
            with self.subTest(context=invalid):
                self.assertIs(lane.begin_check(invalid).finding.fault, Fault.INVALID_OBSERVATION)
                self.assertIs(lane.status(ctx).phase, CheckPhase.NOT_CHECKED)
        ticket = lane.begin_check(ctx).ticket
        err = lane.complete_check(ctx, CheckObservation(ticket, ctx, "observed", True, good_facts()))
        self.assertIs(err.finding.fault, Fault.INVALID_OBSERVATION)


if __name__ == "__main__":
    unittest.main()
