PYTHON ?= python3

.PHONY: build build-all test clean

# This machine -> dist/: zir-<os>-<arch> (one file, text interface) and the desktop app
# (.dmg on macOS, .zip on Windows, .tar.gz on Linux)
build:
	$(PYTHON) scripts/build.py

# macOS (arm64) + Linux (x86_64, arm64) + Windows via GitHub Actions -> dist/
build-all:
	$(PYTHON) scripts/build.py --all

test:
	.venv/bin/pytest -q

clean:
	rm -rf build dist .venv-build
