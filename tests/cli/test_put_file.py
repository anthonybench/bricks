"""Tests for the ``put-file`` command."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

import sleepybricks.cli.commands.put_file as put_file_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient

runner = CliRunner()


def _localFile(tmp_path: Path) -> Path:
    path = tmp_path / "notebook.py"
    path.write_text("print('hi')\n", encoding="utf-8")
    return path


def testUploadsToWorkspacePath(env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A workspace-tree destination uses the workspace import API."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient()
    monkeypatch.setattr(put_file_cmd, "getClient", lambda profile: fake)
    local = _localFile(tmp_path)

    result = runner.invoke(app, ["put-file", str(local), "/Users/me/notebook.py", "dev"])

    assert result.exit_code == 0
    assert fake.workspace.uploaded == [("/Users/me/notebook.py", True)]
    assert fake.dbfs.uploaded == []
    assert "uploaded → workspace" in result.output


def testUploadsToFilestorePath(env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A /FileStore destination uses the DBFS API."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient()
    monkeypatch.setattr(put_file_cmd, "getClient", lambda profile: fake)
    local = _localFile(tmp_path)

    result = runner.invoke(app, ["put-file", str(local), "/FileStore/tmp/notebook.py", "dev"])

    assert result.exit_code == 0
    assert fake.dbfs.uploaded == [("/FileStore/tmp/notebook.py", True)]
    assert fake.workspace.uploaded == []
    assert "uploaded → dbfs" in result.output


def testMissingLocalFileIsRejected(env, tmp_path: Path) -> None:
    """A non-existent local file is rejected before any upload."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["put-file", str(tmp_path / "nope.py"), "/Users/me/x.py", "dev"])

    assert result.exit_code != 0
