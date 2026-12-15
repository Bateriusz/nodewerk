from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_check_fixture_policy import (  # noqa: E402
    Arm, Closed, Created, Event, EventKind, Exit, Fault, FixtureTicket,
    HeldProcess, JobFacts, JobOccupancy, JobTermination, Lane, LaunchBinding,
    LivePair, Membership, Output, STREAM_CAP, Stream, StreamFact,
    TERMINATION_EXIT, TokenClass, check_arm,
)
from nw08_developer_preflight import CheckWindow, WindowSample  # noqa: E402


def plan(arm=Arm.POSITIVE, lane=Lane.STANDARD_ACCOUNT):
    token = TokenClass.STANDARD_ACCOUNT if lane is Lane.STANDARD_ACCOUNT else TokenClass.ADMINISTRATOR
    binding = LaunchBinding("primary/session", "loaded-profile", token, True,
                            "pinned-image", "python-startup-and-loader", "closed-env", "admitted-cwd",
                            ("stdin-eof", "stdout-pipe", "stderr-pipe"))
    return FixtureTicket(arm, lane, "private-job", CheckWindow("fixture-window", 100, 6100),
                         10100, 100, 45100, binding)


def event(ticket, tick, kind, fact):
    return Event(ticket, WindowSample(ticket.window.identity, tick), kind, fact)


def stream(which):
    return StreamFact(which, "stdout-pipe" if which is Stream.OUT else "stderr-pipe")


def output(which, data):
    return Output(stream(which), len(data), data)


def trace(ticket):
    root = HeldProcess("root-instance", 110, None, ticket.job)
    job = JobFacts(ticket.job, True, True, True, True, True)
    created = Created(root, job, Membership.CREATE_TIME_JOB_LIST, ticket.arm, True, ticket.binding)
    facts = [(111, EventKind.CREATE, created)]
    processes = (root,)
    code = 0
    if ticket.arm is Arm.CANCEL_BEFORE_RESUME:
        facts.append((120, EventKind.CANCEL, root))
    else:
        facts.append((120, EventKind.RESUME, root))
        if ticket.arm is Arm.POSITIVE:
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-OK\n")),
                          (126, EventKind.OUTPUT, output(Stream.ERR, b"NW58-FIXTURE-ERR\n"))))
        elif ticket.arm is Arm.OUTPUT_BOUND:
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"x" * STREAM_CAP)),
                          (126, EventKind.OUTPUT, Output(stream(Stream.OUT), 1))))
        else:
            child = HeldProcess("descendant-instance", 130, root.identity, ticket.job)
            processes += (child,)
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-CHILD\n")),
                          (131, EventKind.CREATE, replace(created, process=child, created_suspended=False,
                                                          membership=Membership.CREATION_IN_JOB)),
                          (140, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-DESCENDANT\n")),
                          (150, EventKind.CANCEL, LivePair(root, child, True))))
    if ticket.arm is not Arm.POSITIVE:
        code = TERMINATION_EXIT
        facts.append((160, EventKind.TERMINATE, JobTermination(ticket.job, code, True)))
    facts += [(170 + i, EventKind.EXIT, Exit(p, True, code)) for i, p in enumerate(processes)]
    facts.extend(((172, EventKind.PROCESS_HANDLES_CLOSED, Closed(tuple(p.identity for p in processes), True)),
                  (173, EventKind.JOB_ZERO, JobOccupancy(ticket.job, 0)),
                  (174, EventKind.EOF, stream(Stream.OUT)),
                  (175, EventKind.EOF, stream(Stream.ERR)),
                  (176, EventKind.PUMP_RETIRED, stream(Stream.OUT)),
                  (177, EventKind.PUMP_RETIRED, stream(Stream.ERR)),
                  (178, EventKind.OWNER_HANDLES_CLOSED, Closed((ticket.job, *ticket.binding.stdio), True))))
    return tuple(event(ticket, *row) for row in facts)


def change(events, kind, change_fact, occurrence=0):
    out = list(events)
    indexes = [i for i, e in enumerate(out) if e.kind is kind]
    i = indexes[occurrence]
    out[i] = replace(out[i], fact=change_fact(out[i].fact))
    return tuple(out)


