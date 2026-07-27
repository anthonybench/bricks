"""Tests for the ``groups-audit`` command."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

import sleepybricks.cli.commands.groups_audit as groups_cmd
from sleepybricks.main import app
from tests.fakes import FakeAccountClient, accountGroup, accountUser

runner = CliRunner()


def _account() -> FakeAccountClient:
    users = [
        accountUser("alice@corp.com", "Alice", True, "u1"),
        accountUser("bob@corp.com", "Bob", False, "u2"),  # inactive — likely left
    ]
    groups = [
        accountGroup("Engineering", ["u1", "u2"], group_id="g1"),
        accountGroup("Data", ["u1"], group_id="g2"),  # only active members
    ]
    return FakeAccountClient(users=users, groups=groups)


def testGroupsAuditListsPerGroup(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each group is listed with its users (email, display name, active)."""

    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 0
    assert "Engineering" in result.output
    assert "Data" in result.output
    assert "alice@corp.com" in result.output
    assert "bob@corp.com" in result.output
    assert "True" in result.output and "False" in result.output


def testGroupsAuditInactiveOnly(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--inactive keeps only inactive users and skips groups without any."""

    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--inactive"])

    assert result.exit_code == 0
    assert "bob@corp.com" in result.output
    assert "alice@corp.com" not in result.output  # active, filtered out
    assert "Engineering" in result.output
    assert "Data" not in result.output  # no inactive members -> skipped


def testGroupsAuditJson(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--json emits groups with their member users."""

    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    eng = next(g for g in payload if g["group"] == "Engineering")
    assert {"email": "bob@corp.com", "display_name": "Bob", "active": False} in eng["members"]
    assert {"email": "alice@corp.com", "display_name": "Alice", "active": True} in eng["members"]


def testGroupsAuditInactiveJsonSkipsEmptyGroups(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--inactive --json only includes groups that have inactive users."""

    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--inactive", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [g["group"] for g in payload] == ["Engineering"]
    assert all(not m["active"] for g in payload for m in g["members"])


def testGroupsAuditGracefulOnAccountError(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure to reach the account API exits 1 with guidance."""

    def _boom(profile):
        raise RuntimeError("no account creds")

    monkeypatch.setattr(groups_cmd, "getAccountClient", _boom)

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 1
    assert "account" in result.output.lower()
