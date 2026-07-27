"""Tests for the ``groups-audit`` command."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

import sleepybricks.cli.commands.groups_audit as groups_cmd
from sleepybricks.main import app
from tests.conftest import writeAccountConfig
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
        accountGroup("account users", ["u1", "u2"], group_id="g0"),  # all-users; excluded
    ]
    return FakeAccountClient(users=users, groups=groups)


def testGroupsAuditAutoDetectsAccountProfile(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """With one account profile in config, it is auto-detected (no --profile)."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    captured: list[str] = []

    def _client(profile: str) -> FakeAccountClient:
        captured.append(profile)
        return _account()

    monkeypatch.setattr(groups_cmd, "getAccountClient", _client)

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 0
    assert captured == ["ACCOUNT"]  # detected by content, whatever the name
    assert "Engineering" in result.output
    assert "Data" in result.output
    assert "alice@corp.com" in result.output
    assert "bob@corp.com" in result.output
    assert "True" in result.output and "False" in result.output
    assert "account users" not in result.output  # all-users group always excluded


def testGroupsAuditErrorsWhenNoAccountProfile(env) -> None:
    """No account profile (and no --profile) exits 1 with guidance."""

    writeAccountConfig(env.cfg, [])  # empty file: no account profiles

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 1
    assert "No account profile" in result.output


def testGroupsAuditErrorsWhenMultipleAccountProfiles(env) -> None:
    """Several account profiles require an explicit --profile."""

    writeAccountConfig(env.cfg, ["ACCOUNT", "ACCOUNT2"])

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 1
    assert "Multiple account profiles" in result.output


def testGroupsAuditExplicitProfileBypassesDetection(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit --profile is used even when auto-detection would find none."""

    writeAccountConfig(env.cfg, [])  # nothing to auto-detect
    captured: list[str] = []

    def _client(profile: str) -> FakeAccountClient:
        captured.append(profile)
        return _account()

    monkeypatch.setattr(groups_cmd, "getAccountClient", _client)

    result = runner.invoke(app, ["groups-audit", "--profile", "my_account"])

    assert result.exit_code == 0
    assert captured == ["my_account"]


def testGroupsAuditInactiveOnly(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--inactive keeps only inactive users and skips groups without any."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--inactive"])

    assert result.exit_code == 0
    assert "bob@corp.com" in result.output
    assert "alice@corp.com" not in result.output  # active, filtered out
    assert "Engineering" in result.output
    assert "Data" not in result.output  # no inactive members -> skipped


def testGroupsAuditFiltersByUsers(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--users keeps only the named users and hides groups without them."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--users", "bob@corp.com"])

    assert result.exit_code == 0
    assert "Engineering" in result.output  # contains bob
    assert "bob@corp.com" in result.output
    assert "alice@corp.com" not in result.output  # not requested
    assert "Data" not in result.output  # only alice -> hidden


def testGroupsAuditUsersIsCaseInsensitive(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Email matching ignores case."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--users", "BOB@CORP.COM"])

    assert result.exit_code == 0
    assert "bob@corp.com" in result.output


def testGroupsAuditUsersComposesWithInactive(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--users and --inactive together keep only requested inactive users."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(
        app, ["groups-audit", "--users", "alice@corp.com,bob@corp.com", "--inactive"]
    )

    assert result.exit_code == 0
    assert "bob@corp.com" in result.output  # requested and inactive
    assert "alice@corp.com" not in result.output  # requested but active
    assert "Data" not in result.output  # alice filtered out -> empty -> hidden


def testGroupsAuditUsersNoMatch(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """When no group contains the requested users, a clear message is shown."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--users", "nobody@corp.com"])

    assert result.exit_code == 0
    assert "No groups contain the requested users." in result.output


def testGroupsAuditUsersJson(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--users --json returns only matching groups/users."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--users", "bob@corp.com", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [g["group"] for g in payload] == ["Engineering"]
    assert [m["email"] for m in payload[0]["members"]] == ["bob@corp.com"]


def testGroupsAuditJson(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--json emits groups with their member users."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert "account users" not in [g["group"] for g in payload]  # excluded
    eng = next(g for g in payload if g["group"] == "Engineering")
    assert {"email": "bob@corp.com", "display_name": "Bob", "active": False} in eng["members"]
    assert {"email": "alice@corp.com", "display_name": "Alice", "active": True} in eng["members"]


def testGroupsAuditInactiveJsonSkipsEmptyGroups(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--inactive --json only includes groups that have inactive users."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])
    monkeypatch.setattr(groups_cmd, "getAccountClient", lambda profile: _account())

    result = runner.invoke(app, ["groups-audit", "--inactive", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [g["group"] for g in payload] == ["Engineering"]
    assert all(not m["active"] for g in payload for m in g["members"])


def testGroupsAuditGracefulOnAccountError(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure to reach the account API (after resolution) exits 1 with guidance."""

    writeAccountConfig(env.cfg, ["ACCOUNT"])

    def _boom(profile):
        raise RuntimeError("no account creds")

    monkeypatch.setattr(groups_cmd, "getAccountClient", _boom)

    result = runner.invoke(app, ["groups-audit"])

    assert result.exit_code == 1
    assert "Failed to query the account API" in result.output
