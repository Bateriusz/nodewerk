from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_export_form import ExportSettingsForm, SettingsSnapshot, show_export_settings  # noqa: E402
from nw08_gui import StudioWindow  # noqa: E402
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



class PackageActionTests(unittest.TestCase):
    def test_advisory_tool_hints_do_not_probe(self):
        from nw08_gui import _developer_notes
        app = SimpleNamespace(dxc_executable="", pipeline=SimpleNamespace(
            toolchain=SimpleNamespace(dxc_version="unavailable")))
        with patch("subprocess.Popen", side_effect=AssertionError), patch("shutil.which", side_effect=AssertionError):
            missing = " ".join(_developer_notes(app, {}))
            for word in ("not recorded", "configuration missing", "SDK configuration incomplete",
                         "DXC path missing", "NW-02 helper identity unknown"):
                self.assertIn(word, missing)
            app.dxc_executable = "bundled/dxc.exe"
            app.pipeline.toolchain.dxc_version = "1.7"
            hints = " ".join(_developer_notes(app, {"PATH": "PortableGit", "VSCMD_ARG_TGT_ARCH": "x86"}))
            for word in ("Wrong developer target", "PortableGit", "differs"):
                self.assertIn(word, hints)
            for version in ("1.8.2407.7", "1.8.2407.12"):
                app.pipeline.toolchain.dxc_version = version
                self.assertIn("cached version pin only", " ".join(_developer_notes(app, {})))

    def test_package_action_rejects_replaced_application_after_dialog(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        import nw05_export

        for action in (StudioWindow.edit_export_settings, StudioWindow.export):
            with self.subTest(action=action.__name__), TemporaryDirectory() as output:
                document = object()
                session = SimpleNamespace(document=document, snapshot_generation=1,
                                          source_path=Path("composition.nwgraph"), source_text="draft")
                window = StudioWindow.__new__(StudioWindow)
                window.application = SimpleNamespace(session=session, dxc_executable=None, cache_dir=None)
                window.root, window.status = None, Mock()
                form = settings(GraphKind.COMPOSITION)
                choice = form.apply(ExportAction.PACKAGE, form.values(ExportAction.PACKAGE))
                before = (session, document, 1, session.source_path, choice)
                choice = replace(choice, destination=output)
                window._package_settings = before

                def switch_application(*args, **kwargs):
                    # Only the window owner changes; every captured session fact stays valid.
                    window.application = SimpleNamespace(session=session, dxc_executable=None, cache_dir=None)
                    return choice

                with (patch("nw20_composition.is_composition", return_value=True),
                      patch("nw08_export_form.show_export_settings", side_effect=switch_application),
                      patch("nw08_editor.parse_graph_text", return_value=(document, [])) as parse,
                      patch.object(nw05_export, "export_film_composition") as send):
                    action(window)
                self.assertIs(window._package_settings, before)
                send.assert_not_called()
                parse.assert_not_called()
                window.status.configure.assert_called_once_with(
                    text="Package export failed: Composition changed. Reopen export settings.")

    def test_isolated_composition_action(self):
        import tempfile
        from unittest.mock import Mock
        import nw05_export

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            session = SimpleNamespace(document=object(), snapshot_generation=1,
                                      source_path=root / "source.nwgraph", source_text="draft")
            app = SimpleNamespace(session=session, dxc_executable="bundled", cache_dir=None,
                                  player_template="stale.exe", export_settings={"audio_song_path": "old"},
                                  export_report=Mock(side_effect=AssertionError),
                                  configure_export=Mock(side_effect=AssertionError))
            window = SimpleNamespace(application=app, root=None, status=Mock(), stop_audio=Mock())
            form = settings(GraphKind.COMPOSITION)
            choice = replace(form.apply(ExportAction.PACKAGE, form.values(ExportAction.PACKAGE)),
                             destination=raw)
            with (patch("nw20_composition.is_composition", return_value=True) as kind,
                  patch("nw08_export_form.show_export_settings") as dialog,
                  patch("nw08_editor.parse_graph_text", return_value=(session.document, [])) as parse,
                  patch.object(nw05_export, "export_film_composition") as send):
                run = lambda: StudioWindow._package_dialog(window, True)
                dialog.return_value = None
                run()
                window.stop_audio.assert_not_called()
                def change(*args, **kwargs):
                    session.snapshot_generation += 1
                    return choice
                dialog.side_effect = change
                run()
                dialog.side_effect = None
                dialog.return_value = choice
                sentinel = root / "sentinel"
                sentinel.write_text("original")
                run()
                self.assertEqual(sentinel.read_text(), "original")
                send.assert_not_called()
                sentinel.unlink()
                run()
                send.assert_called_once()
                self.assertEqual(parse.call_args.kwargs["source_name"], str(session.source_path))
                self.assertEqual(send.call_args.kwargs["settings"], nw05_export.ExportSettings())
                self.assertEqual(send.call_args.kwargs["render_profile"], "1080p")
                kind.return_value = False
                run()
                send.assert_called_once()
                app.export_report.assert_not_called()
                app.configure_export.assert_not_called()


class _FileMenu:
    def __init__(self):
        self.items = {}

    def add_command(self, *, label, command):
        self.items[label] = command

    def add_separator(self):
        pass

    def add_cascade(self, *, label, menu):
        self.items[label] = menu


class ExportAvailabilityMenuTests(unittest.TestCase):
    def test_cold_gui_import_does_not_load_export_availability_dependencies(self):
        tools = Path(__file__).resolve().parents[1] / "tools"
        script = "\n".join((
            "import sys",
            "sys.path.insert(0, sys.argv[1])",
            "import nw08_gui",
            "deferred = {'nw08_export_form', 'nw08_export_request', 'nw20_composition'}",
            "assert not deferred & sys.modules.keys(), sorted(deferred & sys.modules.keys())",
        ))
        run = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(tools)],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def _invoke(self, operator_id, exposed_preflight=None, planner=plan_export, *, revisit=False):
        window = StudioWindow.__new__(StudioWindow)
        document = (None if operator_id is None else SimpleNamespace(
            nodes={"root": SimpleNamespace(operator_id=operator_id)}))
        session = SimpleNamespace(document=document)
        window.application = SimpleNamespace(session=session, developer_preflight=exposed_preflight)
        messages = []

        def forbidden(*args, **kwargs):
            self.fail("informational command started an export, tool, or file operation")

        window.root = SimpleNamespace(destroy=forbidden)
        window.tk = SimpleNamespace(Menu=lambda parent, *, tearoff: _FileMenu())
        for name in ("new_proof", "open_graph", "save_graph", "edit_export_settings",
                     "export", "stop_audio", "preview"):
            setattr(window, name, forbidden)
        window.actions = SimpleNamespace(export_to=forbidden)
        tk = ModuleType("tkinter")
        tk.filedialog = SimpleNamespace(askdirectory=forbidden, asksaveasfilename=forbidden)
        tk.messagebox = SimpleNamespace(showinfo=lambda title, message, *, parent:
                                       messages.append((title, message, parent)))
        menubar = _FileMenu()
        window._build_file_menu(menubar)
        file_menu = menubar.items["File"]
        self.assertIs(file_menu.items["Export…"], window.export)
        self.assertIs(file_menu.items["Export Settings…"], window.edit_export_settings)
        with (patch.dict(sys.modules, {"tkinter": tk}),
              patch("builtins.open", forbidden),
              patch("os.open", forbidden),
              patch("pathlib.Path.open", forbidden),
              patch("pathlib.Path.mkdir", forbidden),
              patch("os.replace", forbidden),
              patch("os.rename", forbidden),
              patch("shutil.which", forbidden),
              patch("subprocess.Popen", forbidden),
              patch("nw08_export_form.plan_export", wraps=planner) as call):
            show = file_menu.items["EXE export availability…"]
            show()
            if revisit:
                self.assertIsNone(document)
                self.assertEqual(len(messages), 1)
                initial = messages[0][1]
                for operator, kind, note in (
                    ("nw.shader.film", GraphKind.SCENE, "scene exe"),
                    ("nw.film.compose", GraphKind.COMPOSITION, "linked score"),
                    ("nw.shader.film", GraphKind.SCENE, "scene exe"),
                    (None, None, None),
                ):
                    current = (None if operator is None else SimpleNamespace(
                        nodes={"root": SimpleNamespace(operator_id=operator)}))
                    session.document = current
                    before = len(messages)
                    show()
                    self.assertIs(session.document, current)
                    self.assertEqual(len(messages), before + 1)
                    title, text, parent = messages[-1]
                    self.assertIs(parent, window.root)
                    self.assertEqual(title, "EXE export availability")
                    if kind is None:
                        self.assertEqual(text, initial)
                    else:
                        call.assert_called_with(ExportAction.EXE, kind,
                                                developer_preflight=DeveloperPreflight.NOT_CHECKED)
                        self.assertIn(note, text.lower())
                self.assertEqual(call.call_count, 3)
                return
        self.assertEqual(len(messages), 1)
        title, message, parent = messages[0]
        self.assertEqual(title, "EXE export availability")
        self.assertIs(parent, window.root)
        self.assertIs(session.document, document)
        self.assertEqual(window.application.developer_preflight, exposed_preflight)
        self.assertIn("No developer tools were checked or started", message)
        self.assertIn("activated, pinned x64 developer toolchain", message)
        self.assertIn("Package export is separate", message)
        self.assertNotIn("preflight is available", message)
        return message, call

    def test_registered_command_is_informational_for_live_composition_and_scene(self):
        for operator_id, graph_kind, expected_note in (
            ("nw.film.compose", GraphKind.COMPOSITION, "linked score"),
            ("nw.shader.film", GraphKind.SCENE, "scene exe uses the selected template"),
        ):
            with self.subTest(graph_kind=graph_kind):
                message, call = self._invoke(operator_id, exposed_preflight=DeveloperPreflight.READY)
                call.assert_called_once_with(ExportAction.EXE, graph_kind,
                                             developer_preflight=DeveloperPreflight.NOT_CHECKED)
                self.assertIn(expected_note, message.lower())
                if graph_kind is GraphKind.COMPOSITION:
                    self.assertNotIn("empty external score", message.lower())

    def test_no_document_and_unexpected_positive_policy_remain_non_authorizing(self):
        self._invoke(None, exposed_preflight=DeveloperPreflight.READY, revisit=True)
        _, call = self._invoke(None)
        call.assert_not_called()
        message, call = self._invoke("nw.shader.film", planner=lambda *args, **kwargs: object())
        call.assert_called_once_with(ExportAction.EXE, GraphKind.SCENE,
                                     developer_preflight=DeveloperPreflight.NOT_CHECKED)
        self.assertNotIn("READY", message)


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


