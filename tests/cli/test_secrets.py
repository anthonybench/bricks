"""Tests for the ``write-secret`` and ``create-scope`` commands."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import typer
from typer.testing import CliRunner

import sleepybricks.cli.commands.secrets as secrets_cmd
from sleepybricks.cli.commands.secrets import SECRET_ENV_VAR, _parseWriteSecretArgs
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient

runner = CliRunner()


def testParseWriteSecretThreeArgForm() -> None:
    """The explicit three-argument form (scope key profiles) is parsed directly."""

    assert _parseWriteSecretArgs(["scope", "key", "dev,stg"]) == ("scope", "key", "dev,stg")


def testParseWriteSecretDottedForm() -> None:
    """The dotted two-argument form splits scope and key."""

    assert _parseWriteSecretArgs(["scope.key", "dev"]) == ("scope", "key", "dev")


def testParseWriteSecretRejectsBadArity() -> None:
    """An unsupported number of arguments is rejected."""

    with pytest.raises(typer.BadParameter):
        _parseWriteSecretArgs(["only"])


def testParseWriteSecretDottedRequiresDot() -> None:
    """The two-arg form requires a dot in the first argument."""

    with pytest.raises(typer.BadParameter):
        _parseWriteSecretArgs(["nodot", "dev"])


def testWriteSecretSucceedsWhenScopeExists(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret (read from the env var) is written when the scope exists."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.setenv(SECRET_ENV_VAR, "s3cret")
    fake = FakeClient(scopes=["my_scope"])
    monkeypatch.setattr(secrets_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["write-secret", "my_scope.api_key", "dev"])

    assert result.exit_code == 0
    assert fake.secrets.put_calls == [("my_scope", "api_key", "s3cret")]
    assert "written" in result.output


def testWriteSecretErrorsWhenEnvVarUnset(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clear error is shown when the secret env var is not set."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.delenv(SECRET_ENV_VAR, raising=False)

    result = runner.invoke(app, ["write-secret", "my_scope.api_key", "dev"])

    assert result.exit_code == 1
    assert SECRET_ENV_VAR in result.output


def testWriteSecretSuggestsCreateScopeWhenMissing(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the scope is missing, the create-scope command is suggested."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.setenv(SECRET_ENV_VAR, "value")
    fake = FakeClient(scopes=[])
    monkeypatch.setattr(secrets_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["write-secret", "ghost", "key", "dev"])

    assert result.exit_code == 0
    assert fake.secrets.put_calls == []
    assert "create-scope ghost dev" in result.output


def testCreateScopeSkipsExisting(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """An existing scope is skipped and reported as already present."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient(scopes=["already"])
    monkeypatch.setattr(secrets_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["create-scope", "already", "dev"])

    assert result.exit_code == 0
    assert fake.secrets.created == []
    assert "already existed" in result.output


def testCreateScopeCreatesWhenMissing(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing scope is created."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient(scopes=[])
    monkeypatch.setattr(secrets_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["create-scope", "fresh", "dev"])

    assert result.exit_code == 0
    assert fake.secrets.created == ["fresh"]
    assert "created" in result.output


def testCreateScopeJsonOutput(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """--json emits parseable JSON keyed by the raw profile name."""

    import json

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient(scopes=[])
    monkeypatch.setattr(secrets_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["create-scope", "fresh", "dev", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload == [{"workspace": "dev", "scope": "fresh", "status": "✅ created"}]
