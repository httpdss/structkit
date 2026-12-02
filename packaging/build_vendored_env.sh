#!/usr/bin/env bash
# Build a relocatable CPython prefix with structkit installed into dist/venv.
#
# A plain `virtualenv` / `python -m venv` created on GitHub Actions is not
# shippable: bin/python is an absolute symlink into /opt/hostedtoolcache, and
# the standard library stays on the runner. This script vendors
# python-build-standalone instead so the .deb/.rpm run on Debian, Ubuntu,
# Fedora, and RHEL regardless of the host Python.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${DEST:-"${ROOT}/dist/venv"}"
INSTALL_ROOT="${INSTALL_ROOT:-/usr/lib/structkit/venv}"

PBS_RELEASE="20261201"
PYTHON_VERSION="3.11.18"

usage() {
    echo "Usage: $0 <amd64|arm64> [wheel]" >&2
    exit 2
}

ARCH="${1:-}"
WHEEL="${2:-}"
if [ -z "${ARCH}" ]; then
    usage
fi

case "${ARCH}" in
    amd64|x86_64)
        PBS_ARCH="x86_64-unknown-linux-gnu"
        SHA256="7fd4150a294393de06f419a5b4f4b76ade73ca6f8e976efc3363e7fe5a2044b2"
        ;;
    arm64|aarch64)
        PBS_ARCH="aarch64-unknown-linux-gnu"
        SHA256="ae6cd69e97d52f5332a4ee3fe163e5c212a1630183d553a219f9c55db298e713"
        ;;
    *)
        echo "Unsupported architecture: ${ARCH}" >&2
        usage
        ;;
esac

if [ -z "${WHEEL}" ]; then
    shopt -s nullglob
    wheels=("${ROOT}"/dist/*.whl)
    shopt -u nullglob
    if [ "${#wheels[@]}" -ne 1 ]; then
        echo "Expected exactly one wheel in dist/ (got ${#wheels[@]}). Pass the wheel path explicitly." >&2
        exit 1
    fi
    WHEEL="${wheels[0]}"
fi

if [ ! -f "${WHEEL}" ]; then
    echo "Wheel not found: ${WHEEL}" >&2
    exit 1
fi

TARBALL="cpython-${PYTHON_VERSION}+${PBS_RELEASE}-${PBS_ARCH}-install_only_stripped.tar.gz"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_RELEASE}/cpython-${PYTHON_VERSION}%2B${PBS_RELEASE}-${PBS_ARCH}-install_only_stripped.tar.gz"
CACHE_DIR="${STRUCTKIT_PBS_CACHE:-${XDG_CACHE_HOME:-${HOME}/.cache}/structkit/python-build-standalone}"
TARBALL_PATH="${CACHE_DIR}/${TARBALL}"

mkdir -p "${CACHE_DIR}" "${ROOT}/dist"

if [ ! -f "${TARBALL_PATH}" ]; then
    echo "Downloading ${TARBALL}"
    curl -fsSL -o "${TARBALL_PATH}.partial" "${URL}"
    mv "${TARBALL_PATH}.partial" "${TARBALL_PATH}"
fi

echo "${SHA256}  ${TARBALL_PATH}" | sha256sum -c -

WORKDIR="$(mktemp -d)"
cleanup() {
    rm -rf "${WORKDIR}"
}
trap cleanup EXIT

tar -xzf "${TARBALL_PATH}" -C "${WORKDIR}"
if [ ! -x "${WORKDIR}/python/bin/python" ] && [ ! -x "${WORKDIR}/python/bin/python3" ]; then
    echo "python-build-standalone archive did not contain python/bin/python" >&2
    exit 1
fi

rm -rf "${DEST}"
mkdir -p "$(dirname "${DEST}")"
mv "${WORKDIR}/python" "${DEST}"

PYTHON_BIN="${DEST}/bin/python"
if [ ! -x "${PYTHON_BIN}" ]; then
    PYTHON_BIN="${DEST}/bin/python3"
fi

"${PYTHON_BIN}" -c "import sys; print(f'Vendored CPython {sys.version}')"

"${PYTHON_BIN}" -m pip install --upgrade pip
"${PYTHON_BIN}" -m pip install "${WHEEL}"

rewrite_shebangs() {
    local prefix="$1"
    local shebang="#!${INSTALL_ROOT}/bin/python"
    local script first
    for script in "${prefix}"/bin/*; do
        [ -e "${script}" ] || continue
        [ -L "${script}" ] && continue
        [ -f "${script}" ] || continue
        # Skip ELF/binaries: reading "first line" of a file with no newline
        # would slurp the whole object.
        if [ "$(head -c 2 "${script}" 2>/dev/null || true)" != '#!' ]; then
            continue
        fi
        first="$(head -n 1 "${script}" || true)"
        case "${first}" in
            \#!*python*)
                {
                    printf '%s\n' "${shebang}"
                    tail -n +2 "${script}"
                } > "${script}.new"
                mv "${script}.new" "${script}"
                chmod +x "${script}"
                ;;
        esac
    done
}

rewrite_shebangs "${DEST}"

# Runtime users do not need pip/setuptools/wheel; drop them to keep packages smaller.
rm -rf "${DEST}/lib"/python*/site-packages/pip \
       "${DEST}/lib"/python*/site-packages/pip-*.dist-info \
       "${DEST}/lib"/python*/site-packages/setuptools \
       "${DEST}/lib"/python*/site-packages/setuptools-*.dist-info \
       "${DEST}/lib"/python*/site-packages/_distutils_hack \
       "${DEST}/lib"/python*/site-packages/pkg_resources \
       "${DEST}/lib"/python*/site-packages/wheel \
       "${DEST}/lib"/python*/site-packages/wheel-*.dist-info \
       "${DEST}/lib"/python*/site-packages/pip-*.virtualenv \
       "${DEST}/lib"/python*/site-packages/setuptools-*.virtualenv
rm -f "${DEST}/lib"/python*/site-packages/distutils-precedence.pth
rm -f "${DEST}/bin/pip" "${DEST}/bin/pip3" "${DEST}/bin/pip3."* \
      "${DEST}/bin/pip-"* \
      "${DEST}/bin/wheel" "${DEST}/bin/wheel3" \
      "${DEST}/bin/easy_install"*
find "${DEST}" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "${DEST}" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete 2>/dev/null || true

python3 "${ROOT}/packaging/validate_vendored_env.py" "${DEST}"

echo "Vendored environment ready at ${DEST}"