class _TclError(RuntimeError):
    pass


class _Widget:
    def __init__(self, world, owner=None, kind="widget", **options):
        self.world = world
        self.owner = owner
        self.kind = kind
        self.options = options
        self.children = []
        self.bindings = {}
        self.destroy_failure = None
        self.live = True
        self.visible = kind != "window"
        if owner is not None:
            owner.children.append(self)
        self.path = "." if owner is None else f"{owner.path.rstrip('.')}.widget{len(world.widgets)}"
        self.tags = (self.path, kind, "all")
        self.tk = world
        world.widgets.append(self)

    def __str__(self):
        return self.path

    def register(self, fn):
        name = f"python{self.world.next_binding}"
        self.world.next_binding += 1
        self.world.commands[name] = fn
        return name

    def deletecommand(self, name):
        del self.world.commands[name]

    def bindtags(self, tags=None):
        self._native()
        if tags is None:
            return self.tags
        self.tags = tuple(tags)

    def title(self, title):
        if self.world.title_failure is not None:
            raise self.world.title_failure

    def transient(self, parent):
        self.transient_owner = parent

    def resizable(self, x, y):
        self.resizable_axes = (x, y)

    def pack(self, **args):
        self.options.update(args)

    grid = pack

    def columnconfigure(self, column, **args):
        self.weighted_column = (column, args)

    def configure(self, **args):
        self.options.update(args)

    def state(self, args):
        self.states = args

    def bind(self, event, callback, add=None):
        token = self.world.next_binding
        self.world.next_binding += 1
        if not add:
            self.bindings[event] = []
        self.bindings.setdefault(event, []).append((token, callback))
        return token

    protocol = bind

    def unbind(self, event, token):
        self._native()
        self.bindings[event] = [(tag, fn) for tag, fn in self.bindings[event] if tag != token]

    def call(self, kind, event_widget=None):
        widget = event_widget or self
        for tag in self.tags:
            if tag == self.path:
                for _id, callback in tuple(self.bindings.get(kind, ())):
                    if callback(SimpleNamespace(widget=widget, width=350)) == "break":
                        return "break"
            else:
                script = self.world.tag_scripts.get((tag, kind))
                if script is not None:
                    command, word = script
                    if word != "%W":
                        raise AssertionError("incorrect Tk event substitution")
                    if self.world.commands[command](str(widget)) == "break":
                        return "break"
        return None

    def _native(self):
        if self.world.root_dead:
            self.world.shutdown_queries += 1
            raise _TclError("cannot invoke GUI command: application has been destroyed")

    def winfo_children(self):
        return [child for child in self.children if child.live]

    def winfo_exists(self):
        self._native()
        return self.live

    def winfo_viewable(self):
        self._native()
        return self.live and self.visible and (self.owner is None or self.owner.winfo_viewable())

    def focus_get(self):
        self._native()
        return self.world.focus

    def focus_set(self):
        self._native()
        if self.world.focus_failure is not None and self.owner is not self.world.parent:
            raise self.world.focus_failure
        self.world.focus = self
        self.world.focus_log.append(self)

    def grab_current(self):
        self._native()
        return self.world.grab

    def grab_set(self):
        self._native()
        self.world.grab = self
        self.world.grab_count += 1

    def grab_release(self):
        self._native()
        self.world.release_count += 1
        self.world.grab = None

    def after(self, delay, callback):
        self.world.deadlines.append(delay)
        self.world.timer = callback
        return "owned-timer"

    def after_cancel(self, timer):
        if timer != "owned-timer":
            raise AssertionError("foreign timer")
        self.world.timer = None

    def wait_variable(self, variable):
        dialog = self.world.find("window")
        self.world.events(self.world, dialog)
        self.world.live_when_wait_ended = dialog.live
        if not variable.get():
            raise AssertionError("test script returned without an independent completion signal")

    def destroy(self):
        self._native()
        if self.destroy_failure is not None:
            self.world.failed_destroy_attempts += 1
            raise self.destroy_failure
        for child in self.winfo_children():
            child.destroy()
        if self.world.focus is self:
            self.world.focus = None
        if self.world.grab is self:
            self.world.grab = None  # Tk retires a grab on destruction.
        self.live = False
        self.call("<Destroy>")
        if self is self.world.parent:
            self.world.root_dead = True

    def withdraw(self):
        self._native()
        self.visible = False
        self.world.withdraw_count += 1
        focused = self.world.focus
        while focused is not None:
            if focused is self:
                self.world.focus = None
                break
            focused = focused.owner


