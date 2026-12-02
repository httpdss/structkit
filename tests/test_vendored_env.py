import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))

from validate_vendored_env import (  # noqa: E402
    VendoredEnvError,
    validate_vendored_env,
)


HOSTED_TOOLCACHE_PYTHON = "/opt/hostedtoolcache/Python/3.11.17/x64/bin/python"
SHIM = ROOT / "packaging" / "structkit-shim.sh"


def _make_fake_interpreter(path: Path) -> None:
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _make_stdlib(venv: Path) -> None:
    stdlib = venv / "lib" / "python3.11"
    stdlib.mkdir(parents=True)
    (stdlib / "os.py").write_text("# stdlib marker\n")


def test_dangling_ci_python_symlink_is_rejected(tmp_path):
    """Reproduce the 3.3.1 .deb failure: bin/python points at the Actions runner."""
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").symlink_to(HOSTED_TOOLCACHE_PYTHON)
    _make_stdlib(venv)

    with pytest.raises(VendoredEnvError, match="hostedtoolcache|outside|dangling"):
        validate_vendored_env(venv, execute=False)


def test_venv_without_stdlib_is_rejected(tmp_path):
    venv = tmp_path / "venv"
    bin_dir = venv / "bin"
    bin_dir.mkdir(parents=True)
    _make_fake_interpreter(bin_dir / "python")
    (venv / "lib" / "python3.11" / "site-packages").mkdir(parents=True)

    with pytest.raises(VendoredEnvError, match="standard library"):
        validate_vendored_env(venv, execute=False)


def test_console_script_shebang_pointing_at_runner_is_rejected(tmp_path):
    venv = tmp_path / "venv"
    bin_dir = venv / "bin"
    bin_dir.mkdir(parents=True)
    _make_fake_interpreter(bin_dir / "python")
    _make_stdlib(venv)
    (bin_dir / "structkit").write_text(
        "#!/home/runner/work/structkit/structkit/dist/venv/bin/python\n"
        "from structkit.main import main\n"
    )

    with pytest.raises(VendoredEnvError, match="build machine"):
        validate_vendored_env(venv, execute=False)


def test_relative_in_tree_python_symlink_is_accepted(tmp_path):
    venv = tmp_path / "venv"
    bin_dir = venv / "bin"
    bin_dir.mkdir(parents=True)
    _make_fake_interpreter(bin_dir / "python3.11")
    (bin_dir / "python").symlink_to("python3.11")
    _make_stdlib(venv)

    validate_vendored_env(venv, execute=False)


def test_shim_reports_missing_env_for_dangling_python(tmp_path):
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(HOSTED_TOOLCACHE_PYTHON)

    env = os.environ.copy()
    env["STRUCTKIT_HOME"] = str(tmp_path)
    result = subprocess.run(
        ["bash", str(SHIM), "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 1
    assert "Python environment not found" in result.stderr
    assert str(tmp_path) in result.stderr
    assert "/usr/lib/structkit" not in result.stderr


def test_shim_invokes_bundled_python(tmp_path):
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    python = venv_bin / "python"
    python.write_text("#!/bin/sh\nprintf 'shim-ok %s\\n' \"$*\"\n")
    python.chmod(python.stat().st_mode | stat.S_IEXEC)
    (venv_bin / "structkit").write_text("# console script placeholder\n")

    env = os.environ.copy()
    env["STRUCTKIT_HOME"] = str(tmp_path)
    result = subprocess.run(
        ["bash", str(SHIM), "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0
    assert "shim-ok" in result.stdout
    assert str(venv_bin / "structkit") in result.stdout
    assert "--help" in result.stdout
