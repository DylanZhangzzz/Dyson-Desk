"""Create a Windows x64 installer and portable ZIP from this checkout."""

import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

from collect_notices import collect

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
APP = DIST / "DysonDesk"
BUILD = ROOT / "build"
VERSION = "0.1.1"
QT_TEXTS = {
    "LGPL-3.0-only.txt": "da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768",
    "GPL-3.0-only.txt": "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903",
}


def freeze():
    BUILD.mkdir(exist_ok=True)
    icon = (
        "from PySide6.QtWidgets import QApplication; import panel; "
        "app=QApplication([]); "
        "assert panel.tray_icon().pixmap(64,64).save('build/desk.ico','ICO')"
    )
    subprocess.run([sys.executable, "-B", "-c", icon], cwd=ROOT, check=True)
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "packaging/desktop.spec"],
        cwd=ROOT, check=True, env=dict(os.environ, PYINSTALLER_CONFIG_DIR=str(BUILD / "pyinstaller-cache")),
    )


def notices(nsis):
    qt = APP / "licenses" / "Qt"
    qt.mkdir(exist_ok=True, parents=True)
    for name, digest in QT_TEXTS.items():
        url = "https://raw.githubusercontent.com/qt/qtbase/v6.12.1/LICENSES/" + name
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read(100000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("Unexpected Qt license text for " + name)
        (qt / name).write_bytes(data)
    if collect(APP):
        raise RuntimeError("Review the missing third-party notices before publishing.")
    bootloader = next(f for f in importlib.metadata.files("pyinstaller") if f.name == "COPYING.txt")
    shutil.copyfile(bootloader.locate(), APP / "licenses" / "PyInstaller.txt")
    shutil.copyfile(nsis.parent / "COPYING", APP / "licenses" / "NSIS.txt")
    with (APP / "THIRD_PARTY_INFO.txt").open("a", encoding="utf-8") as stream:
        stream.write("""
This application uses unmodified Qt 6.12.1, PySide6 Essentials and Shiboken6
under LGPL v3. See licenses/Qt for the LGPL and GPL texts. The shared
libraries in _internal may be replaced with interface-compatible versions.
Reverse engineering for debugging modifications to these libraries is permitted.
Source downloads are listed above. For alternative access, open a request at
https://github.com/DylanZhangzzz/Dyson-Desk/issues referencing this release.

The PyInstaller bootloader license and exception are in licenses/PyInstaller.txt.
The installer uses NSIS. See licenses/NSIS.txt for its terms.
The unmodified certifi source is available from https://pypi.org/project/certifi/2026.11.20/#files.
""")


def smoke_test():
    # Keep Python installations and the build environment off the runtime path.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "QT_", "DESK_LIGHT_"))}
    system_root = os.environ["SystemRoot"]
    env["PATH"] = os.pathsep.join((str(Path(system_root) / "System32"), system_root))
    subprocess.run([APP / "DysonDesk.exe", "--self-test"], env=env, cwd=BUILD, check=True, timeout=35)
    subprocess.run([APP / "dyson-desk-cli.exe", "--dry-run", "gaming"], env=env, cwd=BUILD, check=True, timeout=25)


def package(nsis):
    notices(nsis)
    for name in ("README.md", "LICENSE", "skills/dyson-lamp/SKILL.md", "skills/dyson-lamp/agents/openai.yaml"):
        (APP / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, APP / name)
    smoke_test()
    paths = sorted(APP.rglob("*"))
    # Generate the uninstaller from the same manifest as the archive. Never
    # delete a directory recursively or touch settings and user-created files.
    manifest = []
    portable = DIST / "Dyson-Desk-Portable-x64.zip"
    with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for p in paths:
            relative = str(p.relative_to(APP))
            if p.is_symlink() or p.is_junction() or any(c in relative for c in '$"\n\r'):
                raise RuntimeError("Unexpected build output")
            if p.is_file():
                archive.write(p, p.relative_to(DIST))
                manifest.append(f'Delete "$INSTDIR\\{relative}"')
    folders = [f'RMDir "$INSTDIR\\{p.relative_to(APP)}"' for p in reversed(paths) if p.is_dir()]
    (BUILD / "uninstall-dirs.nsh").write_text("\n".join(folders) + "\n", encoding="utf-8-sig")
    (BUILD / "uninstall-files.nsh").write_text("\n".join(manifest) + "\n", encoding="utf-8-sig")
    subprocess.run(
        [nsis, "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={VERSION}", ROOT / "packaging" / "installer.nsi"],
        check=True, cwd=ROOT,
    )
    installer = DIST / "Dyson-Desk-Setup-x64.exe"
    with (DIST / "SHA256SUMS.txt").open("w", encoding="ascii", newline="\n") as stream:
        for artifact in (installer, portable):
            with artifact.open("rb") as src:
                digest = hashlib.file_digest(src, "sha256").hexdigest()
            stream.write(f"{digest}  {artifact.name}\n")
            print(artifact.name, artifact.stat().st_size, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makensis", required=True, type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or sys.maxsize < 2**32 or sys.version_info[:2] != (3, 12):
        parser.error("Use 64-bit Python 3.12 on Windows.")
    freeze()
    package(args.makensis.resolve(strict=True))
