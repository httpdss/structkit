#!/bin/bash
# Shim script for structkit CLI
# Executes structkit from the vendored Python environment

set -euo pipefail

STRUCTKIT_HOME="${STRUCTKIT_HOME:-/usr/lib/structkit}"
PYTHON_BIN="${STRUCTKIT_HOME}/venv/bin/python"
STRUCTKIT_MODULE="${STRUCTKIT_HOME}/venv/bin/structkit"

# -x is false for a dangling symlink, which is how a CI-built virtualenv
# (python -> /opt/hostedtoolcache/...) shows up after install on another host.
if [ ! -x "${PYTHON_BIN}" ]; then
    echo "Error: structkit Python environment not found at ${STRUCTKIT_HOME}" >&2
    echo "Please reinstall structkit." >&2
    exit 1
fi

# Invoke via the bundled interpreter so console-script shebangs cannot
# point at a build-machine Python that is absent at runtime.
exec "${PYTHON_BIN}" "${STRUCTKIT_MODULE}" "$@"
