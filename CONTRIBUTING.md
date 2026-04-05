# Contributing

Thanks for your interest in contributing to `dicom-qr-gateway`. This
document explains the local setup and the expectations for patches.

## Local development

Requires Python 3.11+.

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

Browse the interactive docs at http://localhost:6000/docs.

## Workflow

1. Fork the repo and create a feature branch off `main`.
2. Write tests first — CI enforces **≥ 90 % line/branch coverage**.
3. Keep commits focused and messages descriptive.
4. Run `make lint format test` before pushing.
5. Open a pull request. CI must pass before review.

## Code style

- Formatter + linter: **ruff** (100-col line length; config in
  `pyproject.toml`). The formatter is Black-compatible.
- Type checker: **mypy** (strict-ish).
- Commit subject: imperative mood, ≤ 72 chars
  (e.g. `Fix C-MOVE status code handling`).

## Tests

- `pytest` + `pytest-cov` + FastAPI's `TestClient`.
- Mock pynetdicom with `unittest.mock.patch`; do **not** make real
  network calls in tests.
- Add a regression test with every bug fix.

## Reporting security issues

See [`SECURITY.md`](./SECURITY.md).
