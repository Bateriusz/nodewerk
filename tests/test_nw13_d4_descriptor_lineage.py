"""Offline independent P3.2 observations, including wrong-origin and post-submit events."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13 import d4_descriptor_lineage as d
from nw13 import d4_native_receipt as p
from nw13 import d4_program_lineage as g


def swap(items, i, replacement):
    return items[:i] + (replacement,) + items[i+1:]


def obj(token, gen=1):
    return g.Object(31, 32, 33, token, gen)


def program_setup():
    """Valid upstream recording, deliberately with noncanonical opaque tokens."""
    a = g.Selection(g.Slot(1, 7), obj(803))
    b = g.Selection(g.Slot(2, 8), obj(810))
    rows = (g.RootCreated(0, a, b"same-root", True), g.RootCreated(1, b, b"same-root", True))
    regs = {}
    for i, (slot, root, value) in enumerate((
            (20, b, b"main"), (1, a, b"main"), (2, a, b"prepare"), (3, a, b"refit-stock"),
            (4, a, 1), (5, a, 2), (6, a, b"refit-donor"), (19, a, b"compose"), (21, a, 1))):
        gen = i+12
        if type(value) is bytes:
            reg = g.Selection(g.Slot(slot, gen), obj(120+i))
            row = g.ProgramCreated(2+i, reg, root, root.object, value, True)
        else:
            reg = g.Selection(g.Slot(slot, gen), regs[value].object)
            row = g.ProgramAliased(2+i, reg, root, regs[value])
        regs[slot] = reg
        rows += (row,)
    return a, regs, rows


def frame_commands(cue, a, regs):
    if cue == 0:
        uses = ((2, 8), (3, 10), (1, 12), (19, 19))
    else:
        uses = ((5, 29), (6, 31), (4, 33), (19, 40))
    commands = ()
    for i, ((slot, instruction), entry) in enumerate(zip(uses, ("FilmPrepare", "FilmRefit", "CSMain", "FilmCompose"))):
        if i in (0, 3):
            commands += (g.SetRoot(a),)
        groups = (1, 1, 1) if i < 2 else (240, 135, 1)
        commands += (g.SetProgram(regs[slot]), g.Dispatch(cue, instruction, entry, groups))
    return commands


class DescriptorTest(unittest.TestCase):
    def setUp(self):
        time = p.Timeline(31, 32, 33, 38, 40)
        ticks = ((400, 600), (1999, 2199), (2000, 200))
        self.plan = p.ExpectedPrefix(time, ticks)
        self.prefix = ()
        root, shaders, prows = program_setup()
        frames = ()
        for idx, (tick, local) in enumerate(ticks):
            render = p.Submission(time, p.Role.RENDER, tick, local, 1, idx*2+1, 50+idx*2, 0)
            copy = p.Submission(time, p.Role.OUTPUT_COPY, tick, local, 1, idx*2+2, 51+idx*2, 33177600)
            self.prefix += (render, p.Retirement(render, True, True, render.target),
                            copy, p.Retirement(copy, True, True, copy.target))
            frames += (g.Recording(render, self.prefix[-3], frame_commands(int(idx == 2), root, shaders)),)
        self.program = g.Observation("c2b559135586b0ba3f5a8e117ce4f9039f2ef602aff4e4a6a17c3fdbfed8b9a4",
                                     prows, frames)
        self.heap = d.HeapCreated(obj(770), "CBV_SRV_UAV", "SHADER_VISIBLE", 10, 1024, 8192, 32, True)
        events = [self.heap]
        self.regs, self.creations, self.writes = {}, {}, {}
        # Independent event grammar: CPU and GPU origins intentionally differ.
        for cell, (logical, width, rw) in enumerate(((2, 33177600, True), (7, 592, True), (8, 28, False),
                                                      (16, 972, False), (17, 1176, False))):
            reg = d.Registration(g.Slot(logical, 41+logical), obj(190+cell), obj(490+cell, 4))
            desc = d.BufferDesc("BUFFER", width, 1, 1, 1, "UNKNOWN", 1, 0, "ROW_MAJOR", 0,
                                "ALLOW_UNORDERED_ACCESS" if rw else "NONE")
            create = d.ResourceCreated(reg, d.Committed("DEFAULT", "NONE", "COMMON"), desc, True)
            view = (d.Uav("R32_TYPELESS", "BUFFER", 0, width//4, 0, 0, None, "RAW") if rw
                    else d.Srv("R32_UINT", "BUFFER", "DEFAULT", 0, width//4, 0, "NONE"))
            write = d.Write(obj(770), 1024+cell*32, 1, reg, view)
            self.creations[logical], self.writes[logical], self.regs[logical] = create, write, reg
            events.extend((create, write))

        for i, cue in enumerate((0, 0, 1)):
            events.extend((d.BeginRecording(time, 1, i*2+1), d.BindHeap(obj(770)), g.SetRoot(root)))
            for parameter, logical, cell in ((1, 2, 0), (2, 16+cue, 3+cue), (3, 7, 1)):
                events.append(d.BindTable(parameter, self.regs[logical], obj(770), 8192+32*cell))
            ops = frame_commands(cue, root, shaders)
            events.extend(ops[1:8])  # three dispatches, then second root selection
            events.extend((d.BindTable(1, self.regs[2], obj(770), 8192),
                           d.BindTable(2, self.regs[8], obj(770), 8256)))
            events.extend(ops[8:])  # Compose
            events.extend(self.prefix[4*i:4*i+4])
        self.events = tuple(events)

    def verify(self, events):
        return d.check_descriptor_lineage(self.plan, self.prefix, self.program, events)

    def refuse_replacing(self, original, *bad):
        i = self.events.index(original)
        for replacement in bad:
            with self.subTest(index=i, replacement=replacement):
                self.assertIs(self.verify(swap(self.events, i, replacement)), d.Result.INVALID_DESCRIPTOR)

    def test_exact_five_committed_buffers_and_program(self):
        self.assertIs(self.verify(self.events), d.Result.OFFLINE_DESCRIPTOR_LINEAGE_MATCH)

    def test_placed_origin_even_disjoint_without_realias(self):
        offset = 0
        changed = list(self.events)
        for r in self.creations.values():
            extent = (r.desc.width + 65535) // 65536 * 65536
            placed = r._replace(origin=d.Placed(obj(999), offset, extent))
            self.refuse_replacing(r, placed)
            changed[changed.index(r)] = placed
            offset += extent
        self.assertIs(self.verify(tuple(changed)), d.Result.INVALID_DESCRIPTOR)

    def test_successful_committed_creation_arguments_and_buffer_extent(self):
        r = self.creations[17]
        self.refuse_replacing(r, r._replace(origin=d.Committed("UPLOAD", "NONE", "GENERIC_READ")),
                              r._replace(origin=r.origin._replace(heap_type="UPLOAD")),
                              r._replace(origin=r.origin._replace(heap_flags="SHARED")),
                              r._replace(origin=r.origin._replace(initial_state="GENERIC_READ")),
                              r._replace(desc=r.desc._replace(width=972)),
                              r._replace(desc=r.desc._replace(dimension="TEXTURE2D")),
                              r._replace(desc=r.desc._replace(flags="DENY_SHADER_RESOURCE")),
                              r._replace(success=False))
        u = self.creations[7]
        self.refuse_replacing(u, u._replace(desc=u.desc._replace(flags="NONE")))
        view = self.writes[17].view
        self.assertTrue(d.view_fits_width(view, 1176))
        self.assertFalse(d.view_fits_width(view, 972))  # independent of expected-Width gate
        for bad in (view._replace(first=2**64-1), view._replace(count=2**32),
                    view._replace(count=0), view._replace(first=True), view._replace(first=1)):
            self.assertFalse(d.view_fits_width(bad, 1176))

    def test_mapped_cpu_cells_and_actual_view_fields(self):
        w = self.writes[17]
        self.refuse_replacing(w, w._replace(cpu=w.cpu+1), w._replace(cpu=self.heap.cpu+10*32),
                              w._replace(heap=obj(770, 2)), w._replace(generation=True),
                              w._replace(resource=self.regs[16]), w._replace(view=w.view._replace(count=243)),
                              w._replace(view=w.view._replace(component_mapping="OTHER")))
        u = self.writes[7]
        self.refuse_replacing(u, u._replace(view=u.view._replace(flags="NONE")),
                              u._replace(view=u.view._replace(stride=4)),
                              u._replace(view=u.view._replace(counter_resource=obj(155))),
                              u._replace(view=u.view._replace(format="R32_UINT")))
        self.refuse_replacing(self.heap, self.heap._replace(cpu=2**64-1),
                              self.heap._replace(increment=0), self.heap._replace(capacity=5),
                              self.heap._replace(flags="NONE"), self.heap._replace(success=1))

    def test_descriptor_stride_uint_bounds_are_independent_of_handle_arithmetic(self):
        # Rebuild every observed handle from its original cell: a mismatched
        # address must not be the reason we reject an unrepresentable stride.
        def relocate(stride):
            old = self.heap
            new = old._replace(cpu=1 << 35, gpu=1 << 40, increment=stride)
            relocated = []
            for event in self.events:
                if type(event) is d.HeapCreated:
                    event = new
                elif type(event) is d.Write:
                    cell, rem = divmod(event.cpu - old.cpu, old.increment)
                    self.assertEqual(rem, 0)
                    event = event._replace(cpu=new.cpu + cell * stride)
                elif type(event) is d.BindTable:
                    cell, rem = divmod(event.gpu - old.gpu, old.increment)
                    self.assertEqual(rem, 0)
                    event = event._replace(gpu=new.gpu + cell * stride)
                relocated.append(event)
            return tuple(relocated)

        for stride in (1, 64, (1 << 32) - 1):
            with self.subTest(stride=stride):
                self.assertIs(self.verify(relocate(stride)), d.Result.OFFLINE_DESCRIPTOR_LINEAGE_MATCH)
        # Exact boundary, with ample headroom in both 64-bit handle ranges.
        for stride in (1 << 32, (1 << 32) + 1):
            with self.subTest(stride=stride):
                self.assertIs(self.verify(relocate(stride)), d.Result.INVALID_DESCRIPTOR)

    def test_registrations_backings_and_effective_gpu_table(self):
        r = self.creations[17]
        self.refuse_replacing(r, r._replace(result=r.result._replace(backing=self.regs[16].backing)),
                              r._replace(result=r.result._replace(object=self.regs[16].object)),
                              r._replace(result=r.result._replace(slot=g.Slot(16, 58))),
                              r._replace(result=r.result._replace(object=r.result.object._replace(device=200))))
        donor = d.BindTable(2, self.regs[17], obj(770), 8320)
        self.refuse_replacing(donor, donor._replace(gpu=8288), donor._replace(gpu=8321),
                              donor._replace(gpu=8512), donor._replace(selected=self.regs[16], gpu=8288),
                              donor._replace(heap=obj(770, 2)), donor._replace(parameter=3),
                              donor._replace(selected=donor.selected._replace(backing=obj(494, 5))))
        atlas = d.BindTable(2, self.regs[8], obj(770), 8256)
        self.refuse_replacing(atlas, donor, donor._replace(selected=self.regs[16], gpu=8288))
        self.refuse_replacing(d.BindHeap(obj(770)), d.BindHeap(obj(98)))

    def test_write_and_restore_never_valid_while_in_flight(self):
        w = self.writes[17]
        wrong = w._replace(generation=2, resource=self.regs[16])
        restore = w._replace(generation=3)
        for ix in (self.events.index(d.BindTable(2, self.regs[17], obj(770), 8320))+1,
                   self.events.index(self.prefix[8])+1, self.events.index(self.prefix[9])+1):
            with self.subTest(index=ix):
                self.assertIs(self.verify(self.events[:ix]+(wrong, restore)+self.events[ix:]),
                              d.Result.INVALID_DESCRIPTOR)
        for extra in (None, w, ("release", self.regs[7])):
            self.assertIs(self.verify(self.events+(extra,)), d.Result.INVALID_DESCRIPTOR)

    def test_join_to_specific_program_and_render_retirement(self):
        # Both submitted program traces may individually be valid; the
        # descriptor recording cannot be recycled from a different one.
        a = self.program.initialization[0].result
        b = a._replace(object=a.object._replace(token=98765))
        def rename(x):
            if type(x) is g.Selection and x == a:
                return b
            if type(x) is g.Object and x == a.object:
                return b.object
            if isinstance(x, tuple) and hasattr(type(x), "_fields"):
                return type(x)(*(rename(v) for v in x))
            if type(x) is tuple:
                return tuple(rename(v) for v in x)
            return x
        other = rename(self.program)
        self.assertIs(g.check_program_lineage(self.plan, self.prefix, other), g.Result.OFFLINE_PROGRAM_LINEAGE_MATCH)
        self.assertIs(d.check_descriptor_lineage(self.plan, self.prefix, other, self.events),
                      d.Result.INVALID_DESCRIPTOR)
        self.refuse_replacing(self.prefix[9], self.prefix[11], self.prefix[5])
        self.refuse_replacing(self.prefix[8], self.prefix[10])
        i = self.events.index(g.SetRoot(a))
        self.assertIs(self.verify(self.events[:i]+self.events[i+1:]), d.Result.INVALID_DESCRIPTOR)
        self.assertIs(d.check_descriptor_lineage(self.plan, self.prefix, self.program._replace(renders=()), self.events),
                      d.Result.INVALID_PROGRAM)
