#!/usr/bin/env python3
"""Collect runtime license files and generate third-party notices.

Run from the public project root with the isolated build environment active:

    python packaging/collect_notices.py OUTPUT_DIR

The helper is intentionally offline. It reads the pinned requirements and the
installed distribution metadata from the active interpreter, then copies the
license files that those distributions actually provide.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Iterable


# These direct links were checked against Qt's official source download index.
# Keep explicit entries so a new version is not assigned an unverified URL.
QT_SOURCE_LINKS = {
    "6.12.1": {
        "Qt": "https://download.qt.io/official_releases/qt/6.12/6.12.1/single/qt-everywhere-src-6.12.1.tar.xz",
        "Qt for Python (PySide6 and Shiboken6)": "https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz",
    },
}

QT_LICENSE_REFERENCE = "https://www.gnu.org/licenses/lgpl-3.0.txt"
QT_FOR_PYTHON_LICENSES = "https://doc.qt.io/qtforpython-6/licenses.html"


def normalized_name(name: str) -> str:
    """Apply PEP 503-style normalization without needing packaging."""
    return re.sub(r"[-_.]+", "-", name).lower()


def safe_component(value: str) -> str:
    component = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-_")
    return component or "unknown"


def parse_requirements(path: Path) -> list[tuple[str, str]]:
    pins: list[tuple[str, str]] = []
    for number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if "==" not in line:
            raise ValueError(
                f"{path.name}:{number}: expected an exact name==version pin; got {line!r}"
            )
        name, version = (part.strip() for part in line.split("==", 1))
        if not name or not version:
            raise ValueError(f"{path.name}:{number}: incomplete exact version pin")
        pins.append((name, version))
    return pins


def installed_distribution(
    installed: Iterable[importlib.metadata.Distribution], name: str, version: str
) -> importlib.metadata.Distribution | None:
    normalized = normalized_name(name)
    for distribution in installed:
        installed_name = distribution.metadata.get("Name")
        if (
            installed_name
            and normalized_name(installed_name) == normalized
            and distribution.version == version
        ):
            return distribution
    return None


def dist_info_license_entries(
    distribution: importlib.metadata.Distribution,
) -> tuple[list[tuple[PurePosixPath, Path]], list[PurePosixPath]]:
    """Return declared or conventionally named files inside this dist-info."""
    entries = list(distribution.files or ())
    declared = distribution.metadata.get_all("License-File") or []
    normalized_declared = [PurePosixPath(item.replace("\\", "/")) for item in declared]
    found: list[tuple[PurePosixPath, Path]] = []

    for entry in entries:
        relative = PurePosixPath(str(entry).replace("\\", "/"))
        parts = relative.parts
        dist_info_index = next(
            (index for index, part in enumerate(parts) if part.lower().endswith(".dist-info")),
            None,
        )
        if dist_info_index is None:
            continue
        within_dist_info = PurePosixPath(*parts[dist_info_index + 1 :])
        if not within_dist_info.parts:
            continue

        if normalized_declared:
            is_declared = any(
                within_dist_info == candidate
                or within_dist_info == PurePosixPath("licenses", *candidate.parts)
                for candidate in normalized_declared
            )
        else:
            basename = within_dist_info.name.lower()
            is_declared = basename.startswith(("license", "copying", "notice", "copyright"))
        if not is_declared:
            continue

        try:
            source = Path(distribution.locate_file(entry))
        except (OSError, ValueError):
            continue
        if source.is_file():
            output_relative = within_dist_info
            if output_relative.parts[0].lower() == "licenses":
                output_relative = PurePosixPath(*output_relative.parts[1:])
            found.append((output_relative, source))

    # Some older wheels have no License-File metadata but do contain a license
    # in dist-info/licenses; include all of those files rather than guessing a
    # license from the metadata's short License field.
    # Check each declared filename independently so incomplete wheels are
    # reported instead of silently appearing complete.
    missing_declared: list[PurePosixPath] = []
    if normalized_declared:
        found_keys = {
            tuple(part.casefold() for part in relative.parts): source
            for relative, source in found
        }
        for candidate in normalized_declared:
            wanted = tuple(part.casefold() for part in candidate.parts)
            if wanted not in found_keys:
                missing_declared.append(candidate)
    return found, missing_declared


def copy_license_files(
    distribution: importlib.metadata.Distribution,
    output_root: Path,
) -> tuple[list[str], list[str]]:
    package = distribution.metadata.get("Name") or "unknown"
    directory = output_root / "licenses" / (
        f"{safe_component(normalized_name(package))}-{safe_component(distribution.version)}"
    )
    copied: list[str] = []
    issues: list[str] = []
    license_entries, missing_declared = dist_info_license_entries(distribution)
    issues.extend(
        f"{package} {distribution.version}: metadata declares {name}, but it is not installed"
        for name in missing_declared
    )

    for relative, source in license_entries:
        target = directory.joinpath(*relative.parts)
        try:
            target.resolve().relative_to(directory.resolve())
        except ValueError:
            issues.append(f"{package} {distribution.version}: unsafe license path {relative}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied.append(target.relative_to(output_root).as_posix())

    if not copied and not issues:
        issues.append(f"{package} {distribution.version}: no license text was installed")
    return copied, issues


def python_license_source() -> Path | None:
    base = Path(sys.base_prefix)
    for candidate in ("LICENSE.txt", "LICENSE", "LICENSE.rst", "LICENSE.md"):
        path = base / candidate
        if path.is_file():
            return path
    return None


def package_license_expression(distribution: importlib.metadata.Distribution) -> str:
    expression = distribution.metadata.get("License-Expression")
    if expression:
        return expression
    legacy = distribution.metadata.get("License")
    return legacy.strip() if legacy and legacy.strip() else "Not stated in package metadata"


def write_report(
    destination: Path,
    requirements: list[tuple[str, str]],
    distributions: list[importlib.metadata.Distribution],
    copied: dict[str, list[str]],
    missing: list[str],
    qt_versions: tuple[str, str] | None,
    qt_license_texts: list[str],
    qt_source_notes: list[str],
) -> None:
    lines = [
        "Third-Party Software and License Information",
        "",
        "Runtime dependencies pinned in requirements.txt:",
    ]
    by_name = {
        normalized_name(distribution.metadata.get("Name", "")): distribution
        for distribution in distributions
    }
    for requirement_name, requirement_version in requirements:
        distribution = by_name.get(normalized_name(requirement_name))
        if distribution is None:
            lines.append(f"- {requirement_name} {requirement_version}: not installed in the build environment")
            continue
        expression = package_license_expression(distribution)
        lines.append(f"- {requirement_name} {requirement_version}: {expression}")
        package_files = copied.get(normalized_name(requirement_name), [])
        if package_files:
            lines.extend(f"  License file: {filename}" for filename in package_files)

    lines.extend(
        [
            "",
            "Python runtime:",
            f"- Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} license: licenses/Python/LICENSE.txt",
            "",
            "Project licenses:",
            "- Dyson Desk project: MIT License. See licenses/Project/LICENSE.",
            "- lamp_protocol: MIT License; see licenses/lamp_protocol/LICENSE.",
            "",
            "Qt, PySide6 Essentials, and Shiboken6:",
        ]
    )
    if qt_versions:
        pyside_version, shiboken_version = qt_versions
        lines.extend(
            [
                f"- PySide6_Essentials {pyside_version} and shiboken6 {shiboken_version} package metadata lists LGPL-3.0-only, GPL-2.0-only, and GPL-3.0-only options.",
                f"- Qt for Python documents Qt as available under LGPLv3; the LGPLv3 text is at {QT_LICENSE_REFERENCE}.",
                f"- Qt for Python license and third-party notices: {QT_FOR_PYTHON_LICENSES}",
            ]
        )
        lines.extend(f"- Included license text: {license_path}" for license_path in qt_license_texts)
        if pyside_version == shiboken_version and pyside_version in QT_SOURCE_LINKS:
            sources = QT_SOURCE_LINKS[pyside_version]
            lines.extend(
                [
                    f"- Qt {pyside_version} source: {sources['Qt']}",
                    f"- PySide6/Shiboken6 {pyside_version} source: {sources['Qt for Python (PySide6 and Shiboken6)']}",
                ]
            )
        else:
            lines.append("- No verified source archive link is configured for these Qt for Python versions.")
            qt_source_notes.append(
                "Qt/PySide/Shiboken source archive link not configured for versions "
                f"{pyside_version} and {shiboken_version}"
            )
    else:
        lines.append("- PySide6_Essentials and shiboken6 are not both installed at the pinned versions.")
        qt_source_notes.append("Qt/PySide/Shiboken versions could not be verified from the installed distributions")

    if missing or qt_source_notes:
        lines.extend(["", "Missing license files or source link checks:"])
        lines.extend(f"- {item}" for item in [*missing, *qt_source_notes])
    else:
        lines.extend(["", "License file check: no missing license texts reported."])

    destination.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def collect(output_path: Path) -> int:
    project_root = Path(__file__).resolve().parents[1]
    output_root = output_path.expanduser().resolve()
    requirements_path = project_root / "requirements.txt"
    requirements = parse_requirements(requirements_path)
    output_root.mkdir(parents=True, exist_ok=True)

    installed = list(importlib.metadata.distributions())
    selected: list[importlib.metadata.Distribution] = []
    missing: list[str] = []
    copied: dict[str, list[str]] = {}

    for name, version in requirements:
        distribution = installed_distribution(installed, name, version)
        if distribution is None:
            missing.append(f"{name} {version}: pinned distribution is not installed")
            continue
        selected.append(distribution)
        package_files, package_issues = copy_license_files(distribution, output_root)
        copied[normalized_name(name)] = package_files
        missing.extend(package_issues)

    python_license = python_license_source()
    if python_license is None:
        missing.append(f"Python {sys.version_info.major}.{sys.version_info.minor}: no license text found beside the base interpreter")
    else:
        python_target = output_root / "licenses" / "Python" / "LICENSE.txt"
        python_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(python_license, python_target)

    project_copy_specs = (
        ("LICENSE", output_root / "licenses" / "Project" / "LICENSE", "Desk Light project"),
        ("lamp_protocol/LICENSE", output_root / "licenses" / "lamp_protocol" / "LICENSE", "lamp_protocol"),
    )
    for source, target, label in project_copy_specs:
        if not (project_root / source).is_file():
            missing.append(f"{label}: expected {source} is absent from the project")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project_root / source, target)

    pyside = installed_distribution(installed, "PySide6_Essentials", next((v for n, v in requirements if normalized_name(n) == normalized_name("PySide6_Essentials")), ""))
    shiboken = installed_distribution(installed, "shiboken6", next((v for n, v in requirements if normalized_name(n) == normalized_name("shiboken6")), ""))
    qt_versions = (pyside.version, shiboken.version) if pyside and shiboken else None
    qt_source_notes: list[str] = []
    qt_license_texts: list[str] = []
    if qt_versions:
        lgpl_text = output_root / "licenses" / "Qt" / "LGPL-3.0-only.txt"
        if lgpl_text.is_file():
            qt_license_texts.append(lgpl_text.relative_to(output_root).as_posix())
        else:
            missing.append(
                "Qt/PySide6/Shiboken6: LGPL-3.0-only text was not supplied by the installed wheels "
                "or in licenses/Qt/LGPL-3.0-only.txt"
            )
        gpl_text = output_root / "licenses" / "Qt" / "GPL-3.0-only.txt"
        if gpl_text.is_file():
            qt_license_texts.append(gpl_text.relative_to(output_root).as_posix())

    report_path = output_root / "THIRD_PARTY_INFO.txt"
    write_report(
        report_path,
        requirements,
        selected,
        copied,
        missing,
        qt_versions,
        qt_license_texts,
        qt_source_notes,
    )

    if missing or qt_source_notes:
        print(f"Wrote {report_path.name}; {len(missing) + len(qt_source_notes)} license/source issue(s) need review.")
        for item in [*missing, *qt_source_notes]:
            print(f"  - {item}")
        return 1
    print(f"Collected license files and wrote {report_path.name}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="directory to receive license files and THIRD_PARTY_INFO.txt")
    arguments = parser.parse_args()
    try:
        return collect(arguments.output_dir)
    except (OSError, ValueError) as error:
        print(f"collect_notices: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
