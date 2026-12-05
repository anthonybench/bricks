"""Tests for the ``sql`` command."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from databricks.sdk.service.sql import StatementState
from typer.testing import CliRunner

import sleepybricks.cli.commands.sql as sql_cmd
from sleepybricks.cli.commands.sql import SP_SECRET_ENV_VAR, _resolveStatement
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig

runner = CliRunner()


def _stmtResponse(columns: list[str], rows: list[list]) -> SimpleNamespace:
    """Build a minimal succeeded StatementResponse-like object."""

    schema = SimpleNamespace(columns=[SimpleNamespace(name=c) for c in columns])
    return SimpleNamespace(
        status=SimpleNamespace(state=StatementState.SUCCEEDED, error=None),
        manifest=SimpleNamespace(schema=schema),
        result=SimpleNamespace(data_array=rows),
        statement_id="s1",
    )


def _patchSql(monkeypatch: pytest.MonkeyPatch, responses: dict[str, SimpleNamespace]) -> None:
    """Wire the sql command to canned per-profile responses (no real SDK)."""

    monkeypatch.setattr(sql_cmd, "getClient", lambda profile: SimpleNamespace(name=profile))
    monkeypatch.setattr(sql_cmd, "findWarehouseId", lambda client, name: "wh-1")
    monkeypatch.setattr(
        sql_cmd, "runStatement", lambda client, stmt, wid, **kw: responses[client.name]
    )


def testResolveStatementReadsSqlFile(tmp_path: Path) -> None:
    """A ``.sql`` file is read and its contents returned."""

    sql_path = tmp_path / "query.sql"
    sql_path.write_text("select 1", encoding="utf-8")

    assert _resolveStatement(sql_path, None) == "select 1"


def testResolveStatementUsesLiteralString(tmp_path: Path) -> None:
    """A literal SQL string is returned unchanged."""

    assert _resolveStatement(None, "select 2") == "select 2"


def testResolveStatementRejectsBothOrNeither(tmp_path: Path) -> None:
    """Providing both or neither of -f/-s is an error."""

    with pytest.raises(typer.BadParameter):
        _resolveStatement(None, None)
    with pytest.raises(typer.BadParameter):
        _resolveStatement(tmp_path / "a.sql", "select 1")


def testResolveStatementRequiresSqlExtension(tmp_path: Path) -> None:
    """A non-.sql file path is rejected."""

    bad = tmp_path / "query.txt"
    bad.write_text("select 1", encoding="utf-8")

    with pytest.raises(typer.BadParameter):
        _resolveStatement(bad, None)


def testSqlGracefulWhenConfigMissing(env: SimpleNamespace) -> None:
    """With no databricks config, the command exits 1 with a clear message."""

    result = runner.invoke(app, ["sql", "-s", "select 1", "dev,stg"])

    assert result.exit_code == 1
    assert "Databricks config not found" in result.output


def testSqlGracefulWhenProfileUnknown(env: SimpleNamespace) -> None:
    """An unknown profile is reported with the available ones."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["sql", "-s", "select 1", "dev,prod"])

    assert result.exit_code == 1
    assert "prod" in result.output


