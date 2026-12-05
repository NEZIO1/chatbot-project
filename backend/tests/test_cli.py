import logging
import re
from importlib.metadata import entry_points
from typing import Annotated

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from app.auth import hash_key, require_client
from app.cli import app as cli_app
from app.db.models import ApiClient
from app.db.session import get_session
from app.main import create_app

runner = CliRunner()

# Typer forces a color terminal when GITHUB_ACTIONS (or FORCE_COLOR) is set, so in CI the help
# text comes with ANSI escape codes that split option names like `--dev`. Strip them before
# looking for text in help output.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(text: str) -> str:
    return _ANSI.sub("", text)


@pytest.fixture(autouse=True)
def cli_session(monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
    """Point the CLI at the test transaction, so nothing it commits outlives the test.

    Every command opens its own Session, as in production, but on the connection of `db_session`
    with savepoints: a commit releases a savepoint instead of ending the outer transaction.
    """
    factory = sessionmaker(bind=db_session.get_bind(), join_transaction_mode="create_savepoint")
    monkeypatch.setattr("app.cli.SessionLocal", factory)


def stored_clients(db_session: Session) -> list[ApiClient]:
    db_session.expire_all()
    return list(db_session.scalars(select(ApiClient).order_by(ApiClient.nome)))


# --- criar-chave -------------------------------------------------------------------------------


def test_criar_chave_prints_the_key_once_and_stores_only_its_hash(db_session: Session):
    result = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])

    assert result.exit_code == 0
    key = result.stdout.strip()
    assert key.startswith("dck_")
    # stdout is only the key (easy to capture in a script); the guidance goes to stderr.
    assert "\n" not in key
    assert result.output.count(key) == 1
    (client,) = stored_clients(db_session)
    assert client.nome == "postman"
    assert client.ativo is True
    assert client.key_hash == hash_key(key)
    assert client.key_hash != key


def test_criar_chave_warns_on_stderr_that_the_key_is_shown_once():
    result = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])

    assert "uma única vez" in result.stderr
    assert "postman" in result.stderr


def test_criar_chave_rejects_a_repeated_name(db_session: Session):
    first = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])
    first_key = first.stdout.strip()

    second = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])

    assert second.exit_code == 1
    assert "já existe" in second.stderr
    assert "postman" in second.stderr
    assert second.stdout == ""  # no key is printed on failure
    (client,) = stored_clients(db_session)
    assert client.key_hash == hash_key(first_key)  # the first key is untouched


def test_criar_chave_rejects_the_name_of_a_revoked_client(db_session: Session):
    runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])
    runner.invoke(cli_app, ["revogar-chave", "--nome", "postman"])

    result = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])

    assert result.exit_code == 1
    assert "revogado" in result.stderr
    assert len(stored_clients(db_session)) == 1


@pytest.mark.parametrize("nome", ["", "   ", "x" * 65])
def test_criar_chave_rejects_invalid_names(db_session: Session, nome: str):
    result = runner.invoke(cli_app, ["criar-chave", "--nome", nome])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert stored_clients(db_session) == []


def test_criar_chave_trims_the_name(db_session: Session):
    result = runner.invoke(cli_app, ["criar-chave", "--nome", "  web  "])

    assert result.exit_code == 0
    assert [c.nome for c in stored_clients(db_session)] == ["web"]


def test_criar_chave_requires_a_name():
    result = runner.invoke(cli_app, ["criar-chave"])

    assert result.exit_code == 2  # Click usage error


# --- revogar-chave -----------------------------------------------------------------------------


def test_revogar_chave_deactivates_the_client(db_session: Session):
    runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])
    runner.invoke(cli_app, ["criar-chave", "--nome", "web"])

    result = runner.invoke(cli_app, ["revogar-chave", "--nome", "postman"])

    assert result.exit_code == 0
    assert {c.nome: c.ativo for c in stored_clients(db_session)} == {"postman": False, "web": True}


def test_revogar_chave_unknown_client_fails(db_session: Session):
    result = runner.invoke(cli_app, ["revogar-chave", "--nome", "fantasma"])

    assert result.exit_code == 1
    assert "não encontrado" in result.stderr
    assert "fantasma" in result.stderr


def test_revogar_chave_is_idempotent(db_session: Session):
    runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])
    runner.invoke(cli_app, ["revogar-chave", "--nome", "postman"])

    result = runner.invoke(cli_app, ["revogar-chave", "--nome", "postman"])

    assert result.exit_code == 0
    assert "já estava revogado" in result.stderr
    assert [c.ativo for c in stored_clients(db_session)] == [False]


# --- the CLI as a whole ------------------------------------------------------------------------


def test_help_lists_both_commands():
    result = runner.invoke(cli_app, ["--help"])

    assert result.exit_code == 0
    assert "criar-chave" in plain(result.stdout)
    assert "revogar-chave" in plain(result.stdout)


def test_cli_hides_local_variables_in_tracebacks():
    # Typer's pretty tracebacks print local variables by default, which would put a freshly
    # generated key on screen if a command failed after generating it.
    assert cli_app.pretty_exceptions_show_locals is False


def test_chatbot_script_is_installed():
    # `uv run chatbot ...` needs the console script, which needs the build backend in pyproject.
    scripts = entry_points(group="console_scripts", name="chatbot")

    assert [s.value for s in scripts] == ["app.cli:app"]


def test_ingest_commands_are_registered_in_the_root_app():
    root = runner.invoke(cli_app, ["--help"])
    run_help = runner.invoke(cli_app, ["ingest", "run", "--help"])
    backfill_help = runner.invoke(cli_app, ["ingest", "backfill", "--help"])

    assert root.exit_code == 0
    assert "ingest" in plain(root.output)
    assert run_help.exit_code == 0, run_help.output
    assert "--dev" in plain(run_help.output)
    assert backfill_help.exit_code == 0, backfill_help.output
    assert "--desde" in plain(backfill_help.output)
    assert "--dev" in plain(backfill_help.output)


def test_ingest_without_arguments_lists_its_commands():
    result = runner.invoke(cli_app, ["ingest"])

    assert "run" in plain(result.output)
    assert "backfill" in plain(result.output)


def test_cli_output_never_reaches_the_logs(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)

    result = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])

    key = result.stdout.strip()
    assert key not in caplog.text
    assert hash_key(key) not in caplog.text


def test_key_created_by_the_cli_works_until_it_is_revoked(db_session: Session):
    api = create_app()
    api.dependency_overrides[get_session] = lambda: db_session

    # This route exists only inside the tests: the real /v1 routes come in a later task.
    @api.get("/_test/me")
    def me(client: Annotated[ApiClient, Depends(require_client)]):
        return {"nome": client.nome}

    http = TestClient(api)

    created = runner.invoke(cli_app, ["criar-chave", "--nome", "postman"])
    headers = {"Authorization": f"Bearer {created.stdout.strip()}"}
    assert http.get("/_test/me", headers=headers).status_code == 200

    revoked = runner.invoke(cli_app, ["revogar-chave", "--nome", "postman"])
    assert revoked.exit_code == 0
    response = http.get("/_test/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"] == "application/problem+json"
