# Pass the repo-root .env to the commands that read settings, when it exists.
env_file := if path_exists(".env") == "true" { "--env-file .env" } else { "" }

# List available commands.
default:
    @just --list

# Install the project and dev tools from uv.lock.
sync:
    uv sync --locked --all-extras

# Refresh uv.lock.
lock:
    uv lock

# Run pytest. Extra arguments are passed through.
test *args:
    uv run pytest {{args}}

# Run every flow against the public SMART Health IT launcher (network; no account).
test-launcher *args:
    AIOFHIR_LAUNCHER=1 uv run pytest tests/live/test_smart_launcher.py {{args}}

# Lint with ruff.
lint:
    uv run ruff check .

# Format with ruff.
fmt:
    uv run ruff format .

# Check formatting without writing files.
fmt-check:
    uv run ruff format --check .

# Typecheck with mypy strict.
typecheck:
    uv run mypy

# Apply ruff autofixes and format.
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Run the same checks as CI: sync, lint, format, mypy, pytest.
check: sync lint fmt-check typecheck test

# Discover SMART endpoints and the derived scope for FHIR_BASE.
discover:
    uv run {{env_file}} python examples/discover.py

# Seed Haste. SYNTHEA_DIR defaults to haste/synthea-data. LOG_LEVEL=DEBUG traces requests.
seed:
    SYNTHEA_DIR="{{ env_var_or_default('SYNTHEA_DIR', 'haste/synthea-data') }}" uv run python -m haste.seed

# Post a bundle file to FHIR_BASE as it is, and check every entry succeeded.
post-bundle path:
    uv run python -m haste.post_bundle {{path}}

# Delete the admin seed client (aiofhir-seed). Post haste/bundles/create-seed-client.json to seed again.
seed-cleanup:
    uv run python -m haste.seed --cleanup-client

# Check the patient access policy with $evaluate-policy and that aiofhir-seed needs its secret.
check-policy:
    uv run python -m haste.check_policy

# Sign in with the browser and print a patient-scoped search of each supported type.
smoke:
    uv run python -m haste.smoke

# Run the Streamlit demo on port 8765, the redirect URI the seeded smoke client allows.
demo:
    uv run --group demo streamlit run examples/streamlit_app.py --server.address localhost --server.port 8765 --server.headless true --browser.gatherUsageStats false
