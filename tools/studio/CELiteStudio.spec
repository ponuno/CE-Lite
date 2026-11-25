# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir configuration for CELite Studio (Windows x64).

Build from the repository root:

    py -3.13 -m PyInstaller --noconfirm --clean \
        --distpath dist/studio --workpath build/studio \
        tools/studio/CELiteStudio.spec

Only application resources are collected.  Test fixtures, user projects,
game files, SQLite databases, logs and secrets are deliberately absent.
"""

import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
TOOLS = os.path.join(ROOT, "tools")
STUDIO = os.path.join(TOOLS, "studio")
ASSETS = os.path.join(TOOLS, "assets")

datas = [
    (os.path.join(STUDIO, "ui"), "studio/ui"),
    (os.path.join(TOOLS, "niflod", "profiles"), "niflod/profiles"),
]

# The legacy asset readers are imported through sys.path-based dynamic imports
# from niflod/converter.  Keep the modules as real files in ``assets/`` so
# their __file__-relative lookup continues to work in the bundle.
for name in sorted(os.listdir(ASSETS)):
    full = os.path.join(ASSETS, name)
    if (os.path.isfile(full) and name.endswith(".py")
            and not name.startswith("test_")):
        datas.append((full, "assets"))

hiddenimports = [
    "studio.desktop",
    "studio.desktop_entry",
    "studio.jobs.worker",
    "studio.api.app",
    "niflod.atlas_uv",
    "niflod.collision_write",
    "niflod.lod",
    "niflod.texture.image",
    "niflod.texture.recipes",
    "nif", "dds", "gamefs", "bsa", "convert_textures",
]
hiddenimports += collect_submodules("studio")
hiddenimports += collect_submodules("niflod")
hiddenimports += collect_submodules("converter")

excludes = [
    "PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy",
    "gi", "gtk", "cefpython3", "kivy",
    "matplotlib", "scipy", "pandas", "IPython", "notebook",
    "pytest", "_pytest", "tkinter",
]

analysis = Analysis(
    [os.path.join(STUDIO, "desktop_entry.py")],
    pathex=[TOOLS, ASSETS],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="CELiteStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

collection = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CELiteStudio",
)
