"""``put-file`` command: upload a local file/notebook to each workspace."""

from __future__ import annotations

import io
from pathlib import Path

import typer
from databricks.sdk.service.workspace import ImportFormat

from sleepybricks.cli.runtime import bootstrap
from sleepybricks.core.workspace import getClient
from sleepybricks.utils.formatting import emitRows


def _isDbfsPath(databricks_path: str) -> bool:
    """Return whether a destination path targets DBFS/filestore.

    Paths under DBFS (including the filestore) are uploaded via the DBFS API;
    everything else is imported into the workspace object tree.

    Args:
        databricks_path: The destination path.

    Returns:
        ``True`` for DBFS/filestore destinations.
    """

    lowered = databricks_path.lower()
    return (
        lowered.startswith("dbfs:/")
        or lowered.startswith("/dbfs/")
        or lowered.startswith("/filestore")
    )


def register(app: typer.Typer) -> None:
    """Register the ``put-file`` command.

    Args:
        app: Root Typer application instance.

    Returns:
        None.
    """

    @app.command("put-file")
    def putFile(
        local_path: Path = typer.Argument(
            ..., exists=True, dir_okay=False, readable=True, help="Local file to upload."
        ),
        databricks_path: str = typer.Argument(
            ..., help="Destination path (DBFS/filestore or workspace)."
        ),
        profile_list: str = typer.Argument(
            ..., help="Comma-separated profiles, e.g. 'dev,stg,us'."
        ),
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Upload a local file/notebook to a path across one or more workspaces.

        The destination may be a DBFS/filestore path (``dbfs:/``, ``/dbfs/``,
        ``/FileStore``) or a workspace path (``/Users``, ``/Shared``, ...); the
        right API is chosen automatically. Existing files are overwritten.

        Args:
            local_path: The local file to upload.
            databricks_path: The destination path in each workspace.
            profile_list: Comma-separated list of profiles.
            json_output: Emit JSON instead of a table.

        Returns:
            None.
        """

        config, profiles = bootstrap(profile_list)
        data = local_path.read_bytes()
        to_dbfs = _isDbfsPath(databricks_path)
        kind = "dbfs" if to_dbfs else "workspace"

        rows: list[list[str]] = []
        for profile in profiles:
            try:
                client = getClient(profile)
                if to_dbfs:
                    client.dbfs.upload(databricks_path, io.BytesIO(data), overwrite=True)
                else:
                    client.workspace.upload(
                        databricks_path,
                        io.BytesIO(data),
                        format=ImportFormat.AUTO,
                        overwrite=True,
                    )
                rows.append([profile, databricks_path, f"✅ uploaded → {kind}"])
            except Exception as error:  # noqa: BLE001 - surface any SDK/auth error per profile
                rows.append([profile, databricks_path, f"⚠️ error: {error}"])

        emitRows(
            rows,
            ["Workspace", "Target", "Status"],
            label_fn=config.labelFor,
            table_style=config.table_style,
            as_json=json_output,
        )
