#!/usr/bin/env bash
# Verify that generated SVGs in assets/ match tools/build_assets.py output against committed fixtures.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

python3 -B tools/build_assets.py --check
