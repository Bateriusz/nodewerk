"""Focused authoring-only controls for the closed FX9 Studio entry."""
from contextlib import ExitStack, redirect_stdout
import ctypes
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
import io
import json
import math
import os
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw08_editor as E
import nw08_fx9_depth_study as F
import nw08_studio as S


EVIDENCE = os.environ.get("NW08_FX9_EVIDENCE")
LINUX_PROTECTED_CAPTURE = (
    sys.platform == "linux" and ctypes.sizeof(ctypes.c_long) == 8
    and all(hasattr(os, name) for name in ("O_PATH", "O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC"))
)
CAPTURE_REASON = "protected metadata-first 64-bit Linux capture"


def _body(raw):
    return json.loads(raw[len(F.HEADER):])


def _rational(bits):
    return Fraction(struct.unpack(">f", bytes.fromhex(bits))[0])


def _exact_f32(value):
    """Independent dyadic nearest-even, no use of the candidate's f32 conversion."""
    if value == 0:
        return "00000000"
    sign, value = (1 << 31, -value) if value < 0 else (0, value)
    exp = value.numerator.bit_length() - value.denominator.bit_length()
    if value < Fraction(2)**exp:
        exp -= 1
    norm = round(value * Fraction(2)**(23-exp))
    if norm == 1 << 24:
        exp += 1
        norm >>= 1
    if not -126 <= exp <= 127 or not (1 << 23) <= norm < (1 << 24):
        raise AssertionError("independent test expects normal binary32")
    return f"{sign | (exp+127)<<23 | (norm-(1<<23)):08x}"


def _rn(value):
    return _rational(_exact_f32(value))


def _malformed_sources():
    raw = F.encode(F.DEFAULT_LAYOUT)
    return [
        raw.replace(b'"version":1', b'"version":true', 1),
        raw.replace(b'"version":1', b'"version":1,"version":1', 1),
        raw.replace(b'"3faa9fbe"', b'"3f400c4b"'),
        raw.replace(b'"root":"inspect"', b'"root":"camera"'),
        raw.replace(b'"camera":["camera","camera"]', b'"camera":["mesh","geometry"]'),
        raw.replace(b'"inspect":[0,0]', b'"inspect":[0,4097]'),
        raw.replace(b'"inspect":[0,0]', b'"inspect":[0.0,0]'),
        raw.replace(b'"inspect":[0,0]', b'"inspect":[true,0]'),
        raw.replace(b'1\n', b'2\n', 1),
        raw.replace(b'nw.study.fx9.depth', b'nw.render.present'),
        raw.replace(b'"scope":', b'"renderer":"SDF","scope":'),
        raw.replace(b'"scope":', b'"peer":"../../outside","scope":'),
        raw.replace(b'"scope":', b'"material":"foreign","scope":'),
        b" " + raw, raw + b"\xff", raw + bytes(4096),
        F.HEADER + b"[" * 1500 + b"]" * 1500,
    ]


