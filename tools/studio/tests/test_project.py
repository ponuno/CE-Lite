"""Project creation, locking, snapshots and secret/path hygiene."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.errors import ProjectInUse, ValidationError  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402
from studio.util import export_directory, safe_path, safe_relative  # noqa: E402

import helpers  # noqa: E402


class ProjectTests(unittest.TestCase):
    def test_create_close_reopen_with_unicode_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            source_dir = os.path.join(temp, "исходники с пробелом")
            os.makedirs(source_dir)
            source = helpers.make_nif(source_dir, "модель 01.nif")
            root = os.path.join(temp, "проект — тест")
            project = ProjectService.create(
                root, name="Тестовый проект", source_path=source,
                inline_workers=True)
            project_id = project.project_id
            try:
                self.assertEqual(project.info()["source"]["basename"],
                                 "модель 01.nif")
            finally:
                project.close()
            again = ProjectService.open(root, inline_workers=True)
            try:
                self.assertEqual(again.project_id, project_id)
                self.assertTrue(again.info()["snapshot"]["supported"])
                self.assertTrue(os.path.isfile(os.path.join(root,
                                                            "studio.sqlite")))
                self.assertTrue(os.path.isfile(
                    os.path.join(root, "project.local.json")))
            finally:
                again.close()

    def test_second_writer_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                with self.assertRaises(ProjectInUse):
                    ProjectService.open(project.root, inline_workers=True)
            finally:
                project.close()

    def test_project_files_contain_no_secret_value(self):
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                with open(os.path.join(project.root, "project.json"),
                          "r", encoding="utf-8") as handle:
                    text = handle.read()
                self.assertNotIn("api_key", text.lower())
                self.assertNotIn("sk-", text)
                self.assertNotIn(project.source_path, text)
            finally:
                project.close()

    def test_source_snapshot_detects_missing_source(self):
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                os.unlink(project.source_path)
                snapshot = project.refresh_snapshot()
                self.assertFalse(snapshot["supported"])
                self.assertIn("missing", " ".join(snapshot["blocking"]).lower())
            finally:
                project.close()

    def test_unsupported_kind_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            source = helpers.make_nif(temp)
            from studio.errors import Unsupported
            with self.assertRaises(Unsupported):
                ProjectService.create(
                    os.path.join(temp, "p"), name="x", source_path=source,
                    kind="location", inline_workers=True)

    def test_user_files_under_staging_are_not_deleted(self):
        with tempfile.TemporaryDirectory() as temp:
            source = helpers.make_nif(
                os.path.join(temp, "project", "staging", "user-input"))
            project = ProjectService.open(
                os.path.join(temp, "project"), inline_workers=True) \
                if os.path.isfile(os.path.join(temp, "project", "project.json")) \
                else ProjectService.create(
                    os.path.join(temp, "project"), name="staging",
                    source_path=source, inline_workers=True)
            try:
                self.assertTrue(os.path.isfile(source))
            finally:
                project.close()

    def test_skinned_source_is_not_advertised_as_supported(self):
        with tempfile.TemporaryDirectory() as temp:
            source = helpers.make_nif(temp, "skinned.nif", skinning=True)
            project = helpers.ProjectService.create(
                os.path.join(temp, "project"), name="skinned",
                source_path=source, inline_workers=True)
            try:
                snapshot = project.refresh_snapshot()
                self.assertFalse(snapshot["supported"])
                self.assertTrue(any("skinned" in item.lower()
                                    for item in snapshot["blocking"]))
            finally:
                project.close()


class PathSafetyTests(unittest.TestCase):
    def test_traversal_and_absolute_paths_are_rejected(self):
        for value in ("../outside", "a/../../outside", "/etc/passwd",
                      "C:\\Windows\\win.ini", "\\\\server\\share"):
            with self.assertRaises(ValidationError, msg=value):
                safe_relative(value)

    def test_reserved_windows_names_are_rejected(self):
        with self.assertRaises(ValidationError):
            safe_relative("Data/CON.nif")
        with self.assertRaises(ValidationError):
            safe_relative("Data/trailing.")

    def test_safe_path_resolves_inside_root(self):
        with tempfile.TemporaryDirectory() as temp:
            path = safe_path(temp, "a/b/c.txt")
            self.assertTrue(path.startswith(os.path.realpath(temp)))

    def test_export_folder_is_project_owned_and_must_exist(self):
        with tempfile.TemporaryDirectory() as temp:
            export_id = "export_test"
            directory = os.path.join(temp, "exports", export_id)
            os.makedirs(directory)
            self.assertEqual(export_directory(temp, f"exports/{export_id}"),
                             os.path.realpath(directory))
            with self.assertRaises(ValidationError):
                export_directory(temp, "..\\outside")
            with self.assertRaises(ValidationError):
                export_directory(temp, "exports/missing")
            with self.assertRaises(ValidationError):
                export_directory(temp, "artifacts/not-an-export")


if __name__ == "__main__":
    unittest.main()
