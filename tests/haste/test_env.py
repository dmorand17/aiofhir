"""The Haste scripts read only the repo-root .env, and log through one redacting handler."""

from __future__ import annotations

import ast
import logging
import os
from pathlib import Path

import pytest

from aiofhir.log import IsoFormatter, RedactingFilter
from haste import env

HASTE_DIR = Path(env.__file__).parent
SCRIPTS = ("seed.py", "smoke.py", "check_policy.py", "record_fixtures.py")


def test_paths_point_at_the_repo_root() -> None:
    assert env.ENV_PATH == env.ROOT / ".env"
    assert (env.ROOT / "pyproject.toml").exists()


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_do_not_load_dotenv_themselves(name: str) -> None:
    """Every script goes through haste.env, so no other .env can sneak back in."""
    source = (HASTE_DIR / name).read_text()
    tree = ast.parse(source)
    imports = [
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    ]
    assert "dotenv" not in imports
    assert '"haste" / ".env"' not in source


def test_load_env_reads_only_the_given_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root_env = tmp_path / ".env"
    root_env.write_text("AIOFHIR_TEST_ROOT=root\n")
    haste_dir = tmp_path / "haste"
    haste_dir.mkdir()
    (haste_dir / ".env").write_text("AIOFHIR_TEST_ROOT=stale\nAIOFHIR_TEST_HASTE=stale\n")
    monkeypatch.delenv("AIOFHIR_TEST_ROOT", raising=False)
    monkeypatch.delenv("AIOFHIR_TEST_HASTE", raising=False)
    env.load_env(root_env)
    assert os.environ["AIOFHIR_TEST_ROOT"] == "root"
    assert "AIOFHIR_TEST_HASTE" not in os.environ


def test_start_script_loads_the_root_env_then_sets_up_logging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(env, "load_env", lambda: calls.append("load"))
    monkeypatch.setattr(env, "configure_logging", lambda: calls.append("logging"))
    env.start_script()
    assert calls == ["load", "logging"]


def test_configure_logging_installs_one_redacting_iso_handler() -> None:
    root = logging.getLogger()
    httpx_logger = logging.getLogger("httpx")
    saved = (root.level, list(root.handlers), httpx_logger.level)
    try:
        env.configure_logging("INFO")
        env.configure_logging("DEBUG")
        ours = [h for h in root.handlers if h.get_name() == "haste-cli"]
        assert len(ours) == 1
        assert isinstance(ours[0].formatter, IsoFormatter)
        assert any(isinstance(f, RedactingFilter) for f in ours[0].filters)
        assert root.level == logging.DEBUG
        assert httpx_logger.level == logging.WARNING
    finally:
        for handler in list(root.handlers):
            if handler not in saved[1]:
                root.removeHandler(handler)
        root.setLevel(saved[0])
        httpx_logger.setLevel(saved[2])


def test_configure_logging_rejects_an_unknown_level(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        env.configure_logging("loud")
    assert "loud" in capsys.readouterr().err
