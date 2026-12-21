from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_check_fixture_policy import (  # noqa: E402
    Arm, Closed, Created, Event, EventKind, Exit, Fault, FixtureTicket,
    HeldLive, HeldProcess, JobFacts, JobOccupancy, JobTermination, Lane, LaunchBinding,
    LivePair, Membership, Output, ParentPipes, Recipe, STREAM_CAP, Stream, StreamFact,
    TERMINATION_EXIT, TokenClass, check_arm,
)
from nw08_developer_preflight import CheckWindow, WindowSample  # noqa: E402


def plan(arm=Arm.POSITIVE, lane=Lane.STANDARD_ACCOUNT):
    token = TokenClass.STANDARD_ACCOUNT if lane is Lane.STANDARD_ACCOUNT else TokenClass.ADMINISTRATOR
    binding = LaunchBinding("primary/session", "loaded-profile", token, True,
                            "pinned-image", "python-startup-and-loader", "closed-env", "admitted-cwd",
                            ("stdin-eof", "stdout-pipe", "stderr-pipe"))
    return FixtureTicket(arm, lane, "private-job", CheckWindow("fixture-window", 100, 6100),
                         10100, 100, 45100, binding, ParentPipes(
                             "parent-stdin-writer", "parent-stdout-reader", "parent-stderr-reader",
                             "parent-stdin-copy", "parent-stdout-copy", "parent-stderr-copy"))


def event(ticket, tick, kind, fact):
    sample = WindowSample(ticket.window.identity, tick)
    return Event(ticket, sample, kind, fact(sample) if callable(fact) else fact)


def stream(which):
    return StreamFact(which, "parent-stdout-reader" if which is Stream.OUT else "parent-stderr-reader")


def output(which, data):
    return Output(stream(which), len(data), data)


