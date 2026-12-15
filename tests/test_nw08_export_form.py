from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_export_form import ExportSettingsForm, SettingsSnapshot  # noqa: E402
from nw08_export_request import (  # noqa: E402
    DeveloperPreflight,
    ExportAction,
    ExportRequestError,
    ExportRoute,
    GraphKind,
    RequestProblem,
    ScoreRoute,
    plan_export,
)


def settings(kind, status=None):
    return ExportSettingsForm(SettingsSnapshot(kind), status)


class ExportSettingsFormTests(unittest.TestCase):
    def test_scoped_field_inventory_distinguishes_scene_package_and_exe(self):
        form = settings(GraphKind.SCENE)
        self.assertEqual(list(form.values(ExportAction.PACKAGE)), [
            "optimization", "byte_ceiling", "memory_budget",
        ])
        self.assertEqual(list(form.values(ExportAction.EXE)), [
            "optimization", "player_template", "audio_song_path", "memory_budget",
        ])
        self.assertNotIn("render_profile", form.values(ExportAction.EXE))
        browse_names = {field.name for field in form.fields(ExportAction.EXE) if field.browse}
        self.assertEqual(browse_names, {"player_template", "audio_song_path"})

    def test_composition_does_not_expose_scene_overrides(self):
        form = settings(GraphKind.COMPOSITION, DeveloperPreflight.READY)
        for action in ExportAction:
            with self.subTest(action=action):
                self.assertEqual(form.values(action), {
                    "optimization": "O2", "render_profile": "1080p", "byte_ceiling": "",
                })
                self.assertIn("composition’s linked score", form.media_note(action))
                self.assertFalse(any(field.browse for field in form.fields(action)))

    def test_package_apply_remains_independent_of_every_exe_preflight_state(self):
        for kind in GraphKind:
            for status in (None, *DeveloperPreflight):
                form = settings(kind, status)
                with self.subTest(kind=kind, status=status):
                    action = ExportAction.PACKAGE
                    self.assertTrue(form.availability(action).apply_allowed)
                    accepted = form.apply(action, form.values(action))
                    self.assertIsNotNone(accepted.package)
                    self.assertIsNone(accepted.executable)
                    self.assertIsNone(form.before.package)

    def test_exe_unavailability_matches_real_typed_policy_without_probe(self):
        for kind in GraphKind:
            for status in (None, *(s for s in DeveloperPreflight if s is not DeveloperPreflight.READY)):
                form = settings(kind, status)
                with self.subTest(kind=kind, status=status):
                    with self.assertRaises(ExportRequestError) as direct:
                        plan_export(ExportAction.EXE, kind, developer_preflight=status)
                    availability = form.availability(ExportAction.EXE)
                    self.assertFalse(availability.apply_allowed)
                    self.assertEqual(availability.message, str(direct.exception))
                    with self.assertRaises(ExportRequestError) as applied:
                        form.apply(ExportAction.EXE, form.values(ExportAction.EXE))
                    self.assertIs(applied.exception.problem, direct.exception.problem)
                    self.assertIsNone(form.before.executable)

    def test_positive_scene_exe_advisory_state_does_not_fake_a_template(self):
        form = settings(GraphKind.SCENE, DeveloperPreflight.READY)
        self.assertTrue(form.availability(ExportAction.EXE).apply_allowed)
        self.assertIn("template", form.availability(ExportAction.EXE).message)
        with self.assertRaises(ExportRequestError) as raised:
            form.apply(ExportAction.EXE, form.values(ExportAction.EXE))
        self.assertIs(raised.exception.problem, RequestProblem.TEMPLATE_REQUIRED)

    def test_scene_exe_picks_an_exact_unopened_song_or_leaves_it_empty(self):
        form = settings(GraphKind.SCENE, DeveloperPreflight.READY)
        fields = form.values(ExportAction.EXE)
        template = r"N:\unadmitted\Test Fixture\player.exe"
        score = r"N:\unadmitted\music\test.song.json"
        fields.update(player_template=template, audio_song_path=score, optimization="O3")
        accepted = form.apply(ExportAction.EXE, fields)
        self.assertIs(accepted.executable.route, ExportRoute.SCENE_EXE)
        self.assertEqual(accepted.executable.player_template, template)
        self.assertEqual(accepted.executable.audio_song_path, score)
        self.assertIs(accepted.executable.score_route, ScoreRoute.SCENE_EXTERNAL)
        fields["audio_song_path"] = ""
        quiet = form.apply(ExportAction.EXE, fields)
        self.assertEqual(accepted.executable.audio_song_path, score)
        self.assertIs(quiet.executable.score_route, ScoreRoute.SCENE_NO_SCORE)

    def test_reopening_form_uses_only_its_own_two_settings_snapshots(self):
        form = settings(GraphKind.COMPOSITION, DeveloperPreflight.READY)
        pkg_fields = form.values(ExportAction.PACKAGE)
        pkg_fields.update(optimization="O0", render_profile="2160p", byte_ceiling=" 100 ")
        first = form.apply(ExportAction.PACKAGE, pkg_fields)
        other_form = ExportSettingsForm(first, DeveloperPreflight.READY)
        exe_fields = other_form.values(ExportAction.EXE)
        self.assertEqual(exe_fields, {"optimization": "O2", "render_profile": "1080p", "byte_ceiling": ""})
        exe_fields.update(optimization="O3", render_profile="1440p")
        both = other_form.apply(ExportAction.EXE, exe_fields)
        self.assertIs(both.package, first.package)
        self.assertEqual(both.package.byte_ceiling, 100)
        self.assertIs(both.selected_action, ExportAction.EXE)
        self.assertEqual(both.executable.render_profile, "1440p")
        self.assertIs(both.executable.score_route, ScoreRoute.COMPOSITION_OWNED)
        reloaded = ExportSettingsForm(both, DeveloperPreflight.READY)
        self.assertEqual(reloaded.values(ExportAction.PACKAGE), {**pkg_fields, "byte_ceiling": "100"})
        self.assertEqual(reloaded.values(ExportAction.EXE), exe_fields)

    def test_dropping_an_invalid_or_unapplied_draft_preserves_original_snapshot(self):
        first_form = settings(GraphKind.SCENE)
        base = first_form.apply(ExportAction.PACKAGE, first_form.values(ExportAction.PACKAGE))
        form = ExportSettingsForm(base)
        changed = form.values(ExportAction.PACKAGE)
        changed["optimization"] = "O7"
        with self.assertRaises(ExportRequestError):
            form.apply(ExportAction.PACKAGE, changed)
        self.assertIs(form.before, base)
        self.assertEqual(base.package.optimization, "O2")
        changed["optimization"] = "O0"
        self.assertEqual(form.before.package.optimization, "O2")
        with self.assertRaises(FrozenInstanceError):
            base.package = None

    def test_same_context_preserves_other_route_scene_external_score(self):
        original_form = settings(GraphKind.SCENE, DeveloperPreflight.READY)
        exe_fields = original_form.values(ExportAction.EXE)
        exe_fields.update(player_template="player.exe", audio_song_path="private-control.song.json")
        with_song = original_form.apply(ExportAction.EXE, exe_fields)
        form = ExportSettingsForm(with_song, DeveloperPreflight.MISSING)
        pkg = form.apply(ExportAction.PACKAGE, form.values(ExportAction.PACKAGE))
        self.assertIs(pkg.executable, with_song.executable)
        self.assertIs(pkg.executable.score_route, ScoreRoute.SCENE_EXTERNAL)
        self.assertIs(pkg.package.score_route, ScoreRoute.SCENE_NO_SCORE)

    def test_non_numeric_and_out_of_range_byte_text_fails_without_partial_apply(self):
        form = settings(GraphKind.SCENE)
        for value in ("0", " -1", "1.5", "+17", "１２", "9223372036854775808", "9" * 5000):
            with self.subTest(value=value[:25]), self.assertRaises(ValueError):
                action = ExportAction.PACKAGE
                form.apply(action, {**form.values(action), "memory_budget": value})
        self.assertIsNone(form.before.package)
        action = ExportAction.PACKAGE
        accepted = form.apply(action, {
            **form.values(action), "memory_budget": "  000009223372036854775807 ", "byte_ceiling": " ",
        })
        self.assertEqual(accepted.package.memory_budget, (1 << 63) - 1)
        self.assertIsNone(accepted.package.byte_ceiling)

    def test_hidden_and_missing_fields_are_rejected_instead_of_forwarded(self):
        for kind in GraphKind:
            for action in ExportAction:
                form = settings(kind, DeveloperPreflight.READY)
                values = form.values(action)
                hidden = [name for name in (
                    "player_template", "audio_song_path", "memory_budget", "render_profile", "byte_ceiling",
                    "allow_unpinned_dxc", "cache_dir", "destination",
                ) if name not in values]
                for extra in hidden:
                    with self.subTest(kind=kind, action=action, extra=extra), self.assertRaises(ValueError):
                        form.apply(action, {**values, extra: ""})
                del values["optimization"]
                with self.assertRaises(ValueError):
                    form.apply(action, values)

    def test_saved_intent_from_another_graph_kind_is_rejected(self):
        form = settings(GraphKind.SCENE)
        inherited = plan_export(ExportAction.PACKAGE, GraphKind.COMPOSITION)
        wrong = ExportSettingsForm(replace(form.before, package=inherited))
        with self.assertRaisesRegex(ValueError, "different action or graph kind"):
            wrong.values(ExportAction.PACKAGE)


if __name__ == "__main__":
    unittest.main()
