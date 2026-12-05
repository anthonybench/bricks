"""Databricks workspace client helpers shared across commands."""

from __future__ import annotations

import time
from io import BytesIO
from pathlib import PurePosixPath

from databricks.sdk import AccountClient, WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.sql import StatementResponse, StatementState
from databricks.sdk.service.workspace import ExportFormat, ImportFormat, Language, ObjectType

# Local file extensions that databricks imports as notebooks, and the notebook
# language to import them as. ``.ipynb`` is handled separately (JUPYTER format).
_NOTEBOOK_LANGUAGES = {
    ".py": Language.PYTHON,
    ".sql": Language.SQL,
    ".scala": Language.SCALA,
    ".r": Language.R,
}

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


def getServicePrincipalClient(
    host: str, application_id: str, client_secret: str
) -> WorkspaceClient:
    """Build a workspace client authenticated as a service principal (OAuth M2M).

    Operations run under the service principal rather than the profile's user, so
    e.g. SQL statements execute as that principal.

    Args:
        host: The workspace host URL (taken from the profile).
        application_id: The service principal's OAuth client id (application id).
        client_secret: The service principal's OAuth client secret.

    Returns:
        A workspace client authenticated as the service principal.
    """

    return WorkspaceClient(
        host=host,
        client_id=application_id,
        client_secret=client_secret,
        auth_type="oauth-m2m",
    )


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


def objectLink(host: str, databricks_path: str) -> str | None:
    """Build a browser link to an object at a databricks path, when one exists.

    Workspace objects (notebooks, files, folders) open in the workspace browser.
    FileStore files are served over HTTP under ``/files/``. Other DBFS paths have
    no page to link to.

    Args:
        host: The workspace host URL.
        databricks_path: The object's path (DBFS or workspace).

    Returns:
        The URL, or ``None`` when the path has no browsable page.
    """

    base = host.rstrip("/")
    if not isDbfsPath(databricks_path):
        path = databricks_path if databricks_path.startswith("/") else f"/{databricks_path}"
        return f"{base}/#workspace{path}"

    # Normalize dbfs:/x and /dbfs/x to /x, then link only FileStore content.
    lowered = databricks_path.lower()
    if lowered.startswith("dbfs:/"):
        path = databricks_path[len("dbfs:") :]
    elif lowered.startswith("/dbfs/"):
        path = databricks_path[len("/dbfs") :]
    else:
        path = databricks_path
    prefix = "/filestore/"
    if path.lower().startswith(prefix):
        return f"{base}/files/{path[len(prefix):]}"
    return None


def findClustersByName(client: WorkspaceClient, cluster_name: str) -> list:
    """Return all clusters whose name matches exactly.

    Args:
        client: The workspace client to query.
        cluster_name: The exact cluster name to match.

    Returns:
        A list of matching cluster details.
    """

    return [cluster for cluster in client.clusters.list() if cluster.cluster_name == cluster_name]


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


def readForCopy(
    client: WorkspaceClient, databricks_path: str
) -> tuple[bytes, ImportFormat | None, Language | None]:
    """Read an object for copying elsewhere, classifying it as notebook or file.

    Workspace paths carry no extension, so the source object's own type/language
    (via ``get_status``) decides how it should be re-imported: a notebook is read
    as SOURCE and tagged for SOURCE import with its language (so it lands as a
    notebook, not a file); anything else (or any DBFS path) is read raw for an
    AUTO import.

    Args:
        client: The workspace client to read from.
        databricks_path: The source path (DBFS or workspace).

    Returns:
        A tuple of (content, import format, language). ``import_format`` is
        ``None`` for DBFS paths (where it doesn't apply).
    """

    if isDbfsPath(databricks_path):
        return client.dbfs.download(databricks_path).read(), None, None

    info = client.workspace.get_status(databricks_path)
    if info.object_type == ObjectType.NOTEBOOK:
        content = client.workspace.download(databricks_path, format=ExportFormat.SOURCE).read()
        return content, ImportFormat.SOURCE, info.language

    return client.workspace.download(databricks_path).read(), ImportFormat.AUTO, None


