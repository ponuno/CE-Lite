"""Reproducible Windows x64 portable build for CELite Studio.

The developer runs this script; end users only unpack the resulting archive and
start ``CELiteStudio.exe``.  Build dependencies are pinned in
``requirements-desktop.txt`` and are *not* installed automatically.

Example:

    py -3.13 -m pip install -r tools/studio/requirements-release.txt
    py -3.13 tools/studio/build_windows.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
STUDIO = TOOLS / "studio"
DIST_ROOT = ROOT / "dist" / "studio"
BUILD_ROOT = ROOT / "build" / "studio"
APP_NAME = "CELiteStudio"
REQUIRED_BUILD = {
    "pywebview": "6.1",
    "pythonnet": "3.0.5",
    "pyinstaller": "6.16.0",
}
REQUIRED_RUNTIME = {
    "fastapi": "0.162.0",
    "uvicorn": "0.54.0",
    "numpy": "2.2.6",
    "Pillow": "11.2.1",
}


def _version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return ""


def _check_environment() -> dict:
    problems = []
    if os.name != "nt":
        problems.append("this build script produces a Windows x64 release")
    if sys.version_info[:2] != (3, 13):
        problems.append(f"Python 3.13 is required (found {sys.version.split()[0]})")
    if platform.machine().lower() not in ("amd64", "x86_64"):
        problems.append(f"x64 Python is required (found {platform.machine()})")
    for name, expected in REQUIRED_BUILD.items():
        found = _version(name)
        if not found:
            problems.append(f"{name} is not installed (expected {expected})")
        elif found != expected:
            problems.append(
                f"{name} {found} is installed; this release pins {expected}")
    for name, expected in REQUIRED_RUNTIME.items():
        found = _version(name)
        if not found:
            problems.append(f"runtime dependency {name} is not installed "
                            f"(expected {expected})")
        elif found != expected:
            problems.append(
                f"runtime dependency {name} {found} is installed; this "
                f"release pins {expected}")
    if problems:
        raise SystemExit("build environment is not reproducible:\n- "
                         + "\n- ".join(problems))
    return {
        "python": sys.version.split()[0],
        "architecture": platform.machine(),
        "platform": platform.platform(),
        "build_dependencies": {
            name: _version(name) for name in REQUIRED_BUILD},
        "runtime_dependencies": {
            name: _version(name) for name in REQUIRED_RUNTIME},
    }


def _run_tests() -> None:
    command = [sys.executable, "-B", "-m", "unittest", "discover",
               "-s", str(STUDIO / "tests")]
    print("running studio tests:", " ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit("studio tests failed; build aborted")


def _run_pyinstaller() -> Path:
    if DIST_ROOT.exists():
        shutil.rmtree(DIST_ROOT)
    if BUILD_ROOT.exists():
        shutil.rmtree(BUILD_ROOT)
    DIST_ROOT.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--distpath", str(DIST_ROOT), "--workpath", str(BUILD_ROOT),
        str(STUDIO / "CELiteStudio.spec"),
    ]
    print("running:", " ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit("PyInstaller failed")
    app_dir = DIST_ROOT / APP_NAME
    exe = app_dir / (APP_NAME + ".exe")
    if not exe.is_file():
        raise SystemExit(f"expected executable not found: {exe}")
    return app_dir


def _copy_release_documents(app_dir: Path, build_info: dict) -> None:
    for name in ("THIRD-PARTY-NOTICES.txt", "PORTABLE-README.md"):
        source = STUDIO / name
        if not source.is_file():
            raise SystemExit(f"missing release document: {source}")
        shutil.copy2(source, app_dir / name)
    info = dict(build_info)
    info["built_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    info["package"] = APP_NAME
    info["version"] = "0.1.0"
    (app_dir / "BUILD-INFO.json").write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _assert_no_forbidden_content(app_dir: Path) -> None:
    forbidden_suffixes = {
        ".nif", ".dds", ".tga", ".esm", ".esp", ".bsa", ".ba2",
        ".sqlite", ".sqlite3", ".db", ".psd", ".blend", ".7z", ".rar",
    }
    forbidden_names = {"project.local.json", ".studio.lock", ".env"}
    offenders = []
    for path in app_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in forbidden_suffixes or path.name in forbidden_names:
            offenders.append(str(path.relative_to(app_dir)))
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            offenders.append(str(path.relative_to(app_dir)))
    if offenders:
        raise SystemExit("release contains forbidden files:\n- "
                         + "\n- ".join(sorted(offenders)[:40]))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _make_zip(app_dir: Path) -> Path:
    archive = DIST_ROOT.parent / f"{APP_NAME}-0.1.0-win64-portable.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as bundle:
        for path in sorted(app_dir.rglob("*")):
            if path.is_file():
                bundle.write(path, arcname=(Path(APP_NAME) /
                                            path.relative_to(app_dir)).as_posix())
    checksums = DIST_ROOT.parent / f"{APP_NAME}-0.1.0-SHA256SUMS.txt"
    lines = [f"{_sha256(archive)}  {archive.name}",
             f"{_sha256(app_dir / (APP_NAME + '.exe'))}  "
             f"{APP_NAME}/{APP_NAME}.exe"]
    checksums.write_text("\n".join(lines) + "\n", encoding="ascii")
    return archive


def _directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*")
               if item.is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-tests", action="store_true",
                        help="build without running the studio suite")
    parser.add_argument("--no-zip", action="store_true",
                        help="leave only the onedir build")
    args = parser.parse_args(argv)
    info = _check_environment()
    if not args.skip_tests:
        _run_tests()
    app_dir = _run_pyinstaller()
    _copy_release_documents(app_dir, info)
    _assert_no_forbidden_content(app_dir)
    exe = app_dir / (APP_NAME + ".exe")
    print()
    print(f"portable directory: {app_dir}")
    print(f"executable:         {exe}")
    print(f"directory size:     {_directory_size(app_dir) / (1024 * 1024):.1f} MiB")
    print(f"exe sha256:         {_sha256(exe)}")
    if not args.no_zip:
        archive = _make_zip(app_dir)
        print(f"archive:            {archive}")
        print(f"archive size:       {archive.stat().st_size / (1024 * 1024):.1f} MiB")
        print(f"archive sha256:     {_sha256(archive)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