class RawSourceTests(unittest.TestCase):
    def test_exact_schema_credit_and_layout_excluding_identity(self):
        raw = F.encode(F.DEFAULT_LAYOUT)
        self.assertEqual(F.parse(raw), dict(F.DEFAULT_LAYOUT))
        moved = {**F.DEFAULT_LAYOUT, "inspect": (44, -12)}
        changed = F.encode(moved)
        self.assertNotEqual(sha256(raw).digest(), sha256(changed).digest())
        self.assertEqual(F.parse(changed), moved)
        a, b = _body(raw), _body(changed)
        a.pop("layout")
        b.pop("layout")
        self.assertEqual(a, b)
        self.assertTrue(F.EDITOR_ID.startswith("nw08-fx9-editor-v1:"))
        self.assertEqual([x["operator"] for x in a["nodes"]],
                         ["nw.study.fx9.mesh", "nw.study.fx9.camera", "nw.study.fx9.depth"])

    def test_malformed_sources_fail_pure_parser(self):
        for bad in _malformed_sources():
            with self.subTest(prefix=bad[:30], last=bad[-37:]):
                with self.assertRaises(F.StudyError):
                    F.parse(bad)

    @unittest.skipUnless(LINUX_PROTECTED_CAPTURE, CAPTURE_REASON)
    def test_malformed_refuses_before_second_directory_or_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.nwfx9"
            for bad in _malformed_sources():
                with self.subTest(prefix=bad[:30], last=bad[-37:]):
                    p.write_bytes(bad)
                    real = F._directory
                    accessed = []
                    def watch(path):
                        accessed.append(path)
                        if path != p.parent:
                            raise AssertionError("evidence was accessed for invalid raw bytes")
                        return real(path)
                    with patch.object(F, "_directory", side_effect=watch), self.assertRaises(E.EditorError):
                        E.GraphEditorSession.open_fx9_depth(p, evidence_directory=p.parent / "untouchable")
                    self.assertEqual(accessed, [p.parent])

    @unittest.skipUnless(LINUX_PROTECTED_CAPTURE, CAPTURE_REASON)
    def test_metadata_gate_never_data_opens_unclassified_inert_leaf(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            regular = p / "identity"
            regular.write_bytes(b"only inert test bytes")
            fifo = p / "fifo"
            os.mkfifo(fifo)
            link = p / "symlink"
            link.symlink_to(regular)
            hard = p / "hardlink"
            os.link(regular, hard)
            for name in (fifo.name, link.name, hard.name):
                with self.subTest(name=name), F._directory(p) as directory, \
                        patch.object(F.os, "open", wraps=F.os.open) as op, \
                        patch.object(F, "_open_pinned_regular", side_effect=AssertionError) as data:
                    with self.assertRaises(F.StudyError):
                        F._read(directory, name, 64)
                    op.assert_called_once_with(name, F._metadata_flags(), dir_fd=directory)
                    data.assert_not_called()
            hard.unlink()
            with F._directory(p) as directory, \
                    patch.object(F.os, "open", wraps=F.os.open) as op, \
                    patch.object(F.os, "fstat", return_value=SimpleNamespace(st_mode=stat.S_IFCHR)), \
                    patch.object(F, "_open_pinned_regular", side_effect=AssertionError) as data:
                # The only physical leaf remains a regular inert text file.
                # A mocked character mode must refuse at the metadata gate.
                with self.assertRaises(F.StudyError):
                    F._read(directory, regular.name, 64)
                op.assert_called_once_with(regular.name, F._metadata_flags(), dir_fd=directory)
                data.assert_not_called()
            with F._directory(p) as directory, \
                    patch.object(F.os, "open", wraps=F.os.open) as op, \
                    patch.object(F, "_require_procfs", side_effect=F.StudyError("fake procfs")):
                with self.assertRaisesRegex(F.StudyError, "fake procfs"):
                    F._read(directory, regular.name, 64)
                self.assertEqual(len(op.call_args_list), 2)
                self.assertTrue(all(call.args[1] & os.O_PATH for call in op.call_args_list))

    @unittest.skipUnless(LINUX_PROTECTED_CAPTURE, CAPTURE_REASON)
    def test_name_swap_reopen_cannot_select_new_inode_or_read_after_changed_stamp(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            old, new, moved = p / "same_name", p / "other", p / "renamed"
            old.write_bytes(b"ordinal-original")
            new.write_bytes(b"foreign-mutation")
            want = old.stat()
            actual_open = F._open_pinned_regular
            inspected = []

            def rebind_then_reopen(metadata):
                old.rename(moved)
                new.rename(old)
                leaf = actual_open(metadata)
                pinned = os.fstat(leaf)
                inspected.append((pinned.st_dev, pinned.st_ino))
                self.assertNotEqual(pinned.st_ino, old.stat().st_ino)
                return leaf

            with F._directory(p) as fd, \
                    patch.object(F, "_open_pinned_regular", side_effect=rebind_then_reopen), \
                    patch.object(F.os, "fdopen", side_effect=AssertionError("changed stamp must not read")) as data:
                with self.assertRaisesRegex(F.StudyError, "not the classified regular file"):
                    F._read(fd, old.name, 64)
                data.assert_not_called()
            self.assertEqual(inspected, [(want.st_dev, want.st_ino)])
            self.assertEqual(old.read_bytes(), b"foreign-mutation")

    def test_unsupported_host_refuses_before_any_file_open(self):
        source = PurePosixPath("/test/source.nwfx9")
        # Admit a valid path shape independently of the test host's pathlib
        # flavor, so the real descriptor-platform gate is exercised everywhere.
        with patch.object(F, "_path_parts", return_value=source), \
                patch.object(F.sys, "platform", "unsupported"), \
                patch.object(F.os, "open", side_effect=AssertionError) as op:
            with self.assertRaisesRegex(E.EditorError, "metadata-only capture"):
                E.GraphEditorSession.open_fx9_depth(str(source), evidence_directory="/test/evidence")
            op.assert_not_called()

    def test_windows_drive_anchor_refuses_before_directory_or_file_open(self):
        # Pure path simulation: native Windows anchors fail during shape
        # admission, not at the later metadata-platform gate.
        source = PureWindowsPath("C:/test/source.nwfx9")
        self.assertTrue(source.is_absolute())
        with patch.object(F, "Path", return_value=SimpleNamespace(absolute=lambda: source)), \
                patch.object(F, "_directory", side_effect=AssertionError) as directory, \
                patch.object(F.os, "open", side_effect=AssertionError) as op:
            with self.assertRaisesRegex(E.EditorError, "path outside bounded local form"):
                E.GraphEditorSession.open_fx9_depth(str(source), evidence_directory="C:/test/evidence")
            directory.assert_not_called()
            op.assert_not_called()

    def test_private_artifact_refuses_ordinary_open_and_preview_flags(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "renamed.nwgraph"
            path.write_bytes(F.encode(F.DEFAULT_LAYOUT))
            with patch.object(E.nw03_compiler, "_native_nw02_digest",
                              side_effect=AssertionError("unexpected digest")):
                with self.assertRaises(E.nw03_compiler.CompilerError):
                    E.GraphEditorSession.open(path)
            parser = S.build_parser()
            with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as failure:
                parser.parse_args(["diagnostic-fx9", "--graph", str(path),
                                   "--evidence-dir", td, "--preview"])
            self.assertEqual(failure.exception.code, 2)


@unittest.skipUnless(EVIDENCE, "requires independent exact FX9 custody directory")
@unittest.skipUnless(LINUX_PROTECTED_CAPTURE, CAPTURE_REASON)
class HeldSourceTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        for name, count, h in F.ASSETS:
            data = (Path(EVIDENCE) / name).read_bytes()
            self.assertEqual((len(data), sha256(data).hexdigest()), (count, h))
            (self.evidence / name).write_bytes(data)
        self.graph = self.root / "depth.nwfx9"
        self.graph.write_bytes(F.encode(F.DEFAULT_LAYOUT))

    def open(self):
        return E.GraphEditorSession.open_fx9_depth(self.graph, evidence_directory=self.evidence)

    def cli(self, *args):
        return [sys.executable, "-IB", str(ROOT / "tools/nw08_studio.py"),
                "diagnostic-fx9", "--graph", str(self.graph), "--evidence-dir", str(self.evidence), *args]

    def test_real_launcher_move_undo_redo_save_reopen_then_ordinary_refusal(self):
        saved = self.root / "second.nwfx9"
        run = subprocess.run(self.cli("--move", "44", "-12", "--save-as", str(saved)),
                             text=True, capture_output=True, timeout=20, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(result["history"]["after_move"]["inspect"], [44, -12])
        self.assertEqual(result["history"]["after_undo"]["inspect"], [0, 0])
        self.assertEqual(result["history"]["after_redo"]["inspect"], [44, -12])
        self.assertEqual(result["session"]["selection"], ["inspect"])
        self.assertEqual(result["session"]["editor_identity"], result["reopened"]["editor_identity"])
        self.assertFalse(result["reopened"]["semantic_digest_canonical"])
        self.assertEqual(result["reopened"]["layout"]["inspect"], [44, -12])
        self.assertEqual(result["reopened"]["source_sha256"], sha256(saved.read_bytes()).hexdigest())
        self.assertNotEqual(saved.read_bytes(), self.graph.read_bytes())
        self.assertEqual(set(x.name for x in self.root.iterdir()), {"depth.nwfx9", "second.nwfx9", "evidence"})
        self.assertEqual(len(result["reopened"]["connections"]), 2)
        with self.assertRaises(E.nw03_compiler.CompilerError):
            E.GraphEditorSession.open(saved)

    def test_save_reopen_refuses_same_semantics_different_raw_layout_before_peer_or_model(self):
        saved = self.root / "swapped.nwfx9"
        replacement = F.encode({**F.DEFAULT_LAYOUT, "inspect": (77, 12)})
        real_save, real_directory, real_parse = F.save_source, F._directory, F.parse
        open_dirs, checked_raw = [], []
        self.assertEqual(F.parse(replacement)["inspect"], (77, 12))

        def save_then_rebind(*args, **kwargs):
            path, raw_sha = real_save(*args, **kwargs)
            self.assertEqual(path, saved)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), raw_sha)
            self.assertNotEqual(sha256(replacement).hexdigest(), raw_sha)
            other = path.with_suffix(".temporary")
            other.write_bytes(replacement)
            os.replace(other, path)
            return path, raw_sha

        def watch_directory(path):
            open_dirs.append(path)
            return real_directory(path)

        def watch_parse(raw):
            checked_raw.append(raw)
            return real_parse(raw)

        stdout, stderr = io.StringIO(), io.StringIO()
        argv = self.cli()[3:] + ["--move", "44", "-12", "--save-as", str(saved)]
        with patch.object(F, "save_source", side_effect=save_then_rebind), \
                patch.object(F, "_directory", side_effect=watch_directory), \
                patch.object(F, "parse", side_effect=watch_parse), \
                patch.object(F, "inspect", wraps=F.inspect) as cpu, \
                patch("sys.stderr", stderr), redirect_stdout(stdout):
            self.assertEqual(S.main(argv), 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(json.loads(stderr.getvalue())["error"], "FX9 saved bytes changed before reopen")
        self.assertEqual(saved.read_bytes(), replacement)
        self.assertEqual(open_dirs.count(self.evidence), 1)  # initial Open only
        self.assertEqual(len(checked_raw), 2)  # initial Open plus canonical Save validation
        self.assertNotIn(replacement, checked_raw)
        cpu.assert_called_once()  # initial inspection, never a post-Save operation

    def test_separate_ordinary_layout_before_and_after_without_touching_preview(self):
        def normal(path):
            original = E.GraphEditorSession.open(E.NW07_PROOF_GRAPH)
            node = original.node_ids[0]
            before = original.layout().get(node)
            original.set_layout(node, 17, -23)
            original.undo()
            self.assertEqual(original.layout().get(node), before)
            original.redo()
            original.save(path)
            reopened = E.GraphEditorSession.open(path)
            self.assertEqual(reopened.layout()[node], (17, -23))
            return reopened.semantic_identity()

        # Existing ordinary authoring fallback is enough for this regression;
        # do not execute or build the NW-02 helper for the ordinary control either.
        self.enterContext(patch.dict(os.environ, {"NODEWERK_NW03_TEST_DIGEST": "1"}))
        digest_before = normal(self.root / "ordinary-before.nwgraph")
        with ExitStack() as stack:
            for owner, names in (
                (S, ("StudioApplication", "PreviewPipeline", "create_preview_backend",
                     "toolchain_identity_for", "estimate_size_attribution")),
                (E, ("parse_graph_text", "semantic_digest_status", "structural_hashes",
                     "estimate_size_attribution")),
                (E.nw03_compiler, ("load_graph", "_native_nw02_digest",
                                   "parse_graph_text", "lower_to_fused_hlsl")),
                (E.nw05_export, ("export_graph",)),
            ):
                for name in names:
                    stack.enter_context(patch.object(owner, name,
                        side_effect=AssertionError("unexpected ordinary/device/compiler/cache: " + name)))
            output = stack.enter_context(redirect_stdout(io.StringIO()))
            self.assertEqual(S.main(self.cli()[3:] + ["--move", "9", "10",
                             "--save-as", str(self.root / "after.nwfx9")]), 0)
            self.assertTrue(json.loads(output.getvalue())["ok"])
        self.assertEqual(normal(self.root / "ordinary-after.nwgraph"), digest_before)

    def test_exact_three_source_rows_fixed_y_independently_of_depth(self):
        report = self.open().inspect_fx9_depth()
        self.assertEqual(tuple(report["ordered_vertices"]), (42, 45, 31))
        self.assertEqual(report["clock_absolute_half_open"], [3914912, 4014455])
        self.assertEqual(report["reference_fhd_rect"], [240, 0, 1440, 1080])
        self.assertEqual(report["source_projection_y_bits"], "3faa9fbe")
        vb = (self.evidence / "original-stock-vb-f32le.bin").read_bytes()
        packet = (self.evidence / "chart-and-indices.bin").read_bytes()
        self.assertEqual(struct.unpack_from("<3I", packet, 642*16 + 24), (42,45,31))
        self.assertEqual(sha256(packet[642*16:]).hexdigest(), F.IB_SHA)
        positions = ((4197374, 594027, 2816027), (4128231, 1022514, 3116086),
                     (4314557, 1471330, 2470375))
        xzw_words = (("40d39be8","418c5d70","418c8be4"), ("40b7550d","41972f6e","41975c88"),
                     ("40f7e5dc","4190e625","41911408"))
        lens, old = map(_rational, ("3faa9fbe", "3f400c4b"))
        basis_y = tuple(map(_rational, ("3e6a7e7c", "3f6b948c", "bea27ef1")))
        old_screen_y, correct_y, direct_depths = [], [], []
        for i, row in enumerate(report["vertices"]):
            vi = row["index"]
            x, y, z = positions[i]
            self.assertEqual(row["chart_owner"], 1)
            self.assertEqual(row["q16"], positions[i])
            self.assertEqual(row["original_vb_row_hex"], vb[vi*32:(vi+1)*32].hex())
            offsets = (Fraction(-x-1408,262144), Fraction(y-50242,262144), Fraction(z+40569,262144))
            p, q, r = (_rn(a*b) for a,b in zip(offsets,basis_y,strict=True))
            view_y = _rn(_rn(p+q)+r)
            correct_word = _exact_f32(view_y*lens)
            old_word = _exact_f32(view_y*old)
            cx,cy,cz,cw = row["clip_bits"]
            self.assertEqual((cx,cz,cw), xzw_words[i])
            self.assertEqual(cy, correct_word)
            self.assertNotEqual(cy, old_word)
            w = _rational(cw)
            correct_y.append(float((1-_rational(cy)/w)*512))
            old_screen_y.append(float((1-_rational(old_word)/w)*512))
            direct_depths.append(_rational(cz)/w)
        self.assertLess(abs(report["barycenter_1024"][1] - sum(correct_y)/3), 1e-11)
        self.assertGreater(abs(report["barycenter_1024"][1] - sum(old_screen_y)/3), 55)
        self.assertLess(abs(report["screen_linear_depth"] - float(sum(direct_depths)/3)), 1e-14)
        self.assertGreater(abs(report["oriented_area_twice_px"]), 1)
        self.assertFalse(report["outside_inside_triangle"])

    def test_wrong_order_exclusivity_and_reference_controls(self):
        s = self.open()
        cap = s._capture
        with self.assertRaises(F.StudyError):
            F._inspect(cap, 2, (45,42,31))
        with self.assertRaises(F.StudyError):
            F._inspect(cap, True, (42,45,31))
        pkt = bytearray(cap.chart_and_index)
        struct.pack_into("<III", pkt, F.CHART_BYTES + 24, 45,42,31)
        with self.assertRaisesRegex(F.StudyError, "original ordered triangle"):
            F.inspect(replace(cap, chart_and_index=bytes(pkt)))
        pkt = bytearray(cap.chart_and_index)
        struct.pack_into("<I", pkt, 42*16+12, 0)
        with self.assertRaisesRegex(F.StudyError, "chart/canonical"):
            F.inspect(replace(cap, chart_and_index=bytes(pkt)))

    def test_bad_evidence_does_not_open_and_existing_capture_is_immutable(self):
        s = self.open()
        vb = self.evidence / F.ASSETS[0][0]
        original = vb.read_bytes()
        old = s.inspect_fx9_depth()
        for bad in (original[:-1], bytes([original[0]^1])+original[1:]):
            vb.write_bytes(bad)
            with self.assertRaises(E.EditorError):
                self.open()
        vb.unlink()
        with self.assertRaises(E.EditorError):
            self.open()
        self.assertEqual(s.inspect_fx9_depth(), old)
        s.set_layout("inspect", 10, 11)
        self.assertFalse(hasattr(s._undo[-1].document, "_capture"))
        s.undo()
        s.redo()
        self.assertEqual(s.layout()["inspect"], (10, 11))
        self.assertEqual(s.inspect_fx9_depth(), old)

    def test_symlink_hardlink_fifo_and_traversal_refuse(self):
        link = self.root / "linked.nwfx9"
        link.symlink_to(self.graph)
        with self.assertRaises(E.EditorError):
            E.GraphEditorSession.open_fx9_depth(link,evidence_directory=self.evidence)
        aliased_parent = self.root / "parentAlias"
        aliased_parent.symlink_to(self.evidence, target_is_directory=True)
        with self.assertRaises(E.EditorError):
            E.GraphEditorSession.open_fx9_depth(self.graph,evidence_directory=aliased_parent)
        with self.assertRaises(E.EditorError):
            E.GraphEditorSession.open_fx9_depth(self.graph,evidence_directory=str(self.evidence) + "/../evidence")
        vb = self.evidence / F.ASSETS[0][0]
        aliased_vb = self.root / F.ASSETS[0][0]
        os.link(vb,aliased_vb)
        with self.assertRaises(E.EditorError):
            self.open()
        aliased_vb.unlink()
        vb.unlink()
        os.mkfifo(vb)
        with self.assertRaises(E.EditorError):
            self.open()

    def test_nonlayout_no_export_cache_or_preview_before_io_and_bad_save(self):
        s = self.open()
        identity = s.semantic_identity()
        directory = self.root / "should-not-exist"
        for attempt in (
            lambda: s.set_parameter("mesh", "path", "foreign"),
            lambda: s.connect("mesh", "geometry", "inspect", "camera"),
            lambda: s.remove_node("inspect"),
            lambda: s.add_node("fake", "nw.render.present"),
            lambda: s.set_layout("inspect", 0, math.nan),
            lambda: s.set_layout("inspect", 0, 4097),
            lambda: s.set_layout("inspect", 0, True),
            lambda: s.set_timeline_tick(1),
            lambda: s.export(directory),
            lambda: s.export_report(directory),
            lambda: s.cache_key_inputs(),
            lambda: s.document,
            lambda: s.save(self.root / "private.nwgraph"),
            lambda: s.save(directory / "private.nwfx9"),
            lambda: s.save(self.graph),
        ):
            with self.assertRaises(E.EditorError):
                attempt()
        self.assertFalse(directory.exists())
        self.assertFalse((self.root / "private.nwgraph").exists())
        self.assertFalse(s.can_undo)
        self.assertEqual(s.semantic_identity(), identity)
        self.assertEqual(s.layout(), dict(F.DEFAULT_LAYOUT))
        shared = self.root / "shared"
        shared.mkdir()
        shared.chmod(0o777)
        with self.assertRaises(E.EditorError):
            s.save(shared / "unsafe.nwfx9")
        self.assertEqual(list(shared.iterdir()), [])
        alias = self.root / "used.nwfx9"
        alias.symlink_to(self.graph)
        with self.assertRaises(E.EditorError):
            s.save(alias)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(self.graph.read_bytes(), F.encode(F.DEFAULT_LAYOUT))
        self.assertFalse(any(x.name.startswith(".nw08-fx9-") for x in self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
