---
type: how-to
audience: Developers who want to change the gateway, and the maintainer who releases it
---

# Contributing

Thanks for your interest in contributing to `dicom-qr-gateway`. This document explains the local setup and the expectations for patches.

## Local development

You need Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate   # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"
make test
```

Run the service locally:

```bash
make run                    # uvicorn --reload on :6000
```

To browse the interactive documentation, follow the [quick start](README.md#run-locally), because browsers block port 6000.

The Makefile has these other targets:

| Command | What it does |
|---|---|
| `make install` | Installs the runtime dependencies only |
| `make dev` | Installs the runtime and development dependencies |
| `make lint` | Runs `ruff check`, `ruff format --check` and mypy |
| `make format` | Runs `ruff format` and `ruff check --fix` |
| `make test` | Runs pytest |
| `make cov` | Runs pytest and writes an HTML coverage report to `htmlcov/` |
| `make docker-build` | Builds the image as `dicom-qr-gateway:local` |
| `make clean` | Removes caches and build output |

## Workflow

1. Fork the repository and create a feature branch off `main`.
2. Write tests first. CI enforces **at least 90% line and branch coverage**.
3. Keep commits focused and messages descriptive.
4. Run `make lint format test` before pushing.
5. Open a pull request. CI must pass before review.

CI runs on pushes and pull requests to `main`, and on tags that start with `v`. It lints on Python 3.11, and tests on Python 3.11 and 3.12.

## Code style

- The formatter and linter is **ruff**, with a 100-column line length and its configuration in `pyproject.toml`. The formatter is Black-compatible.
- The type checker is **mypy**, with settings that are close to strict.
- Commit subjects use the imperative mood, in 72 characters at most, such as `Fix C-MOVE status code handling`.

## Dependencies

The runtime dependencies are in both `pyproject.toml` and `requirements.txt`. The Docker image installs from `requirements.txt`, so change both files together.

## Tests

- The tests use `pytest`, `pytest-cov` and the FastAPI `TestClient`.
- Mock pynetdicom with `unittest.mock.patch`. Do not make real network calls in tests.
- Add a regression test with every bug fix.

## Releasing

Set the version, commit it, then tag and push:

```bash
# bump version + tag + push
echo '__version__ = "X.Y.Z"' > __version__.py
git commit -am "chore: release vX.Y.Z"
git tag -a vX.Y.Z -m "Release vX.Y.Z"
git push && git push --tags
```

CI runs on each tag that starts with `v`. It does not publish a package or an image.

## Reporting security issues

Follow the [security policy](./SECURITY.md).