def trace(ticket):
    root = HeldProcess("root-instance", "root-thread", 110, None, ticket.job)
    job = JobFacts(ticket.job, True, True, True, True, True)
    recipes = {
        Arm.POSITIVE: Recipe.POSITIVE_ROOT, Arm.CANCEL_BEFORE_RESUME: Recipe.NEVER_RESUMED_ROOT,
        Arm.DESCENDANT_CANCEL: Recipe.DESCENDANT_CANCEL_ROOT, Arm.OUTPUT_BOUND: Recipe.OUTPUT_BOUND_ROOT,
    }
    created = Created(root, job, Membership.CREATE_TIME_JOB_LIST, recipes[ticket.arm], True, ticket.binding)
    facts = [(111, EventKind.CREATE, created),
             (112, EventKind.STARTUP_HANDLES_CLOSED, Closed(ticket.parent_pipes.startup_closes(), True))]
    root_live = lambda sample: HeldLive(sample, root, ticket.binding, True, True)
    processes = (root,)
    code = 0
    if ticket.arm is Arm.CANCEL_BEFORE_RESUME:
        facts.append((120, EventKind.CANCEL, root_live))
    else:
        facts.append((120, EventKind.RESUME, root_live))
        if ticket.arm is Arm.POSITIVE:
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-OK\n")),
                          (126, EventKind.OUTPUT, output(Stream.ERR, b"NW58-FIXTURE-ERR\n"))))
        elif ticket.arm is Arm.OUTPUT_BOUND:
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"x" * STREAM_CAP)),
                          (126, EventKind.OUTPUT, Output(stream(Stream.OUT), 1))))
        else:
            child = HeldProcess("descendant-instance", "descendant-thread", 130, root.identity, ticket.job)
            processes += (child,)
            facts.extend(((125, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-CHILD\n")),
                          (131, EventKind.CREATE, replace(created, process=child, created_suspended=False,
                                                          membership=Membership.CREATION_IN_JOB,
                                                          recipe=Recipe.DESCENDANT_CANCEL_CHILD)),
                          (140, EventKind.OUTPUT, output(Stream.OUT, b"NW58-FIXTURE-DESCENDANT\n")),
                          (150, EventKind.CANCEL, lambda sample: LivePair(
                              root_live(sample), HeldLive(sample, child, ticket.binding, True, True)))))
    if ticket.arm is not Arm.POSITIVE:
        code = TERMINATION_EXIT
        facts.append((160, EventKind.TERMINATE, JobTermination(ticket.job, code, True)))
    facts += [(170 + i, EventKind.EXIT, Exit(p, True, code)) for i, p in enumerate(processes)]
    facts.extend(((172, EventKind.PROCESS_HANDLES_CLOSED, Closed(
        tuple(handle for p in processes for handle in (p.identity, p.primary_thread)), True)),
                  (173, EventKind.JOB_ZERO, JobOccupancy(ticket.job, 0)),
                  (174, EventKind.EOF, stream(Stream.OUT)),
                  (175, EventKind.EOF, stream(Stream.ERR)),
                  (176, EventKind.PUMP_RETIRED, stream(Stream.OUT)),
                  (177, EventKind.PUMP_RETIRED, stream(Stream.ERR)),
                  (178, EventKind.OWNER_HANDLES_CLOSED,
                   Closed((ticket.job, *ticket.binding.stdio, *ticket.parent_pipes.readers()), True))))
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
            lambda f: replace(f, child=replace(f.child, process=replace(f.child.process, created=131))),
            lambda f: replace(f, child=replace(f.child, process=replace(f.child.process, identity="new-instance"))),
            lambda f: replace(f, child=replace(f.child, unsignaled=False)),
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
        result = check_arm(ticket, rows[:3] + (event(ticket, 121, EventKind.RESUME, rows[0].fact.process),) + rows[3:])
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
        superseded = rows[:2] + (event(ticket, 120, EventKind.SUPERSEDE, None),) + rows[3:]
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

    def test_release_requires_fresh_affirmative_exact_held_image_token_and_job(self):
        ticket = plan()
        rows = trace(ticket)
        for mutation in (
            lambda f: None, lambda f: f.process, lambda f: replace(f, sample=replace(f.sample)),
            lambda f: replace(f, process=replace(f.process, primary_thread="not-held-root-thread")),
            lambda f: replace(f, unsignaled=False), lambda f: replace(f, unsignaled=1),
            lambda f: replace(f, exact_job_member=False), lambda f: replace(f, exact_job_member=1),
            lambda f: replace(f, binding=replace(f.binding, image="foreign-image")),
            lambda f: replace(f, binding=replace(f.binding, primary="changed-primary")),
            lambda f: replace(f, binding=replace(f.binding, profile="changed-profile")),
        ):
            result = check_arm(ticket, change(rows, EventKind.RESUME, mutation))
            self.assertFalse(result.verified)
            self.assertIs(result.first_fault, Fault.INVALID_EVENT)
        early = event(ticket, rows[1].sample.tick, EventKind.RESUME, lambda sample: replace(rows[2].fact, sample=sample))
        repeated = event(ticket, 121, EventKind.RESUME, lambda sample: replace(rows[2].fact, sample=sample))
        for amended in (rows[:2] + rows[3:], rows[:2] + (early,) + rows[3:], rows[:3] + (repeated,) + rows[3:]):
            self.assertFalse(check_arm(ticket, amended).verified)

    def test_role_specific_recipes_and_descendant_creation_limitation(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        for occurrence, mutation in (
            (0, lambda f: replace(f, recipe=Recipe.DESCENDANT_CANCEL_CHILD)),
            (0, lambda f: replace(f, recipe=Arm.DESCENDANT_CANCEL)),
            (1, lambda f: replace(f, recipe=Recipe.DESCENDANT_CANCEL_ROOT)),
            (1, lambda f: replace(f, recipe=Recipe.OUTPUT_BOUND_ROOT)),
            (1, lambda f: replace(f, process=replace(f.process, created=119))),
            (1, lambda f: replace(f, process=replace(f.process, created=120))),
        ):
            with self.subTest(occurrence=occurrence, mutation=mutation):
                rejected = check_arm(ticket, change(rows, EventKind.CREATE, mutation, occurrence))
                self.assertFalse(rejected.verified)
                self.assertIs(rejected.first_fault, Fault.INVALID_AUTHORITY)
        moved = event(ticket, 119, EventKind.CREATE, replace(rows[4].fact, process=replace(rows[4].fact.process, created=118)))
        self.assertFalse(check_arm(ticket, rows[:2] + (moved,) + rows[2:4] + rows[5:]).verified)

    def test_opaque_thread_endpoint_and_startup_copy_closes_are_not_interchangeable(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        for kind in (EventKind.STARTUP_HANDLES_CLOSED, EventKind.PROCESS_HANDLES_CLOSED,
                     EventKind.OWNER_HANDLES_CLOSED):
            fact = next(x.fact for x in rows if x.kind is kind)
            for slot in range(len(fact.identities)):
                for injected in ((), ("foreign-handle",), (fact.identities[(slot + 1) % len(fact.identities)],)):
                    def omit_or_swap(close):
                        return replace(close, identities=close.identities[:slot] + injected + close.identities[slot + 1:])
                    result = check_arm(ticket, change(rows, kind, omit_or_swap))
                    self.assertFalse(result.verified)
                    self.assertFalse(result.retirement_confirmed)
        for altered in (replace(ticket.parent_pipes, child_stdout_copy="stdout-pipe"),
                        replace(ticket.parent_pipes, stderr_reader=ticket.parent_pipes.stdout_reader)):
            alias = replace(ticket, parent_pipes=altered)
            self.assertIs(check_arm(alias, ()).first_fault, Fault.INVALID_AUTHORITY)
        for handle in (ticket.parent_pipes.stdout_reader, ticket.parent_pipes.child_stdout_copy, "root-instance"):
            alias = change(rows, EventKind.CREATE, lambda f: replace(f, process=replace(f.process, primary_thread=handle)))
            result = check_arm(ticket, alias)
            self.assertIs(result.first_fault, Fault.INVALID_AUTHORITY)
            self.assertFalse(result.retirement_confirmed)

    def test_never_resumed_eof_requires_prior_termination_but_running_eof_does_not_require_exit_wait(self):
        ticket = plan(Arm.CANCEL_BEFORE_RESUME)
        rows = trace(ticket)
        for which in Stream:
            shifted = event(ticket, 130, EventKind.EOF, stream(which))
            early = rows[:3] + (shifted,) + tuple(
                e for e in rows[3:] if e.kind is not EventKind.EOF or e.fact.stream is not which
            )
            result = check_arm(ticket, early)
            self.assertIs(result.first_fault, Fault.CANCELLED)
            self.assertIs(result.secondary, Fault.INVALID_EVENT)
            self.assertFalse(result.verified)
            self.assertFalse(result.retirement_confirmed)
        for arm in (Arm.POSITIVE, Arm.DESCENDANT_CANCEL, Arm.OUTPUT_BOUND):
            with self.subTest(arm=arm):
                ticket = plan(arm)
                rows = trace(ticket)
                i = next(n for n, e in enumerate(rows) if e.kind is EventKind.EXIT)
                moved = tuple(event(ticket, 166 + n, EventKind.EOF, stream(which)) for n, which in enumerate(Stream))
                completed = rows[:i] + moved + tuple(e for e in rows[i:] if e.kind is not EventKind.EOF)
                self.assertTrue(check_arm(ticket, completed).verified)

    def test_inherited_writer_cannot_report_eof_before_root_release_or_termination_in_any_arm(self):
        for arm in Arm:
            for which in Stream:
                with self.subTest(arm=arm, which=which):
                    ticket = plan(arm)
                    rows = trace(ticket)
                    early = event(ticket, 115, EventKind.EOF, stream(which))
                    # Both owner startup copies and the root creation have
                    # been witnessed, but the root is still suspended.
                    # Test the transition itself, with no later duplicate
                    # EOF or output violation to supply the same fault.
                    prefix = check_arm(ticket, rows[:2] + (early,))
                    self.assertIs(prefix.first_fault, Fault.INVALID_EVENT)
                    complete = check_arm(ticket, rows[:2] + (early,) + rows[2:])
                    self.assertFalse(complete.verified)

    def test_cannot_admit_a_descendant_inheriting_either_stream_after_its_eof(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        for which in Stream:
            with self.subTest(which=which):
                early = event(ticket, 127, EventKind.EOF, stream(which))
                # Root already resumed; descendant create has not been admitted.
                # This also rejects a delayed notification for an earlier
                # reported creation rather than reopening a retired stream.
                created = replace(rows[4], fact=replace(rows[4].fact, process=replace(
                    rows[4].fact.process, created=126,
                )))
                prefix = rows[:4] + (early, created)
                self.assertIs(check_arm(ticket, prefix).first_fault, Fault.INVALID_EVENT)
                tail = []
                for row in rows[5:]:
                    if row.kind is EventKind.EOF and row.fact.stream is which:
                        continue
                    if row.kind is EventKind.CANCEL:
                        row = replace(row, fact=replace(row.fact, child=replace(
                            row.fact.child, process=created.fact.process,
                        )))
                    if row.kind is EventKind.EXIT and row.fact.process.parent is not None:
                        row = replace(row, fact=replace(row.fact, process=created.fact.process))
                    tail.append(row)
                result = check_arm(ticket, prefix + tuple(tail))
                self.assertIs(result.first_fault, Fault.INVALID_EVENT)
                self.assertFalse(result.verified)
                self.assertFalse(result.retirement_confirmed)

    def test_descendant_marker_racing_create_notification_uses_first_byte_and_actual_creation(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        child_marker = b"NW58-FIXTURE-DESCENDANT\n"
        for first_tick, split, expected in (
            (129, len(child_marker), False), (129, 1, False),
            (130, len(child_marker), True), (130, 1, True), (132, 1, True),
        ):
            with self.subTest(first_tick=first_tick, split=split):
                marker = event(ticket, first_tick, EventKind.OUTPUT, output(Stream.OUT, child_marker[:split]))
                # The root already wrote its marker. The read may appear
                # first; the independent actual creation tick remains 130.
                create = replace(rows[4], sample=WindowSample(ticket.window.identity, 135))
                remaining = ((event(ticket, 140, EventKind.OUTPUT, output(Stream.OUT, child_marker[split:])),)
                             if split < len(child_marker) else ())
                result = check_arm(ticket, rows[:4] + (marker, create) + remaining + rows[6:])
                self.assertIs(result.verified, expected)
                self.assertIs(result.first_fault, Fault.CANCELLED if expected else Fault.INVALID_EVENT)

    def test_one_read_can_straddle_marker_boundary_but_cannot_hide_first_byte_before_creation(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        parent_marker = b"NW58-FIXTURE-CHILD\n"
        child_marker = b"NW58-FIXTURE-DESCENDANT\n"
        for first_tick, expected in ((129, False), (132, True)):
            with self.subTest(first_tick=first_tick):
                parent_prefix = event(ticket, 125, EventKind.OUTPUT, output(Stream.OUT, parent_marker[:-1]))
                cross = event(ticket, first_tick, EventKind.OUTPUT, output(Stream.OUT, parent_marker[-1:] + child_marker[:1]))
                create = replace(rows[4], sample=WindowSample(ticket.window.identity, 135))
                tail = event(ticket, 140, EventKind.OUTPUT, output(Stream.OUT, child_marker[1:]))
                result = check_arm(ticket, rows[:3] + (parent_prefix, cross, create, tail) + rows[6:])
                self.assertIs(result.verified, expected)
                self.assertIs(result.first_fault, Fault.CANCELLED if expected else Fault.INVALID_EVENT)

    def test_fixed_descendant_cancel_requires_owned_terminate_before_either_stream_eof(self):
        ticket = plan(Arm.DESCENDANT_CANCEL)
        rows = trace(ticket)
        cancel = next(i for i, row in enumerate(rows) if row.kind is EventKind.CANCEL)
        terminate = next(i for i, row in enumerate(rows) if row.kind is EventKind.TERMINATE)
        first_exit = next(i for i, row in enumerate(rows) if row.kind is EventKind.EXIT)
        for which in Stream:
            for position, tick, first, secondary in (
                (cancel, 145, Fault.INVALID_EVENT, None),
                (terminate, 155, Fault.CANCELLED, Fault.INVALID_EVENT),
                (first_exit, 166, Fault.CANCELLED, None),
            ):
                with self.subTest(which=which, position=position):
                    premature = event(ticket, tick, EventKind.EOF, stream(which))
                    prefix = rows[:position] + (premature,)
                    observed = check_arm(ticket, prefix)
                    self.assertIs(observed.first_fault, first)
                    self.assertIs(observed.secondary, secondary)
                    moved = prefix + tuple(row for row in rows[position:] if (
                        row.kind is not EventKind.EOF or row.fact.stream is not which
                    ))
                    result = check_arm(ticket, moved)
                    self.assertIs(result.verified, position == first_exit)
                    if result.verified:
                        self.assertTrue(result.retirement_confirmed)
        # A mere termination attempt without the admitted owner fact changes
        # neither the live-writer rule nor the original cancellation cause.
        not_admitted = change(rows, EventKind.TERMINATE, lambda f: replace(f, confirmed=False))
        tail = (event(ticket, 166, EventKind.EOF, stream(Stream.OUT)),
                event(ticket, 167, EventKind.EOF, stream(Stream.ERR)))
        result = check_arm(ticket, not_admitted[:first_exit] + tail)
        self.assertIs(result.first_fault, Fault.CANCELLED)
        self.assertIs(result.secondary, Fault.INVALID_EVENT)
        self.assertFalse(result.retirement_confirmed)


if __name__ == "__main__":
    unittest.main()