def testSqlJsonResults(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """--json emits columns and rows per workspace."""

    writeDatabricksConfig(env.cfg, ["dev"])
    _patchSql(monkeypatch, {"dev": _stmtResponse(["x"], [["1"]])})

    result = runner.invoke(app, ["sql", "-s", "select x", "dev", "--json"])

    assert result.exit_code == 0
    assert json.loads(result.output) == [{"workspace": "dev", "columns": ["x"], "rows": [["1"]]}]


def testSqlSumPerWorkspaceAndTotal(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """--sum shows each workspace's sum and a grand total."""

    writeDatabricksConfig(env.cfg, ["dev", "stg"])
    _patchSql(
        monkeypatch,
        {
            "dev": _stmtResponse(["amount"], [["10"], ["5"]]),
            "stg": _stmtResponse(["amount"], [["2.5"]]),
        },
    )

    result = runner.invoke(app, ["sql", "-s", "select amount", "dev,stg", "--sum", "amount"])

    assert result.exit_code == 0
    assert "15" in result.output
    assert "2.5" in result.output
    assert "TOTAL" in result.output
    assert "17.5" in result.output


def testSqlSumJson(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """--sum --json returns per-workspace sums and a total."""

    writeDatabricksConfig(env.cfg, ["dev"])
    _patchSql(monkeypatch, {"dev": _stmtResponse(["amount"], [["10"], ["5"]])})

    result = runner.invoke(app, ["sql", "-s", "q", "dev", "--sum", "amount", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["total"] == 15
    assert payload["sums"] == [{"workspace": "dev", "sum": 15}]


def testSqlOutWritesCsvAndAppendsExtension(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """--out writes a CSV (with a leading profile column) and enforces .csv."""

    writeDatabricksConfig(env.cfg, ["dev"])
    _patchSql(monkeypatch, {"dev": _stmtResponse(["a", "b"], [["1", "2"], ["3", "4"]])})

    out = tmp_path / "result"  # no extension
    result = runner.invoke(app, ["sql", "-s", "q", "dev", "--out", str(out)])

    assert result.exit_code == 0
    written = tmp_path / "result.csv"
    assert written.exists()
    lines = written.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "profile,a,b"
    assert lines[1] == "dev,1,2"
    assert lines[2] == "dev,3,4"


def testSqlAsSpRequiresSecret(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """--as-sp without the OAuth secret env var exits 1 with guidance."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.delenv(SP_SECRET_ENV_VAR, raising=False)

    result = runner.invoke(app, ["sql", "-s", "select 1", "dev", "--as-sp", "app-123"])

    assert result.exit_code == 1
    assert SP_SECRET_ENV_VAR in result.output


def testSqlAsSpRunsAsServicePrincipal(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--as-sp authenticates with the SP's app id + env secret against the profile host."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.setenv(SP_SECRET_ENV_VAR, "topsecret")

    captured: dict[str, str] = {}

    def _fakeSp(host: str, application_id: str, client_secret: str):
        captured.update(host=host, app=application_id, secret=client_secret)
        return SimpleNamespace(name="dev")

    monkeypatch.setattr(sql_cmd, "getServicePrincipalClient", _fakeSp)
    monkeypatch.setattr(sql_cmd, "findWarehouseId", lambda client, name: "wh-1")
    monkeypatch.setattr(
        sql_cmd, "runStatement", lambda client, stmt, wid, **kw: _stmtResponse(["x"], [["1"]])
    )

    result = runner.invoke(app, ["sql", "-s", "select x", "dev", "--as-sp", "app-123", "--json"])

    assert result.exit_code == 0
    assert captured["app"] == "app-123"
    assert captured["secret"] == "topsecret"
    assert "dev.example.cloud.databricks.com" in captured["host"]  # from the profile
    assert json.loads(result.output) == [{"workspace": "dev", "columns": ["x"], "rows": [["1"]]}]


def testSqlOutAndSumAreMutuallyExclusive(env: SimpleNamespace) -> None:
    """Passing both --out and --sum is rejected."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["sql", "-s", "q", "dev", "--out", "x", "--sum", "y"])

    assert result.exit_code != 0


def _failedResponse(message: str) -> SimpleNamespace:
    """Build a minimal failed StatementResponse-like object."""

    return SimpleNamespace(
        status=SimpleNamespace(state=StatementState.FAILED, error=SimpleNamespace(message=message)),
        manifest=None,
        result=None,
        statement_id="s1",
    )


def testSqlMultiStatementShowsLastResult(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Statements run in order; only the last one's rows are shown, and USE carries over."""

    writeDatabricksConfig(env.cfg, ["dev"])
    calls: list[tuple[str, object, object]] = []

    def fakeRun(client, stmt, wid, catalog=None, schema=None):
        calls.append((stmt, catalog, schema))
        return _stmtResponse(["n"], [[stmt[-1]]])

    monkeypatch.setattr(sql_cmd, "getClient", lambda profile: SimpleNamespace(name=profile))
    monkeypatch.setattr(sql_cmd, "findWarehouseId", lambda client, name: "wh-1")
    monkeypatch.setattr(sql_cmd, "runStatement", fakeRun)

    result = runner.invoke(
        app,
        ["sql", "-s", "use catalog main; use schema sales; select 1; select 2;", "dev", "--json"],
    )

    assert result.exit_code == 0, result.output
    assert calls == [
        ("use catalog main", None, None),
        ("use schema sales", "main", None),
        ("select 1", "main", "sales"),
        ("select 2", "main", "sales"),
    ]
    assert json.loads(result.output) == [{"workspace": "dev", "columns": ["n"], "rows": [["2"]]}]


def testSqlMultiStatementStopsAtFirstFailure(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing statement stops that workspace and names which statement failed."""

    writeDatabricksConfig(env.cfg, ["dev"])
    calls: list[str] = []

    def fakeRun(client, stmt, wid, **kwargs):
        calls.append(stmt)
        return _failedResponse("boom") if stmt == "bad" else _stmtResponse(["x"], [["1"]])

    monkeypatch.setattr(sql_cmd, "getClient", lambda profile: SimpleNamespace(name=profile))
    monkeypatch.setattr(sql_cmd, "findWarehouseId", lambda client, name: "wh-1")
    monkeypatch.setattr(sql_cmd, "runStatement", fakeRun)

    result = runner.invoke(app, ["sql", "-s", "select 1; bad; select 3", "dev", "--json"])

    assert calls == ["select 1", "bad"]
    [row] = json.loads(result.output)
    assert row["error"].startswith("statement 2/3")
    assert "boom" in row["error"]


def testSqlRejectsInputWithNoStatements(env: SimpleNamespace) -> None:
    """Input that is only separators/comments is a usage error."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["sql", "-s", " ; -- nothing", "dev"])

    assert result.exit_code != 0
