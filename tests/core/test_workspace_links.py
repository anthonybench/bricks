"""Tests for building browser links to databricks objects."""

from __future__ import annotations

from sleepybricks.core.workspace import objectLink

HOST = "https://dev.cloud.databricks.com/"


def testWorkspacePathLinksToWorkspaceBrowser() -> None:
    assert (
        objectLink(HOST, "/Users/a@b.com/nb") == f"{HOST.rstrip('/')}/#workspace/Users/a@b.com/nb"
    )


def testFileStoreLinksToFilesUrlInAnyForm() -> None:
    expected = "https://dev.cloud.databricks.com/files/tmp/data.csv"
    assert objectLink(HOST, "/FileStore/tmp/data.csv") == expected
    assert objectLink(HOST, "dbfs:/FileStore/tmp/data.csv") == expected
    assert objectLink(HOST, "/dbfs/FileStore/tmp/data.csv") == expected


def testOtherDbfsPathsHaveNoLink() -> None:
    assert objectLink(HOST, "dbfs:/tmp/data.csv") is None
    assert objectLink(HOST, "/dbfs/mnt/x") is None