class _Variable:
    def __init__(self, _dialog, *, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _TkFixture:
    def __init__(self, events=None):
        self.widgets = []
        self.focus_log = []
        self.focus_failure = self.title_failure = None
        self.grab = self.timer = None
        self.deadlines = []
        self.grab_count = self.release_count = 0
        self.root_dead = False
        self.shutdown_queries = self.failed_destroy_attempts = self.withdraw_count = 0
        self.live_when_wait_ended = None
        self.next_binding = 1
        self.tag_scripts = {}
        self.commands = {}
        self.browse_calls = []
        self.browse_result = ""
        self.parent = _Widget(self, kind="parent")
        self.focus = self.original_focus = _Widget(self, self.parent, "previous_focus")
        self.events = events
        tk = ModuleType("tkinter")
        self.tk = tk
        tk.TclError = _TclError
        tk.StringVar = tk.BooleanVar = _Variable
        tk.Toplevel = lambda parent: _Widget(self, parent, "window")
        tk.filedialog = SimpleNamespace(askopenfilename=self.browse)
        tk.ttk = SimpleNamespace(**{
            kind: self._factory(kind) for kind in ("Frame", "Label", "Button", "Entry", "Combobox")
        })

    def call(self, command, *args):
        if command == "info" and args[0] == "commands":
            return (args[1],) if args[1] in self.commands else ()
        if command != "bind":
            raise AssertionError(f"unmodeled Tcl operation: {command}")
        if self.root_dead:
            self.shutdown_queries += 1
            raise _TclError("cannot invoke GUI command: application has been destroyed")
        tag, event, script = args
        if script:
            self.tag_scripts[(tag, event)] = script
        else:
            self.tag_scripts.pop((tag, event), None)

    def _factory(self, kind):
        return lambda owner, **args: _Widget(self, owner, kind, **args)

    def browse(self, **args):
        self.browse_calls.append(args)
        return self.browse_result

    def find(self, kind, **options):
        return next(w for w in self.widgets if w.live and w.kind == kind
                    and all(w.options.get(k) == v for k, v in options.items()))

    def map(self, dialog):
        dialog.visible = True
        dialog.call("<Map>")

    def choose(self, action):
        control = self.find("Combobox", values=("package", "exe"))
        control.options["textvariable"].set(action.value)
        control.call("<<ComboboxSelected>>")

    def run(self, form):
        with patch.dict(sys.modules, {"tkinter": self.tk}):
            return show_export_settings(self.parent, form)

    def assert_retired(self, tester):
        tester.assertIsNone(self.timer)
        tester.assertIsNone(self.grab)
        tester.assertFalse(any(w.live for w in self.widgets if w.kind == "window"))
        tester.assertFalse(self.tag_scripts)
        tester.assertFalse(self.commands)


class ExportSettingsModalTests(unittest.TestCase):
    def test_bad_initial_action_graph_or_saved_value_allocates_no_toplevel(self):
        base = settings(GraphKind.SCENE)
        r = plan_export(ExportAction.PACKAGE, GraphKind.SCENE)
        invalid = (
            replace(base.before, selected_action="package"),
            replace(base.before, graph_kind="scene"),
            replace(base.before, package=plan_export(ExportAction.PACKAGE, GraphKind.COMPOSITION)),
            replace(base.before, package=replace(r, optimization="O7")),
        )
        for before in invalid:
            fixture = _TkFixture()
            with self.subTest(before=before), self.assertRaises(ValueError):
                fixture.run(ExportSettingsForm(before))
            self.assertFalse(any(widget.kind == "window" for widget in fixture.widgets))

    def test_nonviewable_parent_and_foreign_grab_do_not_allocate_a_window(self):
        fixture = _TkFixture()
        fixture.parent.visible = False
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        fixture.parent.visible = True
        fixture.grab = fixture.original_focus
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        self.assertIs(fixture.grab, fixture.original_focus)
        self.assertIs(fixture.focus, fixture.original_focus)
        self.assertFalse(any(widget.kind == "window" for widget in fixture.widgets))

    def test_destroy_before_map_returns_cancel_and_cancels_the_startup_timer(self):
        def interact(fixture, dialog):
            self.assertIsNotNone(fixture.timer)
            self.assertEqual(dialog.call("<Control-Return>"), "break")
            self.assertTrue(dialog.live)
            dialog.destroy()

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        fixture.assert_retired(self)
        self.assertEqual(fixture.grab_count, 0)
        self.assertIs(fixture.focus, fixture.original_focus)

    def test_unmapped_startup_times_out_without_grab_or_focus_transfer(self):
        def interact(fixture, dialog):
            # A descendant map event does not make the toplevel viewable.
            dialog.call("<Map>", fixture.find("Frame"))
            timer, fixture.timer = fixture.timer, None
            self.assertTrue(callable(timer))
            timer()

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        fixture.assert_retired(self)
        self.assertEqual(len(fixture.deadlines), 1)
        self.assertGreater(fixture.deadlines[0], 0)
        self.assertLessEqual(fixture.deadlines[0], 2000)
        self.assertEqual(fixture.grab_count, 0)
        self.assertFalse(fixture.focus_log)

    def test_parent_becoming_hidden_during_startup_retires_window(self):
        def interact(fixture, dialog):
            fixture.parent.visible = False
            fixture.map(dialog)

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.COMPOSITION)))
        fixture.assert_retired(self)
        self.assertEqual(fixture.grab_count, 0)

    def test_construction_tcl_error_propagates_and_destroys_partial_window(self):
        fixture = _TkFixture()
        fault = _TclError("distinct title failure")
        fixture.title_failure = fault
        with self.assertRaises(_TclError) as raised:
            fixture.run(settings(GraphKind.SCENE))
        self.assertIs(raised.exception, fault)
        fixture.assert_retired(self)
        self.assertEqual(fixture.grab_count, 0)

    def test_synchronous_wait_error_does_not_replace_error_or_leak_grab_or_focus(self):
        fault = _TclError("unrelated wait error")

        def interact(fixture, dialog):
            fixture.map(dialog)
            self.assertIs(fixture.grab, dialog)
            raise fault

        fixture = _TkFixture(interact)
        with self.assertRaises(_TclError) as raised:
            fixture.run(settings(GraphKind.SCENE))
        self.assertIs(raised.exception, fault)
        fixture.assert_retired(self)
        self.assertEqual(fixture.grab_count, 1)
        self.assertEqual(fixture.release_count, 1)
        self.assertIs(fixture.focus, fixture.original_focus)

    def test_focus_failure_in_modal_startup_is_rethrown_to_caller(self):
        fault = _TclError("unrelated focus error")
        fixture = _TkFixture(lambda fixture, dialog: fixture.map(dialog))
        fixture.focus_failure = fault
        with self.assertRaises(_TclError) as raised:
            fixture.run(settings(GraphKind.SCENE))
        self.assertIs(raised.exception, fault)
        fixture.assert_retired(self)
        self.assertEqual(fixture.grab_count, 1)
        self.assertIs(fixture.focus, fixture.original_focus)

    def test_apply_validation_keeps_dialog_open_then_keyboard_cancel_is_unchanged(self):
        form = settings(GraphKind.SCENE)

        def interact(fixture, dialog):
            fixture.map(dialog)
            self.assertIsNone(fixture.timer)
            field = fixture.find("Combobox", values=("O0", "O1", "O2", "O3"))
            field.options["textvariable"].set("O7")
            self.assertEqual(dialog.call("<Control-Return>"), "break")
            self.assertTrue(dialog.live)
            fixture.find("Label", text="Choose a supported optimization: O0, O1, O2, O3.")
            self.assertEqual(dialog.call("<Escape>"), "break")

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(form))
        self.assertIsNone(form.before.package)
        fixture.assert_retired(self)
        self.assertIs(fixture.focus, fixture.original_focus)

    def test_cancelled_browse_keeps_field_and_keyboard_apply_only_returns_new_snapshot(self):
        form = settings(GraphKind.SCENE, DeveloperPreflight.READY)

        def interact(fixture, dialog):
            fixture.map(dialog)
            fixture.choose(ExportAction.EXE)
            control = fixture.find("Entry")
            variable = control.options["textvariable"]
            variable.set("entered-player.exe")
            fixture.find("Button", text="Browse…").options["command"]()
            self.assertEqual(variable.get(), "entered-player.exe")
            self.assertIs(fixture.browse_calls[0]["parent"], dialog)
            fixture.browse_result = "selected-player.exe"
            fixture.find("Button", text="Browse…").options["command"]()
            self.assertEqual(variable.get(), "selected-player.exe")
            self.assertEqual(dialog.call("<Control-Return>"), "break")

        fixture = _TkFixture(interact)
        snapshot = fixture.run(form)
        self.assertEqual(snapshot.executable.player_template, "selected-player.exe")
        self.assertIsNone(form.before.executable)
        fixture.assert_retired(self)

    def test_root_shutdown_before_map_exits_without_querying_retired_gui_commands(self):
        def interact(fixture, dialog):
            self.assertFalse(dialog.visible)
            self.assertIsNotNone(fixture.timer)
            fixture.parent.destroy()

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        self.assertTrue(fixture.root_dead)
        self.assertFalse(fixture.live_when_wait_ended)
        self.assertEqual(fixture.shutdown_queries, 0)
        self.assertEqual(fixture.grab_count, 0)
        fixture.assert_retired(self)

    def test_root_shutdown_after_map_retires_focus_grab_and_wait(self):
        def interact(fixture, dialog):
            fixture.map(dialog)
            self.assertIs(fixture.grab, dialog)
            self.assertIsNot(fixture.focus, fixture.original_focus)
            fixture.parent.destroy()

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.COMPOSITION)))
        self.assertTrue(fixture.root_dead)
        self.assertEqual(fixture.shutdown_queries, 0)
        self.assertEqual(fixture.grab_count, 1)
        self.assertEqual(fixture.release_count, 0)  # Destroy released the native grab.
        self.assertIsNone(fixture.focus)
        fixture.assert_retired(self)

    def test_fault_exits_wait_before_destroy_even_when_owned_window_cannot_retire(self):
        first = _TclError("picker failed first")
        second = _TclError("destroy could not retire the window")

        def interact(fixture, dialog):
            fixture.map(dialog)
            fixture.choose(ExportAction.EXE)
            fixture.tk.filedialog.askopenfilename = lambda **_: (_ for _ in ()).throw(first)
            dialog.destroy_failure = second
            fixture.find("Button", text="Browse…").options["command"]()
            self.assertTrue(dialog.live)
            self.assertEqual(fixture.failed_destroy_attempts, 0)

        fixture = _TkFixture(interact)
        form = settings(GraphKind.SCENE, DeveloperPreflight.READY)
        with self.assertRaises(_TclError) as raised:
            fixture.run(form)
        self.assertIs(raised.exception, first)
        self.assertTrue(fixture.live_when_wait_ended)
        self.assertEqual(fixture.failed_destroy_attempts, 1)
        self.assertEqual(fixture.withdraw_count, 1)
        self.assertFalse(fixture.find("window").visible)
        self.assertIsNone(fixture.timer)
        self.assertIsNone(fixture.grab)
        self.assertIs(fixture.focus, fixture.original_focus)
        self.assertIsNone(form.before.executable)
        self.assertFalse(fixture.tag_scripts)
        self.assertFalse(fixture.commands)

    def test_removing_modal_owner_observer_does_not_remove_existing_bindings(self):
        def interact(fixture, dialog):
            fixture.map(dialog)
            dialog.call("<Escape>")

        fixture = _TkFixture(interact)
        original = fixture.parent.bind("<Destroy>", lambda _: None)
        tags = fixture.parent.tags
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        self.assertEqual([token for token, _ in fixture.parent.bindings["<Destroy>"]], [original])
        self.assertEqual(fixture.parent.tags, tags)
        fixture.assert_retired(self)

    def test_owner_break_handler_preserves_order_but_cannot_hide_root_shutdown(self):
        for map_first in (False, True):
            seen = []

            def interact(fixture, dialog):
                if map_first:
                    fixture.map(dialog)
                fixture.parent.destroy()

            fixture = _TkFixture(interact)

            def owner_handler(event):
                seen.append(event.widget)
                return "break"

            fixture.parent.bind("<Destroy>", owner_handler)
            fixture.parent.bind("<Destroy>", lambda event: seen.append("suppressed"), add="+")
            with self.subTest(map_first=map_first):
                self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
                self.assertEqual(seen, [fixture.parent])
                self.assertEqual(fixture.shutdown_queries, 0)
                fixture.assert_retired(self)

    def test_dialog_break_handler_cannot_hide_child_only_early_destroy(self):
        called = []

        def interact(fixture, dialog):
            def stop(event):
                called.append(event.widget)
                return "break"

            dialog.bind("<Destroy>", stop)
            dialog.bind("<Destroy>", lambda event: called.append("suppressed"), add="+")
            # A descendant sharing this tag does not finish the modal.
            dialog.call("<Destroy>", fixture.find("Frame"))
            fixture.map(dialog)
            self.assertIs(fixture.grab, dialog)
            dialog.destroy()

        fixture = _TkFixture(interact)
        self.assertIsNone(fixture.run(settings(GraphKind.SCENE)))
        self.assertEqual([w.kind for w in called], ["Frame", "window"])
        self.assertTrue(fixture.parent.winfo_exists())
        self.assertIs(fixture.focus, fixture.original_focus)
        fixture.assert_retired(self)

    def test_unrelated_browse_error_is_not_treated_as_cancel(self):
        fault = _TclError("unrelated picker error")

        def interact(fixture, dialog):
            fixture.map(dialog)
            fixture.choose(ExportAction.EXE)
            fixture.browse = lambda **_: (_ for _ in ()).throw(fault)
            fixture.tk.filedialog.askopenfilename = fixture.browse
            fixture.find("Button", text="Browse…").options["command"]()

        fixture = _TkFixture(interact)
        with self.assertRaises(_TclError) as raised:
            fixture.run(settings(GraphKind.SCENE, DeveloperPreflight.READY))
        self.assertIs(raised.exception, fault)
        fixture.assert_retired(self)
        self.assertIs(fixture.focus, fixture.original_focus)


if __name__ == "__main__":
    unittest.main()
