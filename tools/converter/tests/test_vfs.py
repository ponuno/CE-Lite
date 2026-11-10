"""VFS resolver tests: mod priority, provenance, MO2, path safety."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from converter.util import PathError, normalize_virtual  # noqa: E402
from converter.vfs import resolve_layers  # noqa: E402


def _write(path: str, data: bytes = b"x") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


class VfsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.data = os.path.join(self.root, "Data")
        self.mod_a = os.path.join(self.root, "Mod A")
        self.mod_b = os.path.join(self.root, "Mod B")

    def test_later_mod_wins_and_lower_case_identity(self):
        _write(os.path.join(self.data, "meshes", "crate.nif"), b"data")
        _write(os.path.join(self.mod_a, "meshes", "crate.nif"), b"mod-a")
        _write(os.path.join(self.mod_b, "MESHES", "CRATE.NIF"), b"mod-b")
        _write(os.path.join(self.data, "textures", "wall.dds"), b"tex")
        resolved = resolve_layers(self.data, mods=(self.mod_a, self.mod_b))
        files = {item["virtual_path"].lower(): item
                 for item in resolved["files"]}
        self.assertEqual(files["meshes/crate.nif"]["source_mod"], "Mod B")
        self.assertEqual(files["meshes/crate.nif"]["priority"], 2)
        self.assertIn("Mod A", files["meshes/crate.nif"]["shadowed_by"])
        self.assertIn("Data", files["meshes/crate.nif"]["shadowed_by"])
        self.assertEqual(files["meshes/crate.nif"]["sha256"],
                         hashlib.sha256(b"mod-b").hexdigest())
        self.assertEqual(resolved["counts"]["shadowed"], 2)
        self.assertEqual(len(resolved["files"]), 2)
        self.assertEqual(resolved["counts"]["by_kind"]["model"], 1)
        self.assertEqual(resolved["counts"]["by_kind"]["texture"], 1)

    def test_invalid_virtual_paths(self):
        for value in ("../escape.nif", "C:/game/data/x.nif", "/root/x.nif",
                      "\\\\server\\share\\x.nif", "a/b:c.nif"):
            with self.assertRaises(PathError, msg=value):
                normalize_virtual(value)
        self.assertEqual(normalize_virtual("meshes\\clutter\\crate.nif"),
                         "meshes/clutter/crate.nif")

    def test_mo2_profile_priority_and_disabled_mods(self):
        mo2 = os.path.join(self.root, "MO2")
        assets = os.path.join(self.root, "Game")
        os.makedirs(os.path.join(mo2, "profiles", "Default"))
        os.makedirs(os.path.join(mo2, "mods", "Low"))
        os.makedirs(os.path.join(mo2, "mods", "High"))
        os.makedirs(os.path.join(mo2, "mods", "Off"))
        os.makedirs(os.path.join(assets, "Data"))
        with open(os.path.join(mo2, "ModOrganizer.ini"), "w",
                  encoding="utf-8") as handle:
            handle.write("[General]\ngamePath=" + assets + "\n")
        with open(os.path.join(mo2, "profiles", "Default", "modlist.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("# MO2\n+High\n+Low\n-Off\n")
        _write(os.path.join(assets, "Data", "meshes", "x.nif"), b"data")
        _write(os.path.join(mo2, "mods", "Low", "meshes", "x.nif"), b"low")
        _write(os.path.join(mo2, "mods", "High", "meshes", "x.nif"), b"high")
        _write(os.path.join(mo2, "mods", "Off", "meshes", "y.nif"), b"off")
        resolved = resolve_layers(
            os.path.join(mo2, "profiles", "Default"),
            mo2=os.path.join(mo2, "profiles", "Default"))
        files = {item["virtual_path"].lower(): item
                 for item in resolved["files"]}
        self.assertEqual(files["meshes/x.nif"]["source_mod"], "High")
        self.assertNotIn("meshes/y.nif", files)
        self.assertEqual(len(resolved["layers"]), 3)
        self.assertTrue(any("plugin/load-order" in warning
                            for warning in resolved["warnings"]))

    def test_missing_layer_is_an_error(self):
        with self.assertRaises(PathError):
            resolve_layers(os.path.join(self.root, "does-not-exist"))

    def test_signature_is_stable(self):
        _write(os.path.join(self.data, "meshes", "crate.nif"), b"data")
        first = resolve_layers(self.data)
        second = resolve_layers(self.data)
        self.assertEqual(first["signature"], second["signature"])


if __name__ == "__main__":
    unittest.main()
