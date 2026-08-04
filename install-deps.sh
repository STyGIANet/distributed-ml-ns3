#!/usr/bin/env bash

with_apt=1
python_bin="${PYTHON_BIN:-python3}"

usage() {
    cat <<'USAGE'
Usage: ./install-deps.sh [options]

Default installs:
  - satgenpy generation and post-analysis dependencies
  - satviz dependencies, including the legacy CZML extractor imports
  - native Cartopy and gnuplot packages from apt

Intentionally not installed:
  - OpenMPI/MPI packages, because distributed-ml-ns3 uses MTP here
  - lcov, paper-only packages, or networkload

Options:
  --no-apt      Skip native apt packages, useful inside an already prepared image.
  --python PATH Python executable to use, default: $PYTHON_BIN or python3.
  -h, --help    Help.

Extra pip flags can be passed with PIP_ARGS, for example:
  PIP_ARGS="--user" ./install-deps.sh
USAGE
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-apt)
            with_apt=0
            ;;
        --python)
            if [[ $# -lt 2 ]]; then
                echo "error: --python requires a path" >&2
                exit 2
            fi
            python_bin="$2"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "error: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

if ! command -v "$python_bin" >/dev/null 2>&1; then
    echo "error: Python executable not found: $python_bin" >&2
    exit 1
fi

if ! "$python_bin" -m pip --version >/dev/null 2>&1; then
    echo "error: pip is not available for $python_bin" >&2
    exit 1
fi

if ! command -v git >/dev/null 2>&1; then
    echo "error: git is required to install exputilpy from GitHub" >&2
    exit 1
fi

apt_packages=(
    libproj-dev
    proj-data
    proj-bin
    libgeos-dev
    gnuplot
)

python_packages=(
    numpy
    astropy
    ephem
    networkx
    sgp4
    geopy
    matplotlib
    statsmodels
    cartopy
    pandas
    dms2dec
    czml3
    poliastro
    git+https://github.com/snkas/exputilpy.git@v1.6
)

echo "Installing focused Hypatia dependencies for distributed-ml-ns3"

if [[ "$with_apt" -eq 1 ]]; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "error: apt-get not found; rerun with --no-apt if native deps are already installed" >&2
        exit 1
    fi

    echo "Installing native satellite tooling dependencies..."
    sudo apt-get update || exit $?
    sudo apt-get install -y "${apt_packages[@]}" || exit $?
else
    echo "Skipping native apt packages."
fi

read -r -a pip_args <<< "${PIP_ARGS:-}"

echo "Installing satellite Python dependencies..."
"$python_bin" -m pip install "${pip_args[@]}" "${python_packages[@]}" || exit $?

echo "Focused Hypatia dependencies have been installed."
