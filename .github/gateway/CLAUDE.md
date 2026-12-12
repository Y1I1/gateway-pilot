# CLAUDE.md

Guidance for AI assistants working in this repository.

## Project

`review-gateway` — Python 3.12, managed with `uv`. Package code lives in `src/gateway/`:

| Package           | Responsibility                                    |
| ----------------- | ------------------------------------------------- |
| `gateway/policy/` | Review policy decisions                           |
| `gateway/github/` | GitHub API client (httpx)                         |
| `gateway/audit/`  | Audit records                                     |
| `gateway/kpi/`    | KPI computation                                   |

Tests live in `tests/unit/`, `tests/integration/` and `tests/acceptance/`.

## Rules

### 1. `policy/` is pure

`gateway/policy/` contains **pure functions over Pydantic (v2) models**:

- No network access (no `httpx`, no sockets, no imports from `gateway.github`).
- No file I/O (no `open`, `pathlib` reads/writes, env-file loading, logging to files).
- Inputs and outputs are Pydantic models or plain values; same input, same output.

Anything that talks to the outside world belongs in another package and passes data into `policy/`.

### 2. Work test-first

For every change:

1. Write the failing test first and run it to confirm it fails for the expected reason.
2. Write the minimum code to make it pass.
3. Refactor with the tests green.

HTTP calls in tests are mocked with `respx`; no test may hit the real network.

### 3. Append to `DEVLOG.md` after every task

After each task, append (never rewrite) an entry to `DEVLOG.md` containing:

- **Date**
- **What changed**
- **Decision made**
- **Alternatives considered** and why each was rejected
- **Evidence**: test names, test counts, coverage figures (paste the numbers, not "tests pass")

### 4. No unrequested features

Never add features that were not asked for. Record ideas under the **Future work** section of
`DEVLOG.md` instead.

## Commands

```sh
uv sync                                   # install everything
uv run pytest tests/unit --cov            # unit tests (likewise tests/integration, tests/acceptance)
uv run pytest --cov --cov-report=term-missing
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict mode; use `uv run python -m mypy` if Windows blocks mypy.exe
uv run bandit -c pyproject.toml -r src
uv run pre-commit run --all-files
```

CI (`.github/workflows/ci.yml`) runs `lint`, `unit`, `integration` and `acceptance` as separate jobs;
all must pass.
