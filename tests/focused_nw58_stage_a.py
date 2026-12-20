"""Disposable #294 Stage A Windows proof: actual Tk Package export, no playback."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "whole_film"
SCORE_BLOCK = "sopho-b-control-00.json"
SOURCES = ("signal.nwgraph", "signal.song.json", "lantern.production.json",
           "lantern.geometry.json", "lantern.scene.json", SCORE_BLOCK)
CUES = ((0, 4800, 0), (4800, 9600, 4800))
SCORE_SHA256 = "d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"
SIGNAL_CANONICAL = "sha256:v1:0c6021d2cba27ac4d9489f3135fa4c9841c3d859b358870428a5d0eb9c52238a"
SELECTOR = "tests/focused_nw58_stage_a.py::test_signal_stage_a_actual_tk_export_package"
EVIDENCE_PARTS = ("build", "pr-focused", "evidence", "nw58-stage-a")
MAX_NWP_BYTES = 16 * 1024**2  # limit on evidence transfer, not a feature/product budget


def _focused_context():
    assert sys.platform == "win32", "Stage A proof requires the Windows runner"
    assert os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_JOB") == "focused-tests"
    assert Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True) == ROOT
    assert "PYTEST_XDIST_WORKER" not in os.environ, "Stage A uses the stock native-serial lane"
    sys.path.insert(0, str(ROOT / "tools" / "ci"))
    import development

    context = development.context(ROOT)
    assert (context["event"], context["role"], context["repository"], context["pr_number"],
            context["source_ref"]) == (
                "workflow_dispatch", "focused-tests", "Bateriusz/nodewerk", 294,
                "refs/heads/dot/nw58-studio-export-design")
    assert context["source_sha"] == context["head_sha"]
    assert re.fullmatch(r"[a-f0-9]{40}", context["base_sha"])
    assert all(re.fullmatch(r"[1-9][0-9]{0,19}", context[key]) for key in ("run_id", "run_attempt"))
    assert development.selectors(os.environ["FOCUSED_TESTS_JSON"], ROOT) == [SELECTOR]
    return context


def _evidence_target(*, make_parents=False):
    # This checked-in workflow uses a fixed --output build/pr-focused. It has
    # no separate evidence override; never follow links or choose another root.
    cur = ROOT
    for part in EVIDENCE_PARTS[:-1]:
        cur = cur / part
        assert not cur.is_symlink() and not cur.is_junction()
        if make_parents:
            cur.mkdir(exist_ok=True)
        assert not cur.exists() or cur.is_dir()
    target = cur / EVIDENCE_PARTS[-1]
    assert not target.exists() and not target.is_symlink() and not target.is_junction()
    return target


def _retain(raw, summary):
    target = _evidence_target(make_parents=True)
    # The stock upload also runs after failures. Stage OUTSIDE its evidence
    # tree and admit the complete pair with one same-volume rename.
    with tempfile.TemporaryDirectory(prefix="nw58-stage-a-", dir=target.parent.parent) as tmp:
        stage = Path(tmp) / "complete"
        stage.mkdir()
        (stage / "film.nwp").write_bytes(raw)
        (stage / "stage-a.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8")
        assert _sha((stage / "film.nwp").read_bytes()) == summary["files"]["film.nwp"]
        assert _evidence_target() == target
        stage.rename(target)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _snapshot(directory):
    rows = {".": ("dir", directory.stat().st_mtime_ns)}
    for path in directory.rglob("*"):
        assert not path.is_symlink() and not path.is_junction()
        rows[path.relative_to(directory).as_posix()] = (
            ("dir", path.stat().st_mtime_ns) if path.is_dir() else
            (path.stat().st_size, path.stat().st_mtime_ns, _sha(path.read_bytes()))
        )
    return rows


def _invoke_export(root, folder, *, cancel):
    """Drive the production File menu and the mapped modal, not a replaced export seam."""
    from tkinter import TclError, Toplevel, ttk

    menubar = root.nametowidget(root["menu"])
    file_index, = (i for i in range(menubar.index("end") + 1)
                   if menubar.type(i) == "cascade" and menubar.entrycget(i, "label") == "File")
    file_menu = root.nametowidget(menubar.entrycget(file_index, "menu"))
    index, = (i for i in range(file_menu.index("end") + 1)
              if file_menu.type(i) == "command" and file_menu.entrycget(i, "label") == "Export…")

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    preexisting = set(root.winfo_children())
    assert root.grab_current() is None
    outcome = []
    deadline = time.monotonic() + 4
    alarm = None

    def new_modals():
        # Stock form parents its Toplevel directly to the owned Tk root.
        modals = {w for w in root.winfo_children() if isinstance(w, Toplevel) and w not in preexisting}
        grab = root.grab_current()
        if grab is not None:
            owner = grab.winfo_toplevel()
            if isinstance(owner, Toplevel) and owner not in preexisting:
                modals.add(owner)
        return modals

    def fail(error):
        # Record the primary failure before touching Tcl. Do not rely on the
        # product title, map state or grab to retire our own new dialogs.
        outcome.append(error)
        try:
            modals = new_modals()
            grab = root.grab_current()
            if grab is not None and grab.winfo_toplevel() in modals:
                grab.grab_release()
            for modal in modals:
                modal.destroy()
            if modals and not new_modals():
                return
        except Exception as exc:
            error.add_note("Stage A could not retire its modal: " + repr(exc))
        # Last resort is this test's private root. The stock form observes
        # owner Destroy to signal the nested wait, even without a dialog grab.
        try:
            root.destroy()
        except TclError as exc:
            error.add_note("Stage A root destroy: " + repr(exc))
            try:
                root.tk.call("destroy", ".")
            except TclError as last:
                error.add_note("Stage A Tcl destroy fallback: " + repr(last))

    def drive():
        nonlocal alarm
        alarm = None
        try:
            modals = [w for w in new_modals() if w.title() == "Plan Studio export settings"]
            modal = modals[0] if len(modals) == 1 else None
            if not (modal and modal.winfo_viewable() and root.grab_current() is modal):
                if time.monotonic() < deadline:
                    alarm = root.after(20, drive)
                    return
                raise AssertionError("real Tk Package modal did not acquire its grab")

            widgets = tuple(walk(modal))
            action = [w for w in widgets if isinstance(w, ttk.Combobox) and w.get() == "package"]
            profile = [w for w in widgets if isinstance(w, ttk.Combobox) and w.get() == "1080p"]
            assert len(action) == len(profile) == 1
            label, = (w for w in widgets if isinstance(w, ttk.Label)
                      and w["text"] == "Empty destination folder")
            entry, = (w for w in label.master.grid_slaves(row=label.grid_info()["row"], column=1)
                      if isinstance(w, ttk.Entry))
            entry.delete(0, "end")
            entry.insert(0, str(folder))
            assert entry.get() == str(folder)
            caption = "Cancel" if cancel else "Export Package"
            button, = (w for w in widgets if isinstance(w, ttk.Button) and w["text"] == caption)
            assert not button.instate(("disabled",))
            button.invoke()
            outcome.append(caption)
            if modal.winfo_exists():
                alarm = root.after(100, lambda: fail(AssertionError("Tk Package button did not exit its modal")))
        except Exception as exc:
            fail(exc)

    alarm = root.after(0, drive)
    try:
        file_menu.invoke(index)
    except TclError:
        if not any(isinstance(item, Exception) for item in outcome):
            raise
    finally:
        if alarm is not None:
            root.after_cancel(alarm)
    for result in outcome:
        if isinstance(result, Exception):
            raise result
    assert outcome == ["Cancel" if cancel else "Export Package"], "File menu did not drive modal"
    assert root.grab_current() is None and not new_modals()


def test_signal_stage_a_actual_tk_export_package(tmp_path, request):
    context = _focused_context()
    assert request.node.nodeid == SELECTOR
    _evidence_target()
    import tkinter as tk

    sys.path.insert(0, str(ROOT / "tools"))
    import nw03_compiler as compiler
    import nw08_gui
    import nw08_studio
    import nw20_composition
    import nwp_package as nwp

    assert platform.machine().casefold() == "amd64" and struct.calcsize("P") == 8
    assert os.environ.get("NODEWERK_NW03_TEST_DIGEST") != "1"
    revision = context["source_sha"]
    provenance = Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json"
    bootstrap = json.loads(provenance.read_text(encoding="utf-8-sig"))
    assert bootstrap["schema_version"] == "1" and bootstrap["source_commit"] == revision
    observed_dxc = bootstrap["tools"]["DXC"]
    dxc = Path(observed_dxc["executable"])
    assert dxc.is_absolute() and dxc.name.casefold() == "dxc.exe"
    assert dxc.resolve(strict=True) == Path(shutil.which("dxc.exe") or "").resolve(strict=True)
    pin = compiler.load_pinned_dxc_version(ROOT)
    assert observed_dxc["expected_version"] == pin
    dxc_version = compiler.query_dxc_version(str(dxc))
    assert pin in dxc_version
    tool_files = [dxc, dxc.with_name("dxcompiler.dll"), dxc.with_name("dxil.dll")]
    assert all(p.is_file() and not p.is_symlink() for p in tool_files)
    tool_hashes = {p.name: _sha(p.read_bytes()) for p in tool_files}
    assert "NW_CI_SHARED_DIGEST_HELPER" not in os.environ
    helper = compiler._ensure_nw02_digest_binary()  # stock pinned Windows build + golden probe
    assert helper is not None and helper.is_absolute() and helper.name == "nw_graph_cli.exe"
    helper_sha = _sha(helper.read_bytes())

    source = tmp_path / "source"
    source.mkdir()
    for name in SOURCES:
        if name != SCORE_BLOCK:
            shutil.copyfile(FIXTURE / name, source / name)
    assert json.loads((source / "signal.song.json").read_bytes())["blocks"] == [SCORE_BLOCK]
    # The same authentic block is present outside the composition root. The
    # export must reject it there before any output; no parent fallback.
    outside_block = tmp_path / SCORE_BLOCK
    shutil.copyfile(FIXTURE / SCORE_BLOCK, outside_block)
    source_without_block = _snapshot(source)
    scratch = tmp_path / "output"
    scratch.mkdir()
    empty, occupied, target, cache = (scratch / n for n in ("cancelled", "occupied", "package", "cache"))
    for folder in (empty, occupied, target):
        folder.mkdir()
    (occupied / "do-not-overwrite.bin").write_bytes(b"NW58 Stage A occupied destination\x00")
    before = _snapshot(scratch)
    empty_before, occupied_before = _snapshot(empty), _snapshot(occupied)

    app = nw08_studio.StudioApplication.create(
        source / "signal.nwgraph", dxc_executable=str(dxc), cache_dir=cache,
        allow_test_payloads=False,
    )
    identity = app.session.document.semantic_identity()
    assert not identity.is_test and identity.digest == SIGNAL_CANONICAL
    generation = app.session.snapshot_generation
    root = tk.Tk()  # No virtual Tk or GPU preview substitution.
    window = None
    try:
        window = nw08_gui.StudioWindow(root, app)
        root.update()
        assert root.winfo_viewable()
        initial = window.status["text"]
        _invoke_export(root, empty, cancel=True)
        assert window.status["text"] == initial
        cancelled = _snapshot(scratch)
        assert cancelled == before

        _invoke_export(root, occupied, cancel=False)
        rejected = window.status["text"]
        assert rejected == ("Package export failed: Select an existing empty destination "
                            "folder for the current composition")
        rejected_snapshot = _snapshot(scratch)
        assert rejected_snapshot == before

        _invoke_export(root, target, cancel=False)
        assert window.status["text"] == f"Package export failed: missing or linked composition source: {SCORE_BLOCK}"
        assert _snapshot(scratch) == before and _snapshot(source) == source_without_block

        shutil.copyfile(FIXTURE / SCORE_BLOCK, source / SCORE_BLOCK)
        source_before = _snapshot(source)
        assert set(source_before) == {".", *SOURCES}
        peers = []
        composition = nw20_composition.read(app.session.document, observe_source=peers.append)
        assert {dep.name: (dep.size, dep.sha256) for dep in peers} == {
            name: (source_before[name][0], source_before[name][2]) for name in SOURCES if name != "signal.nwgraph"
        }
        assert len(composition.score) == 438 and _sha(composition.score) == SCORE_SHA256

        _invoke_export(root, target, cancel=False)
        assert window.status["text"] == f"Film package exported to {target}"
        assert app.session.snapshot_generation == generation
        assert _snapshot(source) == source_before
        assert _snapshot(empty) == empty_before and _snapshot(occupied) == occupied_before
        tk_version = str(root.tk.call("package", "provide", "Tk"))
        tcl_patchlevel = str(root.tk.call("info", "patchlevel"))
        windowing = str(root.tk.call("tk", "windowingsystem"))
        assert windowing == "win32", "proof requires native Win32 Tk"
    finally:
        if window is not None:
            window.dispatcher.cancel()
        app.close()
        try:
            if root.winfo_exists():
                root.destroy()
        except tk.TclError as exc:
            # The modal guard may have destroyed our root on failure. Preserve
            # that exact failure, not a secondary already-dead application error.
            if "application has been destroyed" not in str(exc):
                raise

    # Assertions come from independently reading the output bytes; export status
    # and its own manifest are not acceptance evidence by themselves.
    assert {p.name for p in target.iterdir()} == {
        "film.nwp", "film_assets.h", "film_assets.rc", "composition.json", "film_profile_stats.json"}
    assert 0 < (target / "film.nwp").stat().st_size <= MAX_NWP_BYTES
    raw = (target / "film.nwp").read_bytes()
    package = nwp.decode_package(raw, allow_dev=False, verify_integrity=True)
    assert package.capability.profile_id == nwp.COMMON_PROFILE_ID
    assert package.capability.toolchain_dxc_version == dxc_version
    assert package.dev_metadata is None and package.audio_song is not None
    assert len(package.audio_song) == 438 and _sha(package.audio_song) == SCORE_SHA256
    assert len(package.shaders) > 0
    assert all(compiler.validate_dxil_container(s.blob,
               allow_test_container=False, reject_debug_reflection=True)["shader_model"] == s.target
               for s in package.shaders)
    dimensions = {p.name: p.value for p in package.parameters}
    assert dimensions["nw05.present.width"] == struct.pack("<I", 1920)
    assert dimensions["nw05.present.height"] == struct.pack("<I", 1080)
    actual_cues = tuple(tuple(op.value for op in insn.operands)
                        for insn in package.frame if insn.opcode == "frame.select_cue")
    assert actual_cues == CUES
    receipt = json.loads((target / "composition.json").read_bytes())
    assert (receipt["package_file"], receipt["package_sha256"], receipt["package_bytes"],
            receipt["render_extent"], receipt["score_sha256"], receipt["executable_bytes"]) == (
            "film.nwp", _sha(raw), len(raw), [1920, 1080], SCORE_SHA256, 0)
    assert tuple((c["begin"], c["end"], c["local_begin"]) for c in receipt["clips"]) == CUES
    assert [c["label"] for c in receipt["clips"]] == ["Amber pulse", "Cyan echo"]
    stats = json.loads((target / "film_profile_stats.json").read_bytes())
    assert stats["shader_cache_hits"] == 0 and stats["shader_dxil_compiles"] > 0
    assert _sha(helper.read_bytes()) == helper_sha
    assert {p.name: _sha(p.read_bytes()) for p in tool_files} == tool_hashes
    assert _focused_context() == context
    summary = {
        "schema": "nodewerk-nw58-stage-a-v1", "identity": {**context, "selector": SELECTOR},
        "tk_version": tk_version, "tcl_patchlevel": tcl_patchlevel,
        "windowing_system": windowing, "profile": "1080p",
        "scope": "Studio File > Export > Package; no preview, playback or EXE",
        "cancel_no_output_changes": True, "occupied_no_output_changes": True,
        "outside_score_block_rejected_no_output_changes": True,
        "sources_unchanged": {name: source_before[name][2] for name in SOURCES},
        "canonical": identity.digest, "nw02_helper_sha256": helper_sha,
        "dxc_version": dxc_version, "dxc_inputs": tool_hashes,
        "package_sha256": _sha(raw), "package_bytes": len(raw), "decoded_cues": actual_cues,
        "score_sha256": SCORE_SHA256, "fresh_dxil_compiles": stats["shader_dxil_compiles"],
        "files": {"film.nwp": _sha(raw)},
    }
    _retain(raw, summary)
    print("NW58_STAGE_A package=" + summary["package_sha256"], flush=True)
