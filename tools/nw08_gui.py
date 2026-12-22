#!/usr/bin/env python3
"""Minimal Tk authoring GUI for ``nodewerk-studio`` (NW-08).

This is deliberately a small editor shell: graph node/connection editing,
parameter and curve inspection, timeline scrubbing, preview, diagnostics,
pass timings, size attribution, undo, selection, layout, and the GPU-cache
budget.  It is authoring-only and never part of the release player closure.

Importing this module does not require a display; ``run_gui`` creates the Tk
root.  Headless tests use :mod:`nw08_studio` instead.
"""

from __future__ import annotations

import json
import math
import os
import queue as queue_module
import struct
import sys
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from nw03_compiler import portable_digest_active  # noqa: E402
from nw08_cache import (  # noqa: E402
    CompletionDecision,
    DeviceLostError,
    GenerationToken,
)
from nw08_editor import CurvePoint, EditResult, EditorError  # noqa: E402
from nw08_film_retime import FilmKeyCatalog, FilmKeyRef  # noqa: E402
from nw08_preview import PreviewError, PreviewFrame, PreviewRecord  # noqa: E402
import nw06_frame_color_source as frame_color_source  # noqa: E402
from nw08_studio import DEFAULT_GPU_CACHE_BUDGET, StudioApplication  # noqa: E402


