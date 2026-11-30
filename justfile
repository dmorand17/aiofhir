# Haste Health tooling: just haste::seed, haste::smoke, ... (just --list haste)
mod haste

# Pass the repo-root .env to the commands that read settings, when it exists.
env_file := if path_exists(".env") == "true" { "--env-file .env" } else { "" }

# List available commands.
default:
    @just --list

# Install the project and dev tools from uv.lock.
sync:
    uv sync --locked --all-extras

# Refresh uv.lock after changing dependencies.
lock:
    uv lock

# Run pytest. Extra arguments are passed through.
test *args:
    uv run pytest {{args}}

# Run every flow against the public SMART Health IT launcher (network; no account).
test-launcher *args:
    AIOFHIR_LAUNCHER=1 uv run pytest tests/live/test_smart_launcher.py {{args}}

# Apply ruff autofixes and format.
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Run what CI runs: sync, lint, format check, mypy strict, pytest.
check: sync
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy
    uv run pytest

# Print a server's SMART endpoints, resource types and the scope sign-in asks for (FHIR_BASE).
discover:
    uv run {{env_file}} python examples/discover.py

# Run the Streamlit demo on port 8765, the redirect URI the seeded smoke client allows.
demo:
    uv run {{env_file}} --group demo streamlit run examples/streamlit_app.py --server.address localhost --server.port 8765 --server.headless true --browser.gatherUsageStats false
