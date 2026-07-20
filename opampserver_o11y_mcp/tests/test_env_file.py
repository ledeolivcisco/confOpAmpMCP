"""Tests for .env loading.

The .env file is advertised in the README and .env.example, so these pin the
two things that make it useful: it is found without being pointed at, and an
exported variable still wins over it.
"""
import pytest

from opampserver_o11y_mcp.main import TOKEN_ENV, load_env_file


@pytest.fixture(autouse=True)
def clean_token(monkeypatch):
    monkeypatch.delenv(TOKEN_ENV, raising=False)


def write_env(directory, token: str) -> None:
    (directory / ".env").write_text(f"{TOKEN_ENV}={token}\n")


def test_loads_dot_env_from_cwd(tmp_path, monkeypatch):
    write_env(tmp_path, "from-file")
    monkeypatch.chdir(tmp_path)

    loaded = load_env_file()

    assert loaded == tmp_path / ".env"
    import os

    assert os.environ[TOKEN_ENV] == "from-file"


def test_exported_variable_beats_the_file(tmp_path, monkeypatch):
    write_env(tmp_path, "from-file")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(TOKEN_ENV, "from-environment")

    load_env_file()

    import os

    assert os.environ[TOKEN_ENV] == "from-environment"


def test_explicit_path_is_used(tmp_path, monkeypatch):
    elsewhere = tmp_path / "config"
    elsewhere.mkdir()
    write_env(elsewhere, "from-explicit")
    monkeypatch.chdir(tmp_path)

    loaded = load_env_file(str(elsewhere / ".env"))

    assert loaded == elsewhere / ".env"
    import os

    assert os.environ[TOKEN_ENV] == "from-explicit"


def test_missing_explicit_path_exits(tmp_path):
    with pytest.raises(SystemExit):
        load_env_file(str(tmp_path / "nope.env"))


def test_no_env_file_anywhere_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "opampserver_o11y_mcp.main.__file__", str(tmp_path / "pkg" / "main.py")
    )

    assert load_env_file() is None