def frame_to_ppm(
    frame: PreviewFrame, *, max_width: int = 480, max_height: int = 270
) -> bytes | None:
    """Convert a captured RGBA32F frame into a displayable PPM P6 image.

    Returns ``None`` when the frame carries no captured pixels (the
    deterministic contract/reference backend produces no real pixels).  The
    conversion is nearest-neighbour and only for display; it never feeds back
    into semantic identity or export.
    """
    data = frame.image_data
    if not data or frame.width <= 0 or frame.height <= 0:
        return None
    expected = frame.width * frame.height * 16
    if len(data) != expected:
        return None
    step = max(
        1,
        int(
            math.ceil(
                max(
                    frame.width / max(1, max_width),
                    frame.height / max(1, max_height),
                )
            )
        ),
    )
    out_width = max(1, frame.width // step)
    out_height = max(1, frame.height // step)
    row = bytearray()
    rows: list[bytes] = []
    for y in range(0, out_height * step, step):
        row.clear()
        base = y * frame.width * 16
        for x in range(0, out_width * step, step):
            offset = base + x * 16
            values = []
            for channel in range(3):
                (value,) = struct.unpack_from("<f", data, offset + channel * 4)
                if not math.isfinite(value):
                    value = 0.0
                values.append(max(0, min(255, int(round(value * 255.0)))))
            row.extend(values)
        rows.append(bytes(row))
    header = f"P6\n{out_width} {out_height}\n255\n".encode("ascii")
    return header + b"".join(rows)


@dataclass(frozen=True)
class PreviewOutcome:
    token: GenerationToken
    decision: CompletionDecision | None
    accepted: bool
    record: PreviewRecord | None
    error: str = ""

    @property
    def frame(self) -> PreviewFrame | None:
        return self.record.frame if self.record else None


_hosted_preview_workers = ContextVar("nw08-hosted-preview-workers", default=None)


@contextmanager
def _joined_hosted_preview_workers():
    """Drain all workers using a scoped native helper before its cleanup."""
    workers = []
    binding = _hosted_preview_workers.set(workers)
    try:
        yield
    finally:
        _hosted_preview_workers.reset(binding)
        # busy/latest are not sufficient: superseded jobs may still be
        # finishing an in-flight compiler or runtime operation.
        try:
            for dispatcher in dict.fromkeys(dispatcher for dispatcher, _ in workers):
                dispatcher.cancel()
        finally:
            for _, thread in workers:
                thread.join()


class PreviewDispatcher:
    """Run preview compilation/rendering off the Tk event thread.

    Only the latest requested generation may be installed.  A stale, failed,
    cancelled, or device-epoch-obsolete completion is reported with
    ``accepted=False`` and never replaces the last valid preview.  The GUI
    drains outcomes from the Tk thread (``root.after``) and performs all widget
    updates there.
    """

    def __init__(self, application: StudioApplication):
        self.application = application
        self._lock = threading.Lock()
        self._results: queue_module.Queue[PreviewOutcome] = queue_module.Queue()
        self._latest: GenerationToken | None = None
        self._thread: threading.Thread | None = None
        self._serial = 0

    @property
    def busy(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def latest_token(self) -> GenerationToken | None:
        return self._latest

    def request(self, tick: int | None = None) -> GenerationToken | None:
        if portable_digest_active() and _hosted_preview_workers.get() is None:
            raise RuntimeError("portable Studio preview requires a joined worker scope")
        with self._lock:
            frame_color_source.refuse_consumer(self.application.session.document, PreviewError)
            if self._latest is not None:
                self.application.cancel_preview(self._latest)
            try:
                token = self.application.submit_preview(tick)
            except DeviceLostError:
                self._latest = None
                return None
            self._latest = token
            self._serial += 1
            serial = self._serial
            workers = _hosted_preview_workers.get()
            target, args = self._work, (token, serial)
            if workers is not None:
                target, args = copy_context().run, (target, *args)
            self._thread = threading.Thread(
                target=target,
                args=args,
                name=f"nw08-preview-{token.job_id}",
                daemon=True,
            )
            self._thread.start()
            if workers is not None:
                workers.append((self, self._thread))
            return token

    def cancel(self) -> bool:
        with self._lock:
            token = self._latest
            self._latest = None
            self._serial += 1
            if token is None:
                return False
            return self.application.cancel_preview(token)

    def _work(self, token: GenerationToken, serial: int) -> None:
        try:
            decision = self.application.pipeline.execute(token)
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            self._results.put(
                PreviewOutcome(
                    token=token,
                    decision=None,
                    accepted=False,
                    record=None,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            return
        record = self.application.pipeline.last_valid_preview
        accepted = bool(
            decision.accepted
            and record is not None
            and record.token.job_id == token.job_id
        )
        # A runtime session may create a new device while servicing this job;
        # the installed record then carries the rebound epoch.  Validate and
        # report that actual token rather than the pre-execution one.
        effective = (
            record.token
            if record is not None and record.token.job_id == token.job_id
            else token
        )
        self._results.put(
            PreviewOutcome(
                token=effective,
                decision=decision,
                accepted=accepted,
                record=record,
            )
        )

    def drain(self) -> list[PreviewOutcome]:
        outcomes: list[PreviewOutcome] = []
        while True:
            try:
                outcomes.append(self._results.get_nowait())
            except queue_module.Empty:
                break
        return outcomes

    def install_latest(self, outcomes: list[PreviewOutcome]) -> PreviewOutcome | None:
        """Select the newest outcome that is still valid for this generation."""
        latest = self._latest
        pipeline = self.application.pipeline
        selected: PreviewOutcome | None = None
        for outcome in outcomes:
            if latest is None or outcome.token.job_id != latest.job_id:
                continue
            if outcome.token.snapshot_generation != pipeline.queue.snapshot_generation:
                continue
            if outcome.token.device_epoch != pipeline.device.epoch:
                continue
            selected = outcome
        return selected


class GuiActions:
    """Headless action layer shared by the Tk view and integration checks.

    Every interactive menu/button operation is implemented here and the Tk
    widgets are thin delegations.  Windows integration therefore exercises the
    same export/preview/edit code paths as the GUI instead of a parallel
    controller.
    """

    def __init__(self, application: StudioApplication):
        self.application = application
        self.dispatcher = PreviewDispatcher(application)

    def export_to(
        self,
        directory: str | os.PathLike[str],
        **kwargs: Any,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {
            "dxc_executable": self.application.dxc_executable or None,
            "cache_dir": self.application.cache_dir or None,
            "optimization": self.application.optimization,
        }
        options.update(kwargs)
        return self.application.export_report(directory, **options)

    def set_parameter(self, node_id: str, name: str, value: Any):
        return self.application.set_parameter(node_id, name, value)

    def connect(
        self, target_node: str, target_port: str, source_node: str, source_port: str
    ):
        return self.application.connect(
            target_node, target_port, source_node, source_port
        )

    def disconnect(self, target_node: str, target_port: str):
        return self.application.disconnect(target_node, target_port)

    def film_key_catalog(self, node_id: str) -> FilmKeyCatalog:
        return self.application.film_key_catalog(node_id)

    def retime_film_keys(self, catalog: FilmKeyCatalog, keys: Sequence[FilmKeyRef],
                        offset_ticks: int) -> EditResult:
        return self.application.retime_film_keys(catalog, keys, offset_ticks)

    def add_curve_key(self, node_id: str, tick: int, value: float):
        return self.application.add_curve_key(node_id, tick, value)

    def scrub(self, tick: int):
        return self.application.scrub(tick)

    def reinitialize_device(self):
        return self.application.reinitialize_device()

    def close(self) -> None:
        self.dispatcher.cancel()


class CurveEditorBinding:
    """Headless curve-keyframe controller used by the GUI.

    Keeping this binding outside the Tk widgets makes the exact GUI editing
    path testable without a display: every operation delegates to
    :class:`StudioApplication`, which in turn uses the canonical
    ``GraphEditorSession.set_curve_points`` / ``keys`` parameter path.
    """

    def __init__(self, application: StudioApplication):
        self.application = application

    def supports(self, node_id: str | None) -> bool:
        if not node_id or node_id not in self.application.session.node_ids:
            return False
        return "keys" in self.application.session.parameter_names(node_id)

    def points(self, node_id: str) -> tuple[CurvePoint, ...]:
        return self.application.session.curve_points(node_id)

    def add(self, node_id: str, tick: int, value: float):
        return self.application.add_curve_key(node_id, int(tick), float(value))

    def update(
        self,
        node_id: str,
        old_tick: int,
        new_tick: int,
        value: float | None = None,
    ):
        return self.application.move_curve_key(
            node_id, int(old_tick), int(new_tick), value
        )

    def remove(self, node_id: str, tick: int):
        return self.application.remove_curve_key(node_id, int(tick))


class FilmRetimeDialog:
    """Select exact rows across object tracks, then submit one Studio edit."""

    def __init__(self, parent: Any, catalog: FilmKeyCatalog,
                 submit: Callable[[FilmKeyCatalog, Sequence[FilmKeyRef], int], EditResult],
                 on_apply: Callable[[EditResult, int], None]):
        import tkinter as tk
        from tkinter import ttk

        self.submit = submit
        self.catalog = catalog
        self.on_apply = on_apply
        self.window = tk.Toplevel(parent)
        self.window.title("Retime Film Keys")
        self.window.transient(parent)
        self.window.bind("<Escape>", lambda _event: self.window.destroy())
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(1, weight=1)
        note = (f"Action ticks 0–{catalog.duration_ticks}. Use Ctrl or Shift to select exact rows."
                " Only position and rotation are editable here.")
        if catalog.ambiguous:
            note += f" {len(catalog.ambiguous)} duplicate-tick identities are omitted."
        ttk.Label(self.window, text=note, wraplength=650).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=10, pady=8)
        self.keys = ttk.Treeview(self.window, columns=("tick", "object", "channel"),
                                 show="headings", selectmode="extended", height=16)
        for column, label, width in (("tick", "Action tick", 100), ("object", "Object ID", 240),
                                     ("channel", "Track", 160)):
            self.keys.heading(column, text=label)
            self.keys.column(column, width=width, stretch=column == "object")
        self._refs = {str(i): ref for i, ref in enumerate(
            sorted(catalog.keys, key=lambda ref: (ref.tick, ref.object_id, ref.channel)))}
        for iid, ref in self._refs.items():
            self.keys.insert("", "end", iid=iid, values=(ref.tick, ref.object_id, ref.channel))
        scroll = ttk.Scrollbar(self.window, orient="vertical", command=self.keys.yview)
        self.keys.configure(yscrollcommand=scroll.set)
        self.keys.grid(row=1, column=0, sticky="nsew", padx=(10, 0))
        scroll.grid(row=1, column=1, sticky="ns", padx=(0, 10))
        controls = ttk.Frame(self.window)
        controls.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=8)
        ttk.Label(controls, text="Signed tick offset").pack(side="left")
        self.offset = ttk.Entry(controls, width=14)
        self.offset.pack(side="left", padx=8)
        self.offset.bind("<Return>", lambda _event: self.apply())
        self.apply_button = ttk.Button(controls, text="Retime Selection", command=self.apply)
        self.apply_button.pack(side="left")
        ttk.Button(controls, text="Cancel", command=self.window.destroy).pack(side="right")
        self.error = ttk.Label(self.window, wraplength=650)
        self.error.grid(row=3, column=0, columnspan=2, sticky="w", padx=10)
        self.keys.focus_set()

    def apply(self) -> None:
        try:
            offset = int(self.offset.get(), 10)
        except ValueError:
            self.error.configure(text="Enter a signed integer tick offset, for example +2000.")
            return
        refs = tuple(self._refs[iid] for iid in self.keys.selection())
        try:
            result = self.submit(self.catalog, refs, offset)
        except EditorError as exc:
            self.error.configure(text=str(exc))
            return
        if not result.valid:
            self.error.configure(text=result.message)
            return
        self.window.destroy()
        self.on_apply(result, len(refs))


def _canvas_pixel(value) -> int:
    from fractions import Fraction

    # Tk 8.6 RoundCoord (tkCanvUtil.c): nearest integer, ties away
    # from zero. Do this once with exact rational canvas coordinates.
    half = Fraction(1, 2)
    return math.floor(value + half) if value >= 0 else math.ceil(value - half)


@dataclass(frozen=True)
class _GraphCanvasView:
    session: Any
    document: Any
    geometry: Any
    pixel_rectangles: dict[str, tuple[int, int, int, int]]
    width: int
    height: int


@dataclass(frozen=True)
class _GraphCanvasDrag:
    view: _GraphCanvasView
    node_id: str
    x: Any
    y: Any


def _developer_notes(app, env):
    """Report cached Studio facts and activation hints only. Never resolve PATH or launch tools."""
    target = env.get("VSCMD_ARG_TGT_ARCH", "").lower()
    if not target:
        activation = "x64 activation not recorded. Open an x64 developer prompt."
    elif target != "x64":
        activation = "Wrong developer target. Activate x64."
    else:
        activation = "x64 target declared. Installation and versions unverified."
    compiler = ("VC tools configured. Pinned clang-cl version unknown."
                if env.get("VCToolsInstallDir") else "VC tools configuration missing. Compiler installation unknown.")
    linker = ("PortableGit link.exe is not the MSVC linker. Check the pinned linker configuration."
              if "portablegit" in env.get("PATH", "").lower() else
              "Linker identity unknown. Verify the pinned linker in the developer prompt.")
    sdk = ("Windows SDK configured. Version unverified." if env.get("WindowsSdkDir") and
           env.get("WindowsSDKVersion") else "Windows SDK configuration incomplete.")
    cached = getattr(getattr(app, "pipeline", None), "toolchain", None)
    version = getattr(cached, "dxc_version", "")
    if not getattr(app, "dxc_executable", ""):
        dxc = "DXC path missing. Use Studio's bundled DXC."
    elif version in ("", "unknown", "unavailable", None):
        dxc = "DXC configured but its version is unavailable."
    elif version not in ("1.8.2407", "1.8.2407.7", "1.8.2407.12"):
        dxc = "Cached DXC version differs from the 1.8.2407 pin. Check bundled DXC."
    else:
        dxc = "Configured DXC matches the cached version pin only."
    return [activation, compiler, linker, sdk, dxc,
            "NW-02 helper identity unknown. Verify the canonical helper in the development checkout."]


class StudioWindow:
    """Interactive editor window over :class:`StudioApplication`."""

    def __init__(self, root: Any, application: StudioApplication):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.application = application
        self._graph_view = None
        self._graph_drag = None
        self.curve_editor = CurveEditorBinding(application)
        self.dispatcher = PreviewDispatcher(application)
        self.actions = GuiActions(application)
        self._preview_photo: Any = None
        self._audio_playing = False
        self._audio_pending = None
        self._build()
        self.refresh()
        self._schedule_preview_poll()

    # -- construction -----------------------------------------------------
    def _build_file_menu(self, menubar: Any) -> None:
        file_menu = self.tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="New NW-07 Proof", command=self.new_proof)
        file_menu.add_command(label="Open…", command=self.open_graph)
        file_menu.add_command(label="Save As…", command=self.save_graph)
        file_menu.add_command(label="Export Settings…", command=self.edit_export_settings)
        file_menu.add_command(label="Export…", command=self.export)
        file_menu.add_command(label="EXE export availability…", command=self.show_exe_export_availability)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=file_menu)

    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        self.root.title("Nodewerk Studio — NW-08 Authoring")
        self.root.geometry("1280x820")
        menubar = tk.Menu(self.root)
        self._build_file_menu(menubar)
        edit_menu = tk.Menu(menubar, tearoff=False)
        edit_menu.add_command(label="Undo", command=self.undo)
        edit_menu.add_command(label="Redo", command=self.redo)
        edit_menu.add_command(label="Retime Film Keys…", command=self.retime_film_keys)
        edit_menu.add_command(label="Film resource budgets…", command=self.edit_film_budgets)
        edit_menu.add_command(label="Audio score budgets…", command=self.edit_score_budget)
        menubar.add_cascade(label="Edit", menu=edit_menu)
        self.root.config(menu=menubar)

        outer = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        outer.pack(fill=tk.BOTH, expand=True)
        graph_frame = ttk.Frame(outer)
        inspector = ttk.Frame(outer)
        outer.add(graph_frame, weight=3)
        outer.add(inspector, weight=2)

        graph_controls = ttk.Frame(graph_frame)
        graph_controls.pack(fill=tk.X)
        ttk.Button(graph_controls, text="Center selected", command=self.center_graph_selection).pack(side=tk.LEFT)
        self._graph_status = ttk.Label(graph_controls, text="")
        self._graph_status.pack(side=tk.LEFT, padx=8)

        graph_view = ttk.Frame(graph_frame)
        graph_view.pack(fill=tk.BOTH, expand=True)
        graph_view.rowconfigure(0, weight=1)
        graph_view.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(graph_view, background="#111827", highlightthickness=0)
        horizontal = ttk.Scrollbar(graph_view, orient=tk.HORIZONTAL, command=self.canvas.xview)
        vertical = ttk.Scrollbar(graph_view, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        horizontal.grid(row=1, column=0, sticky="ew")
        vertical.grid(row=0, column=1, sticky="ns")
        self.canvas.bind("<ButtonPress-1>", self._canvas_press)
        self.canvas.bind("<B1-Motion>", self._canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._canvas_release)
        self.canvas.bind("<Configure>", lambda _event: self.refresh_graph())

        timeline_frame = ttk.Frame(graph_frame)
        timeline_frame.pack(fill=tk.X)
        ttk.Label(timeline_frame, text="Timeline").pack(side=tk.LEFT)
        duration = self.application.session.last_drawable_tick()
        self.timeline = tk.Scale(
            timeline_frame,
            from_=0,
            to=960_000 if duration is None else duration,
            orient=tk.HORIZONTAL,
            resolution=800,
            command=self._on_timeline,
            length=700,
        )
        self.timeline.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.tick_label = ttk.Label(timeline_frame, text="tick 0")
        self.tick_label.pack(side=tk.LEFT)
        ttk.Button(timeline_frame, text="Play audio", command=self.play_audio).pack(side=tk.LEFT)
        ttk.Button(timeline_frame, text="Stop", command=self.stop_audio).pack(side=tk.LEFT)

        notebook = ttk.Notebook(inspector)
        notebook.pack(fill=tk.BOTH, expand=True)
        self.inspector_tab = ttk.Frame(notebook)
        self.preview_tab = ttk.Frame(notebook)
        self.diagnostics_tab = ttk.Frame(notebook)
        self.timings_tab = ttk.Frame(notebook)
        self.size_tab = ttk.Frame(notebook)
        self.state_tab = ttk.Frame(notebook)
        notebook.add(self.inspector_tab, text="Inspector")
        notebook.add(self.preview_tab, text="Preview")
        notebook.add(self.diagnostics_tab, text="Diagnostics")
        notebook.add(self.timings_tab, text="Timings")
        notebook.add(self.size_tab, text="Size")
        notebook.add(self.state_tab, text="State")

        self.preview_label = ttk.Label(
            self.preview_tab,
            text="no preview yet",
            anchor="center",
            justify="center",
        )
        self.preview_label.pack(fill=tk.BOTH, expand=True)

        ttk.Label(self.inspector_tab, text="Nodes (select to inspect)").pack(anchor="w")
        self.node_list = tk.Listbox(self.inspector_tab, height=10, exportselection=False)
        self.node_list.pack(fill=tk.X)
        self.node_list.bind("<<ListboxSelect>>", self._on_node_select)
        ttk.Label(self.inspector_tab, text="Parameters (double-click to edit)").pack(
            anchor="w"
        )
        self.parameter_list = tk.Listbox(self.inspector_tab, height=10)
        self.parameter_list.pack(fill=tk.BOTH, expand=True)
        self.parameter_list.bind("<Double-Button-1>", self._edit_parameter)

        curve_frame = ttk.LabelFrame(
            self.inspector_tab, text="Curve keyframes (keys parameter)"
        )
        curve_frame.pack(fill=tk.X, pady=4)
        self.curve_list = tk.Listbox(curve_frame, height=5, exportselection=False)
        self.curve_list.pack(fill=tk.X)
        self.curve_list.bind("<<ListboxSelect>>", self._on_curve_select)
        curve_form = ttk.Frame(curve_frame)
        curve_form.pack(fill=tk.X)
        self.curve_tick_entry = ttk.Entry(curve_form, width=12)
        self.curve_value_entry = ttk.Entry(curve_form, width=12)
        ttk.Label(curve_form, text="tick").pack(side=tk.LEFT)
        self.curve_tick_entry.pack(side=tk.LEFT)
        ttk.Label(curve_form, text="value").pack(side=tk.LEFT)
        self.curve_value_entry.pack(side=tk.LEFT)
        ttk.Button(curve_form, text="Add", command=self.add_curve_key).pack(
            side=tk.LEFT
        )
        ttk.Button(curve_form, text="Update", command=self.update_curve_key).pack(
            side=tk.LEFT
        )
        ttk.Button(curve_form, text="Delete", command=self.delete_curve_key).pack(
            side=tk.LEFT
        )

        connection = ttk.LabelFrame(self.inspector_tab, text="Connection")
        connection.pack(fill=tk.X, pady=4)
        self.source_entry = ttk.Entry(connection)
        self.target_entry = ttk.Entry(connection)
        self.source_port_entry = ttk.Entry(connection, width=10)
        self.target_port_entry = ttk.Entry(connection, width=10)
        ttk.Label(connection, text="source").grid(row=0, column=0, sticky="w")
        self.source_entry.grid(row=0, column=1, sticky="ew")
        ttk.Label(connection, text="port").grid(row=0, column=2)
        self.source_port_entry.grid(row=0, column=3)
        ttk.Label(connection, text="target").grid(row=1, column=0, sticky="w")
        self.target_entry.grid(row=1, column=1, sticky="ew")
        ttk.Label(connection, text="port").grid(row=1, column=2)
        self.target_port_entry.grid(row=1, column=3)
        ttk.Button(connection, text="Connect", command=self.connect).grid(
            row=2, column=1, sticky="ew"
        )
        ttk.Button(connection, text="Disconnect", command=self.disconnect).grid(
            row=2, column=3, sticky="ew"
        )

        self.diagnostics_list = tk.Listbox(self.diagnostics_tab)
        self.diagnostics_list.pack(fill=tk.BOTH, expand=True)
        self.diagnostics_list.bind("<<ListboxSelect>>", self._on_diagnostic_select)

        self.timings_list = tk.Listbox(self.timings_tab)
        self.timings_list.pack(fill=tk.BOTH, expand=True)
        self.size_list = tk.Listbox(self.size_tab)
        self.size_list.pack(fill=tk.BOTH, expand=True)

        budget_frame = ttk.LabelFrame(self.state_tab, text="GPU cache budget (bytes)")
        budget_frame.pack(fill=tk.X, pady=4)
        self.budget_entry = ttk.Entry(budget_frame)
        self.budget_entry.insert(
            0, str(self.application.gpu_cache_budget_bytes)
        )
        self.budget_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(budget_frame, text="Apply", command=self.apply_budget).pack(
            side=tk.LEFT
        )
        self.state_text = tk.Text(self.state_tab, height=18)
        self.state_text.pack(fill=tk.BOTH, expand=True)

        controls = ttk.Frame(self.root)
        controls.pack(fill=tk.X)
        ttk.Button(controls, text="Preview", command=self.preview).pack(side=tk.LEFT)
        ttk.Button(controls, text="Cancel Preview", command=self.cancel_preview).pack(
            side=tk.LEFT
        )
        ttk.Button(
            controls, text="Reinitialize Device", command=self.reinitialize_device
        ).pack(side=tk.LEFT)
        ttk.Button(controls, text="Undo", command=self.undo).pack(side=tk.LEFT)
        ttk.Button(controls, text="Redo", command=self.redo).pack(side=tk.LEFT)
        ttk.Button(controls, text="Export…", command=self.export).pack(side=tk.LEFT)
        self.status = ttk.Label(controls, text="ready")
        self.status.pack(side=tk.LEFT, padx=8)

    # -- refresh ----------------------------------------------------------
    def _selected_node(self) -> str | None:
        selection = self.node_list.curselection()
        if not selection:
            return None
        return self.node_list.get(selection[0])

    def _sync_node_list(self) -> None:
        current = self._selected_node()
        self.node_list.delete(0, self.tk.END)
        for node_id in self.application.session.node_ids:
            self.node_list.insert(self.tk.END, node_id)
        if current:
            try:
                index = list(self.application.session.node_ids).index(current)
                self.node_list.selection_set(index)
            except ValueError:
                pass

    def select_node_if_present(self, node_id: str) -> bool:
        """Select ``node_id`` in the inspector list (used by integration)."""
        try:
            index = list(self.application.session.node_ids).index(node_id)
        except ValueError:
            return False
        self.node_list.selection_clear(0, self.tk.END)
        self.node_list.selection_set(index)
        self.node_list.activate(index)
        self._on_node_select()
        return True

    def _sync_timeline_extent(self) -> None:
        # File → Open, edits to clip/coda duration, and Undo reuse this window.
        # Do not keep the range of the first graph opened at startup.
        from nw20_composition import is_composition
        session = self.application.session
        endpoint = session.last_drawable_tick()
        end = 960_000 if endpoint is None else endpoint
        composition = is_composition(session.document)
        resolution = 1 if composition else 800
        if float(self.timeline.cget("to")) != end or float(self.timeline.cget("resolution")) != resolution:
            self.timeline.configure(to=end, resolution=resolution)
        if composition and self.timeline.get() != session.timeline_tick:
            self.timeline.set(session.timeline_tick)

    def refresh(self) -> None:
        self._sync_timeline_extent()
        self._sync_node_list()
        self.refresh_parameters()
        self.refresh_curve()
        self.refresh_graph()
        self.refresh_diagnostics()
        self.refresh_timings()
        self.refresh_size()
        self.refresh_preview_image()
        self.refresh_state()
        session = self.application.session
        self.status.configure(
            text=(
                f"snapshot {session.snapshot_generation} · "
                f"{session.semantic_digest[:22]}… · "
                f"undo={session.can_undo} redo={session.can_redo}"
            )
        )
        self.tick_label.configure(text=f"tick {session.timeline_tick}")

    def refresh_parameters(self) -> None:
        self.parameter_list.delete(0, self.tk.END)
        node_id = self._selected_node()
        if not node_id:
            return
        for name in self.application.session.parameter_names(node_id):
            value = " ".join(self.application.session.parameter(node_id, name))
            self.parameter_list.insert(self.tk.END, f"{name} = {value}")

    def refresh_curve(self) -> None:
        self.curve_list.delete(0, self.tk.END)
        node_id = self._selected_node()
        if not self.curve_editor.supports(node_id):
            return
        for point in self.curve_editor.points(node_id):
            self.curve_list.insert(self.tk.END, f"{point.tick}: {point.value:g}")

    def _on_curve_select(self, _event: Any = None) -> None:
        selection = self.curve_list.curselection()
        node_id = self._selected_node()
        if not selection or not self.curve_editor.supports(node_id):
            return
        point = self.curve_editor.points(node_id)[selection[0]]
        self.curve_tick_entry.delete(0, self.tk.END)
        self.curve_tick_entry.insert(0, str(point.tick))
        self.curve_value_entry.delete(0, self.tk.END)
        self.curve_value_entry.insert(0, format(point.value, ".17g"))

    def _curve_selection_point(self) -> CurvePoint | None:
        selection = self.curve_list.curselection()
        node_id = self._selected_node()
        if not selection or not self.curve_editor.supports(node_id):
            return None
        points = self.curve_editor.points(node_id)
        if selection[0] >= len(points):
            return None
        return points[selection[0]]

    def add_curve_key(self) -> None:
        node_id = self._selected_node()
        if not self.curve_editor.supports(node_id):
            self.status.configure(text="select a node with a keys curve")
            return
        try:
            result = self.curve_editor.add(
                node_id,
                int(self.curve_tick_entry.get()),
                float(self.curve_value_entry.get()),
            )
        except (EditorError, ValueError) as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def update_curve_key(self) -> None:
        node_id = self._selected_node()
        point = self._curve_selection_point()
        if not node_id or point is None:
            self.status.configure(text="select a curve key to update")
            return
        try:
            result = self.curve_editor.update(
                node_id,
                point.tick,
                int(self.curve_tick_entry.get()),
                float(self.curve_value_entry.get()),
            )
        except (EditorError, ValueError) as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def delete_curve_key(self) -> None:
        node_id = self._selected_node()
        point = self._curve_selection_point()
        if not node_id or point is None:
            self.status.configure(text="select a curve key to delete")
            return
        try:
            result = self.curve_editor.remove(node_id, point.tick)
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def _canvas_size_for(self, geometry) -> tuple[int, int]:
        # Tk 8.6 stores scroll bounds and viewport origins as C ints
        # (generic/tkCanvas.h). Translate the world bounds to zero for display
        # and leave room for the viewport. Never clamp a persisted coordinate.
        bounds = geometry.scroll_region
        width = math.ceil(bounds.right - bounds.left)
        height = math.ceil(bounds.bottom - bounds.top)
        limit = (1 << 31) - 1
        if width + self.canvas.winfo_width() > limit or height + self.canvas.winfo_height() > limit:
            raise ValueError("Graph is too wide or tall for the Tk canvas; saved positions are unchanged.")
        return width, height

    def refresh_graph(self) -> None:
        from fractions import Fraction

        from nw08_graph_layout import resolve_layout

        session = self.application.session
        previous = self._graph_view
        self.canvas.delete("all")
        try:
            geometry = resolve_layout(session.node_ids, session.layout())
            width, height = self._canvas_size_for(geometry)
        except (ValueError, OverflowError) as exc:
            self._graph_view = self._graph_drag = None
            self.canvas.configure(scrollregion="")
            self._graph_status.configure(text=str(exc))
            return

        bounds = geometry.scroll_region
        same_session = previous is not None and previous.session is session
        same_geometry = (same_session and previous.document is session.document
                         and previous.geometry == geometry)
        if not same_geometry:
            self._graph_drag = None
        if same_session:
            old_bounds = previous.geometry.scroll_region
            left = old_bounds.left + Fraction(self.canvas.canvasx(0))
            top = old_bounds.top + Fraction(self.canvas.canvasy(0))
        else:
            left, top = bounds.left, bounds.top
        if not same_geometry:
            pixels = {
                node_id: (_canvas_pixel(rect.left - bounds.left), _canvas_pixel(rect.top - bounds.top),
                          _canvas_pixel(rect.right - bounds.left), _canvas_pixel(rect.bottom - bounds.top))
                for node_id, rect in geometry.rectangles.items()
            }
            self._graph_view = _GraphCanvasView(session, session.document, geometry, pixels, width, height)
        self._graph_status.configure(text="")
        self.canvas.configure(scrollregion=(0, 0, width, height))
        if not same_session or (old_bounds.left, old_bounds.top) != (bounds.left, bounds.top):
            # Limit only the viewport fraction, not world geometry. A previous
            # view can be arbitrarily far from the new compact world bounds.
            self.canvas.xview_moveto(float(min(1, max(0, (left - bounds.left) / width))))
            self.canvas.yview_moveto(float(min(1, max(0, (top - bounds.top) / height))))

        # Drawing and hit testing share the same integer canvas pixels. The
        # exact world model remains separate for dragging and persistence.
        positions = self._graph_view.pixel_rectangles
        for connection in session.connections():
            source = positions.get(connection["source_node"])
            target = positions.get(connection["target_node"])
            if source is not None and target is not None:
                self.canvas.create_line(source[2], (source[1] + source[3]) / 2,
                                        target[0], (target[1] + target[3]) / 2,
                                        fill="#64748b", arrow=self.tk.LAST)

        selection = set(session.selection)
        for node_id in geometry.draw_order:
            node = session.node(node_id)
            x, y, right, bottom = positions[node_id]
            fill = "#1d4ed8" if node_id in selection else "#1f2937"
            tags = (f"node:{node_id}",)
            self.canvas.create_rectangle(x, y, right, bottom, fill=fill, outline="#93c5fd", tags=tags)
            self.canvas.create_text(x + 8, y + 8, anchor="nw", fill="#e5e7eb", text=node_id, tags=tags)
            self.canvas.create_text(x + 8, y + 28, anchor="nw", fill="#94a3b8",
                                    text=node.operator_id, tags=tags)

    def center_graph_selection(self) -> None:
        view = self._active_graph_view()
        if view is None:
            return
        selected = view.session.selection
        rect = view.pixel_rectangles.get(selected[0]) if selected else None
        if rect is None:
            return
        left = (rect[0] + rect[2] - self.canvas.winfo_width()) / 2
        top = (rect[1] + rect[3] - self.canvas.winfo_height()) / 2
        self.canvas.xview_moveto(float(left / view.width))
        self.canvas.yview_moveto(float(top / view.height))

    def refresh_diagnostics(self) -> None:
        self.diagnostics_list.delete(0, self.tk.END)
        for diagnostic in self.application.pipeline.last_diagnostics:
            source = diagnostic.get("source") or {}
            location = source.get("file", "")
            if source.get("line"):
                location += f":{source['line']}"
            self.diagnostics_list.insert(
                self.tk.END,
                f"{diagnostic.get('code', 'diagnostic')}: {diagnostic.get('message', '')} [{location}]",
            )

    def refresh_timings(self) -> None:
        self.timings_list.delete(0, self.tk.END)
        record = self.application.pipeline.last_valid_preview
        if record is None:
            self.timings_list.insert(self.tk.END, "no preview yet")
            return
        for timing in record.frame.pass_timings.timings:
            if not timing.available:
                self.timings_list.insert(
                    self.tk.END,
                    f"{timing.name}: unavailable (not measured)",
                )
                continue
            suffix = "" if timing.counts_toward_total else " [nested]"
            self.timings_list.insert(
                self.tk.END,
                f"{timing.name}: {timing.milliseconds:.3f} ms "
                f"({timing.kind}){suffix}",
            )
        self.timings_list.insert(
            self.tk.END,
            f"total: {record.frame.pass_timings.total_milliseconds:.3f} ms",
        )

    def refresh_preview_image(self) -> None:
        frame = self.application.pipeline.last_valid_frame
        if frame is None:
            self.preview_label.configure(
                text="no preview yet", image=""
            )
            self._preview_photo = None
            self._preview_image_sha = ""
            return
        if (
            self._preview_photo is not None
            and getattr(self, "_preview_image_sha", "") == frame.image_sha256
        ):
            return
        ppm = frame_to_ppm(frame)
        if ppm is None:
            self.preview_label.configure(
                image="",
                text=(
                    "no captured pixels\n"
                    f"backend: {frame.backend}\n"
                    f"execution: {frame.execution_kind}"
                ),
            )
            self._preview_photo = None
            self._preview_image_sha = ""
            return
        try:
            # Tk 8.6 normally accepts binary PPM bytes directly.  Some Windows
            # builds route -data through Tcl's string conversion and reject
            # otherwise-valid P6 payloads containing NUL bytes.  Keep the
            # zero-copy path first, then fall back to a short-lived binary PPM
            # file; PhotoImage eagerly loads the file, so it can be removed
            # immediately after construction.
            photo = self.tk.PhotoImage(master=self.root, data=ppm, format="ppm")
        except Exception:
            temporary: Path | None = None
            try:
                fd, raw_path = tempfile.mkstemp(
                    prefix=".nw08-preview-", suffix=".ppm"
                )
                temporary = Path(raw_path)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(ppm)
                    stream.flush()
                photo = self.tk.PhotoImage(master=self.root, file=str(temporary))
            except Exception as exc:  # pragma: no cover - Tk build without PPM support
                self._preview_decode_error = str(exc)
                self.preview_label.configure(
                    image="",
                    text="captured frame could not be decoded for display",
                )
                self._preview_photo = None
                self._preview_image_sha = ""
                return
            finally:
                if temporary is not None:
                    try:
                        temporary.unlink()
                    except OSError:
                        pass
        self._preview_photo = photo
        self._preview_decode_error = ""
        self._preview_image_sha = frame.image_sha256
        self.preview_label.configure(image=photo, text="")

    def refresh_size(self) -> None:
        self.size_list.delete(0, self.tk.END)
        attribution = (
            self.application.pipeline.last_valid_frame.size_attribution
            if self.application.pipeline.last_valid_frame
            else None
        )
        if not attribution:
            self.size_list.insert(
                self.tk.END, "CPU size attribution (no preview frame yet)"
            )
            attribution = self.application.report()["size_attribution"]
        if not attribution.get("available", False):
            self.size_list.insert(self.tk.END, str(attribution.get("reason", "unavailable")))
            return
        for name, value in attribution.get("pass_attribution", {}).items():
            self.size_list.insert(self.tk.END, f"{name}: {value} bytes")
        self.size_list.insert(
            self.tk.END,
            f"resident payload: {attribution.get('resident_payload_bytes', 0)} bytes",
        )

    def refresh_state(self) -> None:
        self.state_text.delete("1.0", self.tk.END)
        self.state_text.insert(
            "1.0", json.dumps(self.application.report(), indent=2, sort_keys=True)
        )

    # -- actions ----------------------------------------------------------
    def _on_node_select(self, _event: Any = None) -> None:
        node_id = self._selected_node()
        if node_id:
            self.application.select(node_id)
            self.refresh_parameters()
            self.refresh_curve()
            self.refresh_graph()

    def _edit_parameter(self, _event: Any = None) -> None:
        selection = self.parameter_list.curselection()
        node_id = self._selected_node()
        if not selection or not node_id:
            return
        text = self.parameter_list.get(selection[0])
        name = text.split("=", 1)[0].strip()
        current = " ".join(self.application.session.parameter(node_id, name))
        from tkinter import simpledialog

        value = simpledialog.askstring(
            "Edit parameter", f"{node_id}.{name}", initialvalue=current, parent=self.root
        )
        if value is None:
            return
        result = self.application.set_parameter(node_id, name, value)
        self._after_edit(result)

    def _after_edit(self, result: Any) -> None:
        self.stop_audio()
        if not result.valid:
            self.status.configure(text="edit rejected; last valid snapshot retained")
        self.refresh()

    def connect(self) -> None:
        try:
            result = self.application.connect(
                self.target_entry.get().strip(),
                self.target_port_entry.get().strip(),
                self.source_entry.get().strip(),
                self.source_port_entry.get().strip(),
            )
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def disconnect(self) -> None:
        try:
            result = self.application.disconnect(
                self.target_entry.get().strip(),
                self.target_port_entry.get().strip(),
            )
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def undo(self) -> None:
        try:
            result = self.application.undo()
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def redo(self) -> None:
        try:
            result = self.application.redo()
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return
        self._after_edit(result)

    def _on_timeline(self, value: str) -> None:
        resume = self._audio_playing or self._audio_pending is not None
        if resume:
            self.stop_audio()
        try:
            self.application.scrub(int(float(value)))
        except (EditorError, ValueError):
            return
        self.tick_label.configure(text=f"tick {self.application.session.timeline_tick}")
        if resume:
            self.play_audio()

    def play_audio(self) -> None:
        if frame_color_source.marked(self.application.session.document):
            self.status.configure(text=frame_color_source.DIAGNOSTIC)
            return
        self.stop_audio()
        if not self.application.export_settings.get("audio_song_path"):
            self.status.configure(text="Set --audio-song at Studio startup for scene preview")
            return
        tick = self.application.session.timeline_tick
        token = self.dispatcher.request(tick)
        if token is None:
            self.status.configure(text="Audio preview unavailable")
            return
        # Compilation/scene reconstruction is performed by the ordinary
        # preview worker, before starting the endpoint (no audible replay).
        self._audio_pending = (token.job_id, tick)

    def stop_audio(self) -> None:
        was_playing = self._audio_playing
        self._audio_playing = False
        self._audio_pending = None
        if was_playing:
            try:
                self.application.audio_command("audio-stop")
            except (RuntimeError, OSError) as exc:
                self.status.configure(text=f"Audio stop failed: {exc}")

    def _advance_audio(self) -> None:
        if not self._audio_playing or self.dispatcher.busy:
            return
        try:
            result = self.application.audio_command("audio-clock")
            if not result["playing"]:
                self.stop_audio()
                return
            tick = int(result["tick"])
            self.application.scrub(tick, continuous=True)
            self.tick_label.configure(text=f"tick {tick}")
            if self.dispatcher.request(tick) is None:
                self.stop_audio()
        except (RuntimeError, OSError, ValueError) as exc:
            self.stop_audio()
            self.status.configure(text=f"Audio playback failed: {exc}")

    def preview(self) -> None:
        if frame_color_source.marked(self.application.session.document):
            self.status.configure(text=frame_color_source.DIAGNOSTIC)
            return
        self.stop_audio()
        token = self.dispatcher.request(self.application.session.timeline_tick)
        if token is None:
            self.status.configure(
                text="preview unavailable: device lost; reinitialize the device"
            )
            return
        self.status.configure(
            text=f"preview job {token.job_id} compiling/rendering…"
        )

    def cancel_preview(self) -> None:
        self.stop_audio()
        cancelled = self.dispatcher.cancel()
        self.status.configure(
            text="preview cancelled" if cancelled else "no preview to cancel"
        )

    def reinitialize_device(self) -> None:
        if frame_color_source.marked(self.application.session.document):
            self.status.configure(text=frame_color_source.DIAGNOSTIC)
            return
        self.stop_audio()
        try:
            generation = self.application.reinitialize_device()
        except Exception as exc:
            self.status.configure(text=f"device reinitialization failed: {exc}")
            return
        self.status.configure(
            text=f"device reinitialized; epoch {generation.epoch}"
        )
        self.refresh()

    def _schedule_preview_poll(self) -> None:
        try:
            self.root.after(75, self._poll_preview)
        except Exception:  # pragma: no cover - root already destroyed
            return

    def _poll_preview(self) -> None:
        outcomes = self.dispatcher.drain()
        if outcomes:
            outcome = self.dispatcher.install_latest(outcomes)
            if outcome is None:
                # Completion from a cancelled/obsolete generation: never
                # replace the last valid preview.
                self.status.configure(text="discarded stale preview completion")
            elif outcome.error:
                self.stop_audio()
                self.status.configure(
                    text=f"preview failed: {outcome.error}; last valid frame retained"
                )
                self.refresh()
            elif outcome.accepted:
                if self._audio_pending is not None and outcome.token.job_id == self._audio_pending[0]:
                    _, tick = self._audio_pending
                    self._audio_pending = None
                    try:
                        self.application.audio_command(f"audio-start {tick}")
                        self._audio_playing = True
                    except (RuntimeError, OSError) as exc:
                        self.status.configure(text=f"Audio start failed: {exc}")
                        self._schedule_preview_poll()
                        return
                self.status.configure(
                    text=(
                        f"preview updated (job {outcome.token.job_id}, "
                        f"epoch {outcome.token.device_epoch})"
                    )
                )
                self.refresh()
            else:
                self.stop_audio()
                reason = (
                    outcome.decision.reason
                    if outcome.decision is not None
                    else "rejected"
                )
                self.status.configure(
                    text=f"preview rejected ({reason}); last valid frame retained"
                )
                self.refresh_diagnostics()
                self.refresh_timings()
                self.refresh_size()
                self.refresh_state()
        self._advance_audio()
        self._schedule_preview_poll()

    def apply_budget(self) -> None:
        self.stop_audio()
        try:
            self.application.configure_gpu_cache_budget(int(self.budget_entry.get()))
        except (ValueError, RuntimeError) as exc:
            self.status.configure(text=f"budget rejected: {exc}")
            return
        self.refresh_state()
        self.status.configure(text="GPU cache budget updated")

    def new_proof(self) -> None:
        self.stop_audio()
        self.dispatcher.cancel()
        self.actions.close()
        if not self.application.explicit_backend:
            self.application.close()
        self.application = self.application.reopen()
        self.curve_editor = CurveEditorBinding(self.application)
        self.dispatcher = PreviewDispatcher(self.application)
        self.actions = GuiActions(self.application)
        self.refresh()

    def open_graph(self) -> None:
        from tkinter import filedialog

        path = filedialog.askopenfilename(
            title="Open .nwgraph",
            defaultextension=".nwgraph",
            filetypes=[("Nodewerk graph", "*.nwgraph"), ("All files", "*")],
        )
        if not path:
            return
        try:
            self.stop_audio()
            self.dispatcher.cancel()
            self.actions.close()
            replacement = self.application.reopen(path)
            if not self.application.explicit_backend:
                self.application.close()
            self.application = replacement
            self.curve_editor = CurveEditorBinding(self.application)
            self.dispatcher = PreviewDispatcher(self.application)
            self.actions = GuiActions(self.application)
        except (EditorError, OSError) as exc:
            self.status.configure(text=f"open failed: {exc}")
            return
        self.refresh()

    def save_graph(self) -> None:
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(
            title="Save .nwgraph",
            defaultextension=".nwgraph",
            filetypes=[("Nodewerk graph", "*.nwgraph")],
        )
        if not path:
            return
        try:
            self.application.session.save(path)
        except (EditorError, OSError) as exc:
            self.status.configure(text=f"save failed: {exc}")
            return
        self.status.configure(text=f"saved {path}")

    def retime_film_keys(self) -> FilmRetimeDialog | None:
        selected = self._selected_node()
        films = [node_id for node_id, node in self.application.session.nodes.items()
                 if node.operator_id == "nw.shader.film"]
        node_id = selected if selected in films else films[0] if len(films) == 1 else None
        if node_id is None:
            self.status.configure(text="Select a film node to retime its existing keys.")
            return None
        try:
            catalog = self.actions.film_key_catalog(node_id)
        except EditorError as exc:
            self.status.configure(text=str(exc))
            return None
        if not catalog.keys:
            self.status.configure(text="No uniquely selectable film position or rotation keys.")
            return None
        return FilmRetimeDialog(self.root, catalog, self._submit_film_retime, self._after_film_retime)

    def _submit_film_retime(self, catalog: FilmKeyCatalog, refs: Sequence[FilmKeyRef],
                            offset_ticks: int) -> EditResult:
        # A dialog can outlive Open/New. Always submit to the current session.
        return self.actions.retime_film_keys(catalog, refs, offset_ticks)

    def _after_film_retime(self, result: EditResult, count: int) -> None:
        if result.message == "no change":
            self.status.configure(text="Zero offset: film keys unchanged.")
            return
        self._after_edit(result)
        self.status.configure(text=f"Retimed {count} film key(s). Undo restores the whole selection.")

    def edit_film_budgets(self) -> None:
        from tkinter import simpledialog
        import film_resources
        import nw13_geometry

        node_id = self._selected_node()
        if not node_id:
            self.status.configure(text="select a production film node")
            return
        try:
            current = self.application.film_budgets(node_id)
            geo = simpledialog.askstring("Geometry budgets",
                "JSON overrides ({} uses defaults): " + ", ".join(nw13_geometry.Budget().to_dict()),
                initialvalue=json.dumps(current["geometry"]), parent=self.root)
            if geo is None:
                return
            render = simpledialog.askstring("Rendering budgets",
                "JSON overrides ({} uses defaults): " + ", ".join(film_resources.DEFAULT),
                initialvalue=json.dumps(current["rendering"]), parent=self.root)
            if render is None:
                return
            self.stop_audio()
            self._after_edit(self.application.set_film_budgets(node_id, json.loads(geo), json.loads(render)))
        except (EditorError, ValueError, TypeError) as exc:
            self.status.configure(text=f"budget edit rejected: {exc}")

    def edit_score_budget(self) -> None:
        from tkinter import filedialog, simpledialog

        try:
            budget = simpledialog.askstring("Audio score budgets",
                "JSON overrides: max_memory_bytes (default 16777216), max_voices (default 64)",
                initialvalue=json.dumps(self.application.audio_score_budget()), parent=self.root)
            if budget is None:
                return
            path = filedialog.asksaveasfilename(title="Save new score copy", defaultextension=".json",
                                                filetypes=[("JSON", "*.json")])
            if not path:
                return
            self.stop_audio()
            self.application.save_audio_score_budget_as(path, json.loads(budget))
            self.status.configure(text="Score copy selected for preview. Film Package retains its linked score.")
            self.refresh_state()
        except (EditorError, ValueError, TypeError) as exc:
            self.status.configure(text=f"score budget edit rejected: {exc}")

    def show_exe_export_availability(self) -> None:
        from tkinter import messagebox

        notes = ["No developer tools were checked or started."]
        document = self.application.session.document
        if document is not None:
            from nw08_export_form import ExportSettingsForm, SettingsSnapshot
            from nw08_export_request import DeveloperPreflight, ExportAction, GraphKind
            from nw20_composition import is_composition

            kind = GraphKind.COMPOSITION if is_composition(document) else GraphKind.SCENE
            form = ExportSettingsForm(SettingsSnapshot(kind), DeveloperPreflight.NOT_CHECKED)
            availability = form.availability(ExportAction.EXE)
            if not availability.apply_allowed:
                notes.append(availability.message)
            notes.append(form.media_note(ExportAction.EXE))
        notes.append(
            "Creating a standalone EXE requires an activated, pinned x64 developer "
            "toolchain and the canonical digest helper in a Nodewerk checkout. "
            "Package export is separate and does not require the developer EXE toolchain."
        )
        notes.extend(_developer_notes(self.application, os.environ))
        messagebox.showinfo("EXE export availability", "\n\n".join(notes), parent=self.root)

    def edit_export_settings(self) -> None:
        self._package_dialog(False)

    def export(self) -> None:
        self._package_dialog(True)

    def _package_dialog(self, publish: bool) -> None:
        from nw08_export_form import ExportSettingsForm, SettingsSnapshot, show_export_settings
        from nw08_export_request import GraphKind
        from nw20_composition import is_composition

        app = self.application
        session = app.session
        document = session.document
        if document is None or not is_composition(document):
            self.status.configure(text="Package export requires a film composition. Scene preview is available.")
            return
        generation, source = session.snapshot_generation, session.source_path
        if source is None:
            self.status.configure(text="Save the composition before exporting its linked sources.")
            return

        def current():
            return (self.application is app and app.session is session and session.document is document
                    and session.snapshot_generation == generation and session.source_path == source)

        before = SettingsSnapshot(GraphKind.COMPOSITION)
        saved = getattr(self, "_package_settings", None)
        if saved and saved[0] is session and saved[1] is document and saved[2:4] == (generation, source):
            before = saved[4]
        try:
            choice = show_export_settings(self.root, ExportSettingsForm(before), package_mode=True,
                                          publish=publish)
            if choice is None:
                return
            if not current():
                raise EditorError("Composition changed. Reopen export settings.")
            if not publish:
                self._package_settings = (session, document, generation, source, choice)
                self.status.configure(text="Package settings updated for this composition")
                return

            import nw05_export
            from nw08_editor import parse_graph_text
            from pathlib import Path
            parsed, diagnostics = parse_graph_text(session.source_text, source_name=str(source))
            if (parsed is None or any(d.get("severity") == "error" for d in diagnostics)
                    or not is_composition(parsed)):
                raise EditorError("Invalid composition")
            output = Path(choice.destination)
            intent = choice.package
            options = nw05_export.ExportSettings()
            if intent.byte_ceiling is not None:
                from dataclasses import replace
                options = replace(options, byte_ceiling=intent.byte_ceiling)
            if (not output.is_absolute() or output.is_symlink() or not output.is_dir()
                    or any(output.iterdir()) or not current()):
                raise EditorError("Select an existing empty destination folder for the current composition")
            nw05_export.export_film_composition(
                parsed, output, settings=options, optimization=intent.optimization,
                render_profile=intent.render_profile, dxc_executable=app.dxc_executable or None,
                cache_dir=app.cache_dir or None)
            self.status.configure(text=f"Film package exported to {output}")
        except Exception as exc:
            self.status.configure(text=f"Package export failed: {exc}")

    # -- layout dragging -------------------------------------------------
    def _active_graph_view(self) -> _GraphCanvasView | None:
        view = self._graph_view
        session = self.application.session
        if view is not None and view.session is session and view.document is session.document:
            return view
        return None

    def _world_point(self, view: _GraphCanvasView, x: float, y: float):
        from fractions import Fraction

        bounds = view.geometry.scroll_region
        return (bounds.left + Fraction(self.canvas.canvasx(x)),
                bounds.top + Fraction(self.canvas.canvasy(y)))

    def _node_at(self, x: float, y: float) -> str | None:
        view = self._active_graph_view()
        if view is None:
            return None
        cx, cy = self.canvas.canvasx(x), self.canvas.canvasy(y)
        for node_id in reversed(view.geometry.draw_order):
            left, top, right, bottom = view.pixel_rectangles[node_id]
            # Half-open filled pixels, not the decorative outline or text.
            if left <= cx < right and top <= cy < bottom:
                return node_id
        return None

    def _canvas_press(self, event: Any) -> None:
        self.canvas.delete("graph-drag")
        self._graph_drag = None
        view = self._active_graph_view()
        node_id = self._node_at(event.x, event.y)
        if view is None or node_id is None:
            return
        x, y = self._world_point(view, event.x, event.y)
        self.application.select(node_id)
        self.refresh_graph()
        if self._active_graph_view() is view:
            self._graph_drag = _GraphCanvasDrag(view, node_id, x, y)

    def _dragged_origin(self, drag: _GraphCanvasDrag, event: Any):
        view = self._active_graph_view()
        if view is not drag.view:
            return None
        x, y = self._world_point(view, event.x, event.y)
        rect = view.geometry.rectangles[drag.node_id]
        return rect.left + (x - drag.x), rect.top + (y - drag.y)

    def _canvas_drag(self, event: Any) -> None:
        self.canvas.delete("graph-drag")
        drag = self._graph_drag
        if drag is None:
            return
        point = self._dragged_origin(drag, event)
        if point is None:
            return
        x, y = point
        rect = drag.view.geometry.rectangles[drag.node_id]
        bounds = drag.view.geometry.scroll_region
        lx, ly = x - bounds.left, y - bounds.top
        right, bottom = lx + rect.right - rect.left, ly + rect.bottom - rect.top
        limit_x = (1 << 31) - 1 - self.canvas.winfo_width()
        limit_y = (1 << 31) - 1 - self.canvas.winfo_height()
        if -limit_x <= lx <= right <= limit_x and -limit_y <= ly <= bottom <= limit_y:
            self.canvas.create_rectangle(_canvas_pixel(lx), _canvas_pixel(ly),
                                         _canvas_pixel(right), _canvas_pixel(bottom),
                                         outline="#93c5fd", dash=(3, 3), tags=("graph-drag",))

    def _canvas_release(self, event: Any) -> None:
        from fractions import Fraction

        from nw08_graph_layout import resolve_layout

        drag, self._graph_drag = self._graph_drag, None
        self.canvas.delete("graph-drag")
        problem = ""
        point = self._dragged_origin(drag, event) if drag is not None else None
        if point is not None:
            rect = drag.view.geometry.rectangles[drag.node_id]
            if point != (rect.left, rect.top):
                session = drag.view.session
                try:
                    x, y = map(float, point)
                    # GraphEditor stores floats. A real drop in an extreme world
                    # region must not silently round to a different canvas pixel.
                    if any(abs(Fraction(v) - exact) >= Fraction(1, 2)
                           for v, exact in zip((x, y), point, strict=True)):
                        raise ValueError("The drop cannot be represented in saved layout coordinates.")
                    positions = session.layout()
                    if resolve_layout(session.node_ids, positions) != drag.view.geometry:
                        raise ValueError("The graph layout changed during the drag.")
                    positions[drag.node_id] = (x, y)
                    self._canvas_size_for(resolve_layout(session.node_ids, positions))
                    self.application.set_layout(drag.node_id, x, y)
                except (EditorError, OverflowError, ValueError):
                    problem = "Cannot place the node at that canvas position; saved positions are unchanged."
        self.refresh()
        if problem:
            self._graph_status.configure(text=problem)

    def _on_diagnostic_select(self, _event: Any = None) -> None:
        selection = self.diagnostics_list.curselection()
        if not selection:
            return
        index = selection[0]
        diagnostics = self.application.pipeline.last_diagnostics
        if index >= len(diagnostics):
            return
        source = diagnostics[index].get("source") or {}
        node_id = source.get("node_id")
        if node_id and node_id in self.application.session.node_ids:
            self.application.select(node_id)
            self.refresh()


def run_gui(
    *,
    graph: str | os.PathLike[str] | None = None,
    player_executable: str | os.PathLike[str] | None = None,
    capture_controls: bool = True,
    gpu_cache_budget: int = DEFAULT_GPU_CACHE_BUDGET,
    preview_mode: str = "package-host",
    dxc_executable: str | os.PathLike[str] | None = None,
    player_template: str | os.PathLike[str] | None = None,
    cache_dir: str | os.PathLike[str] | None = None,
    optimization: str = "O2",
    allow_test_payloads: bool = False,
    audio_song: str | None = None,
    reconstruction: str = "native",
    streamline_include_dir: str | None = None,
) -> int:
    try:
        import tkinter as tk
    except Exception as exc:  # pragma: no cover - platform-dependent
        print(f"nodewerk-studio GUI unavailable: {exc}", file=sys.stderr)
        return 1
    try:
        settings = {"audio_song_path": audio_song} if audio_song else {}
        if reconstruction != "native":
            if not streamline_include_dir or (preview_mode == "package-host" and not player_executable):
                raise EditorError("DLSS/DLAA preview requires pinned Streamline headers and a native reconstruction player")
            settings.update(reconstruction_mode=reconstruction, streamline_include_dir=streamline_include_dir)
        application = StudioApplication.create(
            graph,
            player_executable=player_executable,
            capture_controls=capture_controls,
            gpu_cache_budget_bytes=gpu_cache_budget,
            preview_mode=preview_mode,
            dxc_executable=dxc_executable,
            player_template=player_template,
            cache_dir=cache_dir,
            optimization=optimization,
            allow_test_payloads=allow_test_payloads,
            export_settings=settings or None,
        )
    except (EditorError, RuntimeError) as exc:
        print(f"cannot create studio application: {exc}", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - headless display
        print(f"cannot create GUI root: {exc}", file=sys.stderr)
        return 1
    # Ordinary portable GUI requests must inherit the admitted helper and
    # retain it until every cancelled/superseded worker has stopped. Developer
    # and hosted GUI lifetime behavior remains unchanged outside this mode.
    scope = _joined_hosted_preview_workers() if portable_digest_active() else nullcontext()
    window = None
    try:
        with scope:
            window = StudioWindow(root, application)
            root.mainloop()
    finally:
        # The Tk widgets are already destroyed; close the native process
        # directly (quit stops audio before retirement), not UI callbacks.
        if window is not None:
            window.dispatcher.cancel()
            window.application.close()
        else:
            application.close()
    return 0


__all__ = [
    "CurveEditorBinding",
    "GuiActions",
    "PreviewDispatcher",
    "PreviewOutcome",
    "StudioWindow",
    "frame_to_ppm",
    "run_gui",
]
