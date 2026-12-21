from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_gui import StudioWindow  # noqa: E402


class _Status:
    text = ""

    def configure(self, *, text):
        self.text = text


class _Canvas:
    """Controller test double: obey Tk's public canvas/world scroll protocol."""

    def __init__(self):
        self.width = 120
        self.height = 110
        self.x_offset = self.y_offset = 0
        self.region = ""
        self.items = []

    def configure(self, *, scrollregion):
        self.region = scrollregion

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def canvasx(self, x):
        return self.x_offset + x

    def canvasy(self, y):
        return self.y_offset + y

    def xview_moveto(self, fraction):
        width = self.region[2]
        self.x_offset = min(max(0, round(fraction * width)), max(0, width - self.width))

    def yview_moveto(self, fraction):
        height = self.region[3]
        self.y_offset = min(max(0, round(fraction * height)), max(0, height - self.height))

    def delete(self, tag):
        if tag == "all":
            self.items.clear()
        else:
            self.items = [item for item in self.items if tag not in item[2].get("tags", ())]

    def _record(self, kind, coords, options):
        self.items.append((kind, coords, options))

    def create_rectangle(self, *coords, **options):
        self._record("rectangle", coords, options)

    def create_text(self, *coords, **options):
        self._record("text", coords, options)

    def create_line(self, *coords, **options):
        self._record("line", coords, options)


class _Session:
    def __init__(self, names, positions):
        self.document = object()
        self.node_ids = tuple(names)
        self.selection = ()
        self.saved = dict(positions)

    def layout(self):
        return self.saved.copy()

    def node(self, _node_id):
        return SimpleNamespace(operator_id="operator")

    def connections(self):
        return ()


class _Application:
    def __init__(self, session):
        self.session = session
        self.edits = []
        self.undo = []

    def select(self, node_id):
        self.session.selection = (node_id,)

    def set_layout(self, node_id, x, y):
        self.edits.append((node_id, x, y))
        self.undo.append((self.session, self.session.saved.copy()))
        self.session.saved[node_id] = (x, y)

    def undo_latest(self):
        session, saved = self.undo.pop()
        session.saved = saved
        session.document = object()


def _window(session):
    window = StudioWindow.__new__(StudioWindow)
    window.application = _Application(session)
    window.canvas = _Canvas()
    window.tk = SimpleNamespace(LAST="last")
    window._graph_status = _Status()
    window._graph_view = window._graph_drag = None
    window.refresh = window.refresh_graph
    window.refresh_graph()
    return window


def _event(x, y):
    return SimpleNamespace(x=x, y=y)


