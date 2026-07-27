"""Databricks workspace client helpers shared across commands."""

from __future__ import annotations

import time
from io import BytesIO

from databricks.sdk import AccountClient, WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.sql import StatementResponse, StatementState
from databricks.sdk.service.workspace import ImportFormat

# Terminal statement states; anything else means the query is still in flight.
_TERMINAL_STATES = {
    StatementState.SUCCEEDED,
    StatementState.FAILED,
    StatementState.CANCELED,
    StatementState.CLOSED,
}


def getClient(profile: str) -> WorkspaceClient:
    """Build a workspace client for a databricks profile.

    The client reads host/token from the standard databricks config file
    (``~/.databrickscfg`` or ``DATABRICKS_CONFIG_FILE``).

    Args:
        profile: The databricks profile name.

    Returns:
        A configured :class:`WorkspaceClient`.
    """

    return WorkspaceClient(profile=profile)


def getAccountClient(profile: str | None = None) -> AccountClient:
    """Build an account-level client for account-scoped operations.

    Account operations (users, groups) are not tied to a single workspace. When
    a profile is given it is used; otherwise the SDK's default account-auth
    resolution applies (env vars or the default account profile).

    Args:
        profile: Optional account profile name in ``~/.databrickscfg`` (a profile
            whose host is ``accounts.<cloud>.databricks.com`` with an
            ``account_id``).

    Returns:
        A configured :class:`AccountClient`.
    """

    if profile:
        return AccountClient(profile=profile)
    return AccountClient()


def isDbfsPath(databricks_path: str) -> bool:
    """Return whether a databricks path targets DBFS/filestore.

    DBFS (including the filestore) uses the DBFS API; everything else lives in
    the workspace object tree.

    Args:
        databricks_path: The path to classify.

    Returns:
        ``True`` for DBFS/filestore paths, ``False`` for workspace paths.
    """

    lowered = databricks_path.lower()
    return (
        lowered.startswith("dbfs:/")
        or lowered.startswith("/dbfs/")
        or lowered.startswith("/filestore")
    )


def pathExists(client: WorkspaceClient, databricks_path: str) -> bool:
    """Return whether a file/object exists at a databricks path.

    Args:
        client: The workspace client to query.
        databricks_path: The path to check (DBFS or workspace).

    Returns:
        ``True`` when the path exists.
    """

    try:
        if isDbfsPath(databricks_path):
            client.dbfs.get_status(databricks_path)
        else:
            client.workspace.get_status(databricks_path)
        return True
    except NotFound:
        return False


def downloadFile(client: WorkspaceClient, databricks_path: str) -> bytes:
    """Download the contents of a file at a databricks path.

    Args:
        client: The workspace client to read from.
        databricks_path: The source path (DBFS or workspace).

    Returns:
        The file contents as bytes.
    """

    if isDbfsPath(databricks_path):
        stream = client.dbfs.download(databricks_path)
    else:
        stream = client.workspace.download(databricks_path)
    return stream.read()


def uploadFile(client: WorkspaceClient, databricks_path: str, content: bytes) -> None:
    """Upload (overwriting) file contents to a databricks path.

    Args:
        client: The workspace client to write to.
        databricks_path: The destination path (DBFS or workspace).
        content: The bytes to write.

    Returns:
        None.
    """

    if isDbfsPath(databricks_path):
        client.dbfs.upload(databricks_path, BytesIO(content), overwrite=True)
    else:
        client.workspace.upload(
            databricks_path, BytesIO(content), format=ImportFormat.AUTO, overwrite=True
        )


def findWarehouseId(client: WorkspaceClient, warehouse_name: str) -> str | None:
    """Return the id of the warehouse matching a name, if present.

    Args:
        client: The workspace client to query.
        warehouse_name: The exact (case-sensitive) warehouse name to find.

    Returns:
        The warehouse id, or ``None`` when no warehouse matches.
    """

    for endpoint in client.warehouses.list():
        if endpoint.name == warehouse_name:
            return endpoint.id
    return None


def runStatement(
    client: WorkspaceClient,
    statement: str,
    warehouse_id: str,
    poll_interval_seconds: float = 2.0,
) -> StatementResponse:
    """Execute a SQL statement and block until it reaches a terminal state.

    Args:
        client: The workspace client to run against.
        statement: The SQL text to execute.
        warehouse_id: The serverless SQL warehouse id to run on.
        poll_interval_seconds: Delay between status polls while the statement runs.

    Returns:
        The terminal :class:`StatementResponse`.
    """

    response = client.statement_execution.execute_statement(
        statement=statement,
        warehouse_id=warehouse_id,
        wait_timeout="50s",
    )

    while response.status is not None and response.status.state not in _TERMINAL_STATES:
        time.sleep(poll_interval_seconds)
        response = client.statement_execution.get_statement(response.statement_id)

    return response
