"""Tests for the ``grant`` command and its statement-building core."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from databricks.sdk.service.sql import StatementState
from typer.testing import CliRunner

import sleepybricks.cli.commands.grant as grant_cmd
from sleepybricks.core.grants import (
    buildGrantStatements,
    parseUnityObject,
    quotePrincipal,
)
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig

runner = CliRunner()


# --- pure core: parsing + statement building ---------------------------------


def testParseUnityObjectLevels() -> None:
    """A 1/2/3-part name parses into the right components and level."""

    catalog = parseUnityObject("cat")
    assert (catalog.catalog, catalog.schema, catalog.table) == ("cat", None, None)
    assert catalog.level == "catalog"

    schema = parseUnityObject("cat.sch")
    assert (schema.catalog, schema.schema, schema.table) == ("cat", "sch", None)
    assert schema.level == "schema"

    table = parseUnityObject("cat.sch.tbl")
    assert (table.catalog, table.schema, table.table) == ("cat", "sch", "tbl")
    assert table.level == "table"


def testParseUnityObjectRejectsBadNames() -> None:
    """Empty parts or more than three components are rejected."""

    for bad in ["", "a.b.c.d", "a..b", "cat."]:
        with pytest.raises(ValueError):
            parseUnityObject(bad)


def testQuotePrincipalEscapesBackticks() -> None:
    """Principals are backtick-quoted with embedded backticks doubled."""

    assert quotePrincipal("data_science") == "`data_science`"
    assert quotePrincipal("a`b") == "`a``b`"


def testBuildGrantStatementsReadTable() -> None:
    """read on a single table issues USE_CATALOG, USE_SCHEMA, and SELECT."""

    statements = buildGrantStatements("cat", {"sch": ["tbl"]}, "me@co.com", "read")

    assert statements == [
        "GRANT USE_CATALOG ON CATALOG cat TO `me@co.com`;",
        "GRANT USE_SCHEMA ON SCHEMA cat.sch TO `me@co.com`;",
        "GRANT SELECT ON TABLE cat.sch.tbl TO `me@co.com`;",
    ]


def testBuildGrantStatementsAccessLevels() -> None:
    """Each access level maps to the documented table-level privilege."""

    def tablePrivilege(access: str) -> str:
        stmts = buildGrantStatements("c", {"s": ["t"]}, "grp", access)
        return stmts[-1]

    assert tablePrivilege("read") == "GRANT SELECT ON TABLE c.s.t TO `grp`;"
    assert tablePrivilege("write") == "GRANT SELECT, MODIFY ON TABLE c.s.t TO `grp`;"
    assert tablePrivilege("all") == "GRANT ALL PRIVILEGES ON TABLE c.s.t TO `grp`;"
    assert tablePrivilege("manage") == "GRANT MANAGE ON TABLE c.s.t TO `grp`;"


def testBuildGrantStatementsCatalogWide() -> None:
    """A multi-schema scope issues USE_SCHEMA per schema and a grant per table."""

    statements = buildGrantStatements("cat", {"s1": ["t1", "t2"], "s2": ["t3"]}, "grp", "write")

    assert statements == [
        "GRANT USE_CATALOG ON CATALOG cat TO `grp`;",
        "GRANT USE_SCHEMA ON SCHEMA cat.s1 TO `grp`;",
        "GRANT SELECT, MODIFY ON TABLE cat.s1.t1 TO `grp`;",
        "GRANT SELECT, MODIFY ON TABLE cat.s1.t2 TO `grp`;",
        "GRANT USE_SCHEMA ON SCHEMA cat.s2 TO `grp`;",
        "GRANT SELECT, MODIFY ON TABLE cat.s2.t3 TO `grp`;",
    ]


# --- CLI behavior ------------------------------------------------------------


def _fakeClientWithCatalog(catalog: dict[str, list[str]]):
    """Build a fake workspace client exposing UC schema/table listing."""

    schemas = [SimpleNamespace(name=name) for name in catalog]

    def listTables(*, catalog_name: str, schema_name: str):
        return iter(SimpleNamespace(name=t) for t in catalog[schema_name])

    return SimpleNamespace(
        schemas=SimpleNamespace(list=lambda *, catalog_name: iter(schemas)),
        tables=SimpleNamespace(list=listTables),
    )


def _succeeded():
    return SimpleNamespace(status=SimpleNamespace(state=StatementState.SUCCEEDED, error=None))


def testGrantGracefulWhenConfigMissing(env: SimpleNamespace) -> None:
    """With no databricks config, the command exits 1 with a clear message."""

    result = runner.invoke(app, ["grant", "group", "ds", "read", "cat.sch.tbl", "dev"])

    assert result.exit_code == 1
    assert "Databricks config not found" in result.output


def testGrantRejectsNonEmailUser(env: SimpleNamespace) -> None:
    """A 'user' principal without an '@' is rejected before any workspace call."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["grant", "user", "notanemail", "read", "cat.sch.tbl", "dev"])

    assert result.exit_code != 0
    assert "email" in result.output.lower()


def testGrantDryRunTablePrintsStatements(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--dry-run on a table needs no warehouse and prints the statements."""

    writeDatabricksConfig(env.cfg, ["dev"])
    monkeypatch.setattr(grant_cmd, "getClient", lambda profile: SimpleNamespace())

    result = runner.invoke(
        app,
        ["grant", "sp", "app-123", "manage", "cat.sch.tbl", "dev", "--dry-run"],
    )

    assert result.exit_code == 0
    assert "GRANT USE_CATALOG ON CATALOG cat TO `app-123`;" in result.output
    assert "GRANT MANAGE ON TABLE cat.sch.tbl TO `app-123`;" in result.output


def testGrantExecutesAndReportsPerWorkspace(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A catalog-wide grant enumerates schemas/tables and runs every statement."""

    writeDatabricksConfig(env.cfg, ["dev"])

    client = _fakeClientWithCatalog({"sales": ["orders", "refunds"], "information_schema": ["x"]})
    executed: list[str] = []

    monkeypatch.setattr(grant_cmd, "getClient", lambda profile: client)
    monkeypatch.setattr(grant_cmd, "findWarehouseId", lambda c, name: "wh-1")

    def fakeRun(c, statement, warehouse_id):
        executed.append(statement)
        return _succeeded()

    monkeypatch.setattr(grant_cmd, "runStatement", fakeRun)

    result = runner.invoke(app, ["grant", "group", "ds", "read", "cat", "dev", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    # information_schema is skipped; only the 2 sales tables are in scope.
    assert payload == [
        {"workspace": "dev", "tables": "2", "statements": "4", "status": "✅ granted"}
    ]
    assert not any("information_schema" in stmt for stmt in executed)
    assert "GRANT SELECT ON TABLE cat.sales.orders TO `ds`;" in executed


def testGrantReportsStatementFailure(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing statement is surfaced per workspace without raising."""

    writeDatabricksConfig(env.cfg, ["dev"])

    client = _fakeClientWithCatalog({"sch": ["tbl"]})
    monkeypatch.setattr(grant_cmd, "getClient", lambda profile: client)
    monkeypatch.setattr(grant_cmd, "findWarehouseId", lambda c, name: "wh-1")

    def failingRun(c, statement, warehouse_id):
        return SimpleNamespace(
            status=SimpleNamespace(
                state=StatementState.FAILED,
                error=SimpleNamespace(message="permission denied"),
            )
        )

    monkeypatch.setattr(grant_cmd, "runStatement", failingRun)

    result = runner.invoke(app, ["grant", "group", "ds", "read", "cat.sch.tbl", "dev", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert "permission denied" in payload[0]["status"]
