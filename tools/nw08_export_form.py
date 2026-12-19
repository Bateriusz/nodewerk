"""Isolated NW-58 settings dialog and controller.

Applying this form returns a new in-memory snapshot; it does not call
StudioApplication.configure_export, probe tools, read preferences, or
perform an export. Preview configuration remains separate.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from nw08_export_request import (
    DeveloperPreflight,
    ExportAction,
    ExportIntent,
    ExportRequestError,
    GraphKind,
    RequestProblem,
    plan_export,
)


@dataclass(frozen=True)
class SettingsField:
    name: str
    caption: str
    choices: tuple[str, ...] = ()
    browse: tuple[str, str] | None = None


_OPTIMIZATION = SettingsField("optimization", "Optimization", ("O0", "O1", "O2", "O3"))
_RENDER_PROFILE = SettingsField("render_profile", "Render profile", ("1080p", "1440p", "2160p"))
_BYTE_CEILING = SettingsField("byte_ceiling", "Byte ceiling (optional)")
_MEMORY_BUDGET = SettingsField("memory_budget", "Memory budget in bytes (optional)")
_TEMPLATE = SettingsField("player_template", "Scene player template", browse=("Windows executable", "*.exe"))
_SCENE_SCORE = SettingsField("audio_song_path", "External scene score (optional)",
                             browse=("Procedural song JSON", "*.song.json"))


@dataclass(frozen=True)
class SettingsSnapshot:
    """Independent settings for one graph context and its two future actions."""

    graph_kind: GraphKind
    selected_action: ExportAction = ExportAction.PACKAGE
    package: ExportIntent | None = None
    executable: ExportIntent | None = None
    destination: str = ""

    def intent_for(self, action: ExportAction) -> ExportIntent | None:
        if action is ExportAction.PACKAGE:
            return self.package
        if action is ExportAction.EXE:
            return self.executable
        raise ValueError("Choose Package or EXE explicitly.")


@dataclass(frozen=True)
class SettingsAvailability:
    apply_allowed: bool
    message: str


@dataclass(frozen=True)
class ExportSettingsForm:
    before: SettingsSnapshot
    developer_preflight: DeveloperPreflight | None = None

    def fields(self, action: ExportAction) -> tuple[SettingsField, ...]:
        # A form's controls are a scoped projection, not a legacy settings pass-through.
        self.before.intent_for(action)
        kind = self.before.graph_kind
        if kind is GraphKind.COMPOSITION:
            return (_OPTIMIZATION, _RENDER_PROFILE, _BYTE_CEILING)
        if kind is not GraphKind.SCENE:
            raise ValueError("Identify the graph as scene or composition.")
        if action is ExportAction.PACKAGE:
            return (_OPTIMIZATION, _BYTE_CEILING, _MEMORY_BUDGET)
        return (_OPTIMIZATION, _TEMPLATE, _SCENE_SCORE, _MEMORY_BUDGET)

    def media_note(self, action: ExportAction) -> str:
        self.fields(action)
        if self.before.graph_kind is GraphKind.COMPOSITION:
            return "Uses the composition’s linked score. There is no scene score override or silence setting."
        if action is ExportAction.PACKAGE:
            return "Scene Package does not add an external score or require a player template."
        return "Scene EXE uses the selected template. An empty external score adds no score."

    def availability(self, action: ExportAction) -> SettingsAvailability:
        fields = self.fields(action)
        if action is ExportAction.PACKAGE:
            return SettingsAvailability(True, "Package does not require the developer EXE toolchain.")
        try:
            plan_export(action, self.before.graph_kind, developer_preflight=self.developer_preflight)
        except ExportRequestError as exc:
            if exc.problem is RequestProblem.TEMPLATE_REQUIRED and _TEMPLATE in fields:
                return SettingsAvailability(True, "Select a scene template to complete the EXE settings.")
            return SettingsAvailability(False, str(exc))
        return SettingsAvailability(True, "Developer EXE preflight is available; no export is performed here.")

    def values(self, action: ExportAction) -> dict[str, str]:
        names = self.fields(action)
        saved = self.before.intent_for(action)
        if saved is not None and (saved.action is not action or saved.graph_kind is not self.before.graph_kind):
            raise ValueError("Saved form intent belongs to a different action or graph kind.")
        defaults = plan_export(ExportAction.PACKAGE, self.before.graph_kind)
        return {
            field.name: _form_text(getattr(saved or defaults, field.name))
            for field in names
        }

    def apply(self, action: ExportAction, values: dict[str, str]) -> SettingsSnapshot:
        fields = self.fields(action)
        names = {field.name for field in fields}
        if type(values) is not dict or set(values) != names or any(type(v) is not str for v in values.values()):
            raise ValueError("Supply the edited fields for the selected action and graph kind.")
        chosen: dict[str, object] = {}
        for field in fields:
            value = values[field.name]
            if field in (_BYTE_CEILING, _MEMORY_BUDGET):
                chosen[field.name] = _parse_bytes(field.caption, value)
            elif field.browse is None or value:
                # A nonempty reference remains exact. It is not admitted simply
                # because the user typed it or used the file picker.
                chosen[field.name] = value
        intent = plan_export(action, self.before.graph_kind, chosen,
                             developer_preflight=self.developer_preflight)
        if action is ExportAction.PACKAGE:
            return replace(self.before, selected_action=action, package=intent)
        return replace(self.before, selected_action=action, executable=intent)


def _form_text(value: str | int | None) -> str:
    return "" if value is None else str(value)


def _parse_bytes(caption: str, text: str) -> int | None:
    raw = text.strip()
    if not raw:
        return None
    if not raw.isascii() or not raw.isdecimal():
        raise ValueError(f"{caption}: enter a positive whole number of bytes, or leave it blank.")
    digits = raw.lstrip("0") or "0"
    if len(digits) > 19 or not 1 <= int(digits) <= (1 << 63) - 1:
        raise ValueError(f"{caption}: enter a positive signed 64-bit byte count.")
    return int(digits)


_MODAL_MAP_TIMEOUT_MS = 1000


def show_export_settings(parent, form: ExportSettingsForm, *, package_mode=False, publish=False) -> SettingsSnapshot | None:
    """Run one isolated form. Return an accepted snapshot or None on cancel."""
    # Resolve both in-memory drafts and the initial selection before touching
    # Tk. Malformed incoming state must never leave a partial Toplevel.
    current = form.before.selected_action
    form.fields(current)
    fields = {action: form.fields(action) for action in ExportAction}
    draft = {action: form.values(action) for action in ExportAction}
    notes = {action: form.media_note(action) for action in ExportAction}
    statuses = {action: form.availability(action) for action in ExportAction}
    for action, spec in fields.items():
        for field in spec:
            raw = draft[action][field.name]
            if field.choices and raw not in field.choices:
                raise ValueError(f"{field.caption}: choose a supported value.")
            if field in (_BYTE_CEILING, _MEMORY_BUDGET):
                _parse_bytes(field.caption, raw)
            if field.browse is not None and raw and (not raw.strip() or "\0" in raw):
                raise ValueError(f"{field.caption}: select a nonempty file reference.")

    import tkinter as tk
    from tkinter import filedialog, ttk

    if not parent.winfo_exists() or not parent.winfo_viewable() or parent.grab_current() is not None:
        return None
    original_focus = parent.focus_get()
    dialog = tk.Toplevel(parent)
    map_deadline = None
    observer_command = observer_tag = None
    observer_bound = False
    owner_path, dialog_path = str(parent), str(dialog)
    cleanup_errors = []
    terminal = None
    completed = False
    dialog_destroyed = False
    owner_destroyed = False
    active = False
    result = None
    callback_error = None
    primary = None

    def stop_startup_timer() -> None:
        nonlocal map_deadline
        if map_deadline is not None:
            timer, map_deadline = map_deadline, None
            parent.after_cancel(timer)

    def complete() -> str:
        nonlocal completed
        if not completed:
            completed = True
            terminal.set(True)
        return "break"

    def clear_destroy_binding() -> None:
        nonlocal observer_bound
        if observer_bound:
            parent.tk.call("bind", observer_tag, "<Destroy>", "")
            observer_bound = False

    def observe_destroy(widget_path: str) -> None:
        nonlocal dialog_destroyed, owner_destroyed
        if widget_path == dialog_path:
            dialog_destroyed = True
            complete()
        elif widget_path == owner_path:
            owner_destroyed = True
            complete()
            # This exact Destroy notification runs before Tk retires its bind
            # table, also when the owner is only one of several live windows.
            try:
                clear_destroy_binding()
            except tk.TclError as exc:
                cleanup_errors.append(exc)

    def guarded(callback):
        def run(*args):
            nonlocal callback_error
            if completed:
                return "break"
            try:
                return callback(*args)
            except Exception as exc:
                # End the nested wait before attempting GUI cleanup. Destroy
                # can itself fail; it is not the completion signal.
                if callback_error is None:
                    callback_error = exc
                return complete()

        return run

    def release_owned_grab() -> None:
        if not owner_destroyed and not dialog_destroyed and parent.grab_current() is dialog:
            dialog.grab_release()

    def retire_window() -> None:
        if owner_destroyed or dialog_destroyed:
            return
        try:
            dialog.destroy()
        except tk.TclError as exc:
            # Do not keep a visible modal after a failed destroy. The wait
            # has already ended, and the original error remains reportable.
            if not owner_destroyed and not dialog_destroyed:
                try:
                    dialog.withdraw()
                except tk.TclError:
                    exc.add_note("Could not hide the unretired settings window.")
            raise

    def detach_destroy_tag(widget, destroyed: bool) -> None:
        if observer_tag is not None and not destroyed and not owner_destroyed:
            tags = widget.bindtags()
            if observer_tag in tags:
                widget.bindtags(tuple(tag for tag in tags if tag != observer_tag))

    def clear_live_destroy_binding() -> None:
        if not owner_destroyed:
            clear_destroy_binding()

    def forget_destroy_command() -> None:
        # Tcl core commands remain available after Tk's windows are destroyed.
        if observer_command is not None and parent.tk.call("info", "commands", observer_command):
            parent.deletecommand(observer_command)

    def restore_focus() -> None:
        if (not owner_destroyed and original_focus is not None and parent.winfo_exists()
                and parent.winfo_viewable() and original_focus.winfo_exists() and original_focus.winfo_viewable()
                and parent.focus_get() is None):
            original_focus.focus_set()

    try:
        terminal = tk.BooleanVar(dialog, value=False)
        # Give our exact Destroy observer its own first bindtag on both
        # windows. A later existing handler can still return "break" without
        # hiding shutdown from us; no existing handler is removed/reordered.
        observer_command = parent.register(observe_destroy)
        observer_tag = "nw58-modal-destroy-" + observer_command
        parent.tk.call("bind", observer_tag, "<Destroy>", (observer_command, "%W"))
        observer_bound = True
        parent.bindtags((observer_tag, *parent.bindtags()))
        dialog.bindtags((observer_tag, *dialog.bindtags()))
        dialog.title("Plan Studio export settings")
        dialog.transient(parent)
        dialog.resizable(True, True)
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text=f"Graph: {form.before.graph_kind.value}").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(body, text="Action").grid(row=1, column=0, sticky="w")
        action_text = tk.StringVar(dialog, value=current.value)
        action_box = ttk.Combobox(body, textvariable=action_text, state="readonly",
                                  values=(ExportAction.PACKAGE.value,) if package_mode else tuple(action.value for action in ExportAction))
        action_box.grid(row=1, column=1, columnspan=2, sticky="ew")

        options = ttk.Frame(body)
        options.columnconfigure(1, weight=1)
        options.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=6)
        note = ttk.Label(body, justify="left")
        note.grid(row=3, column=0, columnspan=3, sticky="ew")
        availability = ttk.Label(body, justify="left")
        availability.grid(row=4, column=0, columnspan=3, sticky="ew")
        problem = ttk.Label(body, justify="left")
        problem.grid(row=5, column=0, columnspan=3, sticky="ew")
        buttons = ttk.Frame(body)
        buttons.grid(row=6, column=0, columnspan=3, sticky="e", pady=(8, 0))

        inputs: dict[str, tk.StringVar] = {}

        def capture() -> None:
            if inputs:
                draft[current] = {name: variable.get() for name, variable in inputs.items()}

        def browse(variable: tk.StringVar, field: SettingsField) -> None:
            picked = filedialog.askopenfilename(parent=dialog, title=field.caption,
                                                filetypes=(field.browse, ("All files", "*")))
            if picked and not completed:
                variable.set(picked)

        destination = tk.StringVar(dialog, value=form.before.destination) if package_mode else None

        def pick_folder():
            folder = filedialog.askdirectory(parent=dialog, mustexist=True, title="Empty package folder")
            if folder:
                destination.set(folder)

        def redraw(_event=None) -> None:
            nonlocal current
            capture()
            current = ExportAction(action_text.get())
            for widget in options.winfo_children():
                widget.destroy()
            inputs.clear()
            for row, field in enumerate(fields[current]):
                ttk.Label(options, text=field.caption).grid(row=row, column=0, sticky="w", padx=(0, 6), pady=2)
                variable = tk.StringVar(dialog, value=draft[current][field.name])
                inputs[field.name] = variable
                if field.choices:
                    control = ttk.Combobox(options, textvariable=variable, values=field.choices, state="readonly")
                else:
                    control = ttk.Entry(options, textvariable=variable)
                control.grid(row=row, column=1, sticky="ew", pady=2)
                if field.browse is not None:
                    ttk.Button(options, text="Browse…", command=guarded(lambda v=variable, f=field: browse(v, f))).grid(
                        row=row, column=2, padx=(6, 0), pady=2,
                    )
            if package_mode:
                row = len(fields[current])
                ttk.Label(options, text="Empty destination folder").grid(row=row, column=0, sticky="w")
                ttk.Entry(options, textvariable=destination).grid(row=row, column=1, sticky="ew")
                ttk.Button(options, text="Browse…", command=guarded(pick_folder)).grid(row=row, column=2)
            state = statuses[current]
            note.configure(text=notes[current])
            availability.configure(text=state.message)
            problem.configure(text="")
            apply_button.state(("!disabled",) if state.apply_allowed else ("disabled",))

        def apply(_event=None) -> str:
            nonlocal result
            if not active:
                return "break"
            capture()
            try:
                if package_mode and (current is not ExportAction.PACKAGE or
                                     (publish and not destination.get().strip())):
                    raise ValueError("Choose a destination for Package export.")
                accepted = form.apply(current, draft[current])
                result = replace(accepted, destination=destination.get()) if package_mode else accepted
            except ValueError as exc:
                problem.configure(text=str(exc))
                return "break"
            return complete()

        def cancel(_event=None) -> str:
            return complete()

        def resize(event) -> None:
            wrap = max(120, event.width - 12)
            for label in (note, availability, problem):
                label.configure(wraplength=wrap)

        def activate(event=None) -> None:
            nonlocal active
            if (event is not None and event.widget is not dialog) or active or completed:
                return
            if not parent.winfo_exists() or not parent.winfo_viewable():
                complete()
            elif dialog.winfo_viewable():
                if parent.grab_current() is not None:
                    complete()
                    return
                dialog.grab_set()
                active = True
                action_box.focus_set()
                stop_startup_timer()

        def on_unmap(event) -> None:
            if event.widget is dialog and active:
                complete()

        def on_startup_timeout() -> None:
            nonlocal map_deadline
            map_deadline = None
            activate()
            if not active:
                complete()

        ttk.Button(buttons, text="Cancel", command=guarded(cancel)).pack(side="left", padx=(0, 6))
        apply_button = ttk.Button(buttons, text="Export Package" if publish else "Apply settings", command=guarded(apply))
        apply_button.pack(side="left")
        action_box.bind("<<ComboboxSelected>>", guarded(redraw))
        body.bind("<Configure>", guarded(resize))
        dialog.bind("<Escape>", guarded(cancel))
        dialog.bind("<Control-Return>", guarded(apply))
        dialog.bind("<Map>", guarded(activate))
        dialog.bind("<Visibility>", guarded(activate))
        dialog.bind("<Unmap>", guarded(on_unmap))
        dialog.protocol("WM_DELETE_WINDOW", guarded(cancel))
        redraw()
        map_deadline = parent.after(_MODAL_MAP_TIMEOUT_MS, guarded(on_startup_timeout))
        activate()
        # The timer bounds startup. After activation, any terminal event or
        # callback fault completes this Tcl variable wait; window retirement is
        # independent, and root shutdown cannot force later Tk introspection.
        if not completed:
            parent.wait_variable(terminal)
        if callback_error is not None:
            raise callback_error
        if not completed:
            raise RuntimeError("The settings wait ended without a terminal event.")
        return result
    except BaseException as exc:
        primary = exc
        raise
    finally:
        for retire in (
            stop_startup_timer, release_owned_grab, retire_window,
            lambda: detach_destroy_tag(dialog, dialog_destroyed),
            lambda: detach_destroy_tag(parent, owner_destroyed),
            clear_live_destroy_binding, forget_destroy_command, restore_focus,
        ):
            try:
                retire()
            except tk.TclError as exc:
                cleanup_errors.append(exc)
        if cleanup_errors:
            if primary is None:
                raise cleanup_errors[0]
            primary.add_note("Tk also reported a settings-modal cleanup error.")
