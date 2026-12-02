#!/usr/bin/env python3
"""Validate that a vendored CPython prefix is self-contained and relocatable.

Linux .deb/.rpm packages ship this prefix at /usr/lib/structkit/venv. A
plain virtualenv created on a GitHub Actions runner is not relocatable:
bin/python is typically an absolute symlink into /opt/hostedtoolcache, and
the standard library is not copied into the venv. This checker rejects that
layout so broken packages fail the build instead of failing on install.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


class VendoredEnvError(ValueError):
    """The vendored environment is missing, dangling, or not self-contained."""


# Paths that mean the interpreter or console scripts still point at the
# machine that built the package, not at the install prefix.
_BUILD_MACHINE_MARKERS = (
    "/opt/hostedtoolcache/",
    "/home/runner/work/structkit/",
)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def assert_stdlib_packaged(venv_dir: Path) -> Path:
    """Require a real stdlib, not a venv that only contains site-packages."""
    markers = sorted(venv_dir.glob("lib/python3.*/os.py"))
    if not markers:
        raise VendoredEnvError(
            f"Python standard library is missing from {venv_dir}. "
            "A virtualenv only copies site-packages; the interpreter and "
            "stdlib must be vendored (for example via python-build-standalone)."
        )
    return markers[0]


def assert_interpreter_packaged(venv_dir: Path) -> Path:
    venv_dir = venv_dir.resolve()
    python = venv_dir / "bin" / "python"

    if not python.is_symlink() and not python.exists():
        raise VendoredEnvError(f"Python interpreter missing at {python}")

    if python.is_symlink():
        raw_target = Path(os.readlink(python))
        if raw_target.is_absolute() and not _is_within(raw_target, venv_dir):
            raise VendoredEnvError(
                f"{python} is an absolute symlink to {raw_target}, which is "
                f"outside {venv_dir}. This typically happens when a virtualenv "
                "is created on a CI runner (e.g. /opt/hostedtoolcache/...) "
                "and packaged as-is."
            )
        if not python.exists():
            raise VendoredEnvError(
                f"{python} is a dangling symlink to {raw_target}"
            )

    resolved = python.resolve()
    if not resolved.is_file():
        raise VendoredEnvError(f"{python} does not resolve to a regular file")
    if not os.access(resolved, os.X_OK):
        raise VendoredEnvError(f"{resolved} is not executable")
    if not _is_within(resolved, venv_dir):
        raise VendoredEnvError(
            f"{python} resolves to {resolved}, which is outside {venv_dir}"
        )
    return resolved


def _contains_build_machine_path(text: str) -> bool:
    return any(marker in text for marker in _BUILD_MACHINE_MARKERS)


def assert_no_build_machine_python_paths(venv_dir: Path) -> None:
    """Reject interpreter symlinks, shebangs, and pyvenv.cfg that point at CI."""
    venv_dir = Path(venv_dir)
    bin_dir = venv_dir / "bin"
    if not bin_dir.is_dir():
        raise VendoredEnvError(f"missing bin directory: {bin_dir}")

    problems: list[str] = []
    for entry in sorted(bin_dir.iterdir()):
        if entry.is_symlink():
            target = os.readlink(entry)
            if _contains_build_machine_path(target):
                problems.append(f"{entry} -> {target}")
            continue
        if not entry.is_file():
            continue
        try:
            with entry.open("rb") as handle:
                magic = handle.read(2)
        except OSError:
            continue
        if magic != b"#!":
            continue
        first_line = entry.read_text(errors="replace").splitlines()[0]
        if _contains_build_machine_path(first_line):
            problems.append(f"{entry}: {first_line}")

    pyvenv = venv_dir / "pyvenv.cfg"
    if pyvenv.is_file() and _contains_build_machine_path(pyvenv.read_text(errors="replace")):
        problems.append(f"{pyvenv} references a build-machine Python")

    if problems:
        raise VendoredEnvError(
            "vendored environment still references the build machine:\n"
            + "\n".join(problems)
        )


def assert_structkit_importable(venv_dir: Path) -> None:
    python = venv_dir / "bin" / "python"
    proc = subprocess.run(
        [str(python), "-c", "import structkit, sys; print(sys.executable)"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise VendoredEnvError(
            "bundled python could not import structkit:\n"
            f"{proc.stdout}{proc.stderr}"
        )


def validate_vendored_env(venv_dir: Path | str, execute: bool = True) -> None:
    venv_path = Path(venv_dir)
    if not venv_path.is_dir():
        raise VendoredEnvError(f"vendored environment directory not found: {venv_path}")
    assert_interpreter_packaged(venv_path)
    assert_stdlib_packaged(venv_path)
    assert_no_build_machine_python_paths(venv_path)
    if execute:
        assert_structkit_importable(venv_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a self-contained vendored CPython prefix."
    )
    parser.add_argument("venv_dir")
    parser.add_argument(
        "--skip-execute",
        action="store_true",
        help="Only check filesystem layout (do not run the bundled interpreter).",
    )
    args = parser.parse_args(argv)
    try:
        validate_vendored_env(Path(args.venv_dir), execute=not args.skip_execute)
    except VendoredEnvError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"OK: self-contained Python environment at {args.venv_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
