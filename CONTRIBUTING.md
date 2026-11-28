# Contributing

Thanks for helping botanists everywhere! 🌱

## Setup
```bash
uv venv && uv pip install -e ".[dev]"
uv run pytest && uv run ruff check src tests && uv run ruff format --check src tests
```

## Principles (please keep them)
1. **Scientific integrity first.** Never fabricate data, never silently fall back to invented values, keep the
   source on every fact, keep conflicting values side by side.
2. **No reverse-engineering of private APIs.** Only integrate officially available or openly published
   endpoints, and document terms and licences in `ProviderInfo`.
3. **Provider confidence ≠ evidence.** Don't average scores across engines; extend `core/ranking.py` and
   `data/ranking.yaml` instead.
4. **Tests must run offline.** Mock HTTP with `respx`; add fixtures under `tests/fixtures/`.
5. **Fail visibly.** Provider errors must surface in `provider_errors`/`provider_runs`.

## Adding a provider
1. Create `providers/<name>.py` subclassing `BaseProvider` (or `IdentificationProvider`) with a complete
   `ProviderInfo` (capabilities, licence, terms URL, key env var).
2. Register it in `providers/registry.py`; add per-host timeout/concurrency in `core/http.py` if needed.
3. Use it from a service, add calibration to `data/ranking.yaml` for identification engines.
4. Add fixtures + tests, update the README provider table and `CHANGELOG.md`.

## Pull requests
Small, focused PRs with tests. Describe data sources and licensing implications.
