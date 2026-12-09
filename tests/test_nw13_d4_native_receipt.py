"""Fixed D4.4 prefix checks against synthetic observations, not GPU results."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13.d4_native_receipt import (
    ExpectedPrefix, Outcome, Retirement, Role, Submission, Timeline, check_prefix,
)


class PrefixTest(unittest.TestCase):
    def setUp(self):
        # The verifier's plan and test observer are independently seeded.
        self.plan = ExpectedPrefix(Timeline(11, 12, 13, 14, 15),
                                   ((400, 600), (1999, 2199), (2000, 200)))
        timeline = Timeline(11, 12, 13, 14, 15)
        self.events = ()
        for tick, local, role, size, cmdlist, gen, target in (
            (400, 600, Role.RENDER, 0, 9, 1, 21),
            (400, 600, Role.OUTPUT_COPY, 33177600, 9, 2, 24),
            (1999, 2199, Role.RENDER, 0, 10, 1, 27),
            (1999, 2199, Role.OUTPUT_COPY, 33177600, 9, 3, 30),
            (2000, 200, Role.RENDER, 0, 9, 4, 33),
            (2000, 200, Role.OUTPUT_COPY, 33177600, 9, 5, 36),
        ):
            s = Submission(timeline, role, tick, local, cmdlist, gen, target, size)
            self.events += (s, Retirement(s, True, True, target))

    def refuse(self, events):
        self.assertIs(check_prefix(self.plan, events), Outcome.INVALID_OBSERVATION)

    def test_exact_typed_prefix(self):
        self.assertIs(check_prefix(self.plan, self.events), Outcome.PREFIX_MODEL_MATCH)

    def test_missing_extra_and_misordered_prefix(self):
        e = self.events
        for bad in (e[:2] + e[4:], e + e[-2:], e[:2] + e[:2] + e[4:],
                    e[2:4] + e[:2] + e[4:], list(e)):
            with self.subTest(bad=bad):
                self.refuse(bad)

    def test_output_copy_is_not_a_render_retirement(self):
        e = self.events
        for donor in (e[3], e[7], e[11]):
            # Includes a later successful completion on the very same fence.
            self.refuse(e[:9] + (donor,) + e[10:])
        self.refuse(e[:9] + (e[9]._replace(submission=e[8]._replace(role=Role.OUTPUT_COPY)),) + e[10:])

    def test_cannot_relabel_clock_copy_extent_or_timeline(self):
        for changes in (dict(global_tick=1999), dict(local_tick=2199), dict(output_copy_bytes=16),
                        dict(timeline=Timeline(11, 12, 13, 14, 99)), dict(role="output_copy")):
            with self.subTest(changes=changes):
                s = self.events[10]._replace(**changes)
                self.refuse(self.events[:10] + (s, self.events[11]._replace(submission=s)))

    def test_reused_list_generation_and_fence_rejected(self):
        for changes in (dict(recording_generation=2), dict(target=33), dict(target=True),
                        dict(target=2**64 - 1)):
            with self.subTest(changes=changes):
                s = self.events[10]._replace(**changes)
                self.refuse(self.events[:10] + (s, self.events[11]._replace(submission=s)))
        e = self.events
        self.refuse(e[:9] + (e[9]._replace(completed=36),) + e[10:])

    def test_wait_completion_and_type_confusion(self):
        for changes in (dict(success=False), dict(on_time=False), dict(success=1),
                        dict(completed=32), dict(completed=True), dict(completed=2**64 - 1),
                        dict(submission=self.events[8]._replace(output_copy_bytes=False))):
            with self.subTest(changes=changes):
                self.refuse(self.events[:9] + (self.events[9]._replace(**changes),) + self.events[10:])

    def test_invalid_plan_cannot_redefine_the_fixture(self):
        for plan in (self.plan._replace(ticks=((400, 600), (2000, 200))),
                     self.plan._replace(ticks=((400.0, 600), (1999, 2199), (2000, 200))),
                     self.plan._replace(timeline=Timeline(True, 12, 13, 14, 15))):
            self.assertIs(check_prefix(plan, self.events), Outcome.INVALID_EXPECTATION)
