#!/bin/sh
# One command, no dependencies: run the whole boundary test suite.
set -eu
cd "$(dirname "$0")"
PYTHONPATH=src python3 -m unittest discover -s tests -v
