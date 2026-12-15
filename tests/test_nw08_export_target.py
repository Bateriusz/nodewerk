"""NW-58 portable Studio intent checks. No GUI, compiler or writer is invoked."""
from pathlib import Path
import os
import shutil
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw08_export_target import TargetError, TargetIntent, plan_target


def snapshot(folder):
    """Include names and identities: recreating matching sentinel bytes is not OK."""
    result = {}
    for item in folder.rglob("*"):
        info = item.lstat()
        content = item.read_bytes() if stat.S_ISREG(info.st_mode) else None
        result[item.relative_to(folder)] = (info.st_dev, info.st_ino, info.st_mode, content)
    return result


class TestTargetIntent(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "source"
        shutil.copytree(ROOT / "fixtures/nw08/linked-film", self.project)
        self.dependencies = self.root / "templates"
        self.dependencies.mkdir()
        self.output = self.root / "source-output"
        self.output.mkdir()

    def plan(self, action, selected):
        return plan_target(action, str(selected), project_root=self.project,
                           dependency_roots=(self.dependencies,))

    def test_safe_sibling_is_a_proposal_only(self):
        sibling = self.output / "sequence.export"
        sibling.mkdir()
        (sibling / "foreign").write_bytes(b"not ours")
        before = snapshot(self.root)
        for action, name in (("package", "sequence.nwp"), ("executable", "sequence.EXE")):
            self.assertEqual(self.plan(action, self.output / name),
                             TargetIntent(action, self.output, name))
        self.assertEqual(snapshot(self.root), before)

    def test_never_replace_writable_directories_or_files(self):
        folder = self.output / "build.nwp"
        folder.mkdir()
        (folder / "sentinel").write_bytes(b"not owned")
        foreign = self.output / "foreign.exe"
        foreign.write_bytes(b"MZ-unrelated")
        previous = self.output / "sequence.nwp"
        previous.write_bytes(b"last good output")
        before = snapshot(self.root)
        with patch("os.rename", side_effect=AssertionError), patch("os.replace", side_effect=AssertionError):
            for action, existing in (("package", folder), ("package", previous),
                                     ("executable", foreign)):
                with self.assertRaisesRegex(TargetError, "already exists"):
                    self.plan(action, existing)
            with self.assertRaisesRegex(TargetError, "filename"):
                self.plan("package", self.output)
        self.assertEqual(snapshot(self.root), before)

    def test_action_and_unmodified_picker_spelling(self):
        for action, name in (("package", "film.exe"), ("executable", "film.nwp"),
                             ("unknown", "film.exe"), ("package", "film"), ("package", ".nwp")):
            with self.assertRaises(TargetError):
                self.plan(action, self.output / name)
        for name in ("", "relative.exe", r"C:relative.exe", r"\\?\C:\file.exe",
                     r"\\server\share\file.exe", "/a/../film.exe", "//server/film.exe"):
            with self.assertRaises(TargetError):
                self.plan("executable", name)
        for tail in ("./film.exe", "../film.exe", "/film.exe", "film.exe/", "film.exe.",
                     "film.exe ", "film:stream.exe", "film?.exe", "bad\x00.exe", "bad\ud800.exe",
                     "NUL .more.exe", "com¹.exe", "LpT2.exe", "CONOUT$.exe", "SHORT~1.exe",
                     "AUX/film.exe", "folder./film.exe", "folder /film.exe", "LONGPA~1/film.exe"):
            with self.assertRaisesRegex(TargetError, "unambiguous"):
                self.plan("executable", f"{self.output}/{tail}")

    def test_source_overlap_in_either_direction_and_missing_parent(self):
        for parent in (self.root, self.project, self.project / "sub", self.root / "SOURCE",
                       self.dependencies, self.dependencies / "sub"):
            with self.assertRaisesRegex(TargetError, "outside"):
                self.plan("package", parent / "film.nwp")
        missing = self.output / "missing"
        with self.assertRaisesRegex(TargetError, "Cannot inspect"):
            self.plan("package", missing / "film.nwp")
        self.assertFalse(missing.exists())
        plain_file = self.output / "file.nwp"
        plain_file.write_bytes(b"not a directory")
        with self.assertRaisesRegex(TargetError, "existing directories"):
            self.plan("package", plain_file / "film.nwp")

    def test_leaf_lookup_errors_are_not_absence(self):
        target = self.output / "blocked.exe"
        original = Path.lstat

        def denied(path):
            if path == target:
                raise PermissionError
            return original(path)

        with patch.object(Path, "lstat", denied), self.assertRaisesRegex(TargetError, "Cannot inspect"):
            self.plan("executable", target)

    def test_parent_reparse_observation_and_existing_link(self):
        original = Path.lstat

        def reparse(path):
            if path == self.output:
                return SimpleNamespace(st_mode=stat.S_IFDIR,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, "lstat", reparse), self.assertRaisesRegex(TargetError, "reparse"):
            self.plan("package", self.output / "film.nwp")

        # No symlink privilege required on Windows. The portable Linux owner
        # additionally exercises real dangling and parent links.
        link = self.output / "foreign.exe"
        os.link(self.project / "sequence.nwgraph", link)
        with self.assertRaisesRegex(TargetError, "already exists"):
            self.plan("executable", link)
        if os.name == "posix":
            dangling = self.output / "dangling.exe"
            dangling.symlink_to(self.output / "absent")
            with self.assertRaisesRegex(TargetError, "already exists"):
                self.plan("executable", dangling)
            alias = self.output / "alias"
            alias.symlink_to(self.project, target_is_directory=True)
            with self.assertRaisesRegex(TargetError, "existing directories"):
                self.plan("package", alias / "film.nwp")
            self.assertTrue(dangling.is_symlink())
            self.assertTrue(alias.is_symlink())
