from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from itertools import combinations
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_graph_layout import LayoutGeometry, Rectangle, resolve_layout  # noqa: E402


def origin(layout, node):
    rect = layout.rectangles[node]
    return rect.left, rect.top


def respects_separation(a, b, geometry):
    """Independent separating-axis test with the requested gap."""
    return (a.right + geometry.column_gap <= b.left
            or b.right + geometry.column_gap <= a.left
            or a.bottom + geometry.row_gap <= b.top
            or b.bottom + geometry.row_gap <= a.top)


class GraphLayoutTests(unittest.TestCase):
    def test_default_geometry_matches_stock_grid(self):
        layout = resolve_layout(("e", "c", "a", "d", "b"), {})
        self.assertEqual(layout.draw_order, ("a", "b", "c", "d", "e"))
        self.assertEqual(tuple(layout.rectangles.values()), (
            Rectangle(40, 40, 210, 92), Rectangle(260, 40, 430, 92),
            Rectangle(480, 40, 650, 92), Rectangle(700, 40, 870, 92),
            Rectangle(40, 160, 210, 212),
        ))
        self.assertEqual(layout.scroll_region, Rectangle(0, 0, 910, 252))

    def test_manual_position_is_exact_and_reserves_cell_even_when_drawn_last(self):
        manual = {"z_saved": (40.25, 40.125)}
        layout = resolve_layout(("a_auto", "z_saved"), manual)
        self.assertEqual(origin(layout, "z_saved"), manual["z_saved"])
        self.assertEqual(origin(layout, "a_auto"), (480, 40))
        self.assertEqual(manual, {"z_saved": (40.25, 40.125)})

    def test_single_manual_obstacle_can_block_four_cells_and_not_the_fifth(self):
        geometry = LayoutGeometry(width=20, height=10, column_gap=4, row_gap=6,
                                  columns=3, origin=(0, 0), scroll_padding=2)
        layout = resolve_layout(("a", "b", "c", "z"), {"z": (12, 8)}, geometry=geometry)
        self.assertEqual(origin(layout, "a"), (48, 0))
        self.assertEqual(origin(layout, "b"), (48, 16))
        self.assertEqual(origin(layout, "c"), (0, 32))
        self.assertEqual(origin(layout, "z"), (12, 8))

    def test_intentional_manual_overlap_preserves_both_and_hits_topmost(self):
        saved = {"m_behind": (-32, -40), "z_front": (0, -25)}
        layout = resolve_layout(("z_front", "m_behind", "a_auto"), saved)
        self.assertEqual(origin(layout, "m_behind"), saved["m_behind"])
        self.assertEqual(origin(layout, "z_front"), saved["z_front"])
        self.assertEqual(layout.hit_test(1, -24), "z_front")
        self.assertEqual(layout.hit_test(-31, -39), "m_behind")
        self.assertTrue(all(respects_separation(layout.rectangles["a_auto"], layout.rectangles[node],
                                                LayoutGeometry()) for node in saved))

    def test_stage_ids_use_the_same_sorted_placement_as_all_other_ids(self):
        source = ("stage_output", "middle", "stage_02", "alpha", "stage_01", "z")
        manual = {"stage_02": (40, 40), "z": (700, 40)}
        first = resolve_layout(source, manual)
        other = resolve_layout(reversed(source), dict(reversed(tuple(manual.items()))))
        self.assertEqual(first, other)
        self.assertEqual(first.draw_order, tuple(sorted(source)))
        self.assertEqual(origin(first, "alpha"), (260, 40))
        self.assertEqual(origin(first, "stage_01"), (40, 160))
        self.assertEqual(origin(first, "stage_output"), (260, 160))
        self.assertEqual(origin(first, "stage_02"), (40, 40))

    def test_many_auto_nodes_are_spaced_from_all_other_rectangles(self):
        geometry = LayoutGeometry(width=15, height=6, column_gap=3, row_gap=5,
                                  columns=3, origin=(-15, -20), scroll_padding=4)
        manual = {"save-a": (-14.25, -19.75), "save-b": (25, 14), "save-c": (24, 15)}
        layout = resolve_layout((*manual, *(f"stage_{i:03d}" for i in range(70))),
                                manual, geometry=geometry)
        for left, right in combinations(layout.draw_order, 2):
            if left in manual and right in manual:
                continue
            self.assertTrue(respects_separation(layout.rectangles[left], layout.rectangles[right],
                                                geometry), (left, right))

    def test_random_small_layouts_match_independent_brute_force_first_fit(self):
        rng = random.Random(58)
        for index in range(64):
            geometry = LayoutGeometry(width=rng.randint(1, 16), height=rng.randint(1, 16),
                                      column_gap=rng.randint(0, 4), row_gap=rng.randint(0, 4),
                                      columns=rng.randint(1, 7), origin=(-8, -9), scroll_padding=3)
            manual = {f"m{n}": (Fraction(rng.randint(-48, 50), 2), Fraction(rng.randint(-40, 100), 2))
                      for n in range(rng.randint(0, 10))}
            auto = tuple(f"a{i:02}" for i in range(rng.randint(1, 20)))
            layout = resolve_layout((*manual, *reversed(auto)), manual, geometry=geometry)
            occupied = [Rectangle(x, y, x + geometry.width, y + geometry.height)
                        for x, y in manual.values()]
            # Independent reference: explicitly compare rectangles in candidate
            # cells, with no usage of the resolver's blocked-cell arithmetic.
            cell = 0
            for node in auto:
                while True:
                    row, col = divmod(cell, geometry.columns)
                    cell += 1
                    x = geometry.origin[0] + col * (geometry.width + geometry.column_gap)
                    y = geometry.origin[1] + row * (geometry.height + geometry.row_gap)
                    candidate = Rectangle(x, y, x + geometry.width, y + geometry.height)
                    if all(respects_separation(candidate, rect, geometry) for rect in occupied):
                        occupied.append(candidate)
                        self.assertEqual(layout.rectangles[node], candidate, (index, node))
                        break

    def test_exact_requested_gap_is_allowed_and_one_fraction_less_is_not(self):
        geometry = LayoutGeometry(width=4, height=4, column_gap=2, row_gap=2,
                                  columns=2, origin=(0, 0))
        accepts = resolve_layout(("save", "auto"), {"save": (-6, 0)}, geometry=geometry)
        rejects = resolve_layout(("save", "auto"), {"save": (Fraction(-23, 4), 0)}, geometry=geometry)
        self.assertEqual(origin(accepts, "auto"), (0, 0))
        self.assertEqual(origin(rejects, "auto"), (6, 0))

    def test_all_edges_follow_half_open_hit_geometry(self):
        layout = resolve_layout(("node",), {"node": (-10.5, 6.25)})
        self.assertEqual(layout.hit_test(-10.5, 6.25), "node")
        self.assertEqual(layout.hit_test(159.49, 58.24), "node")
        self.assertIsNone(layout.hit_test(159.5, 7))
        self.assertIsNone(layout.hit_test(-9, 58.25))
        self.assertIsNone(layout.hit_test(-10.51, 7))
        self.assertIsNone(layout.hit_test(-9, 6.24))

    def test_adjacent_zero_gap_nodes_hit_only_the_next_rectangle_at_the_edge(self):
        geometry = LayoutGeometry(width=3, height=2, column_gap=0, row_gap=0,
                                  columns=2, origin=(0, 0))
        layout = resolve_layout(("a", "b", "c"), {}, geometry=geometry)
        self.assertEqual(layout.hit_test(3, 0), "b")
        self.assertFalse(layout.rectangles["a"].contains(3, 0))
        self.assertEqual(layout.hit_test(0, 2), "c")
        self.assertIsNone(layout.hit_test(3, 2))

    def test_padded_union_includes_manual_negative_and_far_positive_extents(self):
        layout = resolve_layout(("left", "right", "a_auto"), {
            "left": (-100_000, -900_000), "right": (1_000_000_000, 500_000),
        })
        self.assertEqual(
            layout.scroll_region, Rectangle(-100_040, -900_040, 1_000_000_210, 500_092),
        )
        self.assertEqual(layout.hit_test(1_000_000_010, 500_005), "right")
        self.assertEqual(origin(layout, "a_auto"), (40, 40))

    def test_finite_float_extremes_keep_unrounded_origin_edges_and_huge_sparse_grid(self):
        huge = sys.float_info.max
        tiny = float.fromhex("0x0.0000000000001p-1022")
        layout = resolve_layout(("far", "high", "stage_03"), {"far": (huge, tiny), "high": (40, huge)})
        rect = layout.rectangles["far"]
        self.assertEqual((rect.left, rect.top), (huge, tiny))
        self.assertEqual(rect.right - rect.left, 170)
        self.assertEqual(rect.bottom - rect.top, 52)
        self.assertEqual(layout.scroll_region.right - rect.right, 40)
        self.assertEqual(layout.hit_test(huge, tiny), "far")
        self.assertEqual(origin(layout, "stage_03"), (40, 40))

    def test_hit_resolves_auto_node_far_below_initial_view(self):
        nodes = tuple(f"stage_{index:03d}" for index in range(60))
        layout = resolve_layout(nodes, {})
        end = layout.rectangles[nodes[-1]]
        self.assertGreater(end.top, 1080)
        self.assertEqual(layout.hit_test(end.left + 1, end.top + 1), nodes[-1])
        self.assertGreater(layout.scroll_region.bottom, end.bottom)

    def test_empty_graph_and_stale_saved_keys_do_not_distort_view(self):
        geometry = LayoutGeometry(origin=(-1, -2), width=7, height=9, scroll_padding=0)
        layout = resolve_layout((), {"ghost": (20_000, -20_000)}, geometry=geometry)
        self.assertEqual(layout.draw_order, ())
        self.assertEqual(dict(layout.rectangles), {})
        self.assertEqual(layout.scroll_region, Rectangle(-1, -2, 6, 7))
        self.assertIsNone(layout.hit_test(0, 0))
        visible = resolve_layout(("active",), {"ghost": (-1, -2)}, geometry=geometry)
        self.assertEqual(origin(visible, "active"), (-1, -2))

    def test_snapshot_is_immutable_and_does_not_follow_saved_mapping_updates(self):
        saved = {"node": [-200, 520]}
        layout = resolve_layout(["node"], saved)
        saved["node"][0] = 77
        self.assertEqual(origin(layout, "node"), (-200, 520))
        with self.assertRaises(TypeError):
            layout.rectangles["x"] = layout.rectangles["node"]
        with self.assertRaises(FrozenInstanceError):
            layout.rectangles["node"].left = 0

    def test_invalid_nonfinite_positions_or_dimensions_are_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf"), True, "2", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    resolve_layout(("node",), {"node": (1, value)})
                with self.assertRaises(ValueError):
                    resolve_layout(("node",), {}, geometry=LayoutGeometry(width=value))
        for point in (1, (), (0,), (0, 1, 2)):
            with self.subTest(point=point), self.assertRaises(ValueError):
                resolve_layout(("node",), {"node": point})

    def test_invalid_grid_parameters_and_ids_are_rejected(self):
        geometry = LayoutGeometry()
        for change in ({"height": 0}, {"column_gap": -1}, {"row_gap": -1},
                       {"scroll_padding": -1}, {"columns": 0}, {"columns": True}, {"columns": 2.0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                resolve_layout(("node",), {}, geometry=replace(geometry, **change))
        for nodes in (("x", "x"), ("",), (None,), (["x"],)):
            with self.subTest(nodes=nodes), self.assertRaises(ValueError):
                resolve_layout(nodes, {})


if __name__ == "__main__":
    unittest.main()