class FixturePolicyTests(unittest.TestCase):
    def test_exact_four_arm_mechanism_and_no_readiness_field(self):
        for lane in Lane:
            for arm, cause in (
                (Arm.POSITIVE, None), (Arm.CANCEL_BEFORE_RESUME, Fault.CANCELLED),
                (Arm.DESCENDANT_CANCEL, Fault.CANCELLED), (Arm.OUTPUT_BOUND, Fault.OVERFLOW),
            ):
                with self.subTest(lane=lane, arm=arm):
                    ticket = plan(arm, lane)
                    result = check_arm(ticket, trace(ticket))
                    self.assertTrue(result.verified)
                    self.assertTrue(result.retirement_confirmed)
                    self.assertIs(result.first_fault, cause)
                    self.assertIsNone(result.secondary)
                    self.assertFalse(hasattr(result, "ready"))

    def test_standard_primary_token_cannot_be_substituted_with_admin_or_other_effective_source(self):
        ticket = plan()
        for binding in (replace(ticket.binding, no_thread_token=False),
                        replace(ticket.binding, no_thread_token=1),
                        replace(ticket.binding, token_class=TokenClass.ADMINISTRATOR),
                        replace(ticket.binding, primary="standard-looking-thread/elevated-process"),
                        replace(ticket.binding, profile="foreign-loaded-profile")):
            with self.subTest(binding=binding):
                rows = change(trace(ticket), EventKind.CREATE, lambda f: replace(f, binding=binding))
                rejected = check_arm(ticket, rows)
                self.assertIs(rejected.first_fault, Fault.INVALID_AUTHORITY)
                self.assertFalse(rejected.retirement_confirmed)
        for t in (replace(ticket, binding=replace(ticket.binding, token_class=TokenClass.OTHER)),
                  replace(ticket, binding=replace(ticket.binding, token_class=TokenClass.ADMINISTRATOR)),
                  replace(ticket, lane=Lane.HOSTED_ADMIN)):
            self.assertIs(check_arm(t, ()).first_fault, Fault.INVALID_AUTHORITY)

    def test_root_requires_supported_create_time_job_and_suspended_verified_instance(self):
        ticket = plan()
        for mutation, fault in (
            (lambda f: replace(f, membership=Membership.CREATION_IN_JOB), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, job=replace(f.job, create_time_supported=False)), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, job=replace(f.job, nesting_admitted=False)), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, job=replace(f.job, noninheritable=False)), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, job=replace(f.job, no_breakaway=False)), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, job=replace(f.job, kill_on_close=1)), Fault.UNSUPPORTED_JOB),
            (lambda f: replace(f, created_suspended=False), Fault.INVALID_AUTHORITY),
            (lambda f: replace(f, process=replace(f.process, job="foreign-job")), Fault.INVALID_AUTHORITY),
            (lambda f: replace(f, binding=replace(f.binding, image="same-name-foreign-binary")), Fault.INVALID_AUTHORITY),
        ):
            with self.subTest(mutation=mutation):
                result = check_arm(ticket, change(trace(ticket), EventKind.CREATE, mutation))
                self.assertIs(result.first_fault, fault)
                self.assertFalse(result.verified)
                self.assertFalse(result.retirement_confirmed)

    def test_exact_startup_environment_cwd_and_endpoints_bind_both_creations(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        for field, foreign in (
            ("startup_and_loader", "foreign-exe-DLL-pth-or-venv"),
            ("startup_and_loader", "foreign-startup-zip-registry-module"),
            ("environment", "different-environment"), ("cwd", "new-directory"),
            ("stdio", ("stdin-eof", "peer-pipe", "stderr-pipe")), ("image", "foreign-image"),
        ):
            for occurrence in (0, 1):
                with self.subTest(field=field, foreign=foreign, occurrence=occurrence):
                    rows = change(trace(ticket), EventKind.CREATE, lambda f: replace(
                        f, binding=replace(f.binding, **{field: foreign})), occurrence)
                    result = check_arm(ticket, rows)
                    self.assertIs(result.first_fault, Fault.INVALID_AUTHORITY)
                    self.assertFalse(result.retirement_confirmed)

    def test_descendant_membership_parent_and_exact_live_held_pair_are_required(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        for mutation in (
            lambda f: replace(f, membership=Membership.CREATE_TIME_JOB_LIST),
            lambda f: replace(f, process=replace(f.process, parent="lookalike")),
            lambda f: replace(f, process=replace(f.process, identity="root-instance")),
        ):
            rejected = check_arm(ticket, change(trace(ticket), EventKind.CREATE, mutation, 1))
            self.assertIs(rejected.first_fault, Fault.INVALID_AUTHORITY)
            self.assertFalse(rejected.retirement_confirmed)
        for mutation in (
            lambda f: replace(f, child=replace(f.child, created=f.child.created + 1)),
            lambda f: replace(f, child=replace(f.child, identity="new-instance")),
            lambda f: replace(f, both_unsignaled=False),
            lambda f: f.root,
        ):
            rejected = check_arm(ticket, change(trace(ticket), EventKind.CANCEL, mutation))
            self.assertIs(rejected.first_fault, Fault.INVALID_EVENT)
            self.assertFalse(rejected.verified)

    def test_cancellation_keeps_first_fault_but_rejects_natural_or_unobserved_termination(self):
        for arm in (Arm.CANCEL_BEFORE_RESUME, Arm.DESCENDANT_CANCEL):
            ticket = plan(arm)
            for transform in (
                lambda rows: change(rows, EventKind.EXIT, lambda f: replace(f, code=17)),
                lambda rows: change(rows, EventKind.EXIT, lambda f: replace(f, signaled=False)),
                lambda rows: change(rows, EventKind.TERMINATE, lambda f: replace(f, confirmed=False)),
                lambda rows: tuple(e for e in rows if e.kind is not EventKind.TERMINATE),
            ):
                with self.subTest(arm=arm, transform=transform):
                    result = check_arm(ticket, transform(trace(ticket)))
                    self.assertIs(result.first_fault, Fault.CANCELLED)
                    self.assertFalse(result.verified)
                    self.assertIsNotNone(result.secondary)

    def test_no_resume_after_pre_resume_cancellation(self):
        ticket = plan(Arm.CANCEL_BEFORE_RESUME)
        rows = trace(ticket)
        result = check_arm(ticket, rows[:2] + (event(ticket, 121, EventKind.RESUME, rows[0].fact.process),) + rows[2:])
        self.assertIs(result.first_fault, Fault.CANCELLED)
        self.assertIs(result.secondary, Fault.INVALID_EVENT)
        self.assertFalse(result.verified)

    def test_retirement_requires_zero_both_streams_both_pumps_and_close(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        for kind in (EventKind.PROCESS_HANDLES_CLOSED, EventKind.JOB_ZERO, EventKind.EOF,
                     EventKind.PUMP_RETIRED, EventKind.OWNER_HANDLES_CLOSED):
            for slot in [i for i, e in enumerate(rows) if e.kind is kind]:
                result = check_arm(ticket, rows[:slot] + rows[slot + 1:])
                self.assertIs(result.first_fault, Fault.CANCELLED)
                self.assertFalse(result.retirement_confirmed)
                self.assertFalse(result.verified)
        for mutation in (lambda f: replace(f, active=1), lambda f: replace(f, active=False),
                         lambda f: replace(f, job="different-job")):
            self.assertFalse(check_arm(ticket, change(rows, EventKind.JOB_ZERO, mutation)).retirement_confirmed)
        endpoint = change(rows, EventKind.EOF, lambda f: replace(f, endpoint="peer"))
        self.assertFalse(check_arm(ticket, endpoint).retirement_confirmed)

    def test_separate_output_cap_and_first_cause_with_cleanup_failure(self):
        ticket = plan(Arm.OUTPUT_BOUND)
        rows = trace(ticket)
        incomplete = tuple(e for e in rows if not (e.kind is EventKind.PUMP_RETIRED and e.fact.stream is Stream.ERR))
        result = check_arm(ticket, incomplete)
        self.assertIs(result.first_fault, Fault.OVERFLOW)
        self.assertIs(result.secondary, Fault.INVALID_EVENT)
        self.assertFalse(result.retirement_confirmed)
        for count, data in ((True, b""), (STREAM_CAP + 2, b""), (1, b"x"), (1, b"xx")):
            candidate = change(rows, EventKind.OUTPUT, lambda f: replace(f, count=count, data=data), 1)
            self.assertIs(check_arm(ticket, candidate).first_fault, Fault.INVALID_EVENT)
        normal = plan()
        extra = change(trace(normal), EventKind.OUTPUT, lambda f: replace(f, data=b"x" * f.count))
        self.assertFalse(check_arm(normal, extra).verified)

    def test_freshness_deadline_order_and_exact_ticket_are_fail_closed(self):
        ticket = plan()
        rows = trace(ticket)
        for bad_sample, expected in ((WindowSample("foreign", 120), Fault.INVALID_EVENT),
                                     (WindowSample("fixture-window", True), Fault.INVALID_EVENT),
                                     (WindowSample("fixture-window", 110), Fault.INVALID_EVENT),
                                     (WindowSample("fixture-window", 6100), Fault.TIMED_OUT)):
            amended = rows[:1] + (replace(rows[1], sample=bad_sample),) + rows[2:]
            rejected = check_arm(ticket, amended)
            self.assertIs(rejected.first_fault, expected)
            self.assertFalse(rejected.verified)
        first = plan()
        self.assertIs(check_arm(first, rows).first_fault, Fault.INVALID_EVENT)
        self.assertTrue(check_arm(first, trace(first)).verified)
        late_close = rows[:-1] + (replace(rows[-1], sample=WindowSample("fixture-window", 10101)),)
        self.assertFalse(check_arm(ticket, late_close).retirement_confirmed)
        bad_plan = replace(ticket, hard_end=50_000, owner_end=65_000)
        self.assertIs(check_arm(bad_plan, ()).first_fault, Fault.INVALID_AUTHORITY)

    def test_supersession_is_a_first_cause_not_retirement_or_authority_for_another_ticket(self):
        ticket = plan(Arm.CANCEL_BEFORE_RESUME)
        rows = trace(ticket)
        superseded = rows[:1] + (event(ticket, 120, EventKind.SUPERSEDE, None),) + rows[2:]
        result = check_arm(ticket, superseded)
        self.assertFalse(result.verified)
        self.assertTrue(result.retirement_confirmed)
        self.assertIs(result.first_fault, Fault.SUPERSEDED)
        replacement = plan(Arm.CANCEL_BEFORE_RESUME)
        self.assertFalse(check_arm(replacement, superseded).verified)
        self.assertTrue(check_arm(replacement, trace(replacement)).verified)

    def test_owner_bound_and_early_failure_retirement_window_do_not_slide(self):
        ticket = plan(Arm.CANCEL_BEFORE_RESUME)
        for amended in (replace(ticket, owner_start=101), replace(ticket, owner_end=45101),
                        replace(ticket, owner_end=ticket.hard_end - 1)):
            self.assertIs(check_arm(amended, ()).first_fault, Fault.INVALID_AUTHORITY)
        rows = trace(ticket)
        # Cancel observed at t=120, so its independent retirement ceiling is
        # t=4120, not the later arm hard end or the owner's overall deadline.
        for tick, acceptable in ((4120, True), (4121, False)):
            latest = replace(rows[-1], sample=WindowSample(ticket.window.identity, tick))
            result = check_arm(ticket, rows[:-1] + (latest,))
            self.assertIs(result.verified, acceptable)
            self.assertIs(result.retirement_confirmed, acceptable)
            self.assertIs(result.first_fault, Fault.CANCELLED)
            if not acceptable:
                self.assertIs(result.secondary, Fault.TIMED_OUT)


if __name__ == "__main__":
    unittest.main()
