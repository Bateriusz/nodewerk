"""Offline P2.1: independent observations, no component or GPU execution."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13 import d4_native_receipt as p
from nw13 import d4_program_lineage as m


def replace_at(items, index, item):
    return items[:index] + (item,) + items[index+1:]


class ProgramLineageTest(unittest.TestCase):
    def setUp(self):
        plan_scope = p.Timeline(11, 12, 13, 14, 15)
        self.plan = p.ExpectedPrefix(plan_scope, ((400, 600), (1999, 2199), (2000, 200)))
        scope = p.Timeline(11, 12, 13, 14, 15)
        self.events = ()
        for tick, local, list_id, gen, target in ((400, 600, 9, 1, 21),
                                                  (1999, 2199, 10, 1, 27),
                                                  (2000, 200, 9, 4, 33)):
            s = p.Submission(scope, p.Role.RENDER, tick, local, list_id, gen, target, 0)
            c = p.Submission(scope, p.Role.OUTPUT_COPY, tick, local, 9,
                             {400: 2, 1999: 3, 2000: 5}[tick], target+3, 33177600)
            self.events += (s, p.Retirement(s, True, True, target), c, p.Retirement(c, True, True, target+3))

        def select(slot, token, generation):
            return m.Selection(m.Slot(slot, generation), m.Object(11, 12, 13, token, 1))

        self.a, self.b = select(1, 50, 1), select(2, 51, 1)
        self.slots = {slot: select(slot, token, gen) for slot, token, gen in (
            (20, 70, 1), (1, 71, 2), (2, 72, 3), (3, 73, 4), (4, 71, 5),
            (5, 72, 6), (6, 74, 7), (19, 75, 8), (21, 71, 9))}
        a, b, q = self.a, self.b, self.slots
        self.init = (
            m.RootCreated(0, a, b"same-root", True), m.RootCreated(1, b, b"same-root", True),
            m.ProgramCreated(2, q[20], b, b.object, b"main", True),
            m.ProgramCreated(3, q[1], a, a.object, b"main", True),
            m.ProgramCreated(4, q[2], a, a.object, b"prepare", True),
            m.ProgramCreated(5, q[3], a, a.object, b"refit-stock", True),
            m.ProgramAliased(6, q[4], a, q[1]), m.ProgramAliased(7, q[5], a, q[2]),
            m.ProgramCreated(8, q[6], a, a.object, b"refit-donor", True),
            m.ProgramCreated(9, q[19], a, a.object, b"compose", True),
            m.ProgramAliased(10, q[21], a, q[1]))
        self.renders = ()
        for i, (cue, slots, positions) in enumerate((
                (0, (2, 3, 1, 19), (8, 10, 12, 19)), (0, (2, 3, 1, 19), (8, 10, 12, 19)),
                (1, (5, 6, 4, 19), (29, 31, 33, 40)))):
            commands = ()
            for j, (role, grid) in enumerate((("FilmPrepare", (1, 1, 1)), ("FilmRefit", (1, 1, 1)),
                                              ("CSMain", (240, 135, 1)), ("FilmCompose", (240, 135, 1)))):
                if j in (0, 3):
                    commands += (m.SetRoot(a),)
                commands += (m.SetProgram(q[slots[j]]), m.Dispatch(cue, positions[j], role, grid))
            self.renders += (m.Recording(self.events[4*i], self.events[4*i+1], commands),)
        self.trace = m.Observation("c2b559135586b0ba3f5a8e117ce4f9039f2ef602aff4e4a6a17c3fdbfed8b9a4",
                                   self.init, self.renders)

    def verify(self, trace):
        return m.check_program_lineage(self.plan, self.events, trace)

    def refuse(self, **fields):
        self.assertIs(self.verify(self.trace._replace(**fields)), m.Result.INVALID_LINEAGE)

    def refuse_init(self, i, *rows):
        for row in rows:
            with self.subTest(i=i, row=row):
                self.refuse(initialization=replace_at(self.init, i, row))

    def test_genuine_reuse_does_not_invent_api_creation(self):
        self.assertNotEqual(self.slots[1].slot, self.slots[4].slot)
        self.assertEqual(self.slots[1].object, self.slots[4].object)
        self.assertIs(self.verify(self.trace), m.Result.OFFLINE_PROGRAM_LINEAGE_MATCH)

    def test_paired_other_same_byte_root_at_init_and_frame(self):
        # The B/B trace is internally consistent, including its logical and
        # actual resolutions; intentionally keep byte spans and grids equal.
        q = self.slots
        init = list(self.init)
        init[3] = m.ProgramAliased(3, q[1]._replace(object=q[20].object), self.b, q[20])
        for i in (4, 5, 8, 9):
            init[i] = init[i]._replace(init_root=self.b, submitted_root=self.b.object)
        for i in (6, 7, 10):
            init[i] = init[i]._replace(init_root=self.b)
        for i in (6, 10):
            init[i] = init[i]._replace(result=init[i].result._replace(object=q[20].object), source=q[20])
        def use_b(c):
            if type(c) is m.SetRoot:
                return m.SetRoot(self.b)
            if type(c) is m.SetProgram and c.selected.slot.logical in (1, 4):
                return m.SetProgram(c.selected._replace(object=q[20].object))
            return c
        changed = tuple(r._replace(commands=tuple(map(use_b, r.commands))) for r in self.renders)
        self.refuse(initialization=tuple(init), renders=changed)
        # Simpler B/B counterexample: Compose remains a genuine creation.
        i = self.init[9]._replace(init_root=self.b, submitted_root=self.b.object)
        changed = tuple(r._replace(commands=replace_at(r.commands, 7, m.SetRoot(self.b)))
                        for r in self.renders)
        self.refuse(initialization=replace_at(self.init, 9, i), renders=changed)

    def test_forged_logical_labels_and_stale_generation(self):
        real = self.init[3]
        self.refuse_init(3, real._replace(init_root=m.Selection(self.a.slot, self.b.object),
                                          submitted_root=self.b.object),
                         real._replace(submitted_root=self.b.object),
                         real._replace(init_root=self.a._replace(slot=m.Slot(1, 2))),
                         real._replace(init_root=self.a._replace(object=self.a.object._replace(device=999))))
        self.refuse_init(1, self.init[1]._replace(result=self.b._replace(object=self.a.object)),
                         self.init[1]._replace(result=self.b._replace(object=self.a.object._replace(generation=2))))

    def test_cache_eligibility_first_origin_and_no_fabricated_create(self):
        q = self.slots
        self.refuse_init(6, self.init[6]._replace(source=q[20]),  # same bytes, other root
                         self.init[6]._replace(source=q[4]),     # not registered yet
                         self.init[6]._replace(result=q[4]._replace(object=q[20].object)),
                         m.ProgramCreated(6, q[4], self.a, self.a.object, b"main", True))
        self.refuse_init(10, self.init[10]._replace(source=q[4]))  # later eligible registration, same PSO
        self.refuse_init(3, m.ProgramAliased(3, q[1], self.a, q[20]))

    def test_real_creation_spans_and_success(self):
        self.refuse_init(9, self.init[9]._replace(final_cs=b"other-compose"),
                         self.init[9]._replace(final_cs=b"composE"), self.init[9]._replace(success=1),
                         self.init[9]._replace(result=self.slots[19]._replace(object=self.slots[6].object)))
        self.refuse_init(0, self.init[0]._replace(submitted=b"other-root"),
                         self.init[0]._replace(success=False))

    def test_equal_program_foreign_occurrence_grid_and_instruction(self):
        render = self.renders[2]
        for j, command in (
                (1, m.SetProgram(self.slots[2])),  # donor 5 aliases stock 2
                (5, m.SetProgram(self.slots[1])),  # donor 4 aliases stock 1
                (7, m.SetRoot(self.b)), (8, m.SetProgram(self.slots[4])),
                (9, render.commands[9]._replace(cue=0)), (9, render.commands[9]._replace(instruction=19)),
                (9, render.commands[9]._replace(groups=(239, 135, 1))),
                (2, render.commands[2]._replace(groups=(True, 1, 1)))):
            with self.subTest(j=j, command=command):
                r = render._replace(commands=replace_at(render.commands, j, command))
                self.refuse(renders=replace_at(self.renders, 2, r))

    def test_render_retirement_and_closed_command_grammar(self):
        r = self.renders[2]
        for bad in (r._replace(submission=self.events[10], retirement=self.events[11]),
                    r._replace(retirement=self.events[11]), r._replace(retirement=self.events[5]),
                    r._replace(submission=r.submission._replace(recording_generation=1)),
                    r._replace(commands=r.commands[1:]), r._replace(commands=r.commands[:-1]),
                    r._replace(commands=r.commands + (r.commands[-1],)),
                    r._replace(commands=replace_at(r.commands, 7, ("release", self.a)))):
            self.refuse(renders=replace_at(self.renders, 2, bad))
        self.refuse(initialization=self.init[:3] + (("release", self.a),) + self.init[3:])
        self.refuse(initialization=self.init[1:])
        self.refuse(renders=self.renders[:2])
        self.refuse(fixture_sha256="0" * 64)
        self.assertIs(m.check_program_lineage(self.plan, self.events[2:], self.trace), m.Result.INVALID_PREFIX)