class CanvasLayoutTests(unittest.TestCase):
    def test_refresh_shares_unclobbered_saved_and_auto_rectangles_with_hit_model(self):
        session = _Session(("a_auto", "m_saved", "z_saved"), {"m_saved": (40, 40), "z_saved": (45, 50)})
        window = _window(session)
        window.refresh_graph()
        rectangles = [item for item in window.canvas.items if item[0] == "rectangle"]
        self.assertEqual([(coords, opts["tags"]) for _, coords, opts in rectangles], [
            ((480, 40, 650, 92), ("node:a_auto",)), ((40, 40, 210, 92), ("node:m_saved",)),
            ((45, 50, 215, 102), ("node:z_saved",)),
        ])
        self.assertEqual(window.canvas.region, (0, 0, 690, 142))
        self.assertEqual(window._node_at(50, 55), "z_saved")
        self.assertEqual(window._node_at(42, 42), "m_saved")
        self.assertIsNone(window._node_at(216, 55))
        self.assertEqual(window.application.edits, [])
        self.assertEqual(session.saved, {"m_saved": (40, 40), "z_saved": (45, 50)})

    def test_fractional_drawn_pixels_own_the_same_scrolled_half_open_hit_area(self):
        session = _Session(("anchor", "behind", "front", "tie"), {
            "anchor": (0, 0), "behind": (300.20, 200.20),
            "front": (300.49, 200.49), "tie": (500.5, 200.5),
        })
        window = _window(session)
        window.canvas.width = 230
        window.canvas.height = 100
        window.canvas.xview_moveto(300 / window.canvas.region[2])
        window.canvas.yview_moveto(210 / window.canvas.region[3])
        drawn = {
            opts["tags"][0]: coords
            for kind, coords, opts in window.canvas.items if kind == "rectangle"
        }
        self.assertEqual(drawn["node:front"], (340, 240, 510, 292))
        self.assertEqual(drawn["node:behind"], drawn["node:front"])
        self.assertEqual(drawn["node:tie"], (541, 241, 711, 293))
        self.assertTrue(all(type(value) is int for box in drawn.values() for value in box))
        self.assertEqual(window._node_at(40, 30), "front")
        self.assertEqual(window._node_at(209, 81), "front")
        self.assertIsNone(window._node_at(39, 30))
        self.assertIsNone(window._node_at(40, 29))
        self.assertIsNone(window._node_at(210, 81))
        self.assertIsNone(window._node_at(209, 82))

    def test_fractional_left_edge_can_start_drag_without_snapping_the_saved_origin(self):
        session = _Session(("anchor", "fractional"), {"anchor": (0, 0), "fractional": (300.25, 200.25)})
        window = _window(session)
        window.canvas.xview_moveto(300 / window.canvas.region[2])
        window.canvas.yview_moveto(210 / window.canvas.region[3])
        # Ensure the offset actually reached those pixels inside the scrollable range.
        self.assertEqual((window.canvas.x_offset, window.canvas.y_offset), (300, 210))
        window._canvas_press(_event(40, 30))
        self.assertEqual(session.selection, ("fractional",))
        window._canvas_drag(_event(45, 37))
        self.assertEqual(window.canvas.items[-1][1], (345, 247, 515, 299))
        window._canvas_release(_event(45, 37))
        self.assertEqual(window.application.edits, [("fractional", 305.25, 207.25)])

    def test_center_and_hit_offscreen_auto_stage_on_narrow_viewport(self):
        nodes = tuple(f"stage_{i:03d}" for i in range(60))
        session = _Session(nodes, {})
        window = _window(session)
        session.selection = (nodes[-1],)
        self.assertEqual(window._node_at(60, 55), nodes[0])
        window.center_graph_selection()
        self.assertGreater(window.canvas.y_offset, 1080)
        self.assertGreater(window.canvas.x_offset, 600)
        self.assertEqual(window._node_at(60, 55), nodes[-1])
        self.assertFalse(window.application.edits)

    def test_drag_uses_canvas_coordinates_and_commits_one_layout_edit_then_undo(self):
        session = _Session(("a_source", "stage_02"), {"stage_02": (760, 1140)})
        window = _window(session)
        session.selection = ("stage_02",)
        window.center_graph_selection()
        rect = window._graph_view.geometry.rectangles["stage_02"]
        bounds = window._graph_view.geometry.scroll_region
        x = int(rect.left - bounds.left) - window.canvas.x_offset + 10
        y = int(rect.top - bounds.top) - window.canvas.y_offset + 9
        window._canvas_press(_event(x, y))
        window._canvas_drag(_event(x + 6, y + 3))
        self.assertEqual(window.canvas.items[-1][2]["tags"], ("graph-drag",))
        self.assertEqual(window.application.edits, [])
        window.canvas.xview_moveto((window.canvas.x_offset - 4) / window.canvas.region[2])
        window.canvas.yview_moveto((window.canvas.y_offset - 5) / window.canvas.region[3])
        window._canvas_drag(_event(x + 12, y + 13))
        window._canvas_release(_event(x + 12, y + 13))
        self.assertEqual(window.application.edits, [("stage_02", 768, 1148)])
        self.assertEqual(len(window.application.undo), 1)
        window.application.undo_latest()
        window.refresh_graph()
        self.assertEqual(session.saved, {"stage_02": (760, 1140)})

    def test_click_and_repeated_refresh_do_not_materialize_an_auto_position(self):
        session = _Session(("stage_01",), {})
        window = _window(session)
        window._canvas_press(_event(43, 45))
        window.refresh_graph()
        window._canvas_release(_event(43, 45))
        self.assertEqual(session.selection, ("stage_01",))
        self.assertEqual(session.saved, {})
        self.assertEqual(window.application.edits, [])

    def test_replacing_active_graph_mid_drag_never_edits_either_owner(self):
        first = _Session(("same",), {"same": (40, 40)})
        second = _Session(("same",), {"same": (40, 40)})
        window = _window(first)
        window._canvas_press(_event(45, 45))
        window.application.session = second
        self.assertIsNone(window._node_at(45, 45))
        window._canvas_release(_event(65, 65))
        self.assertFalse(window.application.edits)
        self.assertEqual(first.saved, second.saved)

    def test_replacing_document_in_same_session_revokes_a_stale_drag(self):
        session = _Session(("same",), {"same": (40, 40)})
        window = _window(session)
        window._canvas_press(_event(45, 45))
        session.document = object()
        window.refresh_graph()
        window._canvas_release(_event(65, 65))
        self.assertFalse(window.application.edits)

    def test_same_document_layout_edit_revokes_a_stale_drag_even_before_redraw(self):
        session = _Session(("a", "b"), {"a": (40, 40)})
        window = _window(session)
        window._canvas_press(_event(45, 45))
        session.saved["b"] = (50, 50)
        window._canvas_release(_event(55, 55))
        self.assertNotEqual(window._graph_status.text, "")
        self.assertEqual(window.application.edits, [])
        self.assertEqual(session.saved, {"a": (40, 40), "b": (50, 50)})

    def test_nonrepresentable_span_clears_hittable_view_without_modifying_graph(self):
        session = _Session(("a", "b"), {"a": (0, 0), "b": (2**31, 0)})
        window = _window(session)
        self.assertIn("too wide or tall", window._graph_status.text)
        self.assertEqual(window.canvas.region, "")
        self.assertEqual(window.canvas.items, [])
        self.assertIsNone(window._node_at(45, 45))
        self.assertEqual(session.saved, {"a": (0, 0), "b": (2**31, 0)})

    def test_small_view_at_extreme_finite_world_origin_is_translated_not_clamped(self):
        origin = -sys.float_info.max
        session = _Session(("a",), {"a": (origin, origin)})
        window = _window(session)
        self.assertEqual(window.canvas.items[0][1], (40, 40, 210, 92))
        self.assertEqual(window._node_at(45, 45), "a")
        window._canvas_press(_event(45, 45))
        window._canvas_release(_event(51, 53))
        self.assertIn("Cannot place", window._graph_status.text)
        self.assertEqual(window.application.edits, [])
        self.assertEqual(session.saved, {"a": (origin, origin)})

    def test_switching_compact_extreme_bounds_preserves_model_without_scroll_overflow(self):
        session = _Session(("a",), {"a": (-sys.float_info.max, -sys.float_info.max)})
        window = _window(session)
        session.saved["a"] = (sys.float_info.max, sys.float_info.max)
        window.refresh_graph()
        self.assertEqual(window.canvas.region, (0, 0, 250, 132))
        self.assertEqual(window.canvas.items[0][1], (40, 40, 210, 92))
        self.assertFalse(window.application.edits)

    def test_drop_leaving_unrepresentable_view_does_not_create_undo_entry(self):
        session = _Session(("a", "b"), {"b": (2**31 - 700, 40)})
        window = _window(session)
        window._canvas_press(_event(45, 45))
        window._canvas_release(_event(-2000, 45))
        self.assertIn("Cannot place", window._graph_status.text)
        self.assertEqual(window.application.edits, [])
        self.assertEqual(window.application.undo, [])
        self.assertNotIn("a", session.saved)


if __name__ == "__main__":
    unittest.main()