def _workspaceImportSpec(source_name: str | None) -> tuple[ImportFormat, Language | None]:
    """Choose the workspace import format/language for a source file name.

    Notebook source extensions are imported as notebooks (SOURCE + language, or
    JUPYTER for ``.ipynb``) so they land as real notebooks rather than plain
    workspace files. Anything else uses AUTO, which databricks stores as a file.

    Args:
        source_name: The local file name (with extension), or ``None`` when the
            source extension is unknown.

    Returns:
        A tuple of (import format, language). Language is ``None`` unless a
        specific notebook language applies.
    """

    suffix = PurePosixPath(source_name).suffix.lower() if source_name else ""
    if suffix == ".ipynb":
        return ImportFormat.JUPYTER, None
    language = _NOTEBOOK_LANGUAGES.get(suffix)
    if language is not None:
        return ImportFormat.SOURCE, language
    return ImportFormat.AUTO, None


def uploadKind(databricks_path: str, source_name: str | None) -> str:
    """Describe how a file will land, for status output.

    Args:
        databricks_path: The destination path.
        source_name: The local file name (with extension), or ``None``.

    Returns:
        ``"dbfs"``, ``"notebook"``, or ``"workspace"``.
    """

    if isDbfsPath(databricks_path):
        return "dbfs"
    import_format, _ = _workspaceImportSpec(source_name)
    return "workspace" if import_format == ImportFormat.AUTO else "notebook"


def uploadFile(
    client: WorkspaceClient,
    databricks_path: str,
    content: bytes,
    *,
    source_name: str | None = None,
    import_format: ImportFormat | None = None,
    language: Language | None = None,
) -> None:
    """Upload (overwriting) file contents to a databricks path.

    For workspace destinations the import format/language can be given
    explicitly (e.g. from :func:`readForCopy` when propagating a notebook);
    otherwise it is derived from ``source_name`` — notebook source files
    (``.py``/``.sql``/``.scala``/``.r``/``.ipynb``) are imported as notebooks and
    everything else (and any DBFS path) is written as a plain file.

    Args:
        client: The workspace client to write to.
        databricks_path: The destination path (DBFS or workspace).
        content: The bytes to write.
        source_name: The local file name (with extension) used to detect
            notebooks when ``import_format`` isn't given.
        import_format: Explicit workspace import format (overrides detection).
        language: Explicit notebook language, used with ``import_format``.

    Returns:
        None.
    """

    if isDbfsPath(databricks_path):
        client.dbfs.upload(databricks_path, BytesIO(content), overwrite=True)
        return

    if import_format is None:
        import_format, language = _workspaceImportSpec(source_name)
    client.workspace.upload(
        databricks_path,
        BytesIO(content),
        format=import_format,
        language=language,
        overwrite=True,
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
    *,
    catalog: str | None = None,
    schema: str | None = None,
) -> StatementResponse:
    """Execute a SQL statement and block until it reaches a terminal state.

    Each call is independent: the Statement Execution API keeps no session, so
    the default catalog/schema must be passed per statement.

    Args:
        client: The workspace client to run against.
        statement: The SQL text to execute (a single statement).
        warehouse_id: The serverless SQL warehouse id to run on.
        poll_interval_seconds: Delay between status polls while the statement runs.
        catalog: Optional default catalog for unqualified names.
        schema: Optional default schema for unqualified names.

    Returns:
        The terminal :class:`StatementResponse`.
    """

    response = client.statement_execution.execute_statement(
        statement=statement,
        warehouse_id=warehouse_id,
        wait_timeout="50s",
        catalog=catalog,
        schema=schema,
    )

    while response.status is not None and response.status.state not in _TERMINAL_STATES:
        time.sleep(poll_interval_seconds)
        response = client.statement_execution.get_statement(response.statement_id)

    return response
