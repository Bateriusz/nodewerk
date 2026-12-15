from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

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


class ExportRequestTests(unittest.TestCase):
    def assert_rejection(self, problem, action, graph, settings=None, *, field=None, status=None):
        with self.assertRaises(ExportRequestError) as raised:
            plan_export(action, graph, settings, developer_preflight=status)
        self.assertIs(raised.exception.problem, problem)
        self.assertEqual(raised.exception.field, field)
        return raised.exception

    def test_scene_package_defaults_without_template_or_developer_tools(self):
        plan = plan_export(ExportAction.PACKAGE, GraphKind.SCENE)
        self.assertIs(plan.route, ExportRoute.SCENE_PACKAGE)
        self.assertEqual(plan.suffix, ".nwp")
        self.assertEqual(plan.optimization, "O2")
        self.assertIsNone(plan.render_profile)
        self.assertIsNone(plan.player_template)
        self.assertIsNone(plan.audio_song_path)
        self.assertIsNone(plan.memory_budget)
        self.assertIsNone(plan.byte_ceiling)
        self.assertIs(plan.score_route, ScoreRoute.SCENE_NO_SCORE)

    def test_composition_package_defaults_preserve_linked_score(self):
        plan = plan_export(ExportAction.PACKAGE, GraphKind.COMPOSITION)
        self.assertIs(plan.route, ExportRoute.COMPOSITION_PACKAGE)
        self.assertEqual(plan.suffix, ".nwp")
        self.assertEqual(plan.optimization, "O2")
        self.assertEqual(plan.render_profile, "1080p")
        self.assertIs(plan.score_route, ScoreRoute.COMPOSITION_OWNED)
        self.assertIsNone(plan.audio_song_path)
        self.assertIsNone(plan.player_template)

    def test_scene_exe_keeps_exact_unopened_template_and_song_references(self):
        template = r"Q:\not-admitted\Build 1\player.exe"
        song = r"Q:\not-admitted\music\score.song.json"
        plan = plan_export(
            ExportAction.EXE, GraphKind.SCENE,
            {"player_template": template, "audio_song_path": song, "optimization": "O3"},
            developer_preflight=DeveloperPreflight.READY,
        )
        self.assertIs(plan.route, ExportRoute.SCENE_EXE)
        self.assertEqual(plan.suffix, ".exe")
        self.assertEqual(plan.optimization, "O3")
        self.assertIs(plan.score_route, ScoreRoute.SCENE_EXTERNAL)
        self.assertEqual(plan.player_template, template)
        self.assertEqual(plan.audio_song_path, song)
        self.assertIsNone(plan.render_profile)

    def test_scene_exe_without_external_song_adds_no_score(self):
        plan = plan_export(
            ExportAction.EXE, GraphKind.SCENE, {"player_template": "player.exe"},
            developer_preflight=DeveloperPreflight.READY,
        )
        self.assertIs(plan.score_route, ScoreRoute.SCENE_NO_SCORE)
        self.assertIsNone(plan.audio_song_path)

    def test_composition_exe_uses_its_own_player_and_same_profiles_as_package(self):
        for profile in ("1080p", "1440p", "2160p"):
            with self.subTest(profile=profile):
                values = {"render_profile": profile, "optimization": "O1"}
                exe = plan_export(ExportAction.EXE, GraphKind.COMPOSITION, values,
                                  developer_preflight=DeveloperPreflight.READY)
                nwp = plan_export(ExportAction.PACKAGE, GraphKind.COMPOSITION, values)
                self.assertIs(exe.route, ExportRoute.COMPOSITION_EXE)
                self.assertEqual(exe.suffix, ".exe")
                self.assertEqual(exe.render_profile, profile)
                self.assertEqual(exe.render_profile, nwp.render_profile)
                self.assertEqual(exe.optimization, "O1")
                self.assertIs(exe.score_route, ScoreRoute.COMPOSITION_OWNED)
                self.assertIsNone(exe.player_template)

    def test_both_package_routes_ignore_all_developer_preflight_states(self):
        for kind in GraphKind:
            expected = plan_export(ExportAction.PACKAGE, kind)
            for status in (None, *DeveloperPreflight):
                with self.subTest(status=status, kind=kind):
                    self.assertEqual(
                        plan_export(ExportAction.PACKAGE, kind, developer_preflight=status), expected,
                    )

    def test_both_exe_routes_fail_closed_without_preflight(self):
        for graph in GraphKind:
            for status in (None, DeveloperPreflight.NOT_CHECKED, True, "ready"):
                with self.subTest(status=status, graph=graph):
                    problem = self.assert_rejection(
                        RequestProblem.EXE_PREFLIGHT_REQUIRED, ExportAction.EXE, graph, status=status,
                    )
                    self.assertIn("pinned x64", str(problem))
                    self.assertIsNone(problem.preflight)

    def test_both_exe_routes_return_distinct_actionable_developer_results(self):
        remedies = {
            DeveloperPreflight.PORTABLE_STUDIO: "checkout-backed Studio",
            DeveloperPreflight.MISSING: "tools and SDK present",
            DeveloperPreflight.NOT_ACTIVATED: "activated pinned x64 developer environment",
            DeveloperPreflight.WRONG_VERSION: "repository-pinned versions",
            DeveloperPreflight.WRONG_ARCHITECTURE: "pinned x64 developer tools",
            DeveloperPreflight.UNVERIFIED_IDENTITY: "matching tool name is insufficient",
        }
        for kind in GraphKind:
            for status, remedy in remedies.items():
                with self.subTest(status=status, kind=kind):
                    problem = self.assert_rejection(
                        RequestProblem.EXE_TOOLCHAIN_UNAVAILABLE, ExportAction.EXE, kind, status=status,
                    )
                    self.assertIs(problem.preflight, status)
                    self.assertIn(remedy, str(problem))

    def test_only_scene_exe_requires_selected_template(self):
        self.assert_rejection(
            RequestProblem.TEMPLATE_REQUIRED, ExportAction.EXE, GraphKind.SCENE,
            field="player_template", status=DeveloperPreflight.READY,
        )
        for candidate in (None, "", " ", "bad\0name.exe", Path("player.exe"), 7):
            with self.subTest(candidate=candidate):
                self.assert_rejection(
                    RequestProblem.INVALID_SETTING, ExportAction.EXE, GraphKind.SCENE,
                    {"player_template": candidate}, field="player_template", status=DeveloperPreflight.READY,
                )

    def test_composition_never_accepts_template_song_silence_or_memory_override(self):
        for action in ExportAction:
            for field, value in (
                ("player_template", "player.exe"), ("audio_song_path", "other.song.json"),
                ("audio_song_path", ""), ("audio_song_path", None),
                ("memory_budget", 1), ("memory_budget", None),
            ):
                with self.subTest(action=action, field=field, value=value):
                    self.assert_rejection(
                        RequestProblem.INAPPLICABLE_SETTING, action, GraphKind.COMPOSITION,
                        {field: value}, field=field, status=DeveloperPreflight.READY,
                    )

    def test_scene_package_never_silently_drops_requested_external_audio_or_template(self):
        for field in ("audio_song_path", "player_template"):
            for value in ("selection", "", None):
                with self.subTest(field=field, value=value):
                    self.assert_rejection(
                        RequestProblem.INAPPLICABLE_SETTING, ExportAction.PACKAGE,
                        GraphKind.SCENE, {field: value}, field=field,
                    )

    def test_scene_exe_validates_an_explicit_external_song_hint(self):
        for candidate in (None, "", " ", "bad\0name.song.json", Path("song.json"), 7):
            with self.subTest(candidate=candidate):
                self.assert_rejection(
                    RequestProblem.INVALID_SETTING, ExportAction.EXE, GraphKind.SCENE,
                    {"player_template": "player.exe", "audio_song_path": candidate},
                    field="audio_song_path", status=DeveloperPreflight.READY,
                )

    def test_scene_dimensions_never_accept_a_composition_profile(self):
        for action in ExportAction:
            for candidate in ("1080p", "2160p", None):
                with self.subTest(action=action, candidate=candidate):
                    self.assert_rejection(
                        RequestProblem.INAPPLICABLE_SETTING, action, GraphKind.SCENE,
                        {"render_profile": candidate}, field="render_profile",
                        status=DeveloperPreflight.READY,
                    )

    def test_optimization_and_profile_choices_are_exact_and_do_not_coerce(self):
        for value in ("O0", "O1", "O2", "O3"):
            with self.subTest(value=value):
                self.assertEqual(plan_export(ExportAction.PACKAGE, GraphKind.SCENE,
                                             {"optimization": value}).optimization, value)
        for field, candidates in (
            ("optimization", (None, 2, "o2", " O2", "O4", [])),
            ("render_profile", (None, 1080, "4K", "1080P", " 2160p", [])),
        ):
            for value in candidates:
                with self.subTest(field=field, value=value):
                    self.assert_rejection(
                        RequestProblem.INVALID_SETTING, ExportAction.PACKAGE, GraphKind.COMPOSITION,
                        {field: value}, field=field,
                    )

    def test_optional_positive_budgets_are_snapshotted_without_int_conversion(self):
        max_bytes = 2**63 - 1
        plan = plan_export(ExportAction.PACKAGE, GraphKind.SCENE,
                           {"byte_ceiling": max_bytes, "memory_budget": 1})
        self.assertEqual(plan.byte_ceiling, max_bytes)
        self.assertEqual(plan.memory_budget, 1)
        plan = plan_export(ExportAction.EXE, GraphKind.SCENE,
                           {"player_template": "player.exe", "memory_budget": 1},
                           developer_preflight=DeveloperPreflight.READY)
        self.assertIsNone(plan.byte_ceiling)
        self.assertEqual(plan.memory_budget, 1)
        for action in ExportAction:
            with self.subTest(action=action):
                plan = plan_export(action, GraphKind.COMPOSITION, {"byte_ceiling": 1},
                                   developer_preflight=DeveloperPreflight.READY)
                self.assertEqual(plan.byte_ceiling, 1)
        for field in ("byte_ceiling", "memory_budget"):
            for value in (True, 1.0, "1", 0, -1, 2**63):
                with self.subTest(field=field, value=value):
                    self.assert_rejection(
                        RequestProblem.INVALID_SETTING, ExportAction.PACKAGE, GraphKind.SCENE,
                        {field: value}, field=field,
                    )

    def test_scene_exe_rejects_an_explicit_byte_ceiling_before_claiming_enforcement(self):
        for value in (1, 2**63 - 1, None):
            with self.subTest(value=value):
                self.assert_rejection(
                    RequestProblem.INAPPLICABLE_SETTING, ExportAction.EXE, GraphKind.SCENE,
                    {"player_template": "player.exe", "byte_ceiling": value}, field="byte_ceiling",
                    status=DeveloperPreflight.READY,
                )

    def test_legacy_and_dev_only_settings_are_not_implicitly_forwarded(self):
        for name in (
            "allow_test_payloads", "allow_unpinned_dxc", "dxc", "cache_dir", "target_profile",
            "specialized_build_root", "report_path", "destination", "overwrite",
            "reconstruction_mode", "streamline_include_dir", "score_mode", 0,
        ):
            with self.subTest(name=name):
                self.assert_rejection(
                    RequestProblem.UNSUPPORTED_SETTING, ExportAction.PACKAGE, GraphKind.SCENE,
                    {name: False},
                )
        self.assert_rejection(
            RequestProblem.INVALID_SETTINGS, ExportAction.PACKAGE, GraphKind.SCENE, [("optimization", "O2")],
        )

    def test_rejects_strings_and_missing_action_or_graph_kind(self):
        for action in (None, ".exe", "package"):
            self.assert_rejection(RequestProblem.INVALID_ACTION, action, GraphKind.SCENE)
        for kind in (None, "composition"):
            self.assert_rejection(RequestProblem.INVALID_GRAPH_KIND, ExportAction.PACKAGE, kind)

    def test_copy_and_frozen_snapshot_do_not_follow_caller_preference_changes(self):
        values = {"optimization": "O1", "render_profile": "2160p"}
        plan = plan_export(ExportAction.PACKAGE, GraphKind.COMPOSITION, values)
        self.assertEqual(values, {"optimization": "O1", "render_profile": "2160p"})
        values["optimization"] = "O3"
        self.assertEqual(plan.optimization, "O1")
        with self.assertRaises(FrozenInstanceError):
            plan.optimization = "O0"


if __name__ == "__main__":
    unittest.main()
