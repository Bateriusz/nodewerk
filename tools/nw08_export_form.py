"""Isolated NW-58 settings dialog and controller.

Applying this form returns a new in-memory snapshot; it does not call
StudioApplication.configure_export, probe tools, read preferences, or
perform an export. The legacy menu and preview configuration remain separate
until a transaction can safely cross that boundary.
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


def show_export_settings(parent, form: ExportSettingsForm) -> SettingsSnapshot | None:
    """Run one isolated form. Return an accepted snapshot or None on cancel."""
    import tkinter as tk
    from tkinter import filedialog, ttk

    dialog = tk.Toplevel(parent)
    dialog.title("Plan Studio export settings")
    dialog.transient(parent)
    dialog.resizable(True, True)
    body = ttk.Frame(dialog, padding=12)
    body.pack(fill="both", expand=True)
    body.columnconfigure(1, weight=1)

    ttk.Label(body, text=f"Graph: {form.before.graph_kind.value}").grid(row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(body, text="Action").grid(row=1, column=0, sticky="w")
    action_text = tk.StringVar(dialog, value=form.before.selected_action.value)
    action_box = ttk.Combobox(body, textvariable=action_text, state="readonly",
                              values=tuple(action.value for action in ExportAction))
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

    draft = {action: form.values(action) for action in ExportAction}
    current = form.before.selected_action
    inputs: dict[str, tk.StringVar] = {}
    result = None

    def capture() -> None:
        if inputs:
            draft[current] = {name: variable.get() for name, variable in inputs.items()}

    def browse(variable: tk.StringVar, field: SettingsField) -> None:
        picked = filedialog.askopenfilename(parent=dialog, title=field.caption,
                                            filetypes=(field.browse, ("All files", "*")))
        if picked:
            variable.set(picked)

    def redraw(_event=None) -> None:
        nonlocal current
        capture()
        current = ExportAction(action_text.get())
        for widget in options.winfo_children():
            widget.destroy()
        inputs.clear()
        for row, field in enumerate(form.fields(current)):
            ttk.Label(options, text=field.caption).grid(row=row, column=0, sticky="w", padx=(0, 6), pady=2)
            variable = tk.StringVar(dialog, value=draft[current][field.name])
            inputs[field.name] = variable
            if field.choices:
                control = ttk.Combobox(options, textvariable=variable, values=field.choices, state="readonly")
            else:
                control = ttk.Entry(options, textvariable=variable)
            control.grid(row=row, column=1, sticky="ew", pady=2)
            if field.browse is not None:
                ttk.Button(options, text="Browse…", command=lambda v=variable, f=field: browse(v, f)).grid(
                    row=row, column=2, padx=(6, 0), pady=2,
                )
        state = form.availability(current)
        note.configure(text=form.media_note(current))
        availability.configure(text=state.message)
        problem.configure(text="")
        apply_button.state(("!disabled",) if state.apply_allowed else ("disabled",))

    def apply(_event=None) -> str:
        nonlocal result
        capture()
        try:
            result = form.apply(current, draft[current])
        except ValueError as exc:
            problem.configure(text=str(exc))
            return "break"
        dialog.destroy()
        return "break"

    def cancel(_event=None) -> str:
        dialog.destroy()
        return "break"

    def resize(event) -> None:
        wrap = max(120, event.width - 12)
        for label in (note, availability, problem):
            label.configure(wraplength=wrap)

    ttk.Button(buttons, text="Cancel", command=cancel).pack(side="left", padx=(0, 6))
    apply_button = ttk.Button(buttons, text="Apply settings", command=apply)
    apply_button.pack(side="left")
    action_box.bind("<<ComboboxSelected>>", redraw)
    body.bind("<Configure>", resize)
    dialog.bind("<Escape>", cancel)
    dialog.bind("<Control-Return>", apply)
    dialog.protocol("WM_DELETE_WINDOW", cancel)
    redraw()
    dialog.wait_visibility()
    dialog.grab_set()
    action_box.focus_set()
    parent.wait_window(dialog)
    return result
